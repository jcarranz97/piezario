"""Projects, their files and their superseded paths."""

import datetime as dt
import enum
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ColumnElement,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.imports.kinds import FileKind
from app.models import BaseModel, pg_enum, utcnow


class FileOrigin(enum.StrEnum):
    """Where a stored file came from."""

    UPLOAD = "upload"
    GITHUB = "github"
    GENERATED = "generated"


class Project(BaseModel):
    """One folder the invariant calls a project. Identity is the id."""

    __tablename__ = "projects"
    __table_args__ = (
        Index(
            "project_catalog_path_active",
            "catalog_id",
            "path",
            unique=True,
            postgresql_where=text("active AND copy_of IS NULL"),
        ),
        # One working copy of each change.
        Index("project_copy_of_change", "copy_of", "copy_change", unique=True),
        Index("idx_projects_catalog", "catalog_id", postgresql_where=text("active")),
        Index("idx_projects_tags", "tags", postgresql_using="gin"),
        Index("idx_projects_capabilities", "capabilities", postgresql_using="gin"),
        CheckConstraint("yield_units >= 1", name="project_yield_positive"),
        CheckConstraint(
            "(markup_percent IS NULL OR markup_percent >= 0) AND "
            "(discount_percent IS NULL OR discount_percent >= 0)",
            name="project_percentages_non_negative",
        ),
    )

    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id"), nullable=False
    )
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    has_readme: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Created on the server in a GitHub-backed catalog, with no folder in
    # the repository yet (FR-293). A sync never removes it, and adopts it
    # when that folder appears (FR-295).
    server_only: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Put away by a member: out of the grid and the Lab's picker, and
    # otherwise as it was (FR-325). A sync leaves it alone.
    archived_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    capabilities: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list
    )
    status: Mapped[str | None] = mapped_column(String(60))
    declared_date: Mapped[dt.date | None] = mapped_column(Date)
    materials: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list
    )
    printers: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list
    )
    profiles: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list
    )
    source_url: Mapped[str | None] = mapped_column(String(500))
    license: Mapped[str | None] = mapped_column(String(120))
    cover_file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("project_files.id", use_alter=True, name="projects_cover_file_fk"),
    )

    failure_risk: Mapped[str | None] = mapped_column(String(10))
    labor_minutes: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    labor_basis: Mapped[str] = mapped_column(String(10), nullable=False, default="part")
    shipping_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    markup_percent: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    discount_percent: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    yield_units: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    preferred_filament_key: Mapped[str | None] = mapped_column(String(120))
    # A price set on the web for a project whose README the repository
    # owns: {"markup_percent": "143.61", "discount_percent": null}. A key
    # present wins over the README's value, null included, and a sync
    # never touches it; a sync drops a key once the README says the same.
    web_pricing: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    customize: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # The form, as the script's click command describes it (FR-272),
    # read in the sandbox whenever the script, its inputs, its runtime or
    # the customize: block change; customize_rev is what it was read at.
    customize_schema: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    customize_error: Mapped[str | None] = mapped_column(Text)
    customize_rev: Mapped[str | None] = mapped_column(String(64))
    customize_checked_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    # Values a member saved as the form's starting point, in the shape a
    # run stores its params; who saved them, and when.
    customize_defaults: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    customize_defaults_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    customize_defaults_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    # A member can switch it off without touching the README (FR-280).
    customize_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    extra_frontmatter: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    # sha256 over the README and every imported file's path and hash: a
    # sync compares it to tell "updated" from "unchanged".
    tree_hash: Mapped[str | None] = mapped_column(String(64))
    import_warnings: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list
    )
    # Its latest change; null while a repository owns its text, whose
    # history git keeps (FR-326).
    head: Mapped[int | None] = mapped_column(Integer)
    # The change its files are, and that one's release. Null in a project
    # with changes and no release yet: then it has no files of its own.
    released_change: Mapped[int | None] = mapped_column(Integer)
    release: Mapped[int | None] = mapped_column(Integer)
    # A working copy: another project as one of its changes had it, made
    # when somebody opens that change. Never listed, never edited.
    copy_of: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id")
    )
    copy_change: Mapped[int | None] = mapped_column(Integer)
    copy_used_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    content_updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    @property
    def origin_id(self) -> uuid.UUID:
        """The project itself, for a working copy of it too."""
        return self.copy_of or self.id

    @property
    def shown_change(self) -> int | None:
        """The change whose files these are."""
        return self.copy_change if self.copy_of else self.released_change

    @classmethod
    def listed(cls) -> ColumnElement[bool]:
        """Live projects, working copies left out.

        Whatever looks for projects starts from this: a copy has the same
        path and catalog as the project it is of.
        """
        return cls.active & cls.copy_of.is_(None)

    @classmethod
    def published(cls) -> ColumnElement[bool]:
        """With something for everybody: released, or a repository's."""
        return cls.head.is_(None) | cls.released_change.is_not(None)

    @property
    def categories(self) -> list[str]:
        """Ancestor folder names (FR-063)."""
        return self.path.split("/")[:-1]


class ProjectFile(BaseModel):
    """One stored file of a project, by content hash (FR-084)."""

    __tablename__ = "project_files"
    __table_args__ = (
        Index(
            "project_file_path_active",
            "project_id",
            "rel_path",
            unique=True,
            postgresql_where=text("active AND origin <> 'generated'"),
        ),
        Index(
            "idx_project_files_project", "project_id", postgresql_where=text("active")
        ),
        Index("idx_project_files_hash", "content_hash"),
        CheckConstraint("size_bytes >= 0", name="project_file_size_non_negative"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    rel_path: Mapped[str] = mapped_column(String(700), nullable=False)
    kind: Mapped[FileKind] = mapped_column(
        pg_enum(FileKind, "file_kind"), nullable=False
    )
    is_output: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_derived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    origin: Mapped[FileOrigin] = mapped_column(
        pg_enum(FileOrigin, "file_origin"), nullable=False
    )
    uploaded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )

    @property
    def name(self) -> str:
        """The last path segment."""
        return self.rel_path.rsplit("/", 1)[-1]


class ProjectPathHistory(Base):
    """A path a project used to have, so old URLs redirect (FR-062)."""

    __tablename__ = "project_path_history"
    __table_args__ = (Index("idx_project_path_history_lookup", "catalog_id", "path"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id"), nullable=False
    )
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ProjectComponent(Base):
    """One ``components:`` line of a kit, bound to a project (FR-095, FR-098).

    The README names a component by path; the binding is made when the
    README is read and then kept, so renaming or moving the component
    does not break the kit. A line whose path matches nothing keeps a
    null ``component_project_id`` and renders as an explained
    placeholder (FR-099). Rows are derived from the README and rebuilt
    whenever it is read, so they are deleted rather than deactivated.
    """

    __tablename__ = "project_components"
    __table_args__ = (
        CheckConstraint("quantity >= 1", name="component_quantity_positive"),
        CheckConstraint(
            "parent_project_id <> component_project_id", name="component_not_self"
        ),
        Index(
            "project_component_unique_reference",
            "parent_project_id",
            "reference",
            unique=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    parent_project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False, index=True
    )
    # The path (or id) exactly as the README wrote it, trimmed.
    reference: Mapped[str] = mapped_column(String(500), nullable=False)
    component_project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), index=True
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    # Subset of supplies/labor/packaging/shipping. Empty means print-only
    # and is never replaced by the default (FR-096).
    include_parts: Mapped[list[str]] = mapped_column(ARRAY(String(20)), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ProjectListing(BaseModel):
    """A place a project is sold, and the link to it there."""

    __tablename__ = "project_listings"
    __table_args__ = (
        Index(
            "idx_project_listings_project",
            "project_id",
            postgresql_where=text("active"),
        ),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    place: Mapped[str] = mapped_column(String(60), nullable=False)
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
