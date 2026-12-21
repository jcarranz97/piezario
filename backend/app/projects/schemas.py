"""Project shapes for the grid, the detail page and file listings."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from app.imports.kinds import FileKind
from app.projects.models import FileOrigin


class ProjectCard(BaseModel):
    """One tile in the grid."""

    id: uuid.UUID
    path: str
    title: str
    description: str | None
    categories: list[str]
    tags: list[str]
    capabilities: list[str]
    cover_file_id: uuid.UUID | None
    has_readme: bool
    has_printable_files: bool
    declared_date: dt.date | None
    content_updated_at: dt.datetime


class Facet(BaseModel):
    """A filter value and how many projects carry it."""

    value: str
    count: int


class ProjectFacets(BaseModel):
    """What the grid can filter by, across the whole catalog."""

    categories: list[Facet]
    tags: list[Facet]
    capabilities: list[Facet]


class ProjectPage(BaseModel):
    """A page of the grid."""

    items: list[ProjectCard]
    total: int
    limit: int
    offset: int
    facets: ProjectFacets


class SliceFilament(BaseModel):
    """One filament slot a sliced plate uses."""

    slot: int
    type: str | None
    color: str | None
    grams: float | None
    metres: float | None


class SliceOut(BaseModel):
    """What a ``.3mf``'s slicer recorded (FR-087). ``sliced`` false: nothing."""

    sliced: bool
    plates: int
    grams: Decimal | None
    seconds: int | None
    printer: str | None
    nozzle: str | None
    supports: bool | None
    filaments: list[SliceFilament]
    error: str | None


class FileOut(BaseModel):
    """One file of a project. ``slice`` is null until a ``.3mf`` is read."""

    id: uuid.UUID
    rel_path: str
    name: str
    kind: FileKind
    is_output: bool
    size_bytes: int
    origin: FileOrigin
    slice: SliceOut | None = None


class ProjectDetail(ProjectCard):
    """Everything the detail page shows."""

    body: str
    status: str | None
    materials: list[str]
    printers: list[str]
    profiles: list[str]
    source_url: str | None
    license: str | None
    failure_risk: str | None
    labor_minutes: Decimal | None
    labor_basis: str
    shipping_cost: Decimal | None
    markup_percent: Decimal | None
    discount_percent: Decimal | None
    yield_units: int
    preferred_filament_key: str | None
    customize: dict[str, Any] | None
    extra_frontmatter: dict[str, Any]
    import_warnings: list[str]
    files: list[FileOut]


class ProjectLookup(BaseModel):
    """A path resolved: the project, or where it moved to (FR-062)."""

    project: ProjectDetail | None
    redirect_to: str | None
