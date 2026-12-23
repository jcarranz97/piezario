"""Upload request and response bodies."""

import datetime as dt
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.projects.models import FileOrigin
from app.uploads.models import UploadStatus


class UploadCreate(BaseModel):
    """Announce a file before sending it."""

    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=0)
    # Folder inside the project; "" (the default) is its root.
    target_dir: str = Field(default="", max_length=500)
    # Hex sha256 of the whole file. Given, the bytes are checked against
    # it on arrival and a mismatch fails the upload.
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")


class CheckItem(BaseModel):
    """A file the client is about to send."""

    filename: str = Field(min_length=1, max_length=255)
    target_dir: str = Field(default="", max_length=500)
    sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")


class CheckRequest(BaseModel):
    """Up to a few hundred files, checked before any byte is sent."""

    files: list[CheckItem] = Field(max_length=500)


class CheckResult(BaseModel):
    """What sending one file would do.

    ``new``: nothing is at that path. ``identical``: the same bytes are
    already there; sending is pointless. ``replaces``: different bytes
    are there, and would be replaced — the client should ask first.
    """

    filename: str
    target_dir: str
    rel_path: str
    status: Literal["new", "identical", "replaces"]
    existing_origin: FileOrigin | None = None
    existing_size_bytes: int | None = None
    existing_updated_at: dt.datetime | None = None


class UploadOut(BaseModel):
    """Where an upload stands. Send the next chunk from ``received_bytes``."""

    id: uuid.UUID
    # None for bytes sent for a push.
    project_id: uuid.UUID | None
    filename: str
    target_dir: str
    size_bytes: int
    sha256: str | None
    received_bytes: int
    status: UploadStatus
    error_code: str | None
    error: str | None
    result: dict[str, Any]
    # The chunk size the client should use.
    chunk_bytes: int


class FileDeleted(BaseModel):
    """A file taken out of its project."""

    # The change that leaves it out; null when a repository owns the project.
    change: int | None
