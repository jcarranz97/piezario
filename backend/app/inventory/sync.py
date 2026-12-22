"""``catalog.yaml``'s inventory against the database (FR-126, FR-291).

The first sync that finds the sections while the catalog is unseeded
imports them. Every later one only compares: the differences are stored,
listed on the Sync tab, and applied one at a time by a member's choice.
"""

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import yaml
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import storage
from app.config import settings
from app.inventory import sections, store
from app.inventory.models import DiffKind, InventoryDiff, InventorySection
from app.inventory.sections import ParsedInventory, Snapshot


class Warner(Protocol):
    """The sync's outcome, as far as this module needs it."""

    stats: dict[str, int]

    def warn(self, code: str, message: str, **details: object) -> None:
        """Record a warning."""
        ...


@dataclass
class StagedInventory:
    """What the checkout's ``catalog.yaml`` says, photos already stored."""

    parsed: ParsedInventory
    text: str | None


def read_text(text: str) -> tuple[ParsedInventory, list[str]]:
    """Parse a ``catalog.yaml``'s inventory; a YAML error is a warning."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return ParsedInventory(), [f"catalog.yaml could not be read: {exc}"]
    parsed = sections.parse(data)
    return parsed, parsed.warnings


def _stage_photos(
    catalog_id: uuid.UUID, root: Path, parsed: ParsedInventory, outcome: Warner
) -> None:
    """Store each supply's photo by content and put its hash in the snapshot."""
    if parsed.supplies is None:
        return
    folder = (root / parsed.images_dir).resolve()
    if not folder.is_relative_to(root.resolve()):
        return
    for key, name in parsed.images.items():
        path = folder / name
        if path.is_symlink() or not path.is_file():
            outcome.warn(
                "SUPPLY_PHOTO_MISSING",
                f"Supply '{key}' names a photo '{name}' that is not in the repository.",
                key=key,
                filename=name,
            )
            continue
        if path.stat().st_size > settings.MAX_SUPPLY_PHOTO_BYTES:
            outcome.warn(
                "SUPPLY_PHOTO_INVALID",
                f"The photo of supply '{key}' is too large; skipped.",
                key=key,
                filename=name,
            )
            continue
        data = path.read_bytes()
        media_type = store.sniff_photo(data)
        if media_type is None:
            outcome.warn(
                "SUPPLY_PHOTO_INVALID",
                f"The photo of supply '{key}' is not an image; skipped.",
                key=key,
                filename=name,
            )
            continue
        sha, _ = storage.save_bytes(data, catalog_id)
        parsed.supplies[key]["photo"] = {"hash": sha, "media_type": media_type}


def stage_inventory(
    catalog_id: uuid.UUID,
    root: Path,
    outcome: Warner,
    leave_out: Collection[InventorySection] = (),
) -> StagedInventory:
    """Read the checkout's ``catalog.yaml``, before the transaction.

    The sections in ``leave_out`` are as if the file did not have them.
    """
    path = root / "catalog.yaml"
    if not path.is_file():
        return StagedInventory(ParsedInventory(), None)
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return StagedInventory(ParsedInventory(), None)
    parsed, warnings = read_text(text)
    for message in warnings:
        outcome.warn("INVENTORY_NOT_READ", message, detail=message)
    if InventorySection.COST in leave_out:
        parsed.cost = None
    if InventorySection.FILAMENTS in leave_out:
        parsed.filaments = None
    if InventorySection.SUPPLIES in leave_out:
        parsed.supplies, parsed.images = None, {}
    _stage_photos(catalog_id, root, parsed, outcome)
    return StagedInventory(parsed, text)


# --------------------------------------------------------------------------
# Seeding and comparing.
# --------------------------------------------------------------------------


def seed(db: Session, catalog_id: uuid.UUID, parsed: ParsedInventory) -> None:
    """Import every section the file has into an unseeded catalog."""
    row = store.ensure_cost(db, catalog_id)
    if parsed.cost is not None:
        store.set_cost(row, parsed.cost)
    for key, snap in (parsed.filaments or {}).items():
        store.create_filament(db, catalog_id, key, snap)
    for key, snap in (parsed.supplies or {}).items():
        store.create_supply(db, catalog_id, key, snap)
    db.flush()


def _compare_items(
    section: InventorySection,
    fields: tuple[str, ...],
    file_items: dict[str, Snapshot],
    web_items: dict[str, Snapshot],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for key in sorted(file_items.keys() | web_items.keys()):
        in_file, in_web = file_items.get(key), web_items.get(key)
        if in_web is None:
            out.append(
                {
                    "section": section,
                    "item_key": key,
                    "field": "",
                    "kind": DiffKind.ONLY_IN_FILE,
                    "file_value": in_file,
                    "web_value": None,
                }
            )
        elif in_file is None:
            out.append(
                {
                    "section": section,
                    "item_key": key,
                    "field": "",
                    "kind": DiffKind.ONLY_IN_WEB,
                    "file_value": None,
                    "web_value": in_web,
                }
            )
        else:
            out.extend(
                {
                    "section": section,
                    "item_key": key,
                    "field": name,
                    "kind": DiffKind.CHANGED,
                    "file_value": in_file.get(name),
                    "web_value": in_web.get(name),
                }
                for name in fields
                if in_file.get(name) != in_web.get(name)
            )
    return out  # fmt: skip


def differences(parsed: ParsedInventory, state: store.State) -> list[dict[str, Any]]:
    """Every way the file and the database disagree, section by section.

    An absent or malformed section says nothing and is not compared.
    """
    out: list[dict[str, Any]] = []
    if parsed.cost is not None:
        web = state.cost_snapshot()
        out.extend(
            {
                "section": InventorySection.COST,
                "item_key": "",
                "field": name,
                "kind": DiffKind.CHANGED,
                "file_value": parsed.cost[name],
                "web_value": web[name],
            }
            for name in sections.COST_FIELDS
            if parsed.cost[name] != web[name]
        )
    if parsed.filaments is not None:
        out += _compare_items(
            InventorySection.FILAMENTS,
            sections.FILAMENT_FIELDS,
            parsed.filaments,
            state.filament_snapshots(),
        )
    if parsed.supplies is not None:
        out += _compare_items(
            InventorySection.SUPPLIES,
            sections.SUPPLY_FIELDS,
            parsed.supplies,
            state.supply_snapshots(),
        )
    return out


def record_differences(
    db: Session, catalog_id: uuid.UUID, parsed: ParsedInventory
) -> int:
    """Bring the stored differences up to date, in place.

    A difference that persists keeps its id, so a page showing it can
    still act on it; a member's choice of the web's value is kept while
    the file still says the same thing.
    """
    db.flush()
    existing = {
        (d.section, d.item_key, d.field): d
        for d in db.scalars(
            select(InventoryDiff).where(InventoryDiff.catalog_id == catalog_id)
        )
    }
    found = differences(parsed, store.load(db, catalog_id))
    for diff in found:
        row = existing.pop((diff["section"], diff["item_key"], diff["field"]), None)
        if row is None:
            db.add(InventoryDiff(catalog_id=catalog_id, **diff))
            continue
        if row.kind is not diff["kind"] or _canon(row.file_value) != _canon(
            diff["file_value"]
        ):
            row.kept = False
        row.kind = diff["kind"]
        row.file_value = diff["file_value"]
        row.web_value = diff["web_value"]
    for gone in existing.values():
        db.delete(gone)
    db.flush()
    return len(found)


def _canon(value: object) -> str:
    return yaml.safe_dump(value, sort_keys=True)


def apply_inventory(
    db: Session, catalog_id: uuid.UUID, staged: StagedInventory, outcome: Warner
) -> None:
    """Seed an unseeded catalog, or compare a seeded one (FR-126, FR-291)."""
    parsed = staged.parsed
    row = store.cost_row(db, catalog_id)
    if row is None:
        if parsed.empty:
            return
        seed(db, catalog_id, parsed)
        row = store.ensure_cost(db, catalog_id)
        outcome.stats["inventory_imported"] = 1
    if staged.text is not None:
        row.source_yaml = staged.text
    row.source_inventory = None if parsed.empty else parsed.to_json()
    outcome.stats["inventory_differences"] = refresh(db, catalog_id)


def refresh(db: Session, catalog_id: uuid.UUID) -> int:
    """Recompute the differences against the last file read.

    Every edit on the web calls this, so a difference disappears once
    the two agree.
    """
    row = store.cost_row(db, catalog_id)
    if row is None or row.source_inventory is None:
        db.execute(delete(InventoryDiff).where(InventoryDiff.catalog_id == catalog_id))
        return 0
    return record_differences(
        db, catalog_id, ParsedInventory.from_json(row.source_inventory)
    )


def take_from_file(db: Session, catalog_id: uuid.UUID, diff: InventoryDiff) -> None:
    """Make the database say what the file says, for this one difference."""
    store.ensure_cost(db, catalog_id)
    state = store.load(db, catalog_id)
    if diff.section is InventorySection.COST:
        store.set_cost_field(store.ensure_cost(db, catalog_id), diff.field,
                             diff.file_value)  # fmt: skip
    elif diff.section is InventorySection.FILAMENTS:
        row = state.filaments.get(diff.item_key)
        if diff.kind is DiffKind.ONLY_IN_FILE and row is None:
            store.create_filament(db, catalog_id, diff.item_key, diff.file_value)
        elif diff.kind is DiffKind.ONLY_IN_WEB and row is not None:
            store.remove_filament(row)
        elif row is not None:
            store.set_filament_field(row, diff.field, diff.file_value)
    else:
        supply = state.supplies.get(diff.item_key)
        if diff.kind is DiffKind.ONLY_IN_FILE and supply is None:
            store.create_supply(db, catalog_id, diff.item_key, diff.file_value)
        elif diff.kind is DiffKind.ONLY_IN_WEB and supply is not None:
            store.remove_supply(db, supply)
        elif supply is not None:
            store.set_supply_field(db, supply, diff.field, diff.file_value)
    refresh(db, catalog_id)
