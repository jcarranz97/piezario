"""A ``catalog.yaml`` carrying the web's inventory (FR-292).

Starts from the last file read from the repository and edits only the
three sections, in place, through a round-trip parser: every other key
and every comment survives, and so do the comments inside a section
wherever the entry they sit on still exists. Committing the result
brings the repository back in line, and the next sync finds no
differences.
"""

import datetime as dt
import io
from decimal import Decimal
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from app.inventory import sections, store
from app.inventory.sections import ParsedInventory

LEGACY_COST_KEYS = ("efficiency_factor", "packaging_cost")
LEGACY_FILAMENT_KEYS = ("type", "color", "colour", "pricePerKg")
LEGACY_SUPPLY_KEYS = ("price", "package_price", "package_qty", "url", "notes")


def _yaml() -> YAML:
    y = YAML()
    y.preserve_quotes = True
    y.width = 4096
    y.indent(mapping=2, sequence=4, offset=2)
    return y


def _number(value: Decimal | float | None) -> int | float | None:
    if value is None:
        return None
    number = Decimal(str(value)).normalize()
    return int(number) if number == number.to_integral_value() else float(number)


FILAMENT_ORDER = ("id", "name", "material", "brand", "price_per_kg", "notes", "colors")
SUPPLY_ORDER = ("id", "name", "unit", "category", "description", "image", "purchases")


def _put(
    target: CommentedMap,
    key: str,
    value: Any,  # noqa: ANN401
    order: tuple[str, ...] = (),
) -> None:
    """Set in place, keeping the key's position and comment; None removes.

    A key not there yet goes before the first one that follows it in
    ``order``, so it never lands after a block's trailing comment.
    """
    if value is None or value == "":
        target.pop(key, None)
    elif key in target:
        if target[key] != value:
            target[key] = value
    else:
        later = order[order.index(key) + 1 :] if key in order else ()
        position = next(
            (i for i, existing in enumerate(target) if existing in later), None
        )
        if position is None:
            target[key] = value
        else:
            target.insert(position, key, value)


def _cost(target: CommentedMap, state: store.State) -> None:
    snap = state.cost_snapshot()
    for key in LEGACY_COST_KEYS:
        target.pop(key, None)
    _put(target, "currency", snap["currency"])
    _put(target, "filament_per_kg", _number(snap["filament_per_kg"]))
    by_type = target.get("filament_per_kg_by_type")
    if not isinstance(by_type, CommentedMap):
        by_type = CommentedMap()
    for material in [
        k for k in by_type if str(k).upper() not in snap["filament_per_kg_by_type"]
    ]:
        del by_type[material]
    for material, rate in snap["filament_per_kg_by_type"].items():
        existing = next((k for k in by_type if str(k).upper() == material), material)
        _put(by_type, existing, _number(rate))
    _put(target, "filament_per_kg_by_type", by_type or None)
    risk = target.get("failure_risk")
    if not isinstance(risk, CommentedMap):
        risk = CommentedMap()
    for level in ("low", "medium", "high"):
        _put(risk, level, _number(snap[f"failure_risk_{level}"]))
    target["failure_risk"] = risk
    for name in (
        "printer_price",
        "maintenance_cost",
        "lifespan_hours",
        "power_watts",
        "electricity_per_kwh",
        "labor_per_hour",
        "shipping_cost",
        "markup_percent",
        "tax_percent",
    ):
        _put(target, name, _number(snap[name]))


def _entries(doc: CommentedMap, name: str) -> CommentedSeq:
    seq = doc.get(name)
    if not isinstance(seq, CommentedSeq):
        seq = CommentedSeq()
        doc[name] = seq
    return seq


def _sync_list(
    seq: CommentedSeq,
    wanted: dict[str, Any],
    write: Any,  # noqa: ANN401
) -> None:
    """Update entries in place by key, drop the gone ones, append the new."""
    seen: set[str] = set()
    for index in reversed(range(len(seq))):
        entry = seq[index]
        key = (
            sections.kebab(str(entry.get("id") or ""))
            if isinstance(entry, CommentedMap)
            else ""
        )
        if key not in wanted or key in seen:
            del seq[index]
            continue
        seen.add(key)
    for entry in seq:
        key = sections.kebab(str(entry.get("id")))
        write(entry, key, wanted[key])
    for key, row in wanted.items():
        if key not in seen:
            entry = CommentedMap()
            write(entry, key, row)
            seq.append(entry)


def _filament(entry: CommentedMap, key: str, snap: dict[str, Any]) -> None:
    for legacy in LEGACY_FILAMENT_KEYS:
        entry.pop(legacy, None)
    _put(entry, "id", key, FILAMENT_ORDER)
    _put(entry, "name", snap["name"], FILAMENT_ORDER)
    _put(entry, "material", snap["material"], FILAMENT_ORDER)
    _put(entry, "brand", snap["brand"], FILAMENT_ORDER)
    _put(entry, "price_per_kg", _number(snap["price_per_kg"]), FILAMENT_ORDER)
    _put(entry, "notes", snap["notes"], FILAMENT_ORDER)
    colors = CommentedSeq()
    for color in snap["colors"]:
        item = CommentedMap()
        _put(item, "name", color.get("name"))
        _put(item, "hex", color.get("hex"))
        colors.append(item)
    current = sections.parse_colors(entry.get("colors"), None)
    if current != snap["colors"]:
        _put(entry, "colors", colors or None, FILAMENT_ORDER)


def _purchase(snap: dict[str, Any]) -> CommentedMap:
    out = CommentedMap()
    if snap["date"]:
        out["date"] = dt.date.fromisoformat(snap["date"])
    _put(out, "url", snap["url"])
    _put(out, "notes", snap["notes"])
    _put(out, "package_price", _number(snap["package_price"]))
    _put(out, "package_qty", _number(snap["package_quantity"]))
    if not snap["counts_toward_price"]:
        out["use_for_price"] = False
    return out


def _supply_writer(source: ParsedInventory):  # noqa: ANN202
    file_supplies = source.supplies or {}

    def write(entry: CommentedMap, key: str, snap: dict[str, Any]) -> None:
        for legacy in LEGACY_SUPPLY_KEYS:
            entry.pop(legacy, None)
        _put(entry, "id", key, SUPPLY_ORDER)
        _put(entry, "name", snap["name"], SUPPLY_ORDER)
        _put(entry, "unit", snap["unit"], SUPPLY_ORDER)
        _put(entry, "category", snap["category"], SUPPLY_ORDER)
        _put(entry, "description", snap["description"], SUPPLY_ORDER)
        photo = snap["photo"]
        image = None
        if photo:
            in_file = file_supplies.get(key, {}).get("photo")
            same = in_file and in_file["hash"] == photo["hash"]
            image = source.images.get(key) if same else None
            image = image or key + store.PHOTO_TYPES.get(photo["media_type"], "")
        _put(entry, "image", image, SUPPLY_ORDER)
        file_purchases = file_supplies.get(key, {}).get("purchases")
        if file_purchases != snap["purchases"] or "purchases" not in entry:
            seq = CommentedSeq(_purchase(p) for p in snap["purchases"])
            _put(entry, "purchases", seq or None, SUPPLY_ORDER)

    return write


def render(source_yaml: str | None, source: ParsedInventory, state: store.State) -> str:
    """The repository's file with the three sections replaced by the web's."""
    y = _yaml()
    doc: Any = None
    if source_yaml:
        try:
            doc = y.load(source_yaml)
        except Exception:
            doc = None
    if not isinstance(doc, CommentedMap):
        doc = CommentedMap()
    cost = doc.get("cost")
    if not isinstance(cost, CommentedMap):
        cost = CommentedMap()
        doc["cost"] = cost
    _cost(cost, state)
    _sync_list(_entries(doc, "filaments"), state.filament_snapshots(), _filament)
    _sync_list(
        _entries(doc, "supplies"), state.supply_snapshots(), _supply_writer(source)
    )
    out = io.StringIO()
    y.dump(doc, out)
    return out.getvalue()
