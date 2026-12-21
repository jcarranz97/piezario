"""Request and response bodies for catalogs and members."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.audit_log.models import ActionChannel
from app.catalogs.constants import SLUG_RE
from app.catalogs.models import MemberRole, SourceType


def _slug(value: str) -> str:
    value = value.strip().lower()
    if not SLUG_RE.match(value):
        msg = "1 to 80 characters: lowercase letters, digits and '-', not at the ends."
        raise ValueError(msg)
    return value


def _folder_names(values: list[str]) -> list[str]:
    cleaned = [v.strip() for v in values if v.strip()]
    for v in cleaned:
        if "/" in v or v in {".", ".."}:
            msg = f"{v!r} is not a folder name."
            raise ValueError(msg)
    return list(dict.fromkeys(cleaned))


Slug = Annotated[str, AfterValidator(_slug)]
Name = Annotated[str, Field(min_length=1, max_length=200)]
FolderNames = Annotated[list[str], AfterValidator(_folder_names)]


class CatalogCreate(BaseModel):
    """FR-021."""

    slug: Slug
    name: Name
    description: str | None = None
    source_type: SourceType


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
