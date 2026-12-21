"""What a project shows that depends on *all* its files.

A sync derives capabilities and the cover from the repository's files,
but a GitHub-backed project gets its geometry by upload (FR-050): a
project whose ``.3mf`` was uploaded is printable even though the
repository has no printable file. So after anything changes a project's
files — a sync, an upload, a deletion, a confirmed move — this runs over
the files the project has now, whatever their origin.
"""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.imports.derive import pick_cover_path
from app.imports.frontmatter import Frontmatter
from app.imports.kinds import capabilities_for
from app.models import utcnow
from app.projects.models import FileOrigin, Project, ProjectFile


def apply_readme(  # noqa: PLR0913 — every argument is a distinct derived fact
    row: Project,
    *,
    title: str,
    description: str | None,
    body: str,
    has_readme: bool,
    meta: Frontmatter,
    warnings: list[str],
) -> None:
    """Set every README-derived column. The sync and the editor both use it."""
    row.title = title[:300]
    row.description = description
    row.body = body
    row.has_readme = has_readme
    row.tags = meta.tags
    row.status = meta.status[:60] if meta.status else None
    row.declared_date = meta.date
    row.materials = meta.materials
    row.printers = meta.printers
    row.profiles = meta.profiles
    row.source_url = meta.source[:500] if meta.source else None
    row.license = meta.license[:120] if meta.license else None
    row.failure_risk = meta.failure_risk
    row.labor_minutes = meta.labor_minutes
    row.labor_basis = meta.labor_basis
    row.shipping_cost = meta.shipping_cost
    row.markup_percent = meta.markup_percent
    row.discount_percent = meta.discount_percent
    row.yield_units = meta.yield_units
    row.preferred_filament_key = (
        meta.cost_filament[:120] if meta.cost_filament else None
    )
    row.customize = meta.customize
    settle_web_pricing(row)
    row.extra_frontmatter = meta.extra
    row.import_warnings = warnings
    row.content_updated_at = utcnow()


def settle_web_pricing(row: Project) -> None:
    """Drop a price set on the web once the README says the same (FR-142)."""
    web = dict(row.web_pricing or {})
    for key in ("markup_percent", "discount_percent"):
        if key not in web:
            continue
        readme = getattr(row, key)
        value = None if web[key] is None else Decimal(str(web[key]))
        if (value is None and readme is None) or (
            value is not None and readme is not None and value.compare(readme) == 0
        ):
            del web[key]
    if web != (row.web_pricing or {}):
        row.web_pricing = web


def is_kit(project: Project) -> bool:
    """A non-empty ``components:`` list makes a kit (FR-095)."""
    components = project.extra_frontmatter.get("components")
    return isinstance(components, list) and len(components) > 0  # pyright: ignore[reportUnknownArgumentType]


def refresh_from_files(db: Session, project: Project) -> None:
    """Recompute capabilities, and the cover when there is none."""
    files = db.scalars(
        select(ProjectFile).where(
            ProjectFile.project_id == project.id,
            ProjectFile.active,
            ProjectFile.origin != FileOrigin.GENERATED,
        )
    ).all()
    project.capabilities = capabilities_for(
        (f.kind for f in files), kit=is_kit(project)
    )
    by_id = {f.id: f for f in files}
    if project.cover_file_id is None or project.cover_file_id not in by_id:
        by_path = {f.rel_path: f.id for f in files if not f.is_output}
        cover = pick_cover_path(sorted(by_path), None)
        project.cover_file_id = by_path[cover] if cover else None
