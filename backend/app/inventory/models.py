"""The catalog's inventory and rates (FR-113 to FR-131, FR-291).

All of it belongs to the catalog, not to a user: every member prices
with the same spools, the same bag of rings and the same labor rate.
"""

import datetime as dt
import enum
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models import BaseModel, pg_enum


class CostSettings(BaseModel):
    """One per catalog (FR-129). Its existence means the inventory is seeded.

    Until the first import or the first edit on the web there is no row,
    and readers get the defaults. Once it exists a sync never overwrites
    the inventory again (FR-126); it only reports differences (FR-291).
    """

    __tablename__ = "cost_settings"
    __table_args__ = (
        Index(
            "cost_settings_one_per_catalog",
            "catalog_id",
            unique=True,
            postgresql_where=text("active"),
        ),
    )

    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id"), nullable=False
    )
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="$")
    filament_per_kg: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    # {"PETG": 27.99}: keys uppercased on write, values as strings.
    filament_per_kg_by_type: Mapped[dict[str, str]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    failure_risk_low: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("1.1")
    )
    failure_risk_medium: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("1.3")
    )
    failure_risk_high: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("1.7")
    )
    printer_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    maintenance_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    lifespan_hours: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    power_watts: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    electricity_per_kwh: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    labor_per_hour: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    shipping_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    markup_percent: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    tax_percent: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    # The last catalog.yaml read from the repository or uploaded: the base
    # the export keeps every other key and comment of (FR-292).
    source_yaml: Mapped[str | None] = mapped_column(Text)
    # What that file's inventory sections said, as snapshots, so every
    # edit on the web can recompute the differences without the checkout.
    source_inventory: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class Filament(BaseModel):
    """One filament product with the colors stocked (FR-113, FR-114)."""

    __tablename__ = "filaments"
    __table_args__ = (
        Index(
            "filament_catalog_key_active",
            "catalog_id",
            "key",
            unique=True,
            postgresql_where=text("active"),
        ),
    )

    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(120), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    material: Mapped[str | None] = mapped_column(String(60))
    brand: Mapped[str | None] = mapped_column(String(120))
    price_per_kg: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    notes: Mapped[str | None] = mapped_column(Text)
    # [{"name": "Jade White", "hex": "#ffffff"}]
    colors: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )


class Supply(BaseModel):
    """A consumable bought rather than printed (FR-116).

    There is no price column, and there must never be one: the unit price
    is derived from the purchases on every read (FR-118).
    """

    __tablename__ = "supplies"
    __table_args__ = (
        Index(
            "supply_catalog_key_active",
            "catalog_id",
            "key",
            unique=True,
            postgresql_where=text("active"),
        ),
    )

    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(120), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    unit: Mapped[str] = mapped_column(String(60), nullable=False, default="piece")
    category: Mapped[str | None] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    # The photo, content-addressed like every other stored file (FR-123).
    photo_hash: Mapped[str | None] = mapped_column(String(64))
    photo_storage_key: Mapped[str | None] = mapped_column(String(500))
    photo_media_type: Mapped[str | None] = mapped_column(String(40))


class SupplyPurchase(BaseModel):
    """One time a supply was bought (FR-117)."""

    __tablename__ = "supply_purchases"
    __table_args__ = (
        Index(
            "idx_supply_purchases_supply",
            "supply_id",
            postgresql_where=text("active"),
        ),
        CheckConstraint(
            "package_quantity IS NULL OR package_quantity > 0",
            name="purchase_quantity_positive",
        ),
    )

    supply_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("supplies.id"), nullable=False
    )
    purchased_on: Mapped[dt.date | None] = mapped_column(Date)
    url: Mapped[str | None] = mapped_column(String(700))
    notes: Mapped[str | None] = mapped_column(Text)
    package_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    package_quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    counts_toward_price: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )


class InventorySection(enum.StrEnum):
    """The three sections of ``catalog.yaml`` the database owns."""

    COST = "cost"
    FILAMENTS = "filaments"
    SUPPLIES = "supplies"


class DiffKind(enum.StrEnum):
    """How the file and the database disagree (FR-291)."""

    ONLY_IN_FILE = "only_in_file"
    ONLY_IN_WEB = "only_in_web"
    CHANGED = "changed"


class InventoryDiff(BaseModel):
    """One difference between ``catalog.yaml`` and the database (FR-291).

    Recomputed by every sync and every uploaded ``catalog.yaml``; never
    applied on its own. ``kept`` records a member's choice of the web's
    value, and the row stays listed until the two agree.
    """

    __tablename__ = "inventory_diffs"
    __table_args__ = (Index("idx_inventory_diffs_catalog", "catalog_id"),)

    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id"), nullable=False
    )
    section: Mapped[InventorySection] = mapped_column(
        pg_enum(InventorySection, "inventory_section"), nullable=False
    )
    # The filament or supply key; "" for the cost section.
    item_key: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    # The field that differs; "" when the whole item is on one side only.
    field: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    kind: Mapped[DiffKind] = mapped_column(
        pg_enum(DiffKind, "inventory_diff_kind"), nullable=False
    )
    file_value: Mapped[Any] = mapped_column(JSONB)
    web_value: Mapped[Any] = mapped_column(JSONB)
    kept: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
