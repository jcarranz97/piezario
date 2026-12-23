"""One sync: clone, walk, store, diff, swap (FR-040 to FR-046, FR-220).

The order is what makes a failed sync harmless (FR-044, NFR-017):

1. Clone and walk into memory. Nothing in the database has changed.
2. Hash every file and copy it into the content-addressed store. Blobs
   are immutable and keyed by content, so a sync that dies after this
   step leaves only bytes nothing points at yet.
3. Diff against the live projects and apply every change in **one**
   transaction. Either the whole new state is visible or none of it is.
"""

import hashlib
import logging
import shutil
import tempfile
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import exists, func, literal, select, update
from sqlalchemy.orm import Session

from app import storage
from app.assets.models import AssetTree, CatalogAsset
from app.assets.sync import StagedAsset, apply_assets, stage_assets
from app.audit_log import service as audit_log
from app.audit_log.models import ActionChannel
from app.catalogs.models import Catalog, SourceType
from app.changes import history, releases
from app.changes.models import ChangeEvent
from app.config import settings
from app.exceptions import AppExceptionError
from app.imports.catalog_config import read_catalog_config
from app.imports.derive import ImportedProject, derive
from app.imports.kinds import FileKind
from app.imports.walker import walk
from app.inventory.models import InventorySection
from app.inventory.store import cost_row
from app.inventory.sync import (
    StagedInventory,
    apply_inventory,
    refresh,
    stage_inventory,
)
from app.models import utcnow
from app.projects import components
from app.projects.derived import apply_readme, refresh_from_files
from app.projects.models import FileOrigin, Project, ProjectFile, ProjectPathHistory
from app.sources import crypto, git
from app.sources.exceptions import (
    CatalogNotEmptyError,
    SourceError,
    SourceTokenInvalidError,
)
from app.sources.models import (
    CatalogSource,
    ImportPart,
    SyncChange,
    SyncChangeKind,
    SyncRun,
    SyncStatus,
)

logger = logging.getLogger(__name__)

# Move detection (FR-220, FR-221), by Jaccard similarity of file hashes.
MOVE_CONFIDENT = Decimal("0.8")
MOVE_SUSPECTED = Decimal("0.3")

Fetcher = Callable[[CatalogSource, Path], str]

STAT_FOR = {
    SyncChangeKind.CREATED: "projects_created",
    SyncChangeKind.UPDATED: "projects_updated",
    SyncChangeKind.MOVED: "projects_moved",
    SyncChangeKind.SUSPECTED_MOVE: "projects_suspected_moved",
    SyncChangeKind.REMOVED: "projects_removed",
    SyncChangeKind.ADOPTED: "projects_adopted",
}


def fetch_from_github(source: CatalogSource, dest: Path) -> str:
    """Clone the linked repository into ``dest``; return the commit SHA."""
    token = None
    if source.token_ciphertext is not None:
        token = crypto.decrypt(source.token_ciphertext)
        if token is None:  # SOURCE_TOKEN_KEY changed since it was saved
            raise SourceTokenInvalidError
    return git.clone(
        source.repo_url,
        source.branch,
        token,
        dest,
        max_bytes=settings.GIT_CLONE_MAX_BYTES,
        timeout=settings.GIT_CLONE_TIMEOUT_SECONDS,
    )


@dataclass
class StagedFile:
    """A walked file, hashed and stored."""

    rel_path: str
    kind: FileKind
    is_output: bool
    size: int
    sha256: str
    key: str


@dataclass
class Staged:
    """One imported project, ready to diff."""

    project: ImportedProject
    files: list[StagedFile]
    tree_hash: str

    @property
    def hashes(self) -> set[str]:
        """The content hashes of its files."""
        return {f.sha256 for f in self.files}


@dataclass
class Outcome:
    """What a sync did, for the run record."""

    stats: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(
            (
                "projects_created",
                "projects_updated",
                "projects_moved",
                "projects_suspected_moved",
                "projects_removed",
                "projects_adopted",
                "projects_unchanged",
                "files_imported",
                "assets_imported",
                "assets_removed",
                "inventory_imported",
                "inventory_differences",
            ),
            0,
        )
    )
    warnings: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])

    def warn(self, code: str, message: str, **details: object) -> None:
        """Record a warning; the sync still succeeds."""
        self.warnings.append({"code": code, "message": message, "details": details})


# --------------------------------------------------------------------------
# Staging: everything before the transaction.
# --------------------------------------------------------------------------


def stage(catalog: Catalog, root: Path, outcome: Outcome) -> list[Staged]:
    """Walk, derive, hash and store. Touches the file store, not the DB."""
    config = read_catalog_config(root)
    exclude = config.exclude or catalog.exclude
    output_dirs = config.output_dirs or catalog.output_dirs
    models_root = root / config.models_dir
    if not models_root.is_dir():
        outcome.warn(
            "MODELS_DIR_MISSING",
            f"The repository has no '{config.models_dir}' folder, so it has "
            "no projects.",
            models_dir=config.models_dir,
        )

    staged: list[Staged] = []
    for walked in walk(models_root, exclude=exclude, output_dirs=output_dirs):
        project = derive(walked)
        for message in project.warnings:
            outcome.warn(
                "PROJECT_WARNING", f"{project.path}: {message}", path=project.path
            )
        files: list[StagedFile] = []
        tree = hashlib.sha256()
        for f in project.files:
            sha = storage.sha256_file(f.abs_path)
            key = storage.blob_key(catalog.id, sha)
            storage.save_file(f.abs_path, key)
            files.append(
                StagedFile(
                    rel_path=f.rel_path,
                    kind=project.kinds[f.rel_path],
                    is_output=f.is_output,
                    size=f.size,
                    sha256=sha,
                    key=key,
                )
            )
            tree.update(f"{f.rel_path}\0{sha}\n".encode())
        staged.append(Staged(project=project, files=files, tree_hash=tree.hexdigest()))
    return staged


# --------------------------------------------------------------------------
# Applying: one transaction.
# --------------------------------------------------------------------------


def _apply_fields(row: Project, staged: Staged) -> None:
    p = staged.project
    apply_readme(
        row,
        title=p.title,
        description=p.description,
        body=p.body,
        has_readme=p.has_readme,
        meta=p.meta,
        warnings=p.warnings,
    )
    row.capabilities = p.capabilities
    row.tree_hash = staged.tree_hash


def _sync_files(db: Session, row: Project, staged: Staged, outcome: Outcome) -> None:
    """Make the project's repository files match the staged set.

    Uploaded and generated files are never touched by a sync. If an
    upload already holds a path the repository now has too, the upload
    wins and the repository's copy is skipped with a warning.
    """
    existing = {
        f.rel_path: f
        for f in db.scalars(
            select(ProjectFile).where(
                ProjectFile.project_id == row.id,
                ProjectFile.active,
                ProjectFile.origin != FileOrigin.GENERATED,
            )
        )
    }
    seen: set[str] = set()
    for sf in staged.files:
        seen.add(sf.rel_path)
        current = existing.get(sf.rel_path)
        if current is not None and current.origin is FileOrigin.UPLOAD:
            outcome.warn(
                "UPLOAD_SHADOWS_REPOSITORY_FILE",
                f"{row.path}/{sf.rel_path} was uploaded, so the repository's "
                "copy was not imported.",
                path=f"{row.path}/{sf.rel_path}",
            )
            continue
        if current is None:
            db.add(
                ProjectFile(
                    project_id=row.id,
                    rel_path=sf.rel_path,
                    kind=sf.kind,
                    is_output=sf.is_output,
                    size_bytes=sf.size,
                    content_hash=sf.sha256,
                    storage_key=sf.key,
                    origin=FileOrigin.GITHUB,
                )
            )
        elif current.content_hash != sf.sha256 or current.kind is not sf.kind:
            current.kind = sf.kind
            current.is_output = sf.is_output
            current.size_bytes = sf.size
            current.content_hash = sf.sha256
            current.storage_key = sf.key
        outcome.stats["files_imported"] += 1
    for rel_path, f in existing.items():
        if f.origin is FileOrigin.GITHUB and rel_path not in seen:
            f.active = False
    db.flush()
    cover = staged.project.cover
    row.cover_file_id = (
        db.scalar(
            select(ProjectFile.id).where(
                ProjectFile.project_id == row.id,
                ProjectFile.rel_path == cover,
                ProjectFile.active,
            )
        )
        if cover
        else None
    )
    refresh_from_files(db, row)


def _adopt(db: Session, row: Project, staged: Staged, outcome: Outcome) -> None:
    """The repository now has a server-only project's folder (FR-295).

    The project keeps its id, URL, uploads and kit references; from here
    on git owns its text. The README written on the server steps aside
    for the repository's — reported when the two differ, because the
    server's may hold edits nobody committed.
    """
    releases.hand_over(db, row)
    server_readme = db.scalar(
        select(ProjectFile).where(
            ProjectFile.project_id == row.id,
            ProjectFile.active,
            ProjectFile.rel_path == "README.md",
            ProjectFile.origin == FileOrigin.UPLOAD,
        )
    )
    repo_readme = next(
        (f for f in staged.files if f.rel_path == "README.md" and not f.is_output), None
    )
    if server_readme is not None and repo_readme is not None:
        if server_readme.content_hash != repo_readme.sha256:
            outcome.warn(
                "ADOPTED_README_DIFFERS",
                f"{row.path}: the repository's README replaced the one edited "
                "on the server, and they differ.",
                path=row.path,
            )
        server_readme.active = False
        db.flush()
    elif server_readme is not None:
        outcome.warn(
            "ADOPTED_WITHOUT_README",
            f"{row.path} reached the repository without its README; commit "
            "the README.md from the project's folder download.",
            path=row.path,
        )
    row.server_only = False
    _apply_fields(row, staged)
    _sync_files(db, row, staged, outcome)


def _repo_hashes(db: Session, project_id: uuid.UUID) -> set[str]:
    return set(
        db.scalars(
            select(ProjectFile.content_hash).where(
                ProjectFile.project_id == project_id,
                ProjectFile.active,
                ProjectFile.origin == FileOrigin.GITHUB,
            )
        )
    )


def _jaccard(a: set[str], b: set[str]) -> Decimal:
    if not a or not b:
        return Decimal(0)
    return (Decimal(len(a & b)) / Decimal(len(a | b))).quantize(Decimal("0.0001"))


def _match_moves(
    gone: dict[uuid.UUID, set[str]], new: dict[str, set[str]]
) -> tuple[dict[str, tuple[uuid.UUID, Decimal]], dict[str, tuple[uuid.UUID, Decimal]]]:
    """Split appeared paths into confident moves and suspected ones.

    A move is confident when the pair is each other's unique best match
    at or above ``MOVE_CONFIDENT``. Anything else above ``MOVE_SUSPECTED``
    is held for a person (FR-221).
    """
    scores = {
        (path, pid): _jaccard(hashes, old)
        for path, hashes in new.items()
        for pid, old in gone.items()
    }
    confident: dict[str, tuple[uuid.UUID, Decimal]] = {}
    suspected: dict[str, tuple[uuid.UUID, Decimal]] = {}
    taken: set[uuid.UUID] = set()
    for path in sorted(new):
        ranked = sorted(
            (
                (s, pid)
                for (p, pid), s in scores.items()
                if p == path and s >= MOVE_SUSPECTED
            ),
            key=lambda t: t[0],
            reverse=True,
        )
        if not ranked:
            continue
        best, pid = ranked[0]
        unique_here = len(ranked) == 1 or ranked[1][0] < best
        rivals = [s for (p, q), s in scores.items() if q == pid and p != path]
        unique_there = all(s < best for s in rivals)
        if best >= MOVE_CONFIDENT and unique_here and unique_there and pid not in taken:
            confident[path] = (pid, best)
            taken.add(pid)
        else:
            suspected[path] = (pid, best)
    return confident, suspected


def apply(  # noqa: C901, PLR0915
    db: Session, catalog: Catalog, run: SyncRun, staged: list[Staged], outcome: Outcome
) -> None:
    """Diff the staged projects against the live ones and apply."""
    live = {
        p.path: p
        for p in db.scalars(
            select(Project).where(Project.catalog_id == catalog.id, Project.listed())
        )
    }
    by_path = {s.project.path: s for s in staged}
    held = set(
        db.scalars(
            select(SyncChange.candidate_project_id).where(
                SyncChange.catalog_id == catalog.id,
                SyncChange.kind == SyncChangeKind.SUSPECTED_MOVE,
                SyncChange.resolved_at.is_(None),
            )
        )
    )

    def record(kind: SyncChangeKind, **values: Any) -> None:  # noqa: ANN401
        db.add(
            SyncChange(sync_run_id=run.id, catalog_id=catalog.id, kind=kind, **values)
        )
        outcome.stats[STAT_FOR[kind]] += 1

    # A server-only project is not in the repository by definition: never
    # gone, never a move candidate (FR-045, FR-293).
    gone = {
        p.id: p
        for path, p in live.items()
        if path not in by_path and p.id not in held and not p.server_only
    }
    appeared = {path: s for path, s in by_path.items() if path not in live}
    confident, suspected = _match_moves(
        {pid: _repo_hashes(db, pid) for pid in gone},
        {path: s.hashes for path, s in appeared.items()},
    )

    # Removals first, so their paths are free; moves park on a temporary
    # path first, so two projects swapping names cannot collide.
    moved_ids = {pid for pid, _ in confident.values()}
    suspected_ids = {pid for pid, _ in suspected.values()}
    for pid, row in gone.items():
        if pid not in moved_ids and pid not in suspected_ids:
            row.active = False
            record(SyncChangeKind.REMOVED, project_id=pid, previous_path=row.path)
    for pid in moved_ids:
        gone[pid].path = f"/moving/{pid}"
    db.flush()

    for path, s in sorted(by_path.items()):
        if path in live and live[path].server_only:
            _adopt(db, live[path], s, outcome)
            record(SyncChangeKind.ADOPTED, project_id=live[path].id, new_path=path)
            continue
        if path in live:
            row = live[path]
            changed = row.tree_hash != s.tree_hash
            if changed:
                _apply_fields(row, s)
                record(SyncChangeKind.UPDATED, project_id=row.id, new_path=path)
            else:
                outcome.stats["projects_unchanged"] += 1
            _sync_files(db, row, s, outcome)
            continue
        if path in confident:
            pid, score = confident[path]
            row = gone[pid]
            previous = live_path = next(p for p, r in live.items() if r.id == pid)
            db.add(
                ProjectPathHistory(
                    project_id=pid, catalog_id=catalog.id, path=live_path
                )
            )
            row.path = path
            _apply_fields(row, s)
            _sync_files(db, row, s, outcome)
            record(
                SyncChangeKind.MOVED,
                project_id=pid,
                previous_path=previous,
                new_path=path,
                match_confidence=score,
                resolved_at=utcnow(),
            )
            continue
        # A new path. A project removed from this same path earlier comes
        # back as itself, with its uploads; not in a hosted catalog, where
        # somebody deleted it.
        row = db.scalar(
            select(Project)
            .where(
                Project.catalog_id == catalog.id,
                Project.path == path,
                Project.active.is_(False),
                Project.copy_of.is_(None),
                literal(catalog.source_type is SourceType.GITHUB),
            )
            .order_by(Project.updated_at.desc())
            .limit(1)
        )
        if row is None:
            row = Project(catalog_id=catalog.id, path=path, title=s.project.title)
            db.add(row)
        row.active = True
        _apply_fields(row, s)
        db.flush()
        _sync_files(db, row, s, outcome)
        if path in suspected:
            pid, score = suspected[path]
            record(
                SyncChangeKind.SUSPECTED_MOVE,
                project_id=row.id,
                candidate_project_id=pid,
                previous_path=gone[pid].path,
                new_path=path,
                match_confidence=score,
            )
        else:
            record(SyncChangeKind.CREATED, project_id=row.id, new_path=path)
    db.flush()


def refresh_counters(db: Session, catalog: Catalog) -> None:
    """Recompute the catalog's project, file and byte counters (FR-035)."""
    catalog.project_count = (
        db.scalar(
            select(func.count()).where(
                Project.catalog_id == catalog.id, Project.listed()
            )
        )
        or 0
    )
    files = (
        select(func.count(), func.coalesce(func.sum(ProjectFile.size_bytes), 0))
        .join(Project, Project.id == ProjectFile.project_id)
        .where(Project.catalog_id == catalog.id, Project.listed(), ProjectFile.active)
    )
    count, total = db.execute(files).one()
    catalog.file_count = int(count)
    catalog.total_bytes = int(total)


def _count_without_printables(db: Session, catalog: Catalog) -> int:
    printable = (
        select(ProjectFile.id)
        .where(
            ProjectFile.project_id == Project.id,
            ProjectFile.active,
            ProjectFile.kind.in_([FileKind.PRINT, FileKind.MESH]),
        )
        .exists()
    )
    return (
        db.scalar(
            select(func.count()).where(
                Project.catalog_id == catalog.id,
                Project.listed(),
                ~printable,
                # A kit prints nothing itself.
                ~Project.capabilities.contains(["kit"]),
            )
        )
        or 0
    )


# --------------------------------------------------------------------------
# The job.
# --------------------------------------------------------------------------


def _stage_assets(
    catalog: Catalog, source: CatalogSource, root: Path, outcome: Outcome
) -> list[StagedAsset]:
    """The fonts and icons trees (FR-297), with the projects' exclusions."""
    config = read_catalog_config(root)
    trees = {
        ImportPart.FONTS: (AssetTree.FONTS, config.fonts_dir),
        ImportPart.ICONS: (AssetTree.ICONS, config.icons_dir),
        ImportPart.PROFILES: (AssetTree.PROFILES, config.profiles_dir),
    }
    return stage_assets(
        catalog.id,
        {
            tree: root / folder
            for part, (tree, folder) in trees.items()
            if source.brings(part)
        },
        config.exclude or catalog.exclude,
        outcome,
    )


def _stage_inventory(
    catalog: Catalog, source: CatalogSource, root: Path, outcome: Outcome
) -> StagedInventory:
    """The sections of ``catalog.yaml`` this source brings."""
    sections = {
        ImportPart.RATES: InventorySection.COST,
        ImportPart.FILAMENTS: InventorySection.FILAMENTS,
        ImportPart.SUPPLIES: InventorySection.SUPPLIES,
    }
    left_out = [s for part, s in sections.items() if not source.brings(part)]
    return stage_inventory(catalog.id, root, outcome, left_out)


def _require_empty(db: Session, catalog: Catalog) -> None:
    """Nothing is copied over projects made while the copy was on its way."""
    db.refresh(catalog, with_for_update=True)
    if db.scalar(
        select(exists().where(Project.catalog_id == catalog.id, Project.active))
    ):
        raise CatalogNotEmptyError


def _let_go(
    db: Session, catalog: Catalog, source: CatalogSource, run: SyncRun, root: Path
) -> None:
    """Make everything copied the server's own, and forget the way back.

    In the import's own transaction: a hosted catalog is never seen with
    files that a repository still answers for (FR-324).
    """
    own = {
        "origin": FileOrigin.UPLOAD,
        "uploaded_by_user_id": run.requested_by_user_id,
    }
    db.execute(
        update(ProjectFile)
        .where(
            ProjectFile.project_id.in_(
                select(Project.id).where(Project.catalog_id == catalog.id)
            ),
            ProjectFile.origin == FileOrigin.GITHUB,
        )
        .values(own)
    )
    db.execute(
        update(CatalogAsset)
        .where(
            CatalogAsset.catalog_id == catalog.id,
            CatalogAsset.origin == FileOrigin.GITHUB,
        )
        .values(own)
    )
    # What the file said about folders, for the uploads that come later.
    if source.brings(ImportPart.SETTINGS):
        config = read_catalog_config(root)
        catalog.exclude = config.exclude or catalog.exclude
        catalog.output_dirs = config.output_dirs or catalog.output_dirs
    # The file is history: a price changed here differs from nothing.
    costs = cost_row(db, catalog.id)
    if costs is not None:
        costs.source_inventory = None
        db.flush()
        refresh(db, catalog.id)
    source.token_ciphertext = None
    source.token_expires_at = None
    source.active = False
    for project in db.scalars(
        select(Project).where(Project.catalog_id == catalog.id, Project.active)
    ):
        # What was copied is what everybody uses, from the start.
        history.record(
            db,
            project,
            ChangeEvent.IMPORT,
            [history.Entry.of(f) for f in history.current_files(db, project.id)],
            user_id=run.requested_by_user_id,
            channel=ActionChannel.SYNC,
            always=True,
        )
        releases.adopt(
            db,
            project,
            user_id=run.requested_by_user_id,
            channel=ActionChannel.SYNC,
        )


def run_sync(  # noqa: PLR0915 — one path, start to finish
    db: Session, run_id: uuid.UUID, fetch: Fetcher | None = None
) -> None:
    """Execute one queued sync run to completion, success or failure."""
    run = db.get(SyncRun, run_id)
    if run is None or run.status is not SyncStatus.RUNNING:
        return
    catalog = db.get(Catalog, run.catalog_id)
    source = db.scalar(
        select(CatalogSource).where(
            CatalogSource.catalog_id == run.catalog_id, CatalogSource.active
        )
    )
    if catalog is None or source is None:
        _fail(db, run, None, "SOURCE_NOT_LINKED", "The repository was disconnected.")
        return

    once = catalog.source_type is SourceType.HOSTED
    outcome = Outcome()
    workdir = Path(tempfile.mkdtemp(prefix="piezario-sync-", dir=settings.WORK_DIR))
    try:
        checkout = workdir / "repo"
        commit = (fetch or fetch_from_github)(source, checkout)
        root = checkout / source.subdirectory if source.subdirectory else checkout
        if not root.resolve().is_relative_to(checkout.resolve()) or not root.is_dir():
            raise AppExceptionError(
                "SUBDIRECTORY_MISSING",
                f"The repository has no folder '{source.subdirectory}'.",
            )
        for message in read_catalog_config(root).warnings:
            outcome.warn("CATALOG_YAML_UNREADABLE", message)
        projects = source.brings(ImportPart.PROJECTS)
        staged = stage(catalog, root, outcome) if projects else []
        assets = _stage_assets(catalog, source, root, outcome)
        inventory = _stage_inventory(catalog, source, root, outcome)
        if once:
            _require_empty(db, catalog)
        run.commit_sha = commit
        apply(db, catalog, run, staged, outcome)
        apply_assets(db, catalog.id, assets, outcome)
        apply_inventory(db, catalog.id, inventory, outcome)
        components.bind_catalog(db, catalog.id)
        if once:
            _let_go(db, catalog, source, run, root)
            outcome.stats["inventory_differences"] = 0
    except AppExceptionError as exc:
        db.rollback()
        _fail(db, run, source, exc.error_code, exc.message)
        return
    except Exception:
        logger.exception("sync %s failed", run_id)
        db.rollback()
        _fail(
            db,
            run,
            source,
            "SYNC_FAILED",
            "The sync stopped on an unexpected error. The catalog was left "
            "as it was; the server log has the details.",
        )
        return
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    missing = _count_without_printables(db, catalog)
    if missing:
        outcome.warn(
            "PROJECTS_WITHOUT_PRINTABLE_FILES",
            f"{missing} projects have no printable files yet. Upload their "
            ".3mf or .stl files to each project.",
            count=missing,
        )
    refresh_counters(db, catalog)
    now = utcnow()
    run.status = SyncStatus.OK
    run.finished_at = now
    run.stats = outcome.stats
    run.warnings = outcome.warnings
    source.last_status = SyncStatus.OK
    source.last_commit_sha = run.commit_sha
    source.last_synced_at = now
    source.last_error = None
    audit_log.record(
        db,
        actor_user_id=run.requested_by_user_id,
        channel=ActionChannel.SYNC,
        catalog_id=catalog.id,
        action="CATALOG_IMPORTED" if once else "CATALOG_SYNCED",
        target_type="sync_run",
        target_id=run.id,
        details={
            "repo": source.repo_full_name,
            "commit_sha": run.commit_sha,
            **outcome.stats,
        },
    )
    db.commit()


def _fail(
    db: Session,
    run: SyncRun,
    source: CatalogSource | None,
    code: str,
    message: str,
) -> None:
    """Record a failed run. The catalog's projects are untouched."""
    now = utcnow()
    db.execute(
        update(SyncRun)
        .where(SyncRun.id == run.id)
        .values(
            status=SyncStatus.FAILED, error=message, error_code=code, finished_at=now
        )
    )
    if source is not None:
        db.execute(
            update(CatalogSource)
            .where(CatalogSource.id == source.id)
            .values(
                last_status=SyncStatus.FAILED, last_error=message, last_synced_at=now
            )
        )
    db.commit()


__all__ = ["SourceError", "run_sync"]
