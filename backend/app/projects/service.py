"""Reading projects and files. Every read goes through the gate."""

import uuid
from collections import Counter
from typing import Any

from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.orm import Session

from app.catalogs.exceptions import CatalogNotFoundError
from app.catalogs.models import Catalog, SourceType
from app.changes import history
from app.dependencies import CallerInfo
from app.imports.kinds import KIND_ORDER, FileKind
from app.permissions import require_member
from app.projects import listings
from app.projects.exceptions import ProjectFileNotFoundError, ProjectNotFoundError
from app.projects.models import (
    Project,
    ProjectFile,
    ProjectListing,
    ProjectPathHistory,
)
from app.projects.schemas import (
    Facet,
    FileOut,
    ListingOut,
    ProjectCard,
    ProjectDetail,
    ProjectFacets,
    ProjectLookup,
    ProjectPage,
    SliceFilament,
    SliceOut,
)
from app.slices.models import SliceSummary

PRINTABLE = (FileKind.PRINT, FileKind.MESH)
ANYWHERE = "*"  # sold somewhere, wherever that is


def _like(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _printable_ids(db: Session, ids: list[uuid.UUID]) -> set[uuid.UUID]:
    if not ids:
        return set()
    return set(
        db.scalars(
            select(ProjectFile.project_id)
            .where(
                ProjectFile.project_id.in_(ids),
                ProjectFile.active,
                ProjectFile.kind.in_(PRINTABLE),
            )
            .distinct()
        )
    )


def _card(
    p: Project, printable: set[uuid.UUID], sold: list[ProjectListing]
) -> ProjectCard:
    return ProjectCard(
        id=p.id,
        path=p.path,
        title=p.title,
        description=p.description,
        categories=p.categories,
        tags=p.tags,
        capabilities=p.capabilities,
        cover_file_id=p.cover_file_id,
        has_readme=p.has_readme,
        has_printable_files=p.id in printable,
        declared_date=p.declared_date,
        content_updated_at=p.content_updated_at,
        server_only=p.server_only,
        archived=p.archived_at is not None,
        unreleased=p.copy_of is None
        and p.head is not None
        and p.released_change is None,
        places=listings.places(sold),
    )


def is_editable(db: Session, project: Project) -> bool:
    """Server-only, or in a hosted catalog: the server owns its text."""
    if project.server_only:
        return True
    catalog = db.get(Catalog, project.catalog_id)
    return catalog is not None and catalog.source_type is SourceType.HOSTED


def _shown(
    catalog_id: uuid.UUID, *, archived: bool, unreleased: bool
) -> list[ColumnElement[bool]]:
    """A catalog's projects.

    Those put away, and those nobody released, only when asked for
    (FR-325, FR-340).
    """
    out = [Project.catalog_id == catalog_id, Project.listed()]
    if not archived:
        out.append(Project.archived_at.is_(None))
    return out if unreleased else [*out, Project.published()]


def _facets(db: Session, shown: list[ColumnElement[bool]]) -> ProjectFacets:
    rows = db.execute(
        select(Project.path, Project.tags, Project.capabilities, Project.id).where(
            *shown
        )
    ).all()
    places: Counter[str] = Counter()
    for sold in listings.of(db, [r.id for r in rows]).values():
        places.update(listings.places(sold))
    categories: Counter[str] = Counter()
    tags: Counter[str] = Counter()
    capabilities: Counter[str] = Counter()
    for path, row_tags, caps, _id in rows:
        parts = path.split("/")[:-1]
        for depth in range(1, len(parts) + 1):
            categories["/".join(parts[:depth])] += 1
        tags.update(row_tags)
        capabilities.update(caps)

    def facets(counter: Counter[str], *, by_name: bool = False) -> list[Facet]:
        items = sorted(
            counter.items(),
            key=(lambda t: t[0]) if by_name else (lambda t: (-t[1], t[0])),
        )
        return [Facet(value=v, count=c) for v, c in items]

    return ProjectFacets(
        categories=facets(categories, by_name=True),
        tags=facets(tags),
        capabilities=facets(capabilities),
        places=facets(places),
    )


def list_projects(  # noqa: PLR0913
    db: Session,
    caller: CallerInfo,
    catalog_id: uuid.UUID,
    *,
    category: str | None,
    tag: str | None,
    capabilities: list[str],
    search: str | None,
    place: str | None = None,
    archived: bool = False,
    unreleased: bool = False,
    limit: int,
    offset: int,
) -> ProjectPage:
    """The grid: filtered, ordered by date then recency then title (FR-075)."""
    require_member(db, catalog_id, caller.user)
    shown = _shown(catalog_id, archived=archived, unreleased=unreleased)
    query: Select[Project] = select(Project).where(*shown)
    if category:
        query = query.where(
            Project.path.like(_like(category.strip("/"))[1:] + "/%", escape="\\")
        )
    if tag:
        query = query.where(Project.tags.contains([tag.lower()]))
    if capabilities:
        query = query.where(Project.capabilities.contains(capabilities))  # FR-078: AND
    if place:
        sold = select(ProjectListing.project_id).where(ProjectListing.active)
        if place != ANYWHERE:
            sold = sold.where(ProjectListing.place == place)
        query = query.where(Project.id.in_(sold))
    if search and search.strip():
        pattern = _like(search.strip())
        query = query.where(
            or_(
                Project.title.ilike(pattern, escape="\\"),
                Project.description.ilike(pattern, escape="\\"),
                Project.path.ilike(pattern, escape="\\"),
                func.array_to_string(Project.tags, " ").ilike(pattern, escape="\\"),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(
            Project.declared_date.desc().nulls_last(),
            Project.content_updated_at.desc(),
            Project.title,
        )
        .limit(limit)
        .offset(offset)
    ).all()
    ids = [p.id for p in rows]
    printable, sold_at = _printable_ids(db, ids), listings.of(db, ids)
    return ProjectPage(
        items=[_card(p, printable, sold_at[p.id]) for p in rows],
        total=total,
        limit=limit,
        offset=offset,
        facets=_facets(db, shown),
        archived_count=db.scalar(
            select(func.count()).where(
                Project.catalog_id == catalog_id,
                Project.listed(),
                Project.archived_at.is_not(None),
            )
        )
        or 0,
        unreleased_count=db.scalar(
            select(func.count()).where(
                Project.catalog_id == catalog_id,
                Project.listed(),
                ~Project.published(),
            )
        )
        or 0,
    )


def _files(db: Session, project_id: uuid.UUID) -> list[FileOut]:
    rows = db.scalars(
        select(ProjectFile).where(
            ProjectFile.project_id == project_id, ProjectFile.active
        )
    ).all()
    order = {k: i for i, k in enumerate(KIND_ORDER)}
    # FR-083: by kind, output files trailing, then by path.
    rows = sorted(rows, key=lambda f: (f.is_output, order[f.kind], f.rel_path.lower()))
    summaries = {
        s.project_file_id: s
        for s in db.scalars(
            select(SliceSummary).where(
                SliceSummary.project_file_id.in_([f.id for f in rows])
            )
        )
    }
    return [
        FileOut(
            id=f.id,
            rel_path=f.rel_path,
            name=f.name,
            kind=f.kind,
            is_output=f.is_output,
            size_bytes=f.size_bytes,
            origin=f.origin,
            slice=_slice(summaries.get(f.id)),
        )
        for f in rows
    ]


def _slice(s: SliceSummary | None) -> SliceOut | None:
    if s is None:
        return None
    return SliceOut(
        sliced=s.sliced,
        plates=s.plates,
        grams=s.grams,
        seconds=s.seconds,
        printer=s.printer,
        nozzle=s.nozzle,
        supports=s.supports,
        filaments=[SliceFilament.model_validate(x) for x in s.filaments],
        error=s.error,
    )


def _detail(db: Session, p: Project) -> ProjectDetail:
    db.refresh(p)  # numbers as the database rounds them
    files = _files(db, p.id)
    changes = _changes(db, p)
    if shown := changes.get("change"):
        touched = history.last_touched(db, p.origin_id, shown)
        for f in files:
            f.change = touched.get(f.rel_path)
    printable = {p.id} if any(f.kind in PRINTABLE for f in files) else set()
    sold = listings.of(db, [p.origin_id])[p.origin_id]
    return ProjectDetail(
        **_card(p, printable, sold).model_dump(),
        # An older change is only to be read, and gone back to.
        editable=is_editable(db, p) and _is_latest(db, p),
        origin_id=p.origin_id,
        **changes,
        body=p.body,
        status=p.status,
        materials=p.materials,
        printers=p.printers,
        profiles=p.profiles,
        source_url=p.source_url,
        license=p.license,
        failure_risk=p.failure_risk,
        labor_minutes=p.labor_minutes,
        labor_basis=p.labor_basis,
        shipping_cost=p.shipping_cost,
        markup_percent=p.markup_percent,
        discount_percent=p.discount_percent,
        yield_units=p.yield_units,
        preferred_filament_key=p.preferred_filament_key,
        customize=p.customize,
        customize_schema=p.customize_schema,
        customize_error=p.customize_error,
        customize_enabled=p.customize_enabled,
        extra_frontmatter=p.extra_frontmatter,
        import_warnings=p.import_warnings,
        files=files,
        listings=[ListingOut.model_validate(row) for row in sold],
    )


def get_project(
    db: Session, caller: CallerInfo, project_id: uuid.UUID
) -> ProjectDetail:
    """One project. Member; 404 otherwise, as if it did not exist."""
    project = db.get(Project, project_id)
    if project is None or not project.active:
        raise ProjectNotFoundError
    try:
        require_member(db, project.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise ProjectNotFoundError from exc
    return _detail(db, project)


def _is_latest(db: Session, p: Project) -> bool:
    if p.copy_of is None:
        return True
    return db.get_one(Project, p.copy_of).head == p.copy_change


def _changes(db: Session, p: Project) -> dict[str, Any]:
    origin = db.get_one(Project, p.copy_of) if p.copy_of else p
    if not is_editable(db, origin):
        return {}
    return {
        "change": p.shown_change,
        "head": origin.head,
        "released_change": origin.released_change,
        "release": origin.release,
    }


def _picked(
    db: Session, project: Project, change: int | None, release: int | None
) -> Project:
    """The project as asked for: a change, a release, or what everybody uses.

    One that nobody released has nothing for everybody: its latest change.
    """
    from app.changes import copies, releases  # noqa: PLC0415 — avoids a cycle
    from app.changes.exceptions import ChangeNotFoundError  # noqa: PLC0415

    if not is_editable(db, project) or project.head is None:
        return project
    if release is not None:
        found = releases.find(db, project.id, release)
        if found is None:
            raise ChangeNotFoundError
        change = found.change
    if change is None:
        change = project.released_change or project.head
    return copies.open_change(db, project, change)


def lookup_by_path(  # noqa: PLR0913, PLR0917 — where, and which of its changes
    db: Session,
    caller: CallerInfo,
    catalog_id: uuid.UUID,
    path: str,
    change: int | None = None,
    release: int | None = None,
) -> ProjectLookup:
    """Resolve a path; a superseded one answers with where it went (FR-062)."""
    require_member(db, catalog_id, caller.user)
    path = path.strip("/")
    project = db.scalar(
        select(Project).where(
            Project.catalog_id == catalog_id, Project.path == path, Project.listed()
        )
    )
    if project is not None:
        shown = _picked(db, project, change, release)
        return ProjectLookup(project=_detail(db, shown), redirect_to=None)
    moved = db.scalar(
        select(Project.path)
        .join(ProjectPathHistory, ProjectPathHistory.project_id == Project.id)
        .where(
            ProjectPathHistory.catalog_id == catalog_id,
            ProjectPathHistory.path == path,
            Project.listed(),
        )
        .order_by(ProjectPathHistory.created_at.desc())
        .limit(1)
    )
    if moved is None:
        raise ProjectNotFoundError
    return ProjectLookup(project=None, redirect_to=moved)


def get_file(db: Session, caller: CallerInfo, file_id: uuid.UUID) -> ProjectFile:
    """A file the caller may read. Member (FR-085)."""
    row = db.execute(
        select(ProjectFile, Project.catalog_id)
        .join(Project, Project.id == ProjectFile.project_id)
        .where(ProjectFile.id == file_id, ProjectFile.active, Project.active)
    ).first()
    if row is None:
        raise ProjectFileNotFoundError(file_id)
    try:
        require_member(db, row[1], caller.user)
    except CatalogNotFoundError as exc:
        raise ProjectFileNotFoundError(file_id) from exc
    return row[0]
