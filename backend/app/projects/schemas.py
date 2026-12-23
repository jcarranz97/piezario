"""Project shapes for the grid, the detail page and file listings."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Any
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)

from app.imports.kinds import FileKind
from app.projects.models import FileOrigin


def _web_link(value: str) -> str:
    """A web address; one pasted without its ``https://`` is given it."""
    url = value.strip()
    if "://" not in url:
        url = f"https://{url}"
    parts = urlsplit(url)
    if (
        parts.scheme not in {"http", "https"}
        or "." not in (parts.hostname or "")
        or any(c.isspace() for c in url)
    ):
        msg = "Paste the link to the listing, such as https://www.etsy.com/listing/…"
        raise ValueError(msg)
    return url


class ListingIn(BaseModel):
    """A link to where a project is sold."""

    url: Annotated[str, Field(max_length=990), AfterValidator(_web_link)]
    # Told from the link when left out.
    place: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] | None
    ) = None


class ListingOut(BaseModel):
    """Where a project is sold."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    place: str
    url: str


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
    # Only on the server: not in the catalog's repository (FR-293).
    server_only: bool
    # Hidden from the grid unless asked for (FR-325).
    archived: bool = False
    # Never released: only who looks for it sees it (FR-340).
    unreleased: bool = False
    # The shops it is sold in.
    places: list[str] = []


class Facet(BaseModel):
    """A filter value and how many projects carry it."""

    value: str
    count: int


class ProjectFacets(BaseModel):
    """What the grid can filter by, across all it may show."""

    categories: list[Facet]
    tags: list[Facet]
    capabilities: list[Facet]
    places: list[Facet] = []


class ProjectPage(BaseModel):
    """A page of the grid."""

    items: list[ProjectCard]
    total: int
    limit: int
    offset: int
    facets: ProjectFacets
    # How many the catalog has put away, shown here or not.
    archived_count: int = 0
    # How many nobody released yet.
    unreleased_count: int = 0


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
    # The change that last altered it; null when a repository keeps its history.
    change: int | None = None


class ProjectDetail(ProjectCard):
    """Everything the detail page shows."""

    # Members may edit its README, path and files here: a server-only
    # project, or any project of a hosted catalog.
    editable: bool
    # The project itself, when this is one of its changes.
    origin_id: uuid.UUID
    # Which of its changes this is, its latest one, and the one everybody
    # uses, with its release. All null when a repository keeps its history.
    change: int | None = None
    head: int | None = None
    released_change: int | None = None
    release: int | None = None
    listings: list[ListingOut] = []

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
    # The form read from the script (FR-272): null until it has been read,
    # or when reading it failed, in which case customize_error says why.
    customize_schema: dict[str, Any] | None
    customize_error: str | None
    customize_enabled: bool
    extra_frontmatter: dict[str, Any]
    import_warnings: list[str]
    files: list[FileOut]


class ProjectLookup(BaseModel):
    """A path resolved: the project, or where it moved to (FR-062)."""

    project: ProjectDetail | None
    redirect_to: str | None


class ProjectCreate(BaseModel):
    """A new project the server owns (FR-293, FR-055)."""

    path: str = Field(min_length=1, max_length=500)
    title: str | None = Field(default=None, max_length=300)


class ProjectMove(BaseModel):
    """Rename or move: the new path, categories included."""

    path: str = Field(min_length=1, max_length=500)


class ProjectArchive(BaseModel):
    """Put a project away, or bring it back."""

    archived: bool


class ReadmeFields(BaseModel):
    """The README frontmatter the edit form shows as fields."""

    title: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=2000)
    status: str | None = Field(default=None, max_length=60)
    source: str | None = Field(default=None, max_length=500)
    license: str | None = Field(default=None, max_length=120)
    date: dt.date | None = None
    tags: list[str] = Field(default_factory=list[str], max_length=100)
    materials: list[str] = Field(default_factory=list[str], max_length=100)
    printers: list[str] = Field(default_factory=list[str], max_length=100)
    profiles: list[str] = Field(default_factory=list[str], max_length=100)


class Readme(BaseModel):
    """A README in the editor's three parts."""

    fields: ReadmeFields
    # Every other frontmatter key, as YAML (FR-074: nothing is lost).
    other_yaml: str = Field(default="", max_length=100_000)
    body: str = Field(default="", max_length=1_000_000)
    # The change it was read at. Given back when saving, a project that
    # moved on meanwhile is not overwritten.
    change: int | None = None
