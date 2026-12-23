"""Versions as the API speaks of them."""

import datetime as dt
import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.imports.kinds import FileKind

Sha = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Message = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]


class Renamed(BaseModel):
    """A file under another name."""

    from_path: str
    to_path: str


class Changes(BaseModel):
    """What a version did to the one before it."""

    added: list[str] = []
    changed: list[str] = []
    renamed: list[Renamed] = []
    removed: list[str] = []


class VersionOut(BaseModel):
    """One version, as the history lists it."""

    number: int
    path: str
    # What made it, to put into words when it has no description.
    event: str
    message: str
    author: str | None
    channel: str
    restored_from: int | None
    kept: bool
    purged_at: dt.datetime | None
    created_at: dt.datetime
    files: int
    size_bytes: int
    changes: Changes


class VersionPage(BaseModel):
    """A project's history, the latest first."""

    items: list[VersionOut]
    total: int
    current: int


class VersionFileOut(BaseModel):
    """A file of a version."""

    path: str
    kind: FileKind
    is_output: bool
    size_bytes: int
    sha256: str
    renamed_from: str | None
    # Its bytes were deleted to free space.
    purged: bool


class VersionDetail(VersionOut):
    """A version and all its files."""

    listing: list[VersionFileOut]


class FileDifference(BaseModel):
    """How one file differs between two versions."""

    path: str
    status: Literal["added", "changed", "renamed", "removed"]
    from_path: str | None = None
    # A unified diff, for text whose bytes are still there.
    diff: str | None = None
    # Why there is none: not text, too long, or purged.
    reason: Literal["binary", "large", "purged"] | None = None


class Comparison(BaseModel):
    """What changed from one version to another."""

    from_version: int
    to_version: int
    files: list[FileDifference]


class VersionEdit(BaseModel):
    """What can be said of a version afterwards (FR-330)."""

    message: Message | None = None
    kept: bool | None = None


class RestoreIn(BaseModel):
    """Which files to bring back; none named means all of it."""

    paths: list[str] | None = Field(default=None, min_length=1, max_length=2000)


# --- pushing ----------------------------------------------------------------------


class TreeFile(BaseModel):
    """A file as a clone needs to know it."""

    path: str
    sha256: str
    size_bytes: int
    kind: FileKind


class TreeProject(BaseModel):
    """A project, its version and its files."""

    id: uuid.UUID
    path: str
    title: str
    version: int
    archived: bool
    files: list[TreeFile]


class Tree(BaseModel):
    """All the server owns in a catalog (FR-335)."""

    catalog_id: uuid.UUID
    slug: str
    name: str
    projects: list[TreeProject]


class HashesIn(BaseModel):
    """Contents a client has."""

    hashes: list[Sha] = Field(max_length=10_000)


class HashesOut(BaseModel):
    """Those the catalog lacks."""

    missing: list[str]


class BlobIn(BaseModel):
    """Bytes about to be sent for a push."""

    sha256: Sha
    size_bytes: int = Field(ge=0)


class PushFile(BaseModel):
    """A file of the version being made."""

    path: str = Field(min_length=1, max_length=700)
    sha256: Sha
    renamed_from: str | None = Field(default=None, max_length=700)


class PushIn(BaseModel):
    """A project's next version (FR-332)."""

    # Its id, or for a new project where it goes.
    project_id: uuid.UUID | None = None
    path: str | None = Field(default=None, min_length=1, max_length=500)
    # The version it started from; 0 for a new project.
    base: int = Field(ge=0)
    message: Message = Field(min_length=1)
    # Every file it has: one left out is deleted.
    files: list[PushFile] = Field(max_length=2000)


class PushOut(BaseModel):
    """Where the project is after a push."""

    project_id: uuid.UUID
    path: str
    version: int
    # False when nothing was different, and no version was made.
    created: bool
    changes: Changes


# --- purging ----------------------------------------------------------------------


class PurgeIn(BaseModel):
    """Which old versions to purge (FR-331). Without ``plan``, only a report."""

    before: dt.date | None = None
    keep_last: int | None = Field(default=None, ge=1, le=10_000)
    project_id: uuid.UUID | None = None
    # Scripts and documents too.
    all_files: bool = False
    plan: str | None = Field(default=None, max_length=64)


class PurgedProject(BaseModel):
    """The versions of one project that would go."""

    project_id: uuid.UUID
    path: str
    title: str
    versions: list[int]


class PurgeOut(BaseModel):
    """What a purge would do, or did."""

    plan: str
    done: bool
    versions: int
    files: int
    freed_bytes: int
    projects: list[PurgedProject]
