"""What a project shows that depends on *all* its files.

A sync derives capabilities and the cover from the repository's files,
but a GitHub-backed project gets its geometry by upload (FR-050): a
project whose ``.3mf`` was uploaded is printable even though the
repository has no printable file. So after anything changes a project's
files — a sync, an upload, a deletion, a confirmed move — this runs over
the files the project has now, whatever their origin.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.imports.derive import pick_cover_path
from app.imports.kinds import capabilities_for
from app.projects.models import FileOrigin, Project, ProjectFile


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
