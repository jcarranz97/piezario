"""The inventory and cost settings as members edit them (FR-113 to FR-131).

Every write seeds the catalog if it was not seeded yet, so the first
edit on the web is also the end of importing from the file (FR-126),
and every write recomputes the differences against the last file read,
so one disappears as soon as the two agree (FR-291).
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.audit_log import service as audit_log
from app.catalogs.exceptions import CatalogNotFoundError
from app.catalogs.models import SourceType
from app.dependencies import CallerInfo
from app.inventory import export, sections, store, sync as inventory_sync
from app.inventory.exceptions import (
    InventoryDiffNotFoundError,
    InventoryFileInvalidError,
    InventoryItemNotFoundError,
    InventoryKeyExistsError,
    InventoryKeyInvalidError,
    NotAHostedCatalogError,
    PurchaseUrlInvalidError,
    SupplyPhotoInvalidError,
)
from app.inventory.models import (
    Filament,
    InventoryDiff,
    Supply,
    SupplyPurchase,
)
from app.inventory.schemas import (
    CostSettingsIn,
    CostSettingsOut,
    FilamentCreate,
    FilamentFields,
    FilamentOut,
    FilamentPatch,
    InventoryDiffOut,
    InventoryImported,
    InventoryReview,
    PurchaseFields,
    PurchaseOut,
    SupplyCreate,
    SupplyFields,
    SupplyOut,
    SupplyPatch,
)
from app.inventory.sections import ParsedInventory
from app.permissions import require_member


def _audit(  # noqa: PLR0913, PLR0917 — every field is a distinct fact
    db: Session,
    caller: CallerInfo,
    catalog_id: uuid.UUID,
    action: str,
    target_type: str,
    target_id: uuid.UUID,
    **details: object,
) -> None:
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=catalog_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details=details or None,
    )


def _written(db: Session, catalog_id: uuid.UUID) -> None:
    """After any edit: seeded from now on, differences recomputed, saved."""
    store.ensure_cost(db, catalog_id)
    inventory_sync.refresh(db, catalog_id)
    db.commit()


def _new_key(raw: str | None, fallback: str) -> str:
    key = sections.kebab(raw or fallback)
    if not key:
        raise InventoryKeyInvalidError
    return key


# --------------------------------------------------------------------------
# Cost settings.
# --------------------------------------------------------------------------


def _cost_out(db: Session, catalog_id: uuid.UUID) -> CostSettingsOut:
    row = store.cost_row(db, catalog_id)
    snap = sections.cost_snapshot(row)
    return CostSettingsOut.model_validate(
        {
            **{k: v for k, v in snap.items() if v is not None},
            "filament_per_kg_by_type": {
                k: str(v) for k, v in snap["filament_per_kg_by_type"].items()
            },
            "seeded": row is not None,
        }
    )


def get_cost_settings(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID
) -> CostSettingsOut:
    """The catalog's rates, or the defaults while unseeded. Member."""
    require_member(db, catalog_id, caller.user)
    return _cost_out(db, catalog_id)


def put_cost_settings(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, body: CostSettingsIn
) -> CostSettingsOut:
    """Replace the whole cost configuration (FR-129). Member."""
    require_member(db, catalog_id, caller.user)
    row = store.ensure_cost(db, catalog_id)
    store.set_cost(row, body.model_dump())
    _audit(db, caller, catalog_id, "COST_SETTINGS_UPDATED", "cost_settings", row.id)
    _written(db, catalog_id)
    return _cost_out(db, catalog_id)


# --------------------------------------------------------------------------
# Filaments.
# --------------------------------------------------------------------------


def _filament_out(row: Filament) -> FilamentOut:
    return FilamentOut.model_validate(
        {**sections.filament_snapshot(row), "id": row.id, "key": row.key}
    )


def _filament(db: Session, catalog_id: uuid.UUID, key: str) -> Filament:
    row = db.scalar(
        select(Filament).where(
            Filament.catalog_id == catalog_id, Filament.key == key, Filament.active
        )
    )
    if row is None:
        raise InventoryItemNotFoundError("filament")
    return row


def list_filaments(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID
) -> list[FilamentOut]:
    """Every filament, by name. Member."""
    require_member(db, catalog_id, caller.user)
    rows = store.load(db, catalog_id).filaments.values()
    return [_filament_out(r) for r in sorted(rows, key=lambda r: r.name.lower())]


def _filament_values(
    body: FilamentFields | FilamentPatch, fields: set[str]
) -> dict[str, Any]:
    data = body.model_dump(include=fields)
    if "colors" in data:
        data["colors"] = [
            {"name": c["name"].strip(), "hex": c["hex"]} for c in data["colors"]
        ]
    if data.get("material"):
        data["material"] = data["material"].strip().upper()
    return data


def create_filament(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, body: FilamentCreate
) -> FilamentOut:
    """Add a filament product (FR-113). Member."""
    require_member(db, catalog_id, caller.user)
    key = _new_key(body.key, body.name)
    if key in store.load(db, catalog_id).filaments:
        raise InventoryKeyExistsError(key)
    row = store.create_filament(
        db, catalog_id, key, _filament_values(body, set(sections.FILAMENT_FIELDS))
    )
    db.flush()
    _audit(db, caller, catalog_id, "FILAMENT_CREATED", "filament", row.id, key=key)
    _written(db, catalog_id)
    return _filament_out(row)


def update_filament(
    db: Session,
    caller: CallerInfo,
    catalog_id: uuid.UUID,
    key: str,
    body: FilamentPatch,
) -> FilamentOut:
    """Edit a filament; only the fields sent change. Member."""
    require_member(db, catalog_id, caller.user)
    row = _filament(db, catalog_id, key)
    for name, value in _filament_values(body, body.model_fields_set).items():
        store.set_filament_field(row, name, value)
    _audit(db, caller, catalog_id, "FILAMENT_UPDATED", "filament", row.id, key=key)
    _written(db, catalog_id)
    return _filament_out(row)


def delete_filament(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, key: str
) -> None:
    """Remove a filament. Member."""
    require_member(db, catalog_id, caller.user)
    row = _filament(db, catalog_id, key)
    store.remove_filament(row)
    _audit(db, caller, catalog_id, "FILAMENT_DELETED", "filament", row.id, key=key)
    _written(db, catalog_id)


# --------------------------------------------------------------------------
# Supplies and purchases.
# --------------------------------------------------------------------------


def _purchase_out(row: SupplyPurchase) -> PurchaseOut:
    return PurchaseOut.model_validate(row, from_attributes=True)


def _supply_out(row: Supply, purchases: list[SupplyPurchase]) -> SupplyOut:
    ordered = sorted(
        purchases,
        key=lambda p: (p.purchased_on is None, -(p.purchased_on or _EPOCH).toordinal()),
    )
    return SupplyOut(
        id=row.id,
        key=row.key,
        name=row.name,
        unit=row.unit,
        category=row.category,
        description=row.description,
        photo_hash=row.photo_hash,
        photo_filename=row.key + store.PHOTO_TYPES.get(row.photo_media_type or "", "")
        if row.photo_hash
        else None,
        unit_price=store.unit_price(purchases),
        purchases=[_purchase_out(p) for p in ordered],
    )


_EPOCH = dt.date(1, 1, 1)


def _supply(db: Session, catalog_id: uuid.UUID, key: str) -> Supply:
    row = db.scalar(
        select(Supply).where(
            Supply.catalog_id == catalog_id, Supply.key == key, Supply.active
        )
    )
    if row is None:
        raise InventoryItemNotFoundError("supply")
    return row


def _purchases(db: Session, supply_id: uuid.UUID) -> list[SupplyPurchase]:
    return list(
        db.scalars(
            select(SupplyPurchase)
            .where(SupplyPurchase.supply_id == supply_id, SupplyPurchase.active)
            .order_by(SupplyPurchase.created_at)
        )
    )


def list_supplies(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID
) -> list[SupplyOut]:
    """Every supply with its derived unit price, by category then name."""
    require_member(db, catalog_id, caller.user)
    state = store.load(db, catalog_id)
    rows = sorted(
        state.supplies.values(),
        key=lambda r: ((r.category or "").lower(), r.name.lower()),
    )
    return [_supply_out(r, state.purchases.get(r.id, [])) for r in rows]


def get_supply(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, key: str
) -> SupplyOut:
    """One supply and its whole purchase history. Member."""
    require_member(db, catalog_id, caller.user)
    row = _supply(db, catalog_id, key)
    return _supply_out(row, _purchases(db, row.id))


def _purchase_values(body: PurchaseFields, fields: set[str]) -> dict[str, Any]:
    data = body.model_dump(include=fields)
    if data.get("url"):
        url = sections.clean_url(data["url"])
        if url is None:
            raise PurchaseUrlInvalidError
        data["url"] = url
    elif "url" in data:
        data["url"] = None
    return data


def create_supply(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, body: SupplyCreate
) -> SupplyOut:
    """Add a supply, with any first purchases (FR-116). Member."""
    require_member(db, catalog_id, caller.user)
    key = _new_key(body.key, body.name)
    if key in store.load(db, catalog_id).supplies:
        raise InventoryKeyExistsError(key)
    purchases = [
        _purchase_values(p, set(PurchaseFields.model_fields)) for p in body.purchases
    ]
    row = store.create_supply(
        db,
        catalog_id,
        key,
        body.model_dump(include=set(SupplyFields.model_fields)) | {"photo": None},
    )
    db.flush()
    for values in purchases:
        db.add(SupplyPurchase(supply_id=row.id, **values))
    db.flush()
    _audit(db, caller, catalog_id, "SUPPLY_CREATED", "supply", row.id, key=key)
    _written(db, catalog_id)
    return _supply_out(row, _purchases(db, row.id))


def update_supply(
    db: Session,
    caller: CallerInfo,
    catalog_id: uuid.UUID,
    key: str,
    body: SupplyPatch,
) -> SupplyOut:
    """Edit a supply; only the fields sent change. Member."""
    require_member(db, catalog_id, caller.user)
    row = _supply(db, catalog_id, key)
    for name, value in body.model_dump(include=body.model_fields_set).items():
        store.set_supply_field(db, row, name, value)
    _audit(db, caller, catalog_id, "SUPPLY_UPDATED", "supply", row.id, key=key)
    _written(db, catalog_id)
    return _supply_out(row, _purchases(db, row.id))


def delete_supply(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, key: str
) -> None:
    """Remove a supply with its purchases and photo (FR-125). Member."""
    require_member(db, catalog_id, caller.user)
    row = _supply(db, catalog_id, key)
    store.remove_supply(db, row)
    _audit(db, caller, catalog_id, "SUPPLY_DELETED", "supply", row.id, key=key)
    _written(db, catalog_id)


def add_purchase(
    db: Session,
    caller: CallerInfo,
    catalog_id: uuid.UUID,
    key: str,
    body: PurchaseFields,
) -> PurchaseOut:
    """Record a purchase (FR-117). Member."""
    require_member(db, catalog_id, caller.user)
    supply = _supply(db, catalog_id, key)
    row = SupplyPurchase(
        supply_id=supply.id,
        **_purchase_values(body, set(PurchaseFields.model_fields)),
    )
    db.add(row)
    db.flush()
    _audit(db, caller, catalog_id, "PURCHASE_ADDED", "supply_purchase", row.id, key=key)
    _written(db, catalog_id)
    return _purchase_out(row)


def _purchase(
    db: Session, caller: CallerInfo, purchase_id: uuid.UUID
) -> tuple[SupplyPurchase, Supply]:
    found = db.execute(
        select(SupplyPurchase, Supply)
        .join(Supply, Supply.id == SupplyPurchase.supply_id)
        .where(SupplyPurchase.id == purchase_id, SupplyPurchase.active, Supply.active)
    ).first()
    if found is None:
        raise InventoryItemNotFoundError("purchase")
    try:
        require_member(db, found[1].catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise InventoryItemNotFoundError("purchase") from exc
    return found[0], found[1]


def update_purchase(
    db: Session, caller: CallerInfo, purchase_id: uuid.UUID, body: PurchaseFields
) -> PurchaseOut:
    """Edit a purchase; only the fields sent change. Member."""
    row, supply = _purchase(db, caller, purchase_id)
    for name, value in _purchase_values(body, body.model_fields_set).items():
        setattr(row, name, value)
    _audit(db, caller, supply.catalog_id, "PURCHASE_UPDATED", "supply_purchase", row.id)
    _written(db, supply.catalog_id)
    return _purchase_out(row)


def delete_purchase(db: Session, caller: CallerInfo, purchase_id: uuid.UUID) -> None:
    """Remove a purchase. Member."""
    row, supply = _purchase(db, caller, purchase_id)
    row.active = False
    _audit(db, caller, supply.catalog_id, "PURCHASE_DELETED", "supply_purchase", row.id)
    _written(db, supply.catalog_id)


def set_supply_photo(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, key: str, data: bytes
) -> SupplyOut:
    """Attach or replace the photo; the old one goes (FR-123, FR-124)."""
    require_member(db, catalog_id, caller.user)
    row = _supply(db, catalog_id, key)
    media_type = store.sniff_photo(data)
    if media_type is None:
        raise SupplyPhotoInvalidError
    sha, _ = storage.save_bytes(data, catalog_id)
    store.set_photo(row, sha, media_type)
    _audit(db, caller, catalog_id, "SUPPLY_PHOTO_SET", "supply", row.id, key=key)
    _written(db, catalog_id)
    return _supply_out(row, _purchases(db, row.id))


def remove_supply_photo(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, key: str
) -> None:
    """Remove the photo. Member."""
    require_member(db, catalog_id, caller.user)
    row = _supply(db, catalog_id, key)
    store.clear_photo(row)
    _audit(db, caller, catalog_id, "SUPPLY_PHOTO_REMOVED", "supply", row.id, key=key)
    _written(db, catalog_id)


def open_supply_photo(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, key: str
) -> tuple[str, str, str]:
    """The photo's storage key, media type and hash. Member."""
    require_member(db, catalog_id, caller.user)
    row = _supply(db, catalog_id, key)
    if not row.photo_storage_key or not row.photo_media_type or not row.photo_hash:
        raise InventoryItemNotFoundError("photo")
    return row.photo_storage_key, row.photo_media_type, row.photo_hash


# --------------------------------------------------------------------------
# The file: differences, upload, export.
# --------------------------------------------------------------------------


def review(db: Session, caller: CallerInfo, catalog_id: uuid.UUID) -> InventoryReview:
    """The differences with the last catalog.yaml read (FR-291). Member."""
    require_member(db, catalog_id, caller.user)
    row = store.cost_row(db, catalog_id)
    diffs = db.scalars(
        select(InventoryDiff)
        .where(InventoryDiff.catalog_id == catalog_id)
        .order_by(InventoryDiff.section, InventoryDiff.item_key, InventoryDiff.field)
    ).all()
    return InventoryReview(
        seeded=row is not None,
        compared=row is not None and row.source_inventory is not None,
        differences=[
            InventoryDiffOut.model_validate(d, from_attributes=True) for d in diffs
        ],
    )


def _diff(db: Session, caller: CallerInfo, diff_id: uuid.UUID) -> InventoryDiff:
    diff = db.get(InventoryDiff, diff_id)
    if diff is None:
        raise InventoryDiffNotFoundError
    try:
        require_member(db, diff.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise InventoryDiffNotFoundError from exc
    return diff


def take_from_file(db: Session, caller: CallerInfo, diff_id: uuid.UUID) -> None:
    """Apply the file's side of one difference. Member."""
    diff = _diff(db, caller, diff_id)
    catalog_id = diff.catalog_id
    _audit(
        db, caller, catalog_id, "INVENTORY_DIFF_TAKEN", "inventory_diff", diff.id,
        section=diff.section.value, key=diff.item_key, field=diff.field,
    )  # fmt: skip
    inventory_sync.take_from_file(db, catalog_id, diff)
    db.commit()


def keep_web(db: Session, caller: CallerInfo, diff_id: uuid.UUID) -> None:
    """Keep the web's value; listed until the two agree. Member."""
    diff = _diff(db, caller, diff_id)
    diff.kept = True
    _audit(
        db, caller, diff.catalog_id, "INVENTORY_DIFF_KEPT", "inventory_diff", diff.id,
        section=diff.section.value, key=diff.item_key, field=diff.field,
    )  # fmt: skip
    db.commit()


class _Warnings:
    def __init__(self) -> None:
        self.stats: dict[str, int] = {}
        self.messages: list[str] = []

    def warn(self, code: str, message: str, **details: object) -> None:  # noqa: ARG002
        self.messages.append(message)


def import_file(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, text: str
) -> InventoryImported:
    """A hosted catalog's catalog.yaml: imported once, compared after (FR-126)."""
    catalog, _ = require_member(db, catalog_id, caller.user)
    if catalog.source_type is not SourceType.HOSTED:
        raise NotAHostedCatalogError
    parsed, warnings = inventory_sync.read_text(text)
    if warnings and parsed.empty:
        raise InventoryFileInvalidError(warnings[0])
    outcome = _Warnings()
    inventory_sync.apply_inventory(
        db, catalog_id, inventory_sync.StagedInventory(parsed, text), outcome
    )
    row = store.ensure_cost(db, catalog_id)
    _audit(db, caller, catalog_id, "INVENTORY_IMPORTED", "cost_settings", row.id)
    db.commit()
    return InventoryImported(
        imported=bool(outcome.stats.get("inventory_imported")),
        differences=outcome.stats.get("inventory_differences", 0),
        warnings=warnings,
    )


def export_file(db: Session, caller: CallerInfo, catalog_id: uuid.UUID) -> str:
    """catalog.yaml with the web's inventory, the rest preserved (FR-292)."""
    require_member(db, catalog_id, caller.user)
    row = store.cost_row(db, catalog_id)
    source = (
        ParsedInventory.from_json(row.source_inventory)
        if row and row.source_inventory
        else ParsedInventory()
    )
    return export.render(
        row.source_yaml if row else None, source, store.load(db, catalog_id)
    )
