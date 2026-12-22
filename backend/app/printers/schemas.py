"""Printers as the API speaks of them."""

import datetime as dt
import ipaddress
import uuid
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    Base64Bytes,
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from app.printers.models import PrinterKind


def _local(value: str) -> str:
    """A private IPv4 address: a printer is on the local network, always."""
    try:
        ip = ipaddress.IPv4Address(value.strip())
    except ValueError as exc:
        msg = "Write the printer's IP address, such as 192.168.1.50."
        raise ValueError(msg) from exc
    if not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified:
        msg = "That is not an address on the local network."
        raise ValueError(msg)
    return str(ip)


PNG = b"\x89PNG\r\n\x1a\n"
PICTURE_BYTES = 200 * 1024


def _png(value: bytes) -> bytes:
    if not value.startswith(PNG) or len(value) > PICTURE_BYTES:
        msg = "The picture must be a small PNG."
        raise ValueError(msg)
    return value


Address = Annotated[str, AfterValidator(_local)]


class PrinterIn(BaseModel):
    """A printer to add; the rest it says itself."""

    kind: PrinterKind = PrinterKind.MOONRAKER
    address: Address
    # Its kind's own, unless said otherwise.
    port: int | None = Field(default=None, ge=1, le=65535)
    name: str | None = Field(default=None, max_length=120)
    # A Moonraker key if it asks for one, or a Bambu Lab printer's access code.
    api_key: str | None = Field(default=None, max_length=400)

    @model_validator(mode="after")
    def _code(self) -> Self:
        self.api_key = (self.api_key or "").strip() or None
        if self.kind is PrinterKind.BAMBU and self.api_key is None:
            msg = "A Bambu Lab printer needs its access code."
            raise ValueError(msg)
        return self


class PrinterPatch(BaseModel):
    """What can be changed; what is absent stays."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    address: Address | None = None
    api_key: str | None = Field(default=None, max_length=400)


PrinterState = Literal[
    "connecting", "idle", "printing", "paused", "finished", "error", "offline"
]


class CheckIn(BaseModel):
    """A slice's plate, and the toolheads chosen for its filaments."""

    slice_id: uuid.UUID
    plate: int = Field(ge=1, le=1000)
    # Slot to toolhead, both from 1; those left out are suggested.
    tools: dict[int, Annotated[int, Field(ge=1, le=16)]] = Field(
        default_factory=dict, max_length=32
    )


class SendIn(CheckIn):
    """The same, to be printed."""

    accept_warnings: bool = False
    # Each makes the print start later, so none is done unless asked for.
    bed_level: bool = False
    flow_calibrate: bool = False
    timelapse: bool = False
    # What it looks like, to show beside its name.
    picture: Annotated[Base64Bytes, AfterValidator(_png)] | None = Field(
        default=None, max_length=PICTURE_BYTES * 2
    )


class SlotOut(BaseModel):
    """A filament of a plate and the toolhead it prints from."""

    slot: int
    tool: int
    type: str | None
    color: str | None
    grams: float | None


class Finding(BaseModel):
    """Something in the way of a print, or worth a second look."""

    level: Literal["refused", "warning"]
    code: str
    facts: dict[str, str]


class CheckOut(BaseModel):
    """How a plate would be printed, and what there is to say about it."""

    slots: list[SlotOut]
    findings: list[Finding]


class PrintJobOut(BaseModel):
    """A plate in a printer's queue or its history."""

    id: uuid.UUID
    printer_id: uuid.UUID
    printer: str
    project_id: uuid.UUID | None
    slice_id: uuid.UUID | None
    # What was sliced, to open it in the Lab; null once it is gone.
    file_kind: Literal["project", "run"] | None
    file_id: uuid.UUID | None
    # Where to go instead; null when the project is gone too.
    project_path: str | None
    plate: int
    name: str
    # Its name on the printer, by which to tell it is the one printing.
    filename: str
    has_picture: bool
    slots: list[SlotOut]
    estimated_seconds: int | None
    status: str
    # Asked for and not done yet.
    command: str | None
    error: str | None
    requested_by: str | None
    created_at: dt.datetime
    started_at: dt.datetime | None
    finished_at: dt.datetime | None
    reported_seconds: int | None


class MoveIn(BaseModel):
    """Which way a waiting print goes."""

    direction: Literal["up", "down"]


class PrinterOut(BaseModel):
    """A printer and how it is."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    kind: str
    address: str
    port: int
    has_api_key: bool
    model: str | None
    serial: str | None
    firmware: str | None
    nozzles: list[float]
    state: PrinterState
    # The last it said; kept while offline, to know what it was doing.
    status: dict[str, Any] | None
    status_at: dt.datetime | None
    contact_error: str | None
    bed_clear: bool
    # Of what it is printing, when it was not sent from here.
    has_picture: bool
    # What it is printing for the catalog, then what waits.
    jobs: list[PrintJobOut] = []


class FoundPrinter(BaseModel):
    """A printer a scan came across."""

    kind: str = "moonraker"
    address: str
    port: int
    name: str
    model: str
    nozzles: list[float]
    added: bool = False


class ScanOut(BaseModel):
    """A scan: going on, or what it found."""

    id: uuid.UUID
    status: str
    found: list[FoundPrinter]
    error: str | None
