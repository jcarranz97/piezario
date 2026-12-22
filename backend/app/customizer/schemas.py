"""The customizer's API shapes (FR-271 to FR-280)."""

import datetime as dt
import uuid
from typing import Annotated, Any

from pydantic import BaseModel, Field, StringConstraints

Scalar = str | int | float | bool


class ChoiceOut(BaseModel):
    """One option of a select; ``hex`` for a filament colour."""

    label: str
    value: Scalar
    hex: str | None = None
    # A catalog font: its format and hash, so the page can draw the
    # option in the font itself.
    font_format: str | None = None
    content_hash: str | None = None


class MultiPartOut(BaseModel):
    """One box of a repeatable option's row."""

    key: str
    label: str
    type: str
    source: str | None = None
    placeholder: str | None = None
    default: str | None = None
    width: str = "wide"


class MultiFieldOut(BaseModel):
    """How one row of a repeatable option is shaped."""

    add_label: str
    empty_label: str | None = None
    separator: str = ""
    parts: list[MultiPartOut]


class DependsOn(BaseModel):
    """This field's default follows another field's value."""

    name: str
    map: dict[str, Scalar]


class ParamOut(BaseModel):
    """One field of the form."""

    name: str
    opt: str
    secondary: str | None = None
    label: str
    help: str = ""
    type: str
    choices: list[ChoiceOut] | None = None
    default: Scalar | None = None
    default_hint: str | None = None
    required: bool = False
    placeholder: str | None = None
    source: str | None = None
    depends_on: DependsOn | None = None
    multiple: MultiFieldOut | None = None
    entries: list[str] = Field(default_factory=list)


class ParamGroup(BaseModel):
    """Advanced fields sharing a prefix."""

    title: str
    params: list[ParamOut]


class CustomizerOut(BaseModel):
    """A project's form, or why there is none (FR-272, FR-280)."""

    enabled: bool
    available: bool
    error: str | None
    script: str | None
    runtime: str
    help: str = ""
    basic: list[ParamOut] = Field(default_factory=list)
    advanced: list[ParamGroup] = Field(default_factory=list)
    # Saved starting values, limited to fields the form still has.
    saved: dict[str, Any] | None = None
    saved_at: dt.datetime | None = None


class CustomizerPatch(BaseModel):
    """Switch a project's customizer on or off (FR-280)."""

    enabled: bool


class RunIn(BaseModel):
    """Form values by field name."""

    params: dict[str, Any] = Field(default_factory=dict)


class RunFileOut(BaseModel):
    """One file a run produced."""

    id: uuid.UUID
    rel_path: str
    size_bytes: int


class RunPatch(BaseModel):
    """What to call a run; null or blank for no name."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | (
        None
    )


class RunOut(BaseModel):
    """One run: its state, and its files once done."""

    id: uuid.UUID
    name: str | None = None
    project_id: uuid.UUID
    status: str
    cache_hit: bool = False
    position: int | None = None
    # preparing → starting → generating → saving, while it runs.
    stage: str | None = None
    # How long this project's runs usually take, for a progress bar.
    expected_seconds: float | None = None
    params: dict[str, Any]
    argv: list[str]
    runtime: str
    channel: str
    requested_by: str | None
    error: str | None
    log_tail: str | None
    created_at: dt.datetime
    started_at: dt.datetime | None
    finished_at: dt.datetime | None
    expired: bool
    # Made in the Lab from its files, and how often those were printed.
    slices: int = 0
    prints: int = 0
    files: list[RunFileOut]
