"""Where a project is sold: a link for each shop it is listed in.

Kept in the database alone. It is about the business, not the part, so it
is neither read from a README nor written to one, and a sync leaves it be.
"""

import uuid
from collections import defaultdict
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit_log import service as audit
from app.catalogs.exceptions import CatalogNotFoundError
from app.dependencies import CallerInfo
from app.exceptions import AppExceptionError
from app.permissions import require_member
from app.projects.exceptions import ProjectNotFoundError
from app.projects.models import Project, ProjectListing
from app.projects.schemas import ListingIn, ListingOut

# A shop's name from its address: part of the host, and of the path where
# one site is more than a shop.
KNOWN = (
    ("etsy.", "", "Etsy"),
    ("amazon.", "", "Amazon"),
    ("a.co.", "", "Amazon"),
    ("facebook.", "/marketplace", "Facebook Marketplace"),
    ("facebook.", "", "Facebook"),
    ("fb.", "", "Facebook"),
    ("mercadolibre.", "", "Mercado Libre"),
    ("mercadolivre.", "", "Mercado Libre"),
    ("ebay.", "", "eBay"),
    ("instagram.", "", "Instagram"),
    ("tiktok.", "", "TikTok"),
    ("myshopify.", "", "Shopify"),
    ("walmart.", "", "Walmart"),
)


class ListingNotFoundError(AppExceptionError):
    """No such listing in the caller's catalogs."""

    def __init__(self) -> None:
        super().__init__("LISTING_NOT_FOUND", "No such link.", status_code=404)


class ListingExistsError(AppExceptionError):
    """The project already has that link."""

    def __init__(self) -> None:
        super().__init__(
            "LISTING_EXISTS", "The project already has that link.", status_code=409
        )


def place_of(url: str) -> str:
    """The shop a link belongs to, or its site when it is not a known one."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().removeprefix("www.")
    dotted = f".{host}"
    for site, path, name in KNOWN:
        if f".{site}" in f"{dotted}." and parts.path.lower().startswith(path):
            return name
    return host[:60]


def of(
    db: Session, project_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[ProjectListing]]:
    """Each project's links, by shop."""
    out: dict[uuid.UUID, list[ProjectListing]] = defaultdict(list)
    if project_ids:
        for row in db.scalars(
            select(ProjectListing)
            .where(ProjectListing.project_id.in_(project_ids), ProjectListing.active)
            .order_by(ProjectListing.place, ProjectListing.created_at)
        ):
            out[row.project_id].append(row)
    return out


def places(rows: list[ProjectListing]) -> list[str]:
    """The shops among some links, each once."""
    return list(dict.fromkeys(r.place for r in rows))


def _project(db: Session, caller: CallerInfo, project_id: uuid.UUID) -> Project:
    project = db.get(Project, project_id)
    if project is None or not project.active:
        raise ProjectNotFoundError
    try:
        require_member(db, project.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise ProjectNotFoundError from exc
    # Where it is sold is the project's, whichever change is looked at.
    return db.get_one(Project, project.origin_id)


def _spelled(db: Session, catalog_id: uuid.UUID, place: str) -> str:
    """The shop as the catalog already writes it, so "etsy" is not a second."""
    used = db.scalars(
        select(ProjectListing.place)
        .join(Project, Project.id == ProjectListing.project_id)
        .where(Project.catalog_id == catalog_id, ProjectListing.active)
        .distinct()
    )
    names = {name.lower(): name for _site, _path, name in KNOWN}
    names |= {p.lower(): p for p in used}
    return names.get(place.lower(), place)


def _audit(
    db: Session, caller: CallerInfo, project: Project, row: ProjectListing, action: str
) -> None:
    audit.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=project.catalog_id,
        action=action,
        target_type="project",
        target_id=project.id,
        details={"path": project.path, "place": row.place, "url": row.url},
    )


def add(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, body: ListingIn
) -> ListingOut:
    """Add a link to where a project is sold. Member."""
    project = _project(db, caller, project_id)
    if any(row.url == body.url for row in of(db, [project.id])[project.id]):
        raise ListingExistsError
    row = ProjectListing(
        project_id=project.id,
        place=_spelled(db, project.catalog_id, body.place or place_of(body.url)),
        url=body.url,
    )
    db.add(row)
    db.flush()
    _audit(db, caller, project, row, "LISTING_ADDED")
    db.commit()
    return ListingOut.model_validate(row)


def remove(db: Session, caller: CallerInfo, listing_id: uuid.UUID) -> None:
    """Take a link away: it is not sold there any more. Member."""
    row = db.get(ProjectListing, listing_id)
    if row is None or not row.active:
        raise ListingNotFoundError
    try:
        project = _project(db, caller, row.project_id)
    except ProjectNotFoundError as exc:
        raise ListingNotFoundError from exc
    row.active = False
    _audit(db, caller, project, row, "LISTING_REMOVED")
    db.commit()
