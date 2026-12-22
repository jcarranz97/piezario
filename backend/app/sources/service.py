"""Linking a repository, starting syncs, and the sync review."""

import uuid
from dataclasses import dataclass

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.audit_log import service as audit_log
from app.catalogs.models import Catalog, SourceType
from app.dependencies import CallerInfo
from app.jobs import service as jobs
from app.models import utcnow
from app.permissions import require_member, require_owner
from app.projects.derived import refresh_from_files
from app.projects.models import Project, ProjectFile, ProjectPathHistory
from app.sources import crypto, git
from app.sources.exceptions import (
    AlreadyImportedError,
    CatalogNotEmptyError,
    NotAGithubCatalogError,
    NotAHostedCatalogError,
    SourceNotLinkedError,
    SyncAlreadyRunningError,
    SyncChangeNotFoundError,
)
from app.sources.models import (
    CatalogSource,
    ImportPart,
    SyncChange,
    SyncChangeKind,
    SyncRun,
    SyncStatus,
)
from app.sources.schemas import (
    ImportFrom,
    ImportOut,
    RepoIn,
    SourceOut,
    SourceSave,
    SyncChangeOut,
    SyncOut,
    SyncReviewOut,
    SyncStarted,
)
from app.sources.sync import refresh_counters

REVIEW_LIMIT = 500
# What a project keeps of its own when a confirmed move gives it the rest.
KEPT_ON_MOVE = {
    "id",
    "catalog_id",
    "created_at",
    "updated_at",
    "active",
    "archived_at",
}


def _source(db: Session, catalog_id: uuid.UUID) -> CatalogSource | None:
    return db.scalar(
        select(CatalogSource).where(
            CatalogSource.catalog_id == catalog_id, CatalogSource.active
        )
    )


def _out(source: CatalogSource) -> SourceOut:
    return SourceOut(
        catalog_id=source.catalog_id,
        repo_url=source.repo_url,
        repo_full_name=source.repo_full_name,
        branch=source.branch,
        subdirectory=source.subdirectory,
        has_token=source.token_ciphertext is not None,
        token_expires_at=source.token_expires_at,
        sync_interval_minutes=source.sync_interval_minutes,
        last_commit_sha=source.last_commit_sha,
        last_synced_at=source.last_synced_at,
        last_status=source.last_status,
        last_error=source.last_error,
    )


def _github_catalog(catalog: Catalog) -> None:
    if catalog.source_type is not SourceType.GITHUB:
        raise NotAGithubCatalogError


def get_source(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID
) -> SourceOut | None:
    """The linked repository, or None. Member."""
    catalog, _ = require_member(db, catalog_id, caller.user)
    _github_catalog(catalog)
    source = _source(db, catalog_id)
    return _out(source) if source else None


@dataclass(frozen=True)
class Checked:
    """A repository GitHub has just answered for."""

    url: str
    full_name: str
    token: str | None
    data: RepoIn


def check_repo(data: RepoIn, source: CatalogSource | None = None) -> Checked:
    """Ask GitHub for the address, branch and token; raise if it says no.

    A token left out is the one ``source`` already has.
    """
    url, full_name = git.parse_repo_url(data.repo_url)
    if data.token is not None:
        token = data.token.strip() or None
    elif source is not None and source.token_ciphertext is not None:
        token = crypto.decrypt(source.token_ciphertext)
    else:
        token = None
    git.ls_remote(url, data.branch, token)
    return Checked(url, full_name, token, data)


def _link(
    db: Session, catalog_id: uuid.UUID, source: CatalogSource | None, repo: Checked
) -> CatalogSource:
    """Save a checked repository as the catalog's. The caller commits."""
    if source is None:
        source = CatalogSource(catalog_id=catalog_id)
        db.add(source)
    elif source.repo_url != repo.url:
        # A different repository: the last commit says nothing about it.
        source.last_commit_sha = None
    source.repo_url = repo.url
    source.repo_full_name = repo.full_name
    source.branch = repo.data.branch
    source.subdirectory = repo.data.subdirectory
    if repo.data.token is not None:
        source.token_ciphertext = crypto.encrypt(repo.token) if repo.token else None
    return source


def save_source(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, data: SourceSave
) -> SourceOut:
    """Link or update the repository. Owner (FR-039, FR-204).

    Checks the address, branch and token with ``git ls-remote`` before
    saving, so a bad token fails here and not at the first sync.
    """
    catalog = require_owner(db, catalog_id, caller.user)
    _github_catalog(catalog)
    source = _source(db, catalog_id)
    repo = check_repo(data, source)
    source = _link(db, catalog_id, source, repo)
    source.sync_interval_minutes = data.sync_interval_minutes
    if data.token is not None:
        source.token_expires_at = data.token_expires_at if repo.token else None
    elif data.token_expires_at is not None:
        source.token_expires_at = data.token_expires_at
    db.flush()
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=catalog_id,
        action="SOURCE_SAVED",
        target_type="catalog_source",
        target_id=source.id,
        details={
            "repo": repo.full_name,
            "branch": data.branch,
            "token_changed": data.token is not None,
        },
    )
    db.commit()
    return _out(source)


def start_sync(
    db: Session,
    catalog_id: uuid.UUID,
    *,
    trigger: str,
    requested_by: uuid.UUID | None,
) -> SyncRun:
    """Create a running sync and its job. The caller commits."""
    source = db.scalar(
        select(CatalogSource)
        .where(CatalogSource.catalog_id == catalog_id, CatalogSource.active)
        .with_for_update()
    )
    if source is None:
        raise SourceNotLinkedError
    running = db.scalar(
        select(SyncRun.id).where(
            SyncRun.catalog_id == catalog_id, SyncRun.status == SyncStatus.RUNNING
        )
    )
    if running is not None:
        raise SyncAlreadyRunningError
    run = SyncRun(
        catalog_id=catalog_id,
        trigger=trigger,
        requested_by_user_id=requested_by,
        status=SyncStatus.RUNNING,
    )
    db.add(run)
    db.flush()
    source.last_status = SyncStatus.RUNNING
    source.last_error = None
    jobs.enqueue(db, jobs.SYNC_CATALOG_SOURCE, {"sync_run_id": str(run.id)})
    return run


def request_sync(db: Session, caller: CallerInfo, catalog_id: uuid.UUID) -> SyncStarted:
    """Start a sync now. Member (FR-042)."""
    catalog, _ = require_member(db, catalog_id, caller.user)
    _github_catalog(catalog)
    run = start_sync(db, catalog_id, trigger="manual", requested_by=caller.user.id)
    db.commit()
    return SyncStarted(sync_id=run.id, status=run.status)


def _sync_out(run: SyncRun) -> SyncOut:
    return SyncOut(
        id=run.id,
        status=run.status,
        trigger=run.trigger,
        commit_sha=run.commit_sha,
        started_at=run.started_at,
        finished_at=run.finished_at,
        stats=run.stats,
        warnings=run.warnings,
        error=run.error,
        error_code=run.error_code,
    )


def begin_import(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, repo: Checked
) -> SyncRun:
    """Queue the one copy of a repository into a hosted catalog (FR-324).

    A source linked to a hosted catalog is what tells the sync to let go
    of the repository when it is done. The caller commits.
    """
    source = _link(db, catalog_id, _source(db, catalog_id), repo)
    if isinstance(repo.data, ImportFrom):
        source.parts = [p.value for p in repo.data.parts]
    db.flush()
    run = start_sync(db, catalog_id, trigger="import", requested_by=caller.user.id)
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=catalog_id,
        action="CATALOG_IMPORT_STARTED",
        target_type="catalog_source",
        target_id=source.id,
        details={
            "repo": repo.full_name,
            "branch": repo.data.branch,
            "parts": source.parts,
        },
    )
    return run


def request_import(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, data: ImportFrom
) -> SyncStarted:
    """Fill an empty hosted catalog, or try again after a failure. Owner."""
    catalog = require_owner(db, catalog_id, caller.user)
    if catalog.source_type is not SourceType.HOSTED:
        raise NotAHostedCatalogError
    if db.scalar(
        select(
            exists().where(
                SyncRun.catalog_id == catalog_id, SyncRun.status == SyncStatus.OK
            )
        )
    ):
        raise AlreadyImportedError
    if db.scalar(
        select(exists().where(Project.catalog_id == catalog_id, Project.active))
    ):
        raise CatalogNotEmptyError
    repo = check_repo(data, _source(db, catalog_id))
    run = begin_import(db, caller, catalog_id, repo)
    db.commit()
    return SyncStarted(sync_id=run.id, status=run.status)


def get_import(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID
) -> ImportOut | None:
    """How a hosted catalog was filled, or None if it was not. Member."""
    catalog, _ = require_member(db, catalog_id, caller.user)
    if catalog.source_type is not SourceType.HOSTED:
        return None
    # Let go of once copied, so whether it is active says nothing here.
    source = db.scalar(
        select(CatalogSource)
        .where(CatalogSource.catalog_id == catalog_id)
        .order_by(CatalogSource.created_at.desc())
        .limit(1)
    )
    run = db.scalar(
        select(SyncRun)
        .where(SyncRun.catalog_id == catalog_id)
        .order_by(SyncRun.started_at.desc())
        .limit(1)
    )
    if source is None or run is None:
        return None
    return ImportOut(
        repo_url=source.repo_url,
        repo_full_name=source.repo_full_name,
        branch=source.branch,
        subdirectory=source.subdirectory,
        has_token=source.token_ciphertext is not None,
        parts=[p for p in ImportPart if source.brings(p)],
        run=_sync_out(run),
    )


def _change_out(change: SyncChange) -> SyncChangeOut:
    return SyncChangeOut(
        id=change.id,
        kind=change.kind,
        project_id=change.project_id,
        candidate_project_id=change.candidate_project_id,
        previous_path=change.previous_path,
        new_path=change.new_path,
        match_confidence=change.match_confidence,
        resolved_at=change.resolved_at,
    )


def list_syncs(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, limit: int
) -> list[SyncOut]:
    """Recent syncs, newest first. Member."""
    require_member(db, catalog_id, caller.user)
    runs = db.scalars(
        select(SyncRun)
        .where(SyncRun.catalog_id == catalog_id)
        .order_by(SyncRun.started_at.desc())
        .limit(limit)
    )
    return [_sync_out(r) for r in runs]


def get_sync(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, sync_id: uuid.UUID
) -> SyncOut:
    """One sync. Member."""
    require_member(db, catalog_id, caller.user)
    run = db.scalar(
        select(SyncRun).where(SyncRun.id == sync_id, SyncRun.catalog_id == catalog_id)
    )
    if run is None:
        raise SyncChangeNotFoundError
    return _sync_out(run)


def sync_review(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID
) -> SyncReviewOut:
    """The last finished sync's changes, plus every open question. Member."""
    require_member(db, catalog_id, caller.user)
    last = db.scalar(
        select(SyncRun)
        .where(SyncRun.catalog_id == catalog_id, SyncRun.status == SyncStatus.OK)
        .order_by(SyncRun.started_at.desc())
        .limit(1)
    )
    pending = db.scalars(
        select(SyncChange)
        .where(
            SyncChange.catalog_id == catalog_id,
            SyncChange.kind == SyncChangeKind.SUSPECTED_MOVE,
            SyncChange.resolved_at.is_(None),
        )
        .order_by(SyncChange.created_at)
    )
    changes = (
        db.scalars(
            select(SyncChange)
            .where(SyncChange.sync_run_id == last.id)
            .order_by(SyncChange.kind, SyncChange.new_path, SyncChange.previous_path)
            .limit(REVIEW_LIMIT)
        )
        if last
        else []
    )
    return SyncReviewOut(
        sync=_sync_out(last) if last else None,
        awaiting_review=[_change_out(c) for c in pending],
        changes=[_change_out(c) for c in changes],
    )


def _pending_change(
    db: Session, caller: CallerInfo, change_id: uuid.UUID
) -> tuple[SyncChange, Catalog]:
    change = db.scalar(
        select(SyncChange)
        .where(
            SyncChange.id == change_id,
            SyncChange.kind == SyncChangeKind.SUSPECTED_MOVE,
            SyncChange.resolved_at.is_(None),
        )
        .with_for_update()
    )
    if change is None:
        raise SyncChangeNotFoundError
    try:
        catalog, _ = require_member(db, change.catalog_id, caller.user)
    except Exception as exc:
        raise SyncChangeNotFoundError from exc
    return change, catalog


def confirm_move(
    db: Session, caller: CallerInfo, change_id: uuid.UUID
) -> SyncChangeOut:
    """It was a move: the old project takes the new path and content (FR-220).

    The old row keeps its id, so its uploads and every kit reference
    survive; the row the sync created for the new path is retired.
    """
    change, catalog = _pending_change(db, caller, change_id)
    old = db.get(Project, change.candidate_project_id)
    new = db.get(Project, change.project_id)
    if old is None or new is None:
        raise SyncChangeNotFoundError
    previous = old.path
    new.active = False
    db.flush()
    # The repository's files move to the old row; its uploads stay with it.
    for f in db.scalars(
        select(ProjectFile).where(ProjectFile.project_id == old.id, ProjectFile.active)
    ):
        if f.origin.value == "github":
            f.active = False
    db.flush()
    for f in db.scalars(
        select(ProjectFile).where(ProjectFile.project_id == new.id, ProjectFile.active)
    ):
        f.project_id = old.id
    for column in Project.__table__.columns.keys():  # noqa: SIM118
        if column not in KEPT_ON_MOVE:
            setattr(old, column, getattr(new, column))
    db.add(ProjectPathHistory(project_id=old.id, catalog_id=catalog.id, path=previous))
    db.flush()
    refresh_from_files(db, old)
    change.kind = SyncChangeKind.MOVED
    change.project_id = old.id
    change.resolved_at = utcnow()
    change.resolved_by_user_id = caller.user.id
    refresh_counters(db, catalog)
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=catalog.id,
        action="MOVE_CONFIRMED",
        target_type="project",
        target_id=old.id,
        details={"from": previous, "to": old.path},
    )
    db.commit()
    return _change_out(change)


def reject_move(db: Session, caller: CallerInfo, change_id: uuid.UUID) -> SyncChangeOut:
    """Not a move: the old project is removed, the new one stands (FR-221)."""
    change, catalog = _pending_change(db, caller, change_id)
    old = db.get(Project, change.candidate_project_id)
    if old is not None:
        old.active = False
    change.resolved_at = utcnow()
    change.resolved_by_user_id = caller.user.id
    db.flush()
    refresh_counters(db, catalog)
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=catalog.id,
        action="MOVE_REJECTED",
        target_type="sync_change",
        target_id=change.id,
        details={"removed": change.previous_path, "kept": change.new_path},
    )
    db.commit()
    return _change_out(change)
