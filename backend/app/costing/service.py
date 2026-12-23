"""Gathering a project's facts and its catalog's rates for the engine.

The engine is pure; everything that touches the database is here: the
project's sliced output files and their summaries, its supply and
packaging lines, the catalog's rates, filaments and supplies, and where
a price set on the web is kept (FR-142).
"""

import re
import uuid
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.audit_log import service as audit_log
from app.catalogs.exceptions import CatalogNotFoundError
from app.changes import copies
from app.changes.models import ChangeEvent
from app.costing import engine, kits
from app.costing.exceptions import (
    KitAddsNothingError,
    NothingToPriceError,
    PriceAbovePartsNeedsConfirmError,
)
from app.costing.schemas import (
    ComponentRow,
    CostCard,
    CostGroup,
    CostRates,
    FilamentOption,
    FileRow,
    MachineRateOut,
    MaterialRow,
    PricingDifference,
    PricingIn,
    PricingSource,
    Rows,
    SupplyRow,
    SupplyUse,
    UnsavedSlice,
)
from app.dependencies import CallerInfo
from app.imports.kinds import FileKind
from app.inventory import sections, store as inventory
from app.inventory.models import Filament
from app.jobs.models import JobStatus
from app.permissions import require_member
from app.projects import readme as readme_text
from app.projects.exceptions import ProjectNotFoundError
from app.projects.models import FileOrigin, Project, ProjectFile
from app.projects.service import is_editable
from app.slices.models import SliceSummary
from app.slicing.models import SliceJob

PRICING_KEYS = ("markup_percent", "discount_percent")
CENT = Decimal("0.01")
# (kind on the card, frontmatter key)
LINE_KINDS: tuple[tuple[Literal["supply", "packaging"], str], ...] = (
    ("supply", "supplies"),
    ("packaging", "packaging"),
)


def _dec(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = Decimal(str(value))
    except InvalidOperation:
        return None
    return out if out.is_finite() else None


def _color(value: object) -> str | None:
    """A slot's color if it is a plain hex value; anything else is dropped."""
    if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{3,8}", value):
        return value
    return None


# --------------------------------------------------------------------------
# The project's half.
# --------------------------------------------------------------------------


def parse_lines(value: object) -> list[tuple[str, Decimal]]:
    """A ``supplies:`` or ``packaging:`` list as (key, quantity), merged.

    ``item`` (or ``name``/``id``) names the supply and ``qty`` (or
    ``count``) the quantity, 1 when absent, as the desktop reads them.
    Keys are normalized like the inventory's (FR-127), so a README may
    name ``Bolsa-de-Carton`` and still find ``bolsa-de-carton``.
    """
    out: dict[str, Decimal] = {}
    if not isinstance(value, list):
        return []
    for raw in value:  # pyright: ignore[reportUnknownVariableType]
        if not isinstance(raw, dict):
            continue
        name = raw.get("item") or raw.get("name") or raw.get("id")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        key = sections.kebab(str(name)) if name else ""
        qty = _dec(raw.get("qty", raw.get("count", 1)))  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
        if not key or qty is None or qty <= 0:
            continue
        out[key] = out.get(key, Decimal(0)) + qty
    return list(out.items())


def batch_of(rel_path: str) -> str | None:
    """The output subfolder a file is in, or None directly in it (FR-136).

    ``out/order-1/plate.3mf`` is batch ``order-1``; ``out/plate.3mf`` is
    the Estimate.
    """
    parts = rel_path.split("/")
    return parts[1] if len(parts) > 2 else None  # noqa: PLR2004


def _materials(
    filaments: object, spools: dict[int, str] | None = None
) -> tuple[engine.SliceMaterial, ...]:
    """What a slice summary says of each filament.

    ``spools`` are the inventory filaments given to its slots in the Lab;
    a file saved from there carries them itself.
    """
    return tuple(
        engine.SliceMaterial(
            type=str(m["type"]) if m.get("type") else None,
            grams=_dec(m.get("grams")),
            color=_color(m.get("color")),
            filament_id=m.get("filament_id") or (spools or {}).get(m.get("slot", 0)),
        )
        for m in (filaments if isinstance(filaments, list) else [])
        if isinstance(m, dict)
    )


def _unsaved(db: Session, project: Project) -> list[engine.PrintFile]:
    """What the Lab has sliced of a project and nobody saved into it."""
    rows = db.scalars(
        select(SliceJob).where(
            SliceJob.project_id.in_(copies.seen_from(db, project)),
            SliceJob.status == JobStatus.DONE,
            SliceJob.expired_at.is_(None),
        )
    )
    return [
        engine.PrintFile(
            file_id=str(j.id),
            rel_path=j.name or j.input_name,
            batch=None,
            grams=_dec(j.summary.get("grams")),
            seconds=j.summary.get("seconds"),
            materials=_materials(j.summary.get("filaments"), j.spools),
            unsaved=True,
        )
        for j in rows
        if j.summary and j.summary.get("sliced")
    ]


def _print_files(db: Session, project: Project) -> list[engine.PrintFile]:
    rows = db.execute(
        select(ProjectFile, SliceSummary)
        .join(SliceSummary, SliceSummary.project_file_id == ProjectFile.id)
        .where(
            ProjectFile.project_id == project.id,
            ProjectFile.active,
            ProjectFile.is_output,  # a .3mf at the root is a source (FR-089)
            ProjectFile.kind == FileKind.PRINT,
            ProjectFile.origin != FileOrigin.GENERATED,
            SliceSummary.sliced,
        )
        .order_by(ProjectFile.rel_path)
    ).all()
    return [
        engine.PrintFile(
            file_id=str(f.id),
            rel_path=f.rel_path,
            batch=batch_of(f.rel_path),
            grams=s.grams,
            seconds=s.seconds,
            materials=_materials(s.filaments),
        )
        for f, s in rows
    ]


def pricing_of(project: Project) -> tuple[Decimal | None, Decimal | None]:
    """The effective markup and discount: the web's where it set one."""
    web = project.web_pricing or {}
    markup = (
        _dec(web["markup_percent"])
        if "markup_percent" in web
        else project.markup_percent
    )
    discount = (
        _dec(web["discount_percent"])
        if "discount_percent" in web
        else project.discount_percent
    )
    return markup, discount


# --------------------------------------------------------------------------
# The catalog's half.
# --------------------------------------------------------------------------


def rates_of(state: inventory.State) -> engine.Rates:
    """The engine's rates from the stored (or default) cost settings."""
    snap = state.cost_snapshot()

    def d(name: str) -> Decimal | None:
        return _dec(snap[name])

    return engine.Rates(
        currency=snap["currency"],
        filament_per_kg=d("filament_per_kg"),
        filament_per_kg_by_type={
            k: Decimal(str(v)) for k, v in snap["filament_per_kg_by_type"].items()
        },
        risk={
            "low": d("failure_risk_low") or Decimal("1.1"),
            "medium": d("failure_risk_medium") or Decimal("1.3"),
            "high": d("failure_risk_high") or Decimal("1.7"),
        },
        printer_price=d("printer_price"),
        maintenance_cost=d("maintenance_cost"),
        lifespan_hours=d("lifespan_hours"),
        power_watts=d("power_watts"),
        electricity_per_kwh=d("electricity_per_kwh"),
        labor_per_hour=d("labor_per_hour"),
        shipping_cost=d("shipping_cost"),
        markup_percent=d("markup_percent"),
        tax_percent=d("tax_percent"),
    )


def _lines(state: inventory.State, raw: object) -> tuple[engine.Line, ...]:
    out: list[engine.Line] = []
    for key, qty in parse_lines(raw):
        supply = state.supplies.get(key)
        if supply is None:
            out.append(engine.Line(key=key, quantity=qty))
            continue
        out.append(
            engine.Line(
                key=key,
                quantity=qty,
                name=supply.name,
                unit=supply.unit,
                unit_price=inventory.unit_price(state.purchases.get(supply.id, [])),
            )
        )
    return tuple(out)


def filament_options(project: Project, state: inventory.State) -> list[Filament]:
    """The filaments whose material the project uses, by name."""
    wanted = {m.strip().lower() for m in project.materials}
    return sorted(
        (
            f
            for f in state.filaments.values()
            if f.material and f.material.strip().lower() in wanted
        ),
        key=lambda f: f.name.lower(),
    )


def chosen_filament(
    project: Project, state: inventory.State, requested: str | None
) -> Filament | None:
    """The filament asked for, else the preferred one, else the first match.

    None prices each material by the rate table.
    """
    if requested is not None:
        return state.filaments.get(sections.kebab(requested))
    options = filament_options(project, state)
    preferred = (
        sections.kebab(project.preferred_filament_key)
        if project.preferred_filament_key
        else None
    )
    return next((f for f in options if f.key == preferred), None) or (
        options[0] if options else None
    )


def _norm(material: str | None) -> str:
    return (material or "").strip().lower()


def _matching(
    material: str | None, project: Project, state: inventory.State
) -> Filament | None:
    """The filament a material is taken to be printed with.

    The project's preferred one if it is of that material, else the first
    by name that has a price.
    """
    found = sorted(
        (
            f
            for f in state.filaments.values()
            if f.price_per_kg is not None
            and _norm(f.material)
            and _norm(f.material) == _norm(material)
        ),
        key=lambda f: f.name.lower(),
    )
    preferred = sections.kebab(project.preferred_filament_key or "")
    return next((f for f in found if f.key == preferred), found[0] if found else None)


def _with_filaments(
    files: list[engine.PrintFile],
    project: Project,
    state: inventory.State,
    filament: Filament | None,
    *,
    asked: bool,
) -> tuple[engine.PrintFile, ...]:
    """Each slot with the inventory filament that prices it (FR-323).

    A filament asked for on the card wins, then the spool the slot was
    given in the Lab. A project that declares no materials takes them
    from its slices, each priced by a filament of its own material.
    """
    by_id = {str(f.id): f for f in state.filaments.values()}

    def pick(m: engine.SliceMaterial) -> Filament | None:
        if asked and (filament is None or project.materials):
            return filament
        if asked and filament and _norm(filament.material) == _norm(m.type):
            return filament
        spool = by_id.get(m.filament_id or "")
        if spool is not None and spool.price_per_kg is not None:
            return spool
        return filament if project.materials else _matching(m.type, project, state)

    def priced(m: engine.SliceMaterial) -> engine.SliceMaterial:
        f = pick(m)
        return replace(
            m,
            filament_id=str(f.id) if f else None,
            per_kg=f.price_per_kg if f else None,
        )

    return tuple(
        replace(f, materials=tuple(priced(m) for m in f.materials)) for f in files
    )


def _main_filament(p: engine.Project, state: inventory.State) -> Filament | None:
    """The filament that prices the most of a project's grams."""
    grams: dict[str, Decimal] = {}
    for m in (m for f in p.files for m in f.materials if m.filament_id):
        key = str(m.filament_id)
        grams[key] = grams.get(key, Decimal(0)) + (m.grams or Decimal(0))
    main = max(grams, key=lambda k: grams[k], default=None)
    return next((f for f in state.filaments.values() if str(f.id) == main), None)


def _card_options(
    project: Project, p: engine.Project, state: inventory.State
) -> list[Filament]:
    """The filaments the card offers: of its materials, and those in use."""
    used = [m for f in p.files for m in f.materials]
    wanted = {_norm(m) for m in project.materials or [m.type for m in used]} - {""}
    ids = {m.filament_id for m in used}
    return sorted(
        (
            f
            for f in state.filaments.values()
            if _norm(f.material) in wanted or str(f.id) in ids
        ),
        key=lambda f: f.name.lower(),
    )


def facts(  # noqa: PLR0913 — the project and how much of it to count
    db: Session,
    project: Project,
    state: inventory.State,
    filament: Filament | None,
    *,
    include: tuple[str, ...] | None = None,
    components: engine.Components | None = None,
    asked: bool = False,
) -> engine.Project:
    """The engine's view of the project.

    ``asked`` says that ``filament`` was picked on the card, rather than
    the one the project starts with.

    ``include`` limits a component to the cost parts its kit line brings
    (FR-095, FR-096); None counts everything, as the project's own card.
    """
    markup, discount = pricing_of(project)
    extra = project.extra_frontmatter or {}

    def counts(part: str) -> bool:
        return include is None or part in include

    def slots(files: list[engine.PrintFile]) -> tuple[engine.PrintFile, ...]:
        return _with_filaments(files, project, state, filament, asked=asked)

    out = engine.Project(
        files=slots(_print_files(db, project)),
        supplies=_lines(state, extra.get("supplies")) if counts("supplies") else (),
        packaging=_lines(state, extra.get("packaging")) if counts("packaging") else (),
        failure_risk=project.failure_risk,
        labor_minutes=project.labor_minutes if counts("labor") else None,
        labor_basis=project.labor_basis,
        yield_units=project.yield_units,
        # Zero, not None: None would fall back to the catalog's default.
        shipping_cost=project.shipping_cost if counts("shipping") else Decimal(0),
        markup_percent=markup,
        discount_percent=discount,
        # With no materials declared, only a slot's own filament prices it.
        filament_per_kg=filament.price_per_kg
        if filament and project.materials
        else None,
        components=components or engine.Components(),
        has_components=components is not None,
    )
    if out.files:
        return out
    # Nothing saved: the dearest of what the Lab has, so as not to fall
    # short, until somebody says which one it is (FR-322).
    rates = rates_of(state)

    def landed(p: engine.Project) -> Decimal:
        cost = engine.compute(p, rates)
        return cost.groups[0].landed if cost else Decimal(0)

    guesses = [replace(out, files=(f,)) for f in slots(_unsaved(db, project))]
    return max(guesses, key=landed, default=out)


def _unsaved_out(db: Session, p: engine.Project) -> UnsavedSlice | None:
    """The slice a price was guessed from, if it was."""
    guess = next((f for f in p.files if f.unsaved), None)
    job = db.get(SliceJob, uuid.UUID(guess.file_id)) if guess else None
    if guess is None or job is None:
        return None
    return UnsavedSlice(
        slice_id=job.id,
        name=guess.rel_path,
        file_kind="project" if job.project_file_id else "run",
        file_id=job.project_file_id or job.run_file_id,
    )


# --------------------------------------------------------------------------
# The card.
# --------------------------------------------------------------------------


def _member_project(db: Session, caller: CallerInfo, project_id: uuid.UUID) -> Project:
    project = db.get(Project, project_id)
    if project is None or not project.active:
        raise ProjectNotFoundError
    try:
        require_member(db, project.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise ProjectNotFoundError from exc
    return project


def _group_out(g: engine.Group) -> CostGroup:
    return CostGroup(
        name=g.name,
        is_estimate=g.is_estimate,
        file_count=len(g.files),
        files=[
            FileRow(
                file_id=uuid.UUID(f.file_id),
                rel_path=f.rel_path,
                grams=f.grams,
                seconds=f.seconds,
                filament=f.filament,
                machine=f.machine,
                per_material=f.per_material,
                materials=[
                    MaterialRow(
                        type=m.type,
                        grams=m.grams,
                        rate=m.rate,
                        cost=m.cost,
                        color=m.color,
                    )
                    for m in f.materials
                ],
            )
            for f in g.files
        ],
        rows=Rows(
            components=g.components,
            filament=g.filament,
            machine=g.machine,
            supplies=g.supplies,
            packaging=g.packaging,
            shipping=g.shipping,
            labor=g.labor,
        ),
        own_landed=g.own_landed,
        landed=g.landed,
        markup_percent=g.markup_percent,
        profit=g.profit,
        components_profit=g.components_profit,
        discount_percent=g.discount_percent,
        discount=g.discount,
        total=g.total,
        tax_percent=g.tax_percent,
        tax=g.tax,
        price=g.price,
        effective_markup_percent=g.effective_markup_percent,
    )


def _source(db: Session, project: Project, rates: engine.Rates) -> PricingSource:
    web = project.web_pricing or {}
    markup, discount = pricing_of(project)
    if "markup_percent" in web:
        markup_source = "web"
    elif project.markup_percent is not None:
        markup_source = "readme"
    elif rates.markup_percent is not None:
        markup_source = "catalog"
    else:
        markup_source = "none"
    if "discount_percent" in web:
        discount_source = "web"
    else:
        discount_source = "readme" if discount is not None else "none"
    del markup
    return PricingSource(
        markup=markup_source,
        discount=discount_source,
        readme_markup_percent=project.markup_percent,
        readme_discount_percent=project.discount_percent,
        editable_readme=is_editable(db, project),
    )


@dataclass(frozen=True)
class Priced:
    """The engine's answer for a project, with what it was priced with."""

    cost: engine.Cost | None
    rates: engine.Rates
    state: inventory.State
    filament: Filament | None
    options: list[Filament]
    kit: kits.Rollup | None
    unsaved: UnsavedSlice | None


def compute(db: Session, project: Project, filament_key: str | None = None) -> Priced:
    """Price a project, its components first."""
    state = inventory.load(db, project.catalog_id)
    rates = rates_of(state)
    filament = chosen_filament(project, state, filament_key)
    kit = kits.roll_up(db, project, state, rates)
    project_facts = facts(
        db,
        project,
        state,
        filament,
        components=kit.totals if kit else None,
        asked=filament_key is not None,
    )
    if filament_key is None:
        filament = _main_filament(project_facts, state) or filament
    return Priced(
        engine.compute(project_facts, rates),
        rates,
        state,
        filament,
        _card_options(project, project_facts, state),
        kit,
        _unsaved_out(db, project_facts),
    )


def _component_out(line: kits.KitLine) -> ComponentRow:
    p = line.project
    return ComponentRow(
        reference=line.reference,
        project_id=p.id if p else None,
        path=p.path if p else None,
        title=p.title if p else None,
        cover_file_id=p.cover_file_id if p else None,
        quantity=line.quantity,
        include=list(line.include),
        group=line.unit.group,
        file_count=line.unit.file_count,
        unit_cost=line.unit.cost,
        unit_profit=line.unit.profit,
        line_cost=line.cost,
        line_profit=line.profit,
        issue=line.unit.issue,
    )


def cost_card(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, filament_key: str | None
) -> CostCard | None:
    """The cost card, or None when there is nothing to price (FR-144)."""
    project = _member_project(db, caller, project_id)
    priced = compute(db, project, filament_key)
    cost, rates, state, filament = (
        priced.cost,
        priced.rates,
        priced.state,
        priced.filament,
    )
    if cost is None:
        return None
    extra = project.extra_frontmatter or {}
    lines = [
        SupplyRow(
            kind=kind,
            key=ln.key,
            name=ln.name,
            unit=ln.unit,
            quantity=ln.quantity,
            unit_price=ln.unit_price,
            line_total=ln.quantity * ln.unit_price
            if ln.unit_price is not None
            else None,
        )
        for kind, name in LINE_KINDS
        for ln in _lines(state, extra.get(name))
    ]
    notes: list[str] = []
    # A kit printing nothing itself is the normal case, not a missing slice.
    if priced.kit is None and not any(g.files for g in cost.groups):
        notes.append("NO_SLICED_OUTPUT")
    if any(g.profit is not None and g.profit < 0 for g in cost.groups):
        notes.append("BELOW_COST")
    return CostCard(
        change=project.shown_change,
        currency=rates.currency,
        filament_key=filament.key if filament else None,
        filament_options=[
            FilamentOption(
                key=f.key, name=f.name, material=f.material, price_per_kg=f.price_per_kg
            )
            for f in priced.options
        ],
        groups=[_group_out(g) for g in cost.groups],
        lines=lines,
        components=[_component_out(ln) for ln in priced.kit.lines]
        if priced.kit
        else [],
        unresolved_supplies=list(cost.unresolved),
        rates=CostRates(
            risk_level=cost.risk_level,
            risk_factor=cost.risk_factor,
            machine=MachineRateOut(
                depreciation=cost.machine.depreciation,
                electricity=cost.machine.electricity,
                risk=cost.machine.risk,
                per_hour=cost.machine.per_hour,
            )
            if cost.machine
            else None,
            labor_per_hour=cost.labor_per_hour,
            labor_minutes=project.labor_minutes,
            labor_basis=project.labor_basis,
            yield_units=project.yield_units,
            filament_per_kg=rates.filament_per_kg,
            filament_per_kg_by_type=rates.filament_per_kg_by_type,
        ),
        pricing=_source(db, project, rates),
        notes=notes,
        unsaved=priced.unsaved,
    )


# --------------------------------------------------------------------------
# Saving a price (FR-141, FR-142).
# --------------------------------------------------------------------------


def _round(value: Decimal | None) -> Decimal | None:
    return None if value is None else value.quantize(CENT, rounding=ROUND_HALF_UP)


def _readme_text(project_files: list[ProjectFile]) -> str:
    f = next((f for f in project_files if f.rel_path == "README.md"), None)
    if f is None:
        return ""
    with storage.open_blob(f.storage_key) as handle:
        return handle.read().decode("utf-8", errors="replace")


def _write(
    db: Session,
    caller: CallerInfo,
    project: Project,
    changes: dict[str, Decimal | None],
) -> Project:
    """Into the README where the server owns it; else the web's override."""
    from app.projects.editing import write_readme  # noqa: PLC0415 — avoids a cycle

    if is_editable(db, project):
        files = list(
            db.scalars(
                select(ProjectFile).where(
                    ProjectFile.project_id == project.id, ProjectFile.active
                )
            )
        )
        text = readme_text.set_frontmatter(
            _readme_text(files),
            {k: None if v is None else float(v) for k, v in changes.items()},
        )
        write_readme(db, project, text, caller.user.id)
        return copies.finish(
            db,
            project,
            ChangeEvent.PRICE,
            user_id=caller.user.id,
            channel=caller.channel,
        )
    web = dict(project.web_pricing or {})
    for key, value in changes.items():
        readme = getattr(project, key)
        if value == readme or (
            value is not None and readme is not None and value.compare(readme) == 0
        ):
            web.pop(key, None)  # the README already says so
        else:
            web[key] = None if value is None else str(value)
    project.web_pricing = web
    return project


def _target_changes(
    db: Session, project: Project, body: PricingIn, target: Decimal
) -> dict[str, Decimal | None]:
    """What to write so the group sells at ``target`` (FR-142)."""
    cost = compute(db, project, body.filament_key).cost
    if cost is None:
        raise NothingToPriceError
    group = next(
        (g for g in cost.groups if g.name == (body.group or engine.ESTIMATE)),
        cost.groups[0],
    )
    solved = engine.back_solve(group, target)
    if solved is None:
        raise NothingToPriceError
    if solved.kind == "nothing":
        raise KitAddsNothingError
    if solved.needs_confirm and not body.confirm:
        raise PriceAbovePartsNeedsConfirmError(
            price=target,
            extra_profit=_round(solved.extra_profit),
            markup_percent=_round(solved.markup_percent),
        )
    if solved.kind == "discount":
        return {"discount_percent": _round(solved.discount_percent)}
    if solved.needs_confirm:
        # A kit raised above its parts no longer sells below them.
        return {
            "markup_percent": _round(solved.markup_percent),
            "discount_percent": None,
        }
    return {"markup_percent": _round(solved.markup_percent)}


def set_pricing(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, body: PricingIn
) -> CostCard | None:
    """Set the markup or discount, or back-solve a target price. Member."""
    project = copies.begin(db, _member_project(db, caller, project_id))
    changes: dict[str, Decimal | None] = {}
    if body.reset:
        project.web_pricing = {}
    elif body.target_price is not None:
        changes = _target_changes(db, project, body, body.target_price)
    else:
        if body.markup_percent is not None:
            changes["markup_percent"] = _round(body.markup_percent)
        if "discount_percent" in body.model_fields_set:
            changes["discount_percent"] = _round(body.discount_percent) or None
    if changes:
        project = _write(db, caller, project, changes)
    elif project.copy_of is not None:
        # Nothing to say in a README: the row that was to be altered goes.
        project = copies.finish(
            db,
            project,
            ChangeEvent.PRICE,
            user_id=caller.user.id,
            channel=caller.channel,
        )
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=project.catalog_id,
        action="PROJECT_PRICED",
        target_type="project",
        target_id=project.origin_id,
        details={
            "path": project.path,
            "reset": body.reset,
            **{k: None if v is None else str(v) for k, v in changes.items()},
        },
    )
    db.commit()
    db.refresh(project)
    return cost_card(db, caller, project.id, body.filament_key)


# --------------------------------------------------------------------------
# Across the catalog.
# --------------------------------------------------------------------------


def supply_uses(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, key: str
) -> list[SupplyUse]:
    """The projects that use a supply, and how many (FR-122). Member."""
    require_member(db, catalog_id, caller.user)
    out: list[SupplyUse] = []
    for project in db.scalars(
        select(Project)
        .where(Project.catalog_id == catalog_id, Project.listed())
        .order_by(Project.path)
    ):
        extra: dict[str, Any] = project.extra_frontmatter or {}
        for kind, name in LINE_KINDS:
            for line_key, qty in parse_lines(extra.get(name)):
                if line_key == key:
                    out.append(
                        SupplyUse(
                            project_id=project.id,
                            path=project.path,
                            title=project.title,
                            kind=kind,
                            quantity=qty,
                        )
                    )
    return out


def pricing_differences(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID
) -> list[PricingDifference]:
    """Projects priced on the web differently from their README. Member."""
    require_member(db, catalog_id, caller.user)
    out: list[PricingDifference] = []
    for project in db.scalars(
        select(Project)
        .where(
            Project.catalog_id == catalog_id,
            Project.listed(),
            Project.web_pricing != {},
        )
        .order_by(Project.path)
    ):
        for key in PRICING_KEYS:
            if key in project.web_pricing:
                out.append(
                    PricingDifference(
                        project_id=project.id,
                        path=project.path,
                        title=project.title,
                        field=key,  # pyright: ignore[reportArgumentType]
                        readme_value=getattr(project, key),
                        web_value=_dec(project.web_pricing[key]),
                    )
                )
    return out
