"""The pricing engine (FR-132 to FR-146). Pure: no queries, no I/O.

It takes the project's facts and the catalog's rates, already resolved,
and returns numbers. Every intermediate stays a full-precision Decimal;
rounding happens at the presentation edge only, or a plate of 52
keycaps accumulates visible error.

The formula, carried over from the desktop app::

    landed   = (filament + machine) / yield
             + supplies + packaging + shipping
             + labor / (yield if labor_basis = plate else 1)
             + what the components cost
    profit   = own landed x markup + the components' own profits
    discount = (landed + profit) x discount       (out of the margin)
    total    = landed + profit - discount         (price before tax)
    price    = total + total x tax                (tax once, on the whole)
"""

from dataclasses import dataclass, field
from decimal import Decimal

ZERO = Decimal(0)
HUNDRED = Decimal(100)
DEFAULT_LABOR_RATE = Decimal(20)  # FR-131
ESTIMATE = "Estimate"


# --------------------------------------------------------------------------
# Inputs.
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Rates:
    """The catalog's half (FR-129)."""

    currency: str = "$"
    filament_per_kg: Decimal | None = None
    filament_per_kg_by_type: dict[str, Decimal] = field(
        default_factory=dict[str, Decimal]
    )
    risk: dict[str, Decimal] = field(
        default_factory=lambda: {
            "low": Decimal("1.1"),
            "medium": Decimal("1.3"),
            "high": Decimal("1.7"),
        }
    )
    printer_price: Decimal | None = None
    maintenance_cost: Decimal | None = None
    lifespan_hours: Decimal | None = None
    power_watts: Decimal | None = None
    electricity_per_kwh: Decimal | None = None
    labor_per_hour: Decimal | None = None
    shipping_cost: Decimal | None = None
    markup_percent: Decimal | None = None
    tax_percent: Decimal | None = None


@dataclass(frozen=True)
class SliceMaterial:
    """One filament slot of a sliced plate."""

    type: str | None
    grams: Decimal | None
    color: str | None = None  # "#F5C542", as the slicer recorded it
    # The inventory filament it is printed with, and what that one costs;
    # None leaves it to the project's filament and the rate table.
    filament_id: str | None = None
    per_kg: Decimal | None = None


@dataclass(frozen=True)
class PrintFile:
    """A sliced ``.3mf`` inside an output folder (FR-089)."""

    file_id: str
    rel_path: str
    # None for files directly in the output folder: the Estimate (FR-136).
    batch: str | None
    grams: Decimal | None
    seconds: int | None
    materials: tuple[SliceMaterial, ...] = ()
    # Made in the Lab and not saved: ``file_id`` is the slice's.
    unsaved: bool = False


@dataclass(frozen=True)
class Line:
    """A supply or packaging line, joined to the catalog's supply."""

    key: str
    quantity: Decimal
    name: str | None = None  # None: no such supply in the catalog
    unit: str | None = None
    unit_price: Decimal | None = None  # None: no qualifying purchase (FR-119)


@dataclass(frozen=True)
class Components:
    """What a kit's components add, already priced (kits fill this in)."""

    cost: Decimal = ZERO
    profit: Decimal = ZERO


@dataclass(frozen=True)
class Project:
    """The project's half."""

    files: tuple[PrintFile, ...] = ()
    supplies: tuple[Line, ...] = ()
    packaging: tuple[Line, ...] = ()
    failure_risk: str | None = None
    labor_minutes: Decimal | None = None
    labor_basis: str = "part"
    yield_units: int = 1
    shipping_cost: Decimal | None = None  # the project's override (FR-141)
    markup_percent: Decimal | None = None  # the project's override
    discount_percent: Decimal | None = None
    # The chosen filament's own price per kg (FR-115); None prices each
    # material by the rate table.
    filament_per_kg: Decimal | None = None
    components: Components = field(default_factory=Components)
    has_components: bool = False


# --------------------------------------------------------------------------
# Outputs.
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class MaterialCost:
    """One slot of one file, priced."""

    type: str | None
    grams: Decimal
    rate: Decimal
    cost: Decimal  # per unit, risk applied
    color: str | None = None


@dataclass(frozen=True)
class FileCost:
    """One file's share of its group, per unit (already divided by yield)."""

    file_id: str
    rel_path: str
    grams: Decimal | None
    seconds: Decimal | None
    filament: Decimal | None
    machine: Decimal | None
    materials: tuple[MaterialCost, ...]
    per_material: bool


@dataclass(frozen=True)
class Group:
    """One costed group: the Estimate or a named batch (FR-136)."""

    name: str
    is_estimate: bool
    files: tuple[FileCost, ...]
    filament: Decimal | None
    machine: Decimal | None
    supplies: Decimal | None
    packaging: Decimal | None
    shipping: Decimal | None
    labor: Decimal | None
    components: Decimal | None
    own_landed: Decimal
    landed: Decimal
    markup_percent: Decimal | None
    components_profit: Decimal
    profit: Decimal | None
    discount_percent: Decimal | None
    discount: Decimal
    total: Decimal
    tax_percent: Decimal | None
    tax: Decimal | None
    price: Decimal
    effective_markup_percent: Decimal | None


@dataclass(frozen=True)
class MachineRate:
    """The hourly machine rate and its parts (FR-133)."""

    depreciation: Decimal
    electricity: Decimal
    risk: Decimal
    per_hour: Decimal  # risk applied


@dataclass(frozen=True)
class Cost:
    """The whole card."""

    groups: tuple[Group, ...]
    risk_level: str
    risk_factor: Decimal
    machine: MachineRate | None
    labor_per_hour: Decimal
    unresolved: tuple[str, ...]


# --------------------------------------------------------------------------
# The arithmetic.
# --------------------------------------------------------------------------


def machine_rate(rates: Rates, risk: Decimal) -> MachineRate | None:
    """Depreciation plus power, times the risk factor (FR-133, FR-134).

    None when neither half is configured.
    """
    depreciation = ZERO
    electricity = ZERO
    configured = False
    if rates.printer_price is not None and rates.lifespan_hours:
        depreciation = (
            rates.printer_price + (rates.maintenance_cost or ZERO)
        ) / rates.lifespan_hours
        configured = True
    if rates.power_watts is not None and rates.electricity_per_kwh is not None:
        electricity = rates.power_watts / 1000 * rates.electricity_per_kwh
        configured = True
    if not configured:
        return None
    return MachineRate(
        depreciation, electricity, risk, (depreciation + electricity) * risk
    )


def rate_for(material: str | None, rates: Rates, own: Decimal | None) -> Decimal | None:
    """The filament's own price, else its material's, else the default (FR-115)."""
    if own is not None:
        return own
    if material:
        specific = rates.filament_per_kg_by_type.get(material.strip().upper())
        if specific is not None:
            return specific
    return rates.filament_per_kg


def _file_cost(  # noqa: PLR0913, PLR0917 — the file and every rate it needs
    f: PrintFile,
    rates: Rates,
    own: Decimal | None,
    risk: Decimal,
    machine: MachineRate | None,
    units: Decimal,
) -> FileCost | None:
    materials: list[MaterialCost] = []
    filament: Decimal | None = None
    # Each material at its own rate when the slicer broke the weight down:
    # 20 g of PLA and 5 g of TPU is not 25 g at one blended rate (FR-132).
    for m in f.materials:
        if m.grams is None:
            continue
        rate = rate_for(m.type, rates, own if m.per_kg is None else m.per_kg)
        if rate is None:
            continue
        cost = m.grams / 1000 * rate * risk / units
        materials.append(MaterialCost(m.type, m.grams / units, rate, cost, m.color))
    if materials:
        filament = sum((m.cost for m in materials), ZERO)
        # The costliest filament first: it is the one worth looking at.
        materials.sort(key=lambda m: m.cost, reverse=True)
    else:
        rate = own if own is not None else rates.filament_per_kg
        if f.grams is not None and rate is not None:
            filament = f.grams / 1000 * rate * risk / units
    machine_cost = (
        Decimal(f.seconds) / 3600 * machine.per_hour / units
        if f.seconds is not None and machine is not None
        else None
    )
    if filament is None and machine_cost is None:
        return None
    return FileCost(
        file_id=f.file_id,
        rel_path=f.rel_path,
        grams=None if f.grams is None else f.grams / units,
        seconds=None if f.seconds is None else Decimal(f.seconds) / units,
        filament=filament,
        machine=machine_cost,
        materials=tuple(materials),
        per_material=bool(materials),
    )


def _line_total(lines: tuple[Line, ...]) -> Decimal | None:
    if not lines:
        return None
    return sum(
        (ln.quantity * ln.unit_price for ln in lines if ln.unit_price is not None),
        ZERO,
    )


def margins(
    own_landed: Decimal,
    *,
    markup_percent: Decimal | None,
    discount_percent: Decimal | None,
    tax_percent: Decimal | None,
    components: Components,
) -> dict[str, Decimal | None]:
    """Landed to price, in the only correct order (FR-137 to FR-140)."""
    own = own_landed * markup_percent / HUNDRED if markup_percent is not None else None
    # No markup anywhere hides the profit row; a component's margin is real.
    gross = (
        None
        if own is None and components.profit == 0
        else (own or ZERO) + components.profit
    )
    landed = own_landed + components.cost
    pre_discount = landed + (gross or ZERO)
    discount = pre_discount * discount_percent / HUNDRED if discount_percent else ZERO
    # Out of the margin, never the cost: deeper than the margin shows as a
    # negative profit, sold below cost (FR-139).
    profit = (-discount if discount else None) if gross is None else gross - discount
    total = landed + (profit or ZERO)
    tax = total * tax_percent / HUNDRED if tax_percent is not None else None
    return {
        "landed": landed,
        "profit": profit,
        "discount": discount,
        "total": total,
        "tax": tax,
        "price": total + (tax or ZERO),
        "effective_markup_percent": profit / landed * HUNDRED
        if profit is not None and landed > 0
        else None,
    }


def compute(project: Project, rates: Rates) -> Cost | None:
    """The cost card, or None when there is nothing to price (FR-144)."""
    level = project.failure_risk if project.failure_risk in rates.risk else "medium"
    risk = rates.risk[level]
    units = Decimal(max(1, project.yield_units))
    machine = machine_rate(rates, risk)

    by_batch: dict[str | None, list[FileCost]] = {}
    for f in project.files:
        priced = _file_cost(f, rates, project.filament_per_kg, risk, machine, units)
        if priced is not None:
            by_batch.setdefault(f.batch, []).append(priced)

    supplies = _line_total(project.supplies)
    packaging = _line_total(project.packaging)
    shipping_rate = (
        project.shipping_cost
        if project.shipping_cost is not None
        else rates.shipping_cost
    )
    shipping = shipping_rate if shipping_rate else None
    labor_rate = rates.labor_per_hour or DEFAULT_LABOR_RATE
    labor = None
    if project.labor_minutes:
        # Plate time divides by the yield like the print; piece time does not.
        per = units if project.labor_basis == "plate" else Decimal(1)
        labor = project.labor_minutes / 60 * labor_rate / per
    components = project.components if project.has_components else Components()

    has_extras = (
        any(v is not None for v in (supplies, packaging, shipping, labor))
        or project.has_components
    )
    if not by_batch and not has_extras:
        return None
    # An Estimate to hold the per-part costs, as the desktop app does; a
    # project sliced only into batches and with nothing else shows those.
    if None not in by_batch and has_extras:
        by_batch[None] = []

    markup = (
        project.markup_percent
        if project.markup_percent is not None
        else rates.markup_percent
    )
    groups: list[Group] = []
    for batch, files in sorted(
        by_batch.items(), key=lambda kv: (kv[0] is not None, kv[0] or "")
    ):
        filament = (
            sum((f.filament for f in files if f.filament is not None), ZERO)
            if any(f.filament is not None for f in files)
            else None
        )
        machine_cost = (
            sum((f.machine for f in files if f.machine is not None), ZERO)
            if any(f.machine is not None for f in files)
            else None
        )
        own_landed = sum(
            (
                v
                for v in (filament, machine_cost, supplies, packaging, shipping, labor)
                if v is not None
            ),
            ZERO,
        )
        m = margins(
            own_landed,
            markup_percent=markup,
            discount_percent=project.discount_percent,
            tax_percent=rates.tax_percent,
            components=components,
        )
        groups.append(
            Group(
                name=batch or ESTIMATE,
                is_estimate=batch is None,
                files=tuple(files),
                filament=filament,
                machine=machine_cost,
                supplies=supplies,
                packaging=packaging,
                shipping=shipping,
                labor=labor,
                components=components.cost if project.has_components else None,
                own_landed=own_landed,
                landed=m["landed"] or ZERO,
                markup_percent=markup,
                components_profit=components.profit,
                profit=m["profit"],
                discount_percent=project.discount_percent,
                discount=m["discount"] or ZERO,
                total=m["total"] or ZERO,
                tax_percent=rates.tax_percent,
                tax=m["tax"],
                price=m["price"] or ZERO,
                effective_markup_percent=m["effective_markup_percent"],
            )
        )

    unresolved = tuple(
        ln.key
        for ln in (*project.supplies, *project.packaging)
        if ln.unit_price is None
    )
    return Cost(
        groups=tuple(groups),
        risk_level=level,
        risk_factor=risk,
        machine=machine,
        labor_per_hour=labor_rate,
        unresolved=unresolved,
    )


# --------------------------------------------------------------------------
# Back-solving a target price (FR-142).
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Solved:
    """What to write for a target price.

    ``kind`` is ``markup`` (a part, or a kit raised above its parts) or
    ``discount`` (a kit below its parts); ``needs_confirm`` marks the kit
    raise, which changes what the sale earns (FR-142). ``nothing`` means
    a kit that adds no cost of its own has nothing to mark up.
    """

    kind: str
    markup_percent: Decimal | None = None
    discount_percent: Decimal | None = None
    needs_confirm: bool = False
    extra_profit: Decimal | None = None


def back_solve(group: Group, target: Decimal) -> Solved | None:  # noqa: PLR0911 — each exit is a distinct case
    """The markup or discount that makes ``group`` sell at ``target``."""
    tax_factor = 1 + (group.tax_percent or ZERO) / HUNDRED
    total = target / tax_factor  # the pre-tax price to hit
    is_kit = group.components is not None
    if not is_kit:
        if group.own_landed <= 0:
            return None
        # A part's own discount stays; the markup absorbs it.
        keep = 1 - (group.discount_percent or ZERO) / HUNDRED
        if keep <= 0:
            return None
        markup = max(ZERO, (total / keep / group.own_landed - 1) * HUNDRED)
        return Solved("markup", markup_percent=markup)
    # A kit: its components keep their own margins.
    pre_discount = group.landed + (group.profit or ZERO) + group.discount
    if pre_discount <= 0:
        return None
    if total <= pre_discount:
        return Solved("discount", discount_percent=(1 - total / pre_discount) * HUNDRED)
    if group.own_landed <= 0:
        return Solved("nothing")
    own_profit = total - group.landed - group.components_profit
    return Solved(
        "markup",
        markup_percent=own_profit / group.own_landed * HUNDRED,
        discount_percent=None,
        needs_confirm=True,
        extra_profit=total - group.total,
    )
