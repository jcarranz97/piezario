"""The cost card on the wire (FR-143, FR-144). Money is Decimal."""

import uuid
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field


class FilamentOption(BaseModel):
    """A filament the card can price at: one whose material the project uses."""

    key: str
    name: str
    material: str | None
    price_per_kg: Decimal | None


class MaterialRow(BaseModel):
    """One filament slot of one file, priced at its own rate (FR-132)."""

    type: str | None
    grams: Decimal
    rate: Decimal
    cost: Decimal
    color: str | None


class FileRow(BaseModel):
    """One sliced file's share of its group, per unit."""

    file_id: uuid.UUID
    rel_path: str
    grams: Decimal | None
    seconds: Decimal | None
    filament: Decimal | None
    machine: Decimal | None
    per_material: bool
    materials: list[MaterialRow]


class Rows(BaseModel):
    """The card's rows; null hides one (FR-144)."""

    components: Decimal | None
    filament: Decimal | None
    machine: Decimal | None
    supplies: Decimal | None
    packaging: Decimal | None
    shipping: Decimal | None
    labor: Decimal | None


class CostGroup(BaseModel):
    """The Estimate or one batch (FR-136)."""

    name: str
    is_estimate: bool
    file_count: int
    files: list[FileRow]
    rows: Rows
    own_landed: Decimal
    landed: Decimal
    markup_percent: Decimal | None
    profit: Decimal | None
    components_profit: Decimal
    discount_percent: Decimal | None
    discount: Decimal
    total: Decimal
    tax_percent: Decimal | None
    tax: Decimal | None
    price: Decimal
    effective_markup_percent: Decimal | None


class SupplyRow(BaseModel):
    """A supply or packaging line, for the expanded rows (FR-143)."""

    kind: Literal["supply", "packaging"]
    key: str
    name: str | None
    unit: str | None
    quantity: Decimal
    unit_price: Decimal | None
    line_total: Decimal | None


class ComponentRow(BaseModel):
    """One kit component line, priced at its own settings (FR-095, FR-143)."""

    reference: str  # as the README wrote it
    project_id: uuid.UUID | None  # None: it names no project (FR-099)
    path: str | None
    title: str | None
    cover_file_id: uuid.UUID | None
    quantity: int
    include: list[str]
    group: str | None  # which of its groups priced it
    file_count: int
    unit_cost: Decimal
    unit_profit: Decimal
    line_cost: Decimal
    line_profit: Decimal
    # missing, cycle, depth, limit, no-print, unsaved, unpriceable, below-cost (FR-100)
    issue: str | None


class MachineRateOut(BaseModel):
    """How the machine rate was built (FR-133)."""

    depreciation: Decimal
    electricity: Decimal
    risk: Decimal
    per_hour: Decimal


class CostRates(BaseModel):
    """The rates behind the numbers, so each row can explain itself."""

    risk_level: str
    risk_factor: Decimal
    machine: MachineRateOut | None
    labor_per_hour: Decimal
    labor_minutes: Decimal | None
    labor_basis: str
    yield_units: int
    filament_per_kg: Decimal | None
    filament_per_kg_by_type: dict[str, Decimal]


class PricingSource(BaseModel):
    """Where the markup and discount come from."""

    markup: Literal["web", "readme", "catalog", "none"]
    discount: Literal["web", "readme", "none"]
    # The README's own values, when the web overrides them.
    readme_markup_percent: Decimal | None
    readme_discount_percent: Decimal | None
    editable_readme: bool


class UnsavedSlice(BaseModel):
    """A slice from the Lab a price is guessed from until one is saved."""

    slice_id: uuid.UUID
    name: str
    file_kind: Literal["project", "run"]
    file_id: uuid.UUID | None


class CostCard(BaseModel):
    """Everything the card shows."""

    currency: str
    filament_key: str | None
    filament_options: list[FilamentOption]
    groups: list[CostGroup]
    lines: list[SupplyRow]
    components: list[ComponentRow]
    unresolved_supplies: list[str]
    rates: CostRates
    pricing: PricingSource
    notes: list[str]
    unsaved: UnsavedSlice | None = None
    # The change it prices: a new one, after setting a price.
    change: int | None = None


Percent = Annotated[Decimal, Field(ge=0, le=100_000, max_digits=12, decimal_places=4)]


class PricingIn(BaseModel):
    """Exactly one of the three, or a confirmed kit raise (FR-142)."""

    markup_percent: Percent | None = None
    discount_percent: (
        Annotated[Decimal, Field(ge=0, le=100, max_digits=9, decimal_places=4)] | None
    ) = None
    target_price: (
        Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=4)] | None
    ) = None
    # Which group the target is for; the Estimate by default.
    group: str | None = None
    confirm: bool = False
    # Clear the web's markup and discount and use the README's again.
    reset: bool = False
    # The filament the card shows: the target is solved at its price, and
    # the card that comes back is priced with it. "-" is the rate table.
    filament_key: str | None = Field(default=None, max_length=120)


class SupplyUse(BaseModel):
    """A project that uses a supply (FR-122)."""

    project_id: uuid.UUID
    path: str
    title: str
    kind: Literal["supply", "packaging"]
    quantity: Decimal


class PricingDifference(BaseModel):
    """A project priced on the web differently from its README."""

    project_id: uuid.UUID
    path: str
    title: str
    field: Literal["markup_percent", "discount_percent"]
    readme_value: Decimal | None
    web_value: Decimal | None
