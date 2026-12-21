"""Reading the inventory as snapshots and writing snapshots back.

The sync's first import, a difference taken from the file, and the web
forms all end here, so a value has one way into the database.
"""

import datetime as dt
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.inventory import sections
from app.inventory.models import CostSettings, Filament, Supply, SupplyPurchase
from app.inventory.sections import Snapshot

PHOTO_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


def sniff_photo(data: bytes) -> str | None:
    """The image type by magic bytes, never by name (FR-123)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in {b"GIF87a", b"GIF89a"}:
        return "image/gif"
    return None


@dataclass
class State:
    """A catalog's whole inventory, loaded once."""

    cost: CostSettings | None
    filaments: dict[str, Filament]
    supplies: dict[str, Supply]
    purchases: dict[uuid.UUID, list[SupplyPurchase]] = field(
        default_factory=dict[uuid.UUID, list[SupplyPurchase]]
    )

    @property
    def seeded(self) -> bool:
        """Imported or edited once: from then on the database owns it."""
        return self.cost is not None

    def cost_snapshot(self) -> Snapshot:
        """The cost settings as a snapshot."""
        return sections.cost_snapshot(self.cost)

    def filament_snapshots(self) -> dict[str, Snapshot]:
        """Every filament as a snapshot, by key."""
        return {k: sections.filament_snapshot(r) for k, r in self.filaments.items()}

    def supply_snapshots(self) -> dict[str, Snapshot]:
        """Every supply as a snapshot, by key."""
        return {
            k: sections.supply_snapshot(r, self.purchases.get(r.id, []))
            for k, r in self.supplies.items()
        }


def cost_row(db: Session, catalog_id: uuid.UUID) -> CostSettings | None:
    """The live cost settings, or None while unseeded."""
    return db.scalar(
        select(CostSettings).where(
            CostSettings.catalog_id == catalog_id, CostSettings.active
        )
    )


def load(db: Session, catalog_id: uuid.UUID) -> State:
    """Everything the catalog has, in one pass."""
    filaments = db.scalars(
        select(Filament).where(Filament.catalog_id == catalog_id, Filament.active)
    ).all()
    supplies = db.scalars(
        select(Supply).where(Supply.catalog_id == catalog_id, Supply.active)
    ).all()
    purchases: dict[uuid.UUID, list[SupplyPurchase]] = defaultdict(list)
    if supplies:
        for row in db.scalars(
            select(SupplyPurchase)
            .where(
                SupplyPurchase.supply_id.in_([s.id for s in supplies]),
                SupplyPurchase.active,
            )
            .order_by(SupplyPurchase.created_at)
        ):
            purchases[row.supply_id].append(row)
    return State(
        cost=cost_row(db, catalog_id),
        filaments={r.key: r for r in filaments},
        supplies={r.key: r for r in supplies},
        purchases=dict(purchases),
    )


def ensure_cost(db: Session, catalog_id: uuid.UUID) -> CostSettings:
    """The cost settings row, created with the defaults if absent."""
    row = cost_row(db, catalog_id)
    if row is None:
        row = CostSettings(catalog_id=catalog_id)
        set_cost(row, sections.default_cost())
        db.add(row)
        db.flush()
    return row


def set_cost_field(row: CostSettings, name: str, value: Any) -> None:  # noqa: ANN401
    """One cost field from its snapshot value."""
    if name == "currency":
        row.currency = str(value or "$")[:8]
    elif name == "filament_per_kg_by_type":
        row.filament_per_kg_by_type = {
            str(k).upper(): str(Decimal(str(v))) for k, v in (value or {}).items()
        }
    elif name.startswith("failure_risk_"):
        level = name.removeprefix("failure_risk_")
        setattr(row, name, sections.decimal_in(value or sections.RISK_DEFAULTS[level]))
    else:
        setattr(row, name, sections.decimal_in(value))


def set_cost(row: CostSettings, snap: Snapshot) -> None:
    """Every cost field from a snapshot."""
    for name in sections.COST_FIELDS:
        set_cost_field(row, name, snap.get(name))


def set_filament_field(row: Filament, name: str, value: Any) -> None:  # noqa: ANN401
    """One filament field from its snapshot value."""
    if name == "price_per_kg":
        row.price_per_kg = sections.decimal_in(value)
    elif name == "colors":
        row.colors = [
            {"name": c.get("name") or "", "hex": c.get("hex")} for c in value or []
        ]
    elif name == "name":
        row.name = str(value or row.key)[:200]
    else:
        setattr(row, name, value)


def create_filament(
    db: Session, catalog_id: uuid.UUID, key: str, snap: Snapshot
) -> Filament:
    """A new filament from a snapshot."""
    row = Filament(catalog_id=catalog_id, key=key, name=key)
    for name in sections.FILAMENT_FIELDS:
        set_filament_field(row, name, snap.get(name))
    db.add(row)
    return row


def _new_purchase(supply_id: uuid.UUID, snap: Snapshot) -> SupplyPurchase:
    date = snap.get("date")
    return SupplyPurchase(
        supply_id=supply_id,
        purchased_on=dt.date.fromisoformat(date) if date else None,
        url=sections.clean_url(snap.get("url")),
        notes=snap.get("notes"),
        package_price=sections.decimal_in(snap.get("package_price")),
        package_quantity=sections.decimal_in(snap.get("package_quantity")),
        counts_toward_price=snap.get("counts_toward_price") is not False,
    )


def set_supply_field(
    db: Session,
    row: Supply,
    name: str,
    value: Any,  # noqa: ANN401
) -> None:
    """One supply field from its snapshot value; purchases are replaced whole."""
    if name == "purchases":
        db.flush()
        for old in db.scalars(
            select(SupplyPurchase).where(
                SupplyPurchase.supply_id == row.id, SupplyPurchase.active
            )
        ):
            old.active = False
        for snap in value or []:
            db.add(_new_purchase(row.id, snap))
    elif name == "photo":
        set_photo(row, value["hash"], value["media_type"]) if value else clear_photo(
            row
        )
    elif name == "name":
        row.name = str(value or row.key)[:200]
    elif name == "unit":
        row.unit = str(value or "piece")[:60]
    else:
        setattr(row, name, value)


def set_photo(row: Supply, sha: str, media_type: str) -> None:
    """Point the supply at a stored photo.

    The previous one is dropped, so a PNG replaced by a WebP leaves
    nothing behind (FR-124).
    """
    row.photo_hash = sha
    row.photo_storage_key = storage.blob_key(row.catalog_id, sha)
    row.photo_media_type = media_type


def clear_photo(row: Supply) -> None:
    """The supply has no photo (FR-125)."""
    row.photo_hash = None
    row.photo_storage_key = None
    row.photo_media_type = None


def create_supply(
    db: Session, catalog_id: uuid.UUID, key: str, snap: Snapshot
) -> Supply:
    """A new supply and its purchases from a snapshot."""
    row = Supply(id=uuid.uuid4(), catalog_id=catalog_id, key=key, name=key)
    db.add(row)
    for name in sections.SUPPLY_FIELDS:
        if name != "purchases":
            set_supply_field(db, row, name, snap.get(name))
    db.flush()
    for purchase in snap.get("purchases") or []:
        db.add(_new_purchase(row.id, purchase))
    return row


def remove_filament(row: Filament) -> None:
    """Soft-delete a filament."""
    row.active = False


def remove_supply(db: Session, row: Supply) -> None:
    """Soft-delete a supply, its purchases and its photo (FR-125)."""
    row.active = False
    clear_photo(row)
    for purchase in db.scalars(
        select(SupplyPurchase).where(
            SupplyPurchase.supply_id == row.id, SupplyPurchase.active
        )
    ):
        purchase.active = False


def unit_price(purchases: list[SupplyPurchase]) -> Decimal | None:
    """Total spent over total units on the counted purchases (FR-118).

    Quantity-weighted: $20 for 100 and $5 for 10 is 22.7 cents, not the
    35 an average of the two rates would say.
    """
    spent = Decimal(0)
    units = Decimal(0)
    for p in purchases:
        if (
            p.counts_toward_price
            and p.package_price is not None
            and p.package_quantity is not None
            and p.package_quantity > 0
        ):
            spent += p.package_price
            units += p.package_quantity
    return spent / units if units > 0 else None
