"""Pricing a kit from its components (FR-095 to FR-102, FR-138).

Each component is re-costed from scratch with its own settings — its
own filament, risk, yield, labor basis, markup, discount and nested
components — and brings only the cost parts its line includes. Its cost
joins the kit's landed cost and its own margin joins the kit's profit,
so a price set on a part survives being sold inside a kit.

Resolution walks a graph, so it is bounded: a cycle, nesting past
``MAX_DEPTH`` and more than ``MAX_PROJECTS`` distinct components each
give the offending line a note instead of a price (FR-100). The cycle
check runs before the memo, or a cached clean result could hide a loop
that only exists on this path.
"""

import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.costing import engine
from app.inventory import store as inventory
from app.projects.components import resolve
from app.projects.models import Project, ProjectComponent

MAX_DEPTH = 5
MAX_PROJECTS = 32
ZERO = Decimal(0)


@dataclass(frozen=True)
class Unit:
    """What one of a component costs and earns, and why if it cannot."""

    cost: Decimal = ZERO
    profit: Decimal = ZERO
    group: str | None = None
    file_count: int = 0
    issue: str | None = None


@dataclass(frozen=True)
class KitLine:
    """One component line, resolved and priced."""

    reference: str
    project: Project | None
    quantity: int
    include: tuple[str, ...]
    unit: Unit

    @property
    def cost(self) -> Decimal:
        """The line's cost: quantity times one unit's."""
        return self.unit.cost * self.quantity

    @property
    def profit(self) -> Decimal:
        """The line's margin: quantity times one unit's."""
        return self.unit.profit * self.quantity


@dataclass
class Rollup:
    """Every component line of one kit, summed."""

    lines: list[KitLine] = field(default_factory=list[KitLine])

    @property
    def totals(self) -> engine.Components:
        """What the components add to the kit's landed cost and profit."""
        return engine.Components(
            cost=sum((ln.cost for ln in self.lines), ZERO),
            profit=sum((ln.profit for ln in self.lines), ZERO),
        )


@dataclass
class _Ctx:
    db: Session
    state: inventory.State
    rates: engine.Rates
    memo: dict[tuple[uuid.UUID, tuple[str, ...]], Unit] = field(
        default_factory=dict[tuple[uuid.UUID, tuple[str, ...]], Unit]
    )
    priced: set[uuid.UUID] = field(default_factory=set[uuid.UUID])


def _rows(db: Session, project: Project) -> list[ProjectComponent]:
    return list(
        db.scalars(
            select(ProjectComponent)
            .where(ProjectComponent.parent_project_id == project.id)
            .order_by(ProjectComponent.position)
        )
    )


def _group(cost: engine.Cost) -> engine.Group:
    """The group a component is priced at.

    The Estimate when it has a sliced file, else the first batch that
    has one, else the Estimate.
    """
    with_files = [g for g in cost.groups if g.files]
    for g in with_files:
        if g.is_estimate:
            return g
    return with_files[0] if with_files else cost.groups[0]


def _unit(
    project: Project,
    include: tuple[str, ...],
    ancestors: tuple[uuid.UUID, ...],
    ctx: _Ctx,
) -> Unit:
    from app.costing import service  # noqa: PLC0415 — service imports this module

    if project.id in ancestors:
        return Unit(issue="cycle")
    if len(ancestors) > MAX_DEPTH:
        return Unit(issue="depth")
    key = (project.id, include)
    if key in ctx.memo:
        return ctx.memo[key]
    if project.id not in ctx.priced and len(ctx.priced) >= MAX_PROJECTS:
        return Unit(issue="limit")
    ctx.priced.add(project.id)

    nested = _roll_up(project, (*ancestors, project.id), ctx)
    filament = service.chosen_filament(project, ctx.state, None)
    facts = service.facts(
        ctx.db,
        project,
        ctx.state,
        filament,
        include=include,
        components=nested.totals if nested else None,
    )
    cost = engine.compute(facts, ctx.rates)
    if cost is None:
        unit = Unit(issue="unpriceable")
    else:
        g = _group(cost)
        profit = g.profit or ZERO
        issue = None
        if not g.files and nested is None:
            issue = "no-print"
        elif profit < 0:
            issue = "below-cost"
        elif any(f.unsaved for f in facts.files):
            issue = "unsaved"
        unit = Unit(g.landed, profit, g.name, len(g.files), issue)
    ctx.memo[key] = unit
    return unit


def _roll_up(
    project: Project, ancestors: tuple[uuid.UUID, ...], ctx: _Ctx
) -> Rollup | None:
    rows = _rows(ctx.db, project)
    if not rows:
        return None
    rollup = Rollup()
    for row in rows:
        target_id = row.component_project_id or resolve(
            ctx.db, project.catalog_id, row.reference
        )
        target = ctx.db.get(Project, target_id) if target_id else None
        if target is not None and (
            not target.active or target.catalog_id != project.catalog_id
        ):
            target = None
        include = tuple(row.include_parts)
        unit = (
            _unit(target, include, ancestors, ctx)
            if target is not None
            else Unit(issue="missing")
        )
        rollup.lines.append(KitLine(row.reference, target, row.quantity, include, unit))
    return rollup


def roll_up(
    db: Session, project: Project, state: inventory.State, rates: engine.Rates
) -> Rollup | None:
    """Price a project's component lines, or None when it has none."""
    return _roll_up(project, (project.id,), _Ctx(db, state, rates))
