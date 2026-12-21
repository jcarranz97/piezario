"""Inventory and cost settings routes (FR-113 to FR-131, FR-291, FR-292).

All of it belongs to the catalog and is edited by any member.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Header, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from app import storage
from app.config import settings
from app.dependencies import Caller, DbSession
from app.inventory import service
from app.inventory.exceptions import InventoryFileInvalidError
from app.inventory.schemas import (
    CostSettingsIn,
    CostSettingsOut,
    FilamentCreate,
    FilamentOut,
    FilamentPatch,
    InventoryImported,
    InventoryReview,
    PurchaseFields,
    PurchaseOut,
    SupplyCreate,
    SupplyOut,
    SupplyPatch,
)
from app.uploads.exceptions import FileTooLargeError

router = APIRouter(tags=["inventory"])

MAX_CATALOG_YAML_BYTES = 1024**2
NO_CONTENT = status.HTTP_204_NO_CONTENT


async def _body(request: Request, content_length: int, cap: int) -> bytes:
    if content_length > cap:
        raise FileTooLargeError(cap)
    data = bytearray()
    async for part in request.stream():
        data.extend(part)
        if len(data) > cap:
            raise FileTooLargeError(cap)
    return bytes(data)


@router.get("/catalogs/{catalog_id}/cost-settings", response_model=CostSettingsOut)
def get_cost_settings(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID
) -> CostSettingsOut:
    """The catalog's rates (FR-129). Member."""
    return service.get_cost_settings(db, caller, catalog_id)


@router.put("/catalogs/{catalog_id}/cost-settings", response_model=CostSettingsOut)
def put_cost_settings(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, body: CostSettingsIn
) -> CostSettingsOut:
    """Replace the rates. Member."""
    return service.put_cost_settings(db, caller, catalog_id, body)


@router.get("/catalogs/{catalog_id}/filaments", response_model=list[FilamentOut])
def list_filaments(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID
) -> list[FilamentOut]:
    """Every filament (FR-113). Member."""
    return service.list_filaments(db, caller, catalog_id)


@router.post(
    "/catalogs/{catalog_id}/filaments",
    response_model=FilamentOut,
    status_code=status.HTTP_201_CREATED,
)
def create_filament(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, body: FilamentCreate
) -> FilamentOut:
    """Add a filament. Member."""
    return service.create_filament(db, caller, catalog_id, body)


@router.patch("/catalogs/{catalog_id}/filaments/{key}", response_model=FilamentOut)
def update_filament(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, key: str, body: FilamentPatch
) -> FilamentOut:
    """Edit a filament. Member."""
    return service.update_filament(db, caller, catalog_id, key, body)


@router.delete("/catalogs/{catalog_id}/filaments/{key}", status_code=NO_CONTENT)
def delete_filament(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, key: str
) -> Response:
    """Remove a filament. Member."""
    service.delete_filament(db, caller, catalog_id, key)
    return Response(status_code=NO_CONTENT)


@router.get("/catalogs/{catalog_id}/supplies", response_model=list[SupplyOut])
def list_supplies(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID
) -> list[SupplyOut]:
    """Every supply with its derived unit price (FR-116, FR-118). Member."""
    return service.list_supplies(db, caller, catalog_id)


@router.post(
    "/catalogs/{catalog_id}/supplies",
    response_model=SupplyOut,
    status_code=status.HTTP_201_CREATED,
)
def create_supply(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, body: SupplyCreate
) -> SupplyOut:
    """Add a supply. Member."""
    return service.create_supply(db, caller, catalog_id, body)


@router.get("/catalogs/{catalog_id}/supplies/{key}", response_model=SupplyOut)
def get_supply(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, key: str
) -> SupplyOut:
    """One supply and its purchase history. Member."""
    return service.get_supply(db, caller, catalog_id, key)


@router.patch("/catalogs/{catalog_id}/supplies/{key}", response_model=SupplyOut)
def update_supply(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, key: str, body: SupplyPatch
) -> SupplyOut:
    """Edit a supply. Member."""
    return service.update_supply(db, caller, catalog_id, key, body)


@router.delete("/catalogs/{catalog_id}/supplies/{key}", status_code=NO_CONTENT)
def delete_supply(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, key: str
) -> Response:
    """Remove a supply, its purchases and its photo (FR-125). Member."""
    service.delete_supply(db, caller, catalog_id, key)
    return Response(status_code=NO_CONTENT)


@router.post(
    "/catalogs/{catalog_id}/supplies/{key}/purchases",
    response_model=PurchaseOut,
    status_code=status.HTTP_201_CREATED,
)
def add_purchase(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, key: str, body: PurchaseFields
) -> PurchaseOut:
    """Record a purchase (FR-117). Member."""
    return service.add_purchase(db, caller, catalog_id, key, body)


@router.patch("/purchases/{purchase_id}", response_model=PurchaseOut)
def update_purchase(
    db: DbSession, caller: Caller, purchase_id: uuid.UUID, body: PurchaseFields
) -> PurchaseOut:
    """Edit a purchase. Member."""
    return service.update_purchase(db, caller, purchase_id, body)


@router.delete("/purchases/{purchase_id}", status_code=NO_CONTENT)
def delete_purchase(db: DbSession, caller: Caller, purchase_id: uuid.UUID) -> Response:
    """Remove a purchase. Member."""
    service.delete_purchase(db, caller, purchase_id)
    return Response(status_code=NO_CONTENT)


@router.put("/catalogs/{catalog_id}/supplies/{key}/photo", response_model=SupplyOut)
async def put_supply_photo(  # noqa: PLR0913, PLR0917 — FastAPI parameters
    request: Request,
    db: DbSession,
    caller: Caller,
    catalog_id: uuid.UUID,
    key: str,
    content_length: Annotated[int, Header(ge=0)],
) -> SupplyOut:
    """Attach or replace the photo; the body is the image (FR-123). Member."""
    data = await _body(request, content_length, settings.MAX_SUPPLY_PHOTO_BYTES)
    return await run_in_threadpool(
        service.set_supply_photo, db, caller, catalog_id, key, data
    )


@router.delete("/catalogs/{catalog_id}/supplies/{key}/photo", status_code=NO_CONTENT)
def delete_supply_photo(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, key: str
) -> Response:
    """Remove the photo. Member."""
    service.remove_supply_photo(db, caller, catalog_id, key)
    return Response(status_code=NO_CONTENT)


@router.get("/catalogs/{catalog_id}/supplies/{key}/photo")
def get_supply_photo(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, key: str
) -> StreamingResponse:
    """The photo, inline. Member."""
    blob, media_type, sha = service.open_supply_photo(db, caller, catalog_id, key)
    return StreamingResponse(
        storage.iter_blob(blob),
        media_type=media_type,
        headers={
            "Content-Security-Policy": "default-src 'none'",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=31536000, immutable",
            "ETag": f'"{sha}"',
        },
    )


@router.get(
    "/catalogs/{catalog_id}/inventory/differences", response_model=InventoryReview
)
def differences(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID
) -> InventoryReview:
    """Where catalog.yaml and the database disagree (FR-291). Member."""
    return service.review(db, caller, catalog_id)


@router.post("/inventory-diffs/{diff_id}/take-file", status_code=NO_CONTENT)
def take_from_file(db: DbSession, caller: Caller, diff_id: uuid.UUID) -> Response:
    """Apply the file's value. Member."""
    service.take_from_file(db, caller, diff_id)
    return Response(status_code=NO_CONTENT)


@router.post("/inventory-diffs/{diff_id}/keep-web", status_code=NO_CONTENT)
def keep_web(db: DbSession, caller: Caller, diff_id: uuid.UUID) -> Response:
    """Keep the web's value. Member."""
    service.keep_web(db, caller, diff_id)
    return Response(status_code=NO_CONTENT)


@router.post(
    "/catalogs/{catalog_id}/inventory/import", response_model=InventoryImported
)
async def import_file(
    request: Request,
    db: DbSession,
    caller: Caller,
    catalog_id: uuid.UUID,
    content_length: Annotated[int, Header(ge=0)],
) -> InventoryImported:
    """A hosted catalog's catalog.yaml; the body is the file (FR-126). Member."""
    data = await _body(request, content_length, MAX_CATALOG_YAML_BYTES)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InventoryFileInvalidError("catalog.yaml must be UTF-8 text.") from exc
    return await run_in_threadpool(service.import_file, db, caller, catalog_id, text)


@router.get("/catalogs/{catalog_id}/inventory/catalog.yaml")
def export_file(db: DbSession, caller: Caller, catalog_id: uuid.UUID) -> Response:
    """catalog.yaml with the web's inventory, to commit (FR-292). Member."""
    text = service.export_file(db, caller, catalog_id)
    return Response(
        content=text,
        media_type="application/yaml; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="catalog.yaml"',
            "Cache-Control": "private, no-store",
        },
    )
