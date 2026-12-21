"""The inventory and the cost settings on the wire. Money is Decimal."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Any, Self

from pydantic import BaseModel, Field, model_validator

from app.inventory.models import DiffKind, InventorySection

Amount = Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=4)]
Factor = Annotated[Decimal, Field(gt=0, max_digits=9, decimal_places=3)]
Short = Annotated[str, Field(max_length=200)]


class CostSettingsIn(BaseModel):
    """The whole cost configuration (FR-129). Absent means unset."""

    currency: Annotated[str, Field(min_length=1, max_length=8)] = "$"
    filament_per_kg: Amount | None = None
    filament_per_kg_by_type: dict[
        Annotated[str, Field(min_length=1, max_length=40)], Amount
    ] = Field(default_factory=dict)
    failure_risk_low: Factor = Decimal("1.1")
    failure_risk_medium: Factor = Decimal("1.3")
    failure_risk_high: Factor = Decimal("1.7")
    printer_price: Amount | None = None
    maintenance_cost: Amount | None = None
    lifespan_hours: Amount | None = None
    power_watts: Amount | None = None
    electricity_per_kwh: Amount | None = None
    labor_per_hour: Amount | None = None
    shipping_cost: Amount | None = None
    markup_percent: Amount | None = None
    tax_percent: Amount | None = None


class CostSettingsOut(CostSettingsIn):
    """The cost settings, or the defaults while nothing is seeded."""

    seeded: bool


class FilamentColor(BaseModel):
    """A color stocked: a name, a hex value, or both (FR-114)."""

    name: Annotated[str, Field(max_length=120)] = ""
    hex: Annotated[str | None, Field(pattern=r"^#[0-9a-fA-F]{3,8}$")] = None

    @model_validator(mode="after")
    def _named_or_hex(self) -> Self:
        if not self.name.strip() and not self.hex:
            msg = "A color needs a name or a hex value."
            raise ValueError(msg)
        return self


class FilamentFields(BaseModel):
    """What a member edits on a filament."""

    name: Annotated[str, Field(min_length=1, max_length=200)]
    material: Annotated[str | None, Field(max_length=60)] = None
    brand: Annotated[str | None, Field(max_length=120)] = None
    price_per_kg: Amount | None = None
    notes: Annotated[str | None, Field(max_length=5000)] = None
    colors: list[FilamentColor] = Field(default_factory=list[FilamentColor])


class FilamentPatch(BaseModel):
    """A filament edit: only the fields sent change."""

    name: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    material: Annotated[str | None, Field(max_length=60)] = None
    brand: Annotated[str | None, Field(max_length=120)] = None
    price_per_kg: Amount | None = None
    notes: Annotated[str | None, Field(max_length=5000)] = None
    colors: list[FilamentColor] | None = None


class FilamentCreate(FilamentFields):
    """A new filament; the key defaults to the name, normalized (FR-127)."""

    key: Annotated[str | None, Field(max_length=120)] = None


class FilamentOut(FilamentFields):
    """A filament product."""

    id: uuid.UUID
    key: str


class PurchaseFields(BaseModel):
    """One purchase of a supply (FR-117)."""

    purchased_on: dt.date | None = None
    url: Annotated[str | None, Field(max_length=700)] = None
    notes: Annotated[str | None, Field(max_length=5000)] = None
    package_price: Amount | None = None
    package_quantity: Annotated[
        Decimal | None, Field(gt=0, max_digits=16, decimal_places=4)
    ] = None
    counts_toward_price: bool = True


class PurchaseOut(PurchaseFields):
    """A purchase on record."""

    id: uuid.UUID


class SupplyFields(BaseModel):
    """What a member edits on a supply."""

    name: Annotated[str, Field(min_length=1, max_length=200)]
    unit: Annotated[str, Field(min_length=1, max_length=60)] = "piece"
    category: Annotated[str | None, Field(max_length=120)] = None
    description: Annotated[str | None, Field(max_length=5000)] = None


class SupplyPatch(BaseModel):
    """A supply edit: only the fields sent change."""

    name: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    unit: Annotated[str, Field(min_length=1, max_length=60)] | None = None
    category: Annotated[str | None, Field(max_length=120)] = None
    description: Annotated[str | None, Field(max_length=5000)] = None


class SupplyCreate(SupplyFields):
    """A new supply, optionally with its first purchases."""

    key: Annotated[str | None, Field(max_length=120)] = None
    purchases: list[PurchaseFields] = Field(default_factory=list[PurchaseFields])


class SupplyOut(SupplyFields):
    """A supply with its derived unit price (FR-118)."""

    id: uuid.UUID
    key: str
    photo_hash: str | None
    # The name to commit it under in supply_images_dir: "<key>.webp".
    photo_filename: str | None
    unit_price: Decimal | None
    purchases: list[PurchaseOut]


class InventoryDiffOut(BaseModel):
    """One difference between catalog.yaml and the database (FR-291)."""

    id: uuid.UUID
    section: InventorySection
    item_key: str
    field: str
    kind: DiffKind
    file_value: Any
    web_value: Any
    kept: bool


class InventoryReview(BaseModel):
    """The differences, and whether there is a file to compare at all."""

    seeded: bool
    compared: bool
    differences: list[InventoryDiffOut]


class InventoryImported(BaseModel):
    """What an uploaded catalog.yaml did (FR-126)."""

    imported: bool
    differences: int
    warnings: list[str]
