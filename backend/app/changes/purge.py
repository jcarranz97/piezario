"""Deleting the bytes of old changes, the one way there is (FR-331)."""

import datetime as dt
import hashlib
import logging
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import storage
from app.audit_log import service as audit
from app.changes.exceptions import PurgeChangedError
from app.changes.models import ProjectChange, ProjectChangeFile, ProjectRelease
from app.changes.schemas import PurgedProject, PurgeIn, PurgeOut
from app.dependencies import CallerInfo
from app.exceptions import AppExceptionError
from app.imports.kinds import FileKind
from app.models import utcnow
from app.permissions import require_owner
from app.projects.models import Project, ProjectFile

logger = logging.getLogger(__name__)

LIGHT = (FileKind.SCRIPT, FileKind.DOC)


class PurgeWithoutLimitError(AppExceptionError):
    """Nothing said which changes are old."""

    def __init__(self) -> None:
        super().__init__(
            "VALIDATION_ERROR",
            "Say which changes: those before a date, or how many to leave.",
            status_code=422,
        )


@dataclass
class _Plan:
    chosen: list[ProjectChange] = field(default_factory=list[ProjectChange])
    # Each file of each file whose bytes a change lets go.
    files: list[ProjectChangeFile] = field(default_factory=list[ProjectChangeFile])

    def digest(self, body: PurgeIn) -> str:
        """Names exactly this plan."""
        h = hashlib.sha256(body.model_dump_json(exclude={"plan"}).encode())
        for v in sorted(str(v.id) for v in self.chosen):
            h.update(v.encode())
        for f in sorted(f"{f.change_id}/{f.rel_path}" for f in self.files):
            h.update(f.encode())
        return h.hexdigest()


def _old(
    changes: list[ProjectChange], head: int, released: set[int], body: PurgeIn
) -> list[ProjectChange]:
    """Which of a project's changes, the latest first, are chosen."""
    out: list[ProjectChange] = []
    for i, v in enumerate(changes):
        if v.number == head or v.number in released or v.kept:
            continue
        # Purged once, chosen ever after: what it shared with a newer
        # change goes when that one does.
        old = v.purged_at is not None or (
            (body.before is None or v.created_at.date() < body.before)
            and (body.keep_last is None or i >= body.keep_last)
        )
        if old:
            out.append(v)
    return out


def _plan(
    db: Session, catalog_id: uuid.UUID, body: PurgeIn
) -> tuple[_Plan, dict[uuid.UUID, Project]]:
    query = select(Project).where(
        Project.catalog_id == catalog_id, Project.listed(), Project.head.is_not(None)
    )
    if body.project_id is not None:
        query = query.where(Project.id == body.project_id)
    projects = {p.id: p for p in db.scalars(query)}
    by_project: dict[uuid.UUID, list[ProjectChange]] = {i: [] for i in projects}
    for v in db.scalars(
        select(ProjectChange)
        .where(ProjectChange.project_id.in_(projects))
        .order_by(ProjectChange.number.desc())
    ):
        by_project[v.project_id].append(v)
    released: dict[uuid.UUID, set[int]] = {i: set() for i in projects}
    for r in db.scalars(
        select(ProjectRelease).where(ProjectRelease.project_id.in_(projects))
    ):
        released[r.project_id].add(r.change)
    plan = _Plan()
    for i, changes in by_project.items():
        plan.chosen += _old(changes, projects[i].head or 0, released[i], body)
    chosen = {v.id for v in plan.chosen}
    if not chosen:
        return plan, projects
    # A change that is not chosen keeps what it holds in every other one.
    other = select(ProjectChangeFile.storage_key).where(
        ProjectChangeFile.change_id.not_in(chosen),
        ProjectChangeFile.purged.is_(False),
    )
    files = select(ProjectChangeFile).where(
        ProjectChangeFile.change_id.in_(chosen),
        ProjectChangeFile.purged.is_(False),
        ProjectChangeFile.storage_key.not_in(other),
    )
    if not body.all_files:
        files = files.where(ProjectChangeFile.kind.not_in(LIGHT))
    plan.files = list(db.scalars(files))
    return plan, projects


def _freed(db: Session, plan: _Plan) -> dict[str, int]:
    """The stored bytes nothing would need any more: key to size."""
    from app.slicing.service import referenced  # noqa: PLC0415 — avoids a cycle

    sizes = {f.storage_key: f.size_bytes for f in plan.files}
    chosen = {(f.change_id, f.rel_path) for f in plan.files}
    out: dict[str, int] = {}
    for key, size in sizes.items():
        holders = db.execute(
            select(ProjectChangeFile.change_id, ProjectChangeFile.rel_path).where(
                ProjectChangeFile.storage_key == key,
                ProjectChangeFile.purged.is_(False),
            )
        ).all()
        if all((v, p) in chosen for v, p in holders) and not referenced(
            db, key, changes=False
        ):
            out[key] = size
    return out


def purge(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, body: PurgeIn
) -> PurgeOut:
    """Report what purging would free; given that report's plan, do it. Owner."""
    require_owner(db, catalog_id, caller.user)
    if body.before is None and body.keep_last is None:
        raise PurgeWithoutLimitError
    if body.plan is not None:
        # Nobody pushes, restores or marks a change while it is decided.
        db.execute(
            select(Project.id)
            .where(Project.catalog_id == catalog_id)
            .order_by(Project.id)
            .with_for_update()
        )
    plan, projects = _plan(db, catalog_id, body)
    digest = plan.digest(body)
    freed = _freed(db, plan)
    losing = {f.change_id for f in plan.files}
    chosen = [v for v in plan.chosen if v.id in losing]
    by_project: dict[uuid.UUID, list[int]] = {}
    for v in chosen:
        by_project.setdefault(v.project_id, []).append(v.number)
    out = PurgeOut(
        plan=digest,
        done=False,
        changes=len(chosen),
        files=len(plan.files),
        freed_bytes=sum(freed.values()),
        projects=sorted(
            (
                PurgedProject(
                    project_id=i,
                    path=projects[i].path,
                    title=projects[i].title,
                    changes=sorted(numbers),
                )
                for i, numbers in by_project.items()
            ),
            key=lambda p: p.path,
        ),
    )
    if body.plan is None:
        db.rollback()
        return out
    if body.plan != digest:
        db.rollback()
        raise PurgeChangedError
    _do(db, caller, catalog_id, plan, chosen, out)
    for key in freed:
        # Asked again: a slice or a run may have taken it up meanwhile.
        _delete(db, key)
    out.done = True
    return out


def _do(  # noqa: PLR0913, PLR0917 — what was planned, whole
    db: Session,
    caller: CallerInfo,
    catalog_id: uuid.UUID,
    plan: _Plan,
    chosen: list[ProjectChange],
    report: PurgeOut,
) -> None:
    now: dt.datetime = utcnow()
    for f in plan.files:
        f.purged = True
    # A working copy of one of them has nothing to show for those files.
    for v in chosen:
        lost = [f.rel_path for f in plan.files if f.change_id == v.id]
        copy = select(Project.id).where(
            Project.copy_of == v.project_id, Project.copy_change == v.number
        )
        db.execute(
            update(ProjectFile)
            .where(ProjectFile.project_id.in_(copy), ProjectFile.rel_path.in_(lost))
            .values(active=False)
            .execution_options(synchronize_session="fetch")
        )
    for v in chosen:
        v.purged_at = v.purged_at or now
    db.flush()
    audit.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=catalog_id,
        action="CHANGES_PURGED",
        target_type="catalog",
        target_id=catalog_id,
        details={
            "changes": report.changes,
            "files": report.files,
            "freed_bytes": report.freed_bytes,
            "projects": [p.path for p in report.projects][:50],
        },
    )
    db.commit()


def _delete(db: Session, key: str) -> None:
    from app.slicing.service import referenced  # noqa: PLC0415 — avoids a cycle

    if referenced(db, key):
        return
    try:
        storage.delete(key)
    except OSError:
        logger.exception("purging %s", key)
