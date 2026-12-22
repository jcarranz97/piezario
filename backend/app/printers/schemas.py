"""Printers as the API speaks of them."""

import datetime as dt
import ipaddress
import uuid
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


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


Address = Annotated[str, AfterValidator(_local)]


class PrinterIn(BaseModel):
    """A printer to add; the rest it says itself."""

    address: Address
    port: int = Field(default=7125, ge=1, le=65535)
    name: str | None = Field(default=None, max_length=120)
    api_key: str | None = Field(default=None, max_length=400)


class PrinterPatch(BaseModel):
    """What can be changed; what is absent stays."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    address: Address | None = None
    api_key: str | None = Field(default=None, max_length=400)


PrinterState = Literal[
    "connecting", "idle", "printing", "paused", "finished", "error", "offline"
]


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


class FoundPrinter(BaseModel):
    """A printer a scan came across."""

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
