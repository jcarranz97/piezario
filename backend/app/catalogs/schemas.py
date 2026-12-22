"""Request and response bodies for catalogs and members."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.audit_log.models import ActionChannel
from app.catalogs.models import MemberRole, SourceType
from app.handles import normalize_handle
from app.sources.schemas import ImportFrom


def _folder_names(values: list[str]) -> list[str]:
    cleaned = [v.strip() for v in values if v.strip()]
    for v in cleaned:
        if "/" in v or v in {".", ".."}:
            msg = f"{v!r} is not a folder name."
            raise ValueError(msg)
    return list(dict.fromkeys(cleaned))


Slug = Annotated[str, AfterValidator(normalize_handle)]
Name = Annotated[str, Field(min_length=1, max_length=200)]
FolderNames = Annotated[list[str], AfterValidator(_folder_names)]


class CatalogCreate(BaseModel):
    """FR-021."""

    slug: Slug
    name: Name
    description: str | None = None
    source_type: SourceType
    # Fill a hosted catalog from a repository, this once (FR-324).
    import_from: ImportFrom | None = None

    @model_validator(mode="after")
    def _import_needs_hosted(self) -> "CatalogCreate":
        if self.import_from and self.source_type is not SourceType.HOSTED:
            msg = "Only a hosted catalog can start from a copy."
            raise ValueError(msg)
        return self


class CatalogUpdate(BaseModel):
    """What any member may change. The slug and source type are fixed."""

    name: Name | None = None
    description: str | None = None
    exclude: FolderNames | None = None
    output_dirs: FolderNames | None = None


class CatalogOut(BaseModel):
    """A catalog as one of its members sees it."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    slug: str
    name: str
    description: str | None
    source_type: SourceType
    exclude: list[str]
    output_dirs: list[str]
    project_count: int
    file_count: int
    total_bytes: int
    created_at: datetime
    my_role: MemberRole
    member_count: int


class MemberOut(BaseModel):
    """One member of a catalog."""

    user_id: uuid.UUID
    username: str
    display_name: str | None
    role: MemberRole
    since: datetime


class MemberCandidate(BaseModel):
    """Someone an owner could add. No email: owners need only the name."""

    user_id: uuid.UUID
    username: str
    display_name: str | None


class MemberAdd(BaseModel):
    """FR-027: add an existing user by username."""

    username: str
    role: MemberRole = MemberRole.EDITOR


class MemberRoleChange(BaseModel):
    """Make someone an owner, or an editor."""

    role: MemberRole


class AuditEntryOut(BaseModel):
    """One line of a catalog's history."""

    id: uuid.UUID
    actor: str | None
    channel: ActionChannel
    action: str
    target_type: str
    details: dict[str, object]
    created_at: datetime
