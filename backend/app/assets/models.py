"""Fonts and icons: the catalog's two asset trees (FR-103, FR-107)."""

import enum
import uuid
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models import BaseModel, pg_enum
from app.projects.models import FileOrigin


class AssetTree(enum.StrEnum):
    """Which tree a file belongs to."""

    FONTS = "fonts"
    ICONS = "icons"
    # Slicer presets, one tree per slicer family (FR-299).
    PROFILES = "profiles"


class CatalogAsset(BaseModel):
    """One stored file of the fonts or icons tree, by content hash.

    Fonts and SVGs, plus the files that describe them: a folder's
    ``README.md`` (icons) and ``LICENSE`` files (both). ``origin`` says
    whether the repository owns it or it was added on the server
    (FR-296); a sync never removes the latter (FR-297).
    """

    __tablename__ = "catalog_assets"
    __table_args__ = (
        Index(
            "catalog_asset_path_active",
            "catalog_id",
            "tree",
            "rel_path",
            unique=True,
            postgresql_where=text("active"),
        ),
        CheckConstraint("size_bytes >= 0", name="catalog_asset_size_non_negative"),
    )

    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id"), nullable=False
    )
    tree: Mapped[AssetTree] = mapped_column(
        pg_enum(AssetTree, "asset_tree"), nullable=False
    )
    # Relative to the tree's root: "social/instagram.svg".
    rel_path: Mapped[str] = mapped_column(String(700), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    origin: Mapped[FileOrigin] = mapped_column(
        pg_enum(FileOrigin, "file_origin"), nullable=False
    )
    # Read once when stored: a README's frontmatter, a LICENSE's name.
    meta: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    uploaded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )

    @property
    def name(self) -> str:
        """The last path segment."""
        return self.rel_path.rsplit("/", 1)[-1]

    @property
    def folder(self) -> str:
        """The folder it sits in, "" for the tree's root."""
        return self.rel_path.rpartition("/")[0]
