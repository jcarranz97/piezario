"""Request and response shapes for sources, syncs and the sync review."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.sources.models import ImportPart, SyncChangeKind, SyncStatus


class RepoIn(BaseModel):
    """A repository to read."""

    repo_url: str = Field(max_length=500)
    branch: str = Field(default="main", min_length=1, max_length=200)
    subdirectory: str | None = Field(default=None, max_length=500)
    # Write-only. Omitted or null keeps the stored token; "" removes it.
    token: str | None = Field(default=None, max_length=400)

    @field_validator("branch")
    @classmethod
    def _branch(cls, value: str) -> str:
        value = value.strip()
        if value.startswith("-") or any(c.isspace() for c in value) or ".." in value:
            msg = "Not a valid branch name."
            raise ValueError(msg)
        return value

    @field_validator("subdirectory")
    @classmethod
    def _subdirectory(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().strip("/")
        if not value:
            return None
        if value.startswith("~") or ".." in value.split("/"):
            msg = "A folder inside the repository, like 'catalog'."
            raise ValueError(msg)
        return value


class ImportFrom(RepoIn):
    """A repository to copy once into a hosted catalog, or some of it (FR-324)."""

    parts: list[ImportPart] = Field(default_factory=lambda: list(ImportPart))

    @field_validator("parts")
    @classmethod
    def _parts(cls, value: list[ImportPart]) -> list[ImportPart]:
        if not value:
            msg = "Choose something to copy."
            raise ValueError(msg)
        # Its projects were told apart by those folders, and so must be the
        # files uploaded to them later.
        if ImportPart.PROJECTS in value:
            value = [*value, ImportPart.SETTINGS]
        return [p for p in ImportPart if p in value]


class SourceSave(RepoIn):
    """Link or update the repository. Owner (FR-039, FR-204)."""

    token_expires_at: dt.date | None = None
    sync_interval_minutes: int | None = Field(default=None, ge=15, le=10080)


class SourceOut(BaseModel):
    """The linked repository. Never carries the token (FR-205)."""

    catalog_id: uuid.UUID
    repo_url: str
    repo_full_name: str
    branch: str
    subdirectory: str | None
    has_token: bool
    token_expires_at: dt.date | None
    sync_interval_minutes: int | None
    last_commit_sha: str | None
    last_synced_at: dt.datetime | None
    last_status: SyncStatus
    last_error: str | None


class SyncStarted(BaseModel):
    """A sync was queued."""

    sync_id: uuid.UUID
    status: SyncStatus


class SyncOut(BaseModel):
    """One sync run."""

    id: uuid.UUID
    status: SyncStatus
    trigger: str
    commit_sha: str | None
    started_at: dt.datetime
    finished_at: dt.datetime | None
    stats: dict[str, int]
    warnings: list[dict[str, Any]]
    error: str | None
    error_code: str | None


class ImportOut(BaseModel):
    """The one copy a hosted catalog was filled with (FR-324)."""

    repo_url: str
    repo_full_name: str
    branch: str
    subdirectory: str | None
    has_token: bool
    parts: list[ImportPart]
    run: SyncOut


class SyncChangeOut(BaseModel):
    """One line of the sync review."""

    id: uuid.UUID
    kind: SyncChangeKind
    project_id: uuid.UUID | None
    candidate_project_id: uuid.UUID | None
    previous_path: str | None
    new_path: str | None
    match_confidence: Decimal | None
    resolved_at: dt.datetime | None


class SyncReviewOut(BaseModel):
    """What the last sync changed, and what awaits a decision (FR-223)."""

    sync: SyncOut | None
    awaiting_review: list[SyncChangeOut]
    changes: list[SyncChangeOut]
