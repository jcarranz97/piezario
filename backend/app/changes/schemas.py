"""Changes and releases as the API speaks of them."""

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


class Differences(BaseModel):
    """What a change did to the one before it."""

    added: list[str] = []
    changed: list[str] = []
    renamed: list[Renamed] = []
    removed: list[str] = []


class ChangeOut(BaseModel):
    """One change, as the history lists it."""

    number: int
    path: str
    # What made it, to put into words when it has no description.
    event: str
    message: str
    author: str | None
    channel: str
    restored_from: int | None
    # The releases it is, the latest first; usually none or one.
    releases: list[int]
    kept: bool
    purged_at: dt.datetime | None
    created_at: dt.datetime
    files: int
    size_bytes: int
    differences: Differences


class ReleaseOut(BaseModel):
    """A change everybody uses, or used."""

    number: int
    change: int
    notes: str
    author: str | None
    channel: str
    created_at: dt.datetime


class ChangePage(BaseModel):
    """A project's history, the latest first."""

    items: list[ChangeOut]
    total: int
    head: int
    released_change: int | None
    release: int | None


class ChangeFileOut(BaseModel):
    """A file of a change."""

    path: str
    kind: FileKind
    is_output: bool
    size_bytes: int
    sha256: str
    renamed_from: str | None
    # Its bytes were deleted to free space.
    purged: bool


class ChangeDetail(ChangeOut):
    """A change and all its files."""

    listing: list[ChangeFileOut]


class FileDifference(BaseModel):
    """How one file differs between two changes."""

    path: str
    status: Literal["added", "changed", "renamed", "removed"]
    from_path: str | None = None
    # A unified diff, for text whose bytes are still there.
    diff: str | None = None
    # Why there is none: not text, too long, or purged.
    reason: Literal["binary", "large", "purged"] | None = None


class Comparison(BaseModel):
    """What is different from one change to another."""

    from_change: int
    to_change: int
    files: list[FileDifference]


class ChangeEdit(BaseModel):
    """What can be said of a change afterwards (FR-330)."""

    message: Message | None = None
    kept: bool | None = None


class RestoreIn(BaseModel):
    """Which files to bring back; none named means all of it."""

    paths: list[str] | None = Field(default=None, min_length=1, max_length=2000)


class Opened(BaseModel):
    """The project as a change had it, to be used by its id."""

    project_id: uuid.UUID
    change: int


# --- releasing --------------------------------------------------------------------


class ReleaseItem(BaseModel):
    """A project to release, and at which change; its latest if none."""

    project_id: uuid.UUID
    change: int | None = Field(default=None, ge=1)


class ReleaseIn(BaseModel):
    """One project or several, all or none (FR-342)."""

    projects: list[ReleaseItem] = Field(min_length=1, max_length=200)
    notes: Message = ""


class Released(BaseModel):
    """A project after its release."""

    project_id: uuid.UUID
    path: str
    release: int
    change: int


class Neighbour(BaseModel):
    """A project the released one reads from, with something unreleased."""

    project_id: uuid.UUID
    path: str
    head: int
    released_change: int | None


class ReleasesOut(BaseModel):
    """What was released."""

    released: list[Released]


class ReleasePreview(BaseModel):
    """What a release would bring to everybody."""

    release: int
    change: int
    # Every change since the one released, the latest first.
    changes: list[ChangeOut]
    # Whatever the project's generator reads next door and is not out yet.
    unreleased_neighbours: list[Neighbour]


# --- pushing ----------------------------------------------------------------------


class TreeFile(BaseModel):
    """A file as a clone needs to know it."""

    path: str
    sha256: str
    size_bytes: int
    kind: FileKind


class TreeProject(BaseModel):
    """A project, where it is, and its files at one of its changes."""

    id: uuid.UUID
    path: str
    title: str
    archived: bool
    # Its latest change, and the one everybody uses, with its release.
    head: int
    released_change: int | None
    release: int | None
    # Of what is released, or of the latest change if that was asked for or
    # nothing is released; which one it is.
    change: int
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
    """A file of the change being made."""

    path: str = Field(min_length=1, max_length=700)
    sha256: Sha
    renamed_from: str | None = Field(default=None, max_length=700)


class PushIn(BaseModel):
    """A project's next change (FR-332)."""

    # Its id, or for a new project where it goes.
    project_id: uuid.UUID | None = None
    path: str | None = Field(default=None, min_length=1, max_length=500)
    # The change it started from; 0 for a new project.
    base: int = Field(ge=0)
    message: Message = Field(min_length=1)
    # Make it the one everybody uses, at once.
    release: bool = False
    # Every file it has: one left out is deleted.
    files: list[PushFile] = Field(max_length=2000)


class PushOut(BaseModel):
    """Where the project is after a push."""

    project_id: uuid.UUID
    path: str
    change: int
    # Its release, when the push was one too.
    release: int | None = None
    # False when nothing was different, and no change was made.
    created: bool
    differences: Differences


# --- purging ----------------------------------------------------------------------


class PurgeIn(BaseModel):
    """Which old changes to purge (FR-331). Without ``plan``, only a report."""

    before: dt.date | None = None
    keep_last: int | None = Field(default=None, ge=1, le=10_000)
    project_id: uuid.UUID | None = None
    # Scripts and documents too.
    all_files: bool = False
    plan: str | None = Field(default=None, max_length=64)


class PurgedProject(BaseModel):
    """The changes of one project that would go."""

    project_id: uuid.UUID
    path: str
    title: str
    changes: list[int]


class PurgeOut(BaseModel):
    """What a purge would do, or did."""

    plan: str
    done: bool
    changes: int
    files: int
    freed_bytes: int
    projects: list[PurgedProject]
