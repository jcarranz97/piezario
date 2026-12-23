"""Request and response bodies of slicing (FR-299 to FR-308, FR-318, FR-319)."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.jobs.models import JobStatus
from app.slicing.models import SlicerStatus

PresetName = Annotated[str, Field(max_length=400)]


class SlicerVersionOut(BaseModel):
    """One installed (or installing) version."""

    id: uuid.UUID
    family: str
    version: str
    status: SlicerStatus
    stage: str | None
    error: str | None
    release_url: str | None
    source_url: str | None
    sha256: str | None
    upstream_sha256: str | None
    size_bytes: int | None
    test_result: dict[str, Any] | None
    created_at: dt.datetime
    installed_at: dt.datetime | None
    activated_at: dt.datetime | None

    model_config = {"from_attributes": True}


class SlicerFamilyOut(BaseModel):
    """A slicer Piezario runs, and its versions."""

    key: str
    label: str
    repo: str
    active: SlicerVersionOut | None
    versions: list[SlicerVersionOut] = []


class ReleaseOut(BaseModel):
    """An upstream release an admin may install."""

    tag: str
    version: str
    name: str
    published_at: str | None
    prerelease: bool
    html_url: str
    asset_name: str
    size: int
    sha256: str | None
    installed: bool


class InstallIn(BaseModel):
    """Install this release of this slicer."""

    family: str = Field(max_length=30)
    tag: str = Field(min_length=1, max_length=80)


class PresetOut(BaseModel):
    """A preset the Lab can choose."""

    ref: str
    name: str
    kind: Literal["machine", "process", "filament"]
    source: Literal["system", "catalog"]
    vendor: str | None = None
    scope: str | None = None
    facts: dict[str, Any] = {}


class PresetsOut(BaseModel):
    """What one slicer family offers, for one machine."""

    family: str
    version: str
    machine: PresetOut | None
    machines: list[PresetOut]
    processes: list[PresetOut]
    filaments: list[PresetOut]
    # The refs to start with, when the catalog set some that suit.
    default_process: str | None = None
    default_filament: str | None = None
    # The project's own, which come first; filaments by slot.
    project_process: str | None = None
    # What the project's README names under ``profiles:``.
    readme_process: str | None = None
    readme_filament: str | None = None
    project_filaments: dict[int, str] = {}


Changes = Annotated[
    dict[
        Annotated[str, Field(max_length=80)],
        Annotated[str, Field(max_length=80)],
    ],
    Field(max_length=400),
]


class ProjectDefaultsIn(BaseModel):
    """A project's presets to start with, by name; null clears one.

    What is absent stays as it is, slot by slot.
    """

    process: str | None = Field(default=None, max_length=400)
    filaments: dict[Annotated[int, Field(ge=1, le=64)], PresetName | None] = Field(
        default_factory=dict, max_length=64
    )
    # Process settings over the preset's: all of them, or none to clear.
    changes: Changes | None = None


class ProcessSettingOut(BaseModel):
    """One process setting and what the preset makes it."""

    key: str
    label: str
    kind: str
    tab: str
    group: str
    unit: str | None
    low: float
    high: float
    choices: list[tuple[str, str]]
    advanced: bool
    # Another setting's key, values, and whether it must be anything but those.
    when: list[tuple[str, list[str], bool]]
    value: str


class ProcessSettingsOut(BaseModel):
    """A process, setting by setting, with what a file and a project change."""

    settings: list[ProcessSettingOut]
    # From the file: these come over the project's.
    own: dict[str, str]
    # What the file changes and cannot be used, by name.
    left_out: list[str]
    project: dict[str, str]


class PresetDefaultsIn(BaseModel):
    """The presets to start with, by name; null for none, absent for as is."""

    process: str | None = Field(default=None, max_length=400)
    filament: str | None = Field(default=None, max_length=400)


class PresetChoiceIn(BaseModel):
    """The system presets a catalog offers in its Lab, by name."""

    machines: list[str] = Field(default_factory=list, max_length=200)
    processes: list[str] = Field(default_factory=list, max_length=500)
    filaments: list[str] = Field(default_factory=list, max_length=1000)


class PresetChoiceOut(PresetChoiceIn):
    """The choice, and what there is to choose from in the active version.

    ``processes`` and ``filaments`` offered are those that suit at least
    one chosen machine.
    """

    family: str
    version: str
    all_machines: list[str]
    all_processes: list[str]
    all_filaments: list[str]


class SlotOut(BaseModel):
    """One filament slot a file expects."""

    slot: int
    color: str | None
    type: str | None
    preset: str | None
    # The part prints with it; else it is only listed in the file.
    used: bool = True


class SourceFileOut(BaseModel):
    """A file the Lab can slice: a project's or a generated one."""

    kind: Literal["project", "run"]
    id: uuid.UUID
    name: str
    rel_path: str
    size_bytes: int
    project_id: uuid.UUID
    project_title: str
    project_path: str | None
    """Null once the project is deleted: a generated file can outlive it."""
    catalog_id: uuid.UUID


class LabSourceOut(BaseModel):
    """A file opened in the Lab, with how it asks to be sliced."""

    file: SourceFileOut
    plates: int
    slots: list[SlotOut]
    saved_machine: str | None
    saved_process: str | None
    family: str | None
    machine: str | None
    process: str | None
    filaments: list[str | None]


class SpoolIn(BaseModel):
    """A colour of an inventory filament, to print a slot with."""

    filament_id: uuid.UUID
    color: str | None = Field(default=None, max_length=200)


class SpoolOut(BaseModel):
    """A spool the Lab can give a slot."""

    filament_id: uuid.UUID
    name: str
    brand: str | None
    material: str | None
    price_per_kg: Decimal | None
    color: str | None
    hex: str | None


class SliceSaveIn(BaseModel):
    """Whether to replace a file of the same name in the project."""

    replace: bool = False


class SliceIn(BaseModel):
    """Slice this file with these presets."""

    file_kind: Literal["project", "run"]
    file_id: uuid.UUID
    family: str = Field(max_length=30)
    machine: str = Field(max_length=400)
    process: str = Field(max_length=400)
    filaments: list[str] = Field(min_length=1, max_length=16)
    spools: list[SpoolIn | None] = Field(default_factory=list, max_length=16)
    # Process settings to use instead of the preset's.
    changes: Changes = Field(default_factory=dict)


class SliceFileOut(BaseModel):
    """One thing a slice produced."""

    id: uuid.UUID
    name: str
    size_bytes: int
    plate: int | None


class SliceCostOut(BaseModel):
    """What the sliced print costs, at the catalog's rates (FR-303)."""

    currency: str
    filament: Decimal | None
    machine: Decimal | None
    total: Decimal | None
    note: str | None = None


class SlicePlateOut(BaseModel):
    """What one plate takes to print."""

    plate: int
    names: list[str] = []
    seconds: int | None = None
    prepare_seconds: int | None = None
    layers: int | None = None
    filament_changes: int | None = None
    bed_type: str | None = None
    bed_temperature: int | None = None
    grams: float | None = None
    filaments: list[dict[str, Any]] = []
    cost: SliceCostOut | None = None


class NameIn(BaseModel):
    """What to call something; null or blank for no name."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | (
        None
    )


class SliceCommentIn(BaseModel):
    """Something to remember about a slice."""

    body: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]


class SliceCommentOut(BaseModel):
    """A member's comment on a slice."""

    id: uuid.UUID
    body: str
    author: str | None
    mine: bool
    created_at: dt.datetime


class SliceChangeOut(BaseModel):
    """A process setting a slice was made with instead of its preset's."""

    label: str
    value: str
    # What the slicer used, when it was something else.
    used: str | None = None


class SliceOut(BaseModel):
    """A slice: queued, running, done or failed."""

    id: uuid.UUID
    status: JobStatus
    stage: str | None
    error: str | None
    log_tail: str | None
    family: str
    version: str
    presets: dict[str, Any]
    changes: list[SliceChangeOut] = []
    input_name: str
    name: str | None = None
    project_id: uuid.UUID | None
    project_title: str | None = None
    file_kind: Literal["project", "run"] | None = None
    file_id: uuid.UUID | None = None
    summary: dict[str, Any] | None
    cost: SliceCostOut | None = None
    plates: list[SlicePlateOut] = []
    files: list[SliceFileOut]
    cache_hit: bool = False
    # The change a save made, to go and look at it.
    saved_change: int | None = None
    saved_as: str | None = None
    prints: int = 0
    last_printed_at: dt.datetime | None = None
    comments: list[SliceCommentOut] = []
    created_at: dt.datetime
    started_at: dt.datetime | None
    finished_at: dt.datetime | None
