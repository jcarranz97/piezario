"""Catalogs and who belongs to them (FR-021 to FR-028)."""

import enum
import uuid

from sqlalchemy import (
    BigInteger,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models import BaseModel

DEFAULT_EXCLUDE = ["node_modules", "__pycache__", "venv", "build", "dist"]
DEFAULT_OUTPUT_DIRS = ["out", "output"]


def _enum(cls: type[enum.Enum], name: str) -> Enum:
    return Enum(cls, name=name, values_callable=lambda e: [m.value for m in e])


class SourceType(enum.StrEnum):
    """Where a catalog's text comes from (FR-023)."""

    GITHUB = "github"
    HOSTED = "hosted"


class MemberRole(enum.StrEnum):
    """Owners manage members and may delete; editors do everything else."""

    OWNER = "owner"
    EDITOR = "editor"


class Catalog(BaseModel):
    """The unit of membership, inventory and pricing."""

    __tablename__ = "catalogs"
    __table_args__ = (
        # FR-022: unique among live catalogs, so a deleted one frees its slug.
        Index(
            "catalog_slug_active",
            "slug",
            unique=True,
            postgresql_where=text("active"),
        ),
    )

    slug: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    source_type: Mapped[SourceType] = mapped_column(
        _enum(SourceType, "catalog_source_type"), nullable=False
    )
    exclude: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=lambda: list(DEFAULT_EXCLUDE)
    )
    output_dirs: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=lambda: list(DEFAULT_OUTPUT_DIRS)
    )
    project_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    file_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class CatalogMember(BaseModel):
    """One user's role in one catalog. Owners live here too (FR-027)."""

    __tablename__ = "catalog_members"
    __table_args__ = (
        Index(
            "catalog_member_unique_active",
            "catalog_id",
            "user_id",
            unique=True,
            postgresql_where=text("active"),
        ),
        Index(
            "idx_catalog_members_user",
            "user_id",
            postgresql_where=text("active"),
        ),
    )

    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    role: Mapped[MemberRole] = mapped_column(
        _enum(MemberRole, "member_role"), nullable=False
    )
    added_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
