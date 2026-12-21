"""The cost card and setting a price (FR-129 to FR-146). Members only."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.costing import service
from app.costing.schemas import CostCard, PricingDifference, PricingIn, SupplyUse
from app.dependencies import Caller, DbSession

router = APIRouter(tags=["costing"])


@router.get(
    "/projects/{project_id}/cost",
    response_model=CostCard,
    responses={204: {"description": "Nothing to price (FR-144)"}},
)
def cost_card(
    db: DbSession,
    caller: Caller,
    project_id: uuid.UUID,
    filament_key: Annotated[str | None, Query(max_length=120)] = None,
) -> CostCard | Response:
    """The cost card; 204 when there is nothing to price. Member."""
    card = service.cost_card(db, caller, project_id, filament_key)
    if card is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return card


@router.put(
    "/projects/{project_id}/pricing",
    response_model=CostCard,
    responses={204: {"description": "Nothing to price"}},
)
def set_pricing(
    db: DbSession, caller: Caller, project_id: uuid.UUID, body: PricingIn
) -> CostCard | Response:
    """Markup, discount or a target price, back-solved (FR-142). Member."""
    card = service.set_pricing(db, caller, project_id, body)
    if card is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return card


@router.get(
    "/catalogs/{catalog_id}/supplies/{key}/uses", response_model=list[SupplyUse]
)
def supply_uses(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, key: str
) -> list[SupplyUse]:
    """The projects that use a supply (FR-122). Member."""
    return service.supply_uses(db, caller, catalog_id, key)


@router.get(
    "/catalogs/{catalog_id}/pricing-differences",
    response_model=list[PricingDifference],
)
def pricing_differences(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID
) -> list[PricingDifference]:
    """Projects priced on the web differently from their README. Member."""
    return service.pricing_differences(db, caller, catalog_id)
