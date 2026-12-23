"""Binding a kit's ``components:`` lines to projects (FR-095 to FR-101).

A README names each component by its path in the catalog, the way the
desktop app did. The path is resolved to a project id when the README
is read, and the binding is kept from then on: a component renamed or
moved stays in the kit (FR-098). Only projects of the same catalog are
looked at (FR-101).
"""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.projects.models import Project, ProjectComponent, ProjectPathHistory

PARTS = ("supplies", "labor", "packaging", "shipping")
DEFAULT_INCLUDE = ("supplies", "labor")  # FR-096


@dataclass
class Line:
    """One ``components:`` line, parsed and merged."""

    reference: str
    quantity: int
    include: list[str] = field(default_factory=list[str])


def _include(value: object) -> list[str]:
    if value is None:
        return list(DEFAULT_INCLUDE)
    items = value if isinstance(value, list) else [value]
    wanted = {str(v).strip().lower() for v in items}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    return [p for p in PARTS if p in wanted]


def parse(value: object) -> list[Line]:
    """The README's ``components:`` list, duplicates merged (FR-097).

    ``model`` (the desktop's spelling) or ``project`` names the
    component; ``qty`` (or ``count``) is a whole number of at least 1,
    1 when absent; ``include`` is the cost parts it brings, the default
    when absent and print-only when an empty list.
    """
    out: dict[str, Line] = {}
    if not isinstance(value, list):
        return []
    for item in value:  # pyright: ignore[reportUnknownVariableType]
        raw = {"model": item} if isinstance(item, str) else item  # pyright: ignore[reportUnknownVariableType]
        if not isinstance(raw, dict):
            continue
        ref = raw.get("model") or raw.get("project") or raw.get("id")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        reference = str(ref).strip().strip("/")[:500] if ref else ""
        try:
            qty = int(raw.get("qty", raw.get("count", 1)))  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
        except (TypeError, ValueError):
            continue
        if not reference or qty < 1:
            continue
        include = _include(raw.get("include"))  # pyright: ignore[reportUnknownMemberType]
        key = reference.lower()
        if key in out:
            line = out[key]
            line.quantity += qty
            line.include = [p for p in PARTS if p in {*line.include, *include}]
        else:
            out[key] = Line(reference, qty, include)
    return list(out.values())


def resolve(db: Session, catalog_id: uuid.UUID, reference: str) -> uuid.UUID | None:
    """The project a reference names, in the same catalog (FR-101).

    An id, a current path, or a path the project used to have (FR-062).
    """
    try:
        as_id = uuid.UUID(reference)
    except ValueError:
        as_id = None
    if as_id is not None:
        return db.scalar(
            select(Project.id).where(
                Project.id == as_id, Project.catalog_id == catalog_id, Project.listed()
            )
        )
    found = db.scalar(
        select(Project.id).where(
            Project.catalog_id == catalog_id,
            Project.listed(),
            func.lower(Project.path) == reference.lower(),
        )
    )
    if found is not None:
        return found
    return db.scalar(
        select(Project.id)
        .join(ProjectPathHistory, ProjectPathHistory.project_id == Project.id)
        .where(
            ProjectPathHistory.catalog_id == catalog_id,
            func.lower(ProjectPathHistory.path) == reference.lower(),
            Project.listed(),
        )
        .order_by(ProjectPathHistory.created_at.desc())
        .limit(1)
    )


def bind(db: Session, project: Project) -> None:
    """Rebuild a project's component rows from its README. No commit.

    A reference that was bound before stays bound to the same project
    while that project is alive, whatever its path is now. Two lines
    that end up naming one project merge (FR-097); a line naming the
    kit itself is dropped here, longer loops are caught when pricing.
    """
    lines = parse((project.extra_frontmatter or {}).get("components"))
    existing = {
        row.reference.lower(): row
        for row in db.scalars(
            select(ProjectComponent).where(
                ProjectComponent.parent_project_id == project.id
            )
        )
    }
    db.execute(
        delete(ProjectComponent).where(ProjectComponent.parent_project_id == project.id)
    )
    by_target: dict[uuid.UUID | str, ProjectComponent] = {}
    for position, line in enumerate(lines):
        old = existing.get(line.reference.lower())
        target = None
        if old is not None and old.component_project_id is not None:
            alive = db.get(Project, old.component_project_id)
            if alive is not None and alive.active:
                target = alive.id
        if target is None:
            target = resolve(db, project.catalog_id, line.reference)
        if target == project.origin_id:
            continue
        key: uuid.UUID | str = target if target is not None else line.reference.lower()
        if key in by_target:
            row = by_target[key]
            row.quantity += line.quantity
            row.include_parts = [
                p for p in PARTS if p in {*row.include_parts, *line.include}
            ]
            continue
        row = ProjectComponent(
            parent_project_id=project.id,
            reference=line.reference,
            component_project_id=target,
            quantity=line.quantity,
            include_parts=line.include,
            position=position,
        )
        by_target[key] = row
    db.add_all(by_target.values())
    db.flush()


def bind_catalog(db: Session, catalog_id: uuid.UUID) -> None:
    """Rebind every kit of a catalog, after a sync has placed all projects."""
    kits = db.scalars(
        select(Project).where(
            Project.catalog_id == catalog_id,
            Project.listed(),
            Project.extra_frontmatter.has_key("components"),
        )
    ).all()
    bound = set(
        db.scalars(
            select(ProjectComponent.parent_project_id)
            .join(Project, Project.id == ProjectComponent.parent_project_id)
            .where(Project.catalog_id == catalog_id, Project.copy_of.is_(None))
        )
    )
    for kit in kits:
        bind(db, kit)
    # A project whose README dropped its components: keeps no rows.
    stale = bound - {k.id for k in kits}
    if stale:
        db.execute(
            delete(ProjectComponent).where(
                ProjectComponent.parent_project_id.in_(stale)
            )
        )
        db.flush()
