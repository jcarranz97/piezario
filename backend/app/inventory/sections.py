"""The inventory sections of ``catalog.yaml``, as comparable snapshots.

One canonical, JSON-ready shape per item serves three jobs: what the
file says (``parse``), what the database says (``*_snapshot``), and the
values a difference carries (FR-291). Comparing two snapshots is plain
equality, so the file and the database disagree exactly when a member
would see a different number.

Parsing follows the desktop app's reader field for field, legacy
spellings included (FR-121), so a ``catalog.yaml`` that priced there
imports here unchanged.
"""

import datetime as dt
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlparse

from app.inventory.models import CostSettings, Filament, Supply, SupplyPurchase

Snapshot = dict[str, Any]

RISK_DEFAULTS = {"low": 1.1, "medium": 1.3, "high": 1.7}  # FR-130

# Cost fields that are a non-negative amount, or null. The rates that are
# meaningless at zero are read as positive-or-null, as the desktop did.
POSITIVE_COST_FIELDS = ("filament_per_kg", "labor_per_hour", "tax_percent")
AMOUNT_COST_FIELDS = (
    "printer_price",
    "maintenance_cost",
    "lifespan_hours",
    "power_watts",
    "electricity_per_kwh",
    "shipping_cost",
    "markup_percent",
)
COST_FIELDS = (
    "currency",
    "filament_per_kg",
    "filament_per_kg_by_type",
    "failure_risk_low",
    "failure_risk_medium",
    "failure_risk_high",
    *AMOUNT_COST_FIELDS[:5],
    "labor_per_hour",
    "shipping_cost",
    "markup_percent",
    "tax_percent",
)
FILAMENT_FIELDS = ("name", "material", "brand", "price_per_kg", "notes", "colors")
SUPPLY_FIELDS = ("name", "unit", "category", "description", "photo", "purchases")
HEX = re.compile(r"^#?[0-9a-fA-F]{3,8}$")


def kebab(value: str) -> str:
    """Lower-kebab form of an identifier (FR-127): "PLA Basic" to "pla-basic"."""
    ascii_ = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_.lower()).strip("-")[:120]


def clean_url(value: object) -> str | None:
    """An http(s) URL, or None (FR-120). Anything else is never a link."""
    text = _string(value)
    if text is None:
        return None
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return text[:700]


def _string(value: object) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float | Decimal):
        return str(value)
    if isinstance(value, str):
        return value.strip() or None
    return None


def _number(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    if not number.is_finite():
        return None
    return float(number)


def _non_negative(value: object) -> float | None:
    number = _number(value)
    return number if number is not None and number >= 0 else None


def _positive(value: object) -> float | None:
    number = _number(value)
    return number if number is not None and number > 0 else None


def _date(value: object) -> str | None:
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    text = _string(value)
    if text and re.match(r"^\d{4}-\d{2}-\d{2}", text):
        try:
            return dt.date.fromisoformat(text[:10]).isoformat()
        except ValueError:
            return None
    return None


def _decimal_out(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def sort_purchases(rows: list[Snapshot]) -> list[Snapshot]:
    """Newest first; undated ones last, in their original order."""
    indexed = list(enumerate(rows))
    dated = sorted(
        (p for p in indexed if p[1]["date"]), key=lambda p: (p[1]["date"], -p[0])
    )
    dated.reverse()
    undated = [p for p in indexed if not p[1]["date"]]
    return [row for _, row in dated + undated]


# --------------------------------------------------------------------------
# The file.
# --------------------------------------------------------------------------


@dataclass
class ParsedInventory:
    """What ``catalog.yaml`` says, section by section.

    ``None`` means the section is absent or malformed; a malformed one is
    in ``warnings`` and never imported.
    """

    cost: Snapshot | None = None
    filaments: dict[str, Snapshot] | None = None
    supplies: dict[str, Snapshot] | None = None
    # A supply's photo filename, inside ``supply_images_dir``.
    images: dict[str, str] = field(default_factory=dict[str, str])
    images_dir: str = "assets/supplies"
    warnings: list[str] = field(default_factory=list[str])

    @property
    def empty(self) -> bool:
        """True when the file has none of the three sections."""
        return self.cost is None and self.filaments is None and self.supplies is None

    def to_json(self) -> Snapshot:
        """The three sections, for ``cost_settings.source_inventory``."""
        return {
            "cost": self.cost,
            "filaments": self.filaments,
            "supplies": self.supplies,
            "images": self.images,
        }

    @classmethod
    def from_json(cls, data: Snapshot) -> "ParsedInventory":
        """Back from ``to_json``."""
        return cls(
            cost=data.get("cost"),
            filaments=data.get("filaments"),
            supplies=data.get("supplies"),
            images=data.get("images") or {},
        )


def parse_cost(section: dict[str, Any]) -> Snapshot:
    """The ``cost:`` mapping as a cost snapshot."""
    by_type: dict[str, float] = {}
    raw_by_type = section.get("filament_per_kg_by_type")
    if isinstance(raw_by_type, dict):
        for material, rate in raw_by_type.items():  # pyright: ignore[reportUnknownVariableType]
            number = _non_negative(rate)
            if isinstance(material, str) and material.strip() and number is not None:
                by_type[material.strip().upper()] = number
    risk = section.get("failure_risk")
    risk = risk if isinstance(risk, dict) else {}
    legacy = section.get("efficiency_factor")
    out: Snapshot = {
        "currency": _string(section.get("currency")) or "$",
        "filament_per_kg_by_type": dict(sorted(by_type.items())),
    }
    for level, default in RISK_DEFAULTS.items():
        raw = risk.get(level)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        if raw is None and level == "medium":
            raw = legacy
        out[f"failure_risk_{level}"] = _positive(raw) or default
    for name in POSITIVE_COST_FIELDS:
        out[name] = _positive(section.get(name))
    for name in AMOUNT_COST_FIELDS:
        out[name] = _non_negative(section.get(name))
    if out["shipping_cost"] is None:
        out["shipping_cost"] = _non_negative(section.get("packaging_cost"))
    return {name: out[name] for name in COST_FIELDS}


def parse_colors(value: object, legacy: object) -> list[Snapshot]:
    """A ``colors:`` list; bare strings and a legacy single color too."""
    out: list[Snapshot] = []

    def push(name: str | None, hex_: str | None) -> None:
        if name or hex_:
            out.append({"name": name or "", "hex": hex_})

    if isinstance(value, list):
        for raw in value:  # pyright: ignore[reportUnknownVariableType]
            if isinstance(raw, dict):
                push(
                    _string(raw.get("name")),  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
                    _string(raw.get("hex") or raw.get("color") or raw.get("colour")),  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
                )
            else:
                text = _string(raw)
                if text:
                    looks_hex = bool(HEX.match(text))
                    push(None if looks_hex else text, text if text[0] == "#" else None)
    if not out:
        push(None, _string(legacy))
    return out


def parse_filament(row: dict[str, Any], key: str) -> Snapshot:
    """One ``filaments:`` entry."""
    return {
        "name": (_string(row.get("name")) or key)[:200],
        "material": _string(row.get("material") or row.get("type")),
        "brand": _string(row.get("brand")),
        "price_per_kg": _non_negative(row.get("price_per_kg")),
        "notes": _string(row.get("notes")),
        "colors": parse_colors(
            row.get("colors"), row.get("color") or row.get("colour")
        ),
    }


def _purchase(entry: dict[str, Any], warnings: list[str], key: str) -> Snapshot:
    url = clean_url(entry.get("url"))
    if entry.get("url") and url is None:
        warnings.append(f"Supply '{key}': a purchase URL that is not http(s) dropped.")
    return {
        "date": _date(entry.get("date")),
        "url": url,
        "notes": _string(entry.get("notes")),
        # A bare price is a package of one, as it always meant.
        "package_price": _non_negative(entry.get("package_price", entry.get("price"))),
        "package_quantity": 1.0
        if "package_qty" not in entry
        else _positive(entry.get("package_qty")),
        "counts_toward_price": entry.get("use_for_price") is not False,
    }


def parse_supply(row: dict[str, Any], key: str, warnings: list[str]) -> Snapshot:
    """One ``supplies:`` entry, the legacy flat form included (FR-121)."""
    purchases = [
        _purchase(entry, warnings, key)  # pyright: ignore[reportUnknownArgumentType]
        for entry in row.get("purchases") or []
        if isinstance(entry, dict)
    ]
    if not purchases:
        legacy = {
            k: row[k]
            for k in ("price", "package_price", "package_qty", "url")
            if k in row
        }
        if _non_negative(legacy.get("package_price", legacy.get("price"))) is not None:
            purchases = [_purchase(legacy, warnings, key)]
    return {
        "name": (_string(row.get("name")) or key)[:200],
        "unit": (_string(row.get("unit")) or "piece")[:60],
        "category": _string(row.get("category")),
        "description": _string(row.get("description") or row.get("notes")),
        "photo": None,  # filled in from the image file by the sync
        "purchases": sort_purchases(purchases),
    }


def _items(
    data: dict[str, Any], name: str, warnings: list[str]
) -> list[tuple[str, dict[str, Any]]] | None:
    """The entries of a list section by normalized key, or None."""
    if name not in data or data[name] is None:
        return None
    raw = data[name]
    if not isinstance(raw, list):
        warnings.append(f"catalog.yaml: '{name}' is not a list; it was not read.")
        return None
    out: list[tuple[str, dict[str, Any]]] = []
    seen: set[str] = set()
    for entry in raw:  # pyright: ignore[reportUnknownVariableType]
        if not isinstance(entry, dict):
            continue
        key = kebab(_string(entry.get("id")) or "")  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
        if not key:
            warnings.append(f"catalog.yaml: an entry of '{name}' has no id; skipped.")
            continue
        if key in seen:
            warnings.append(
                f"catalog.yaml: '{name}' lists '{key}' twice; kept the first."
            )
            continue
        seen.add(key)
        out.append((key, entry))  # pyright: ignore[reportUnknownArgumentType]
    return out


def parse(data: object) -> ParsedInventory:
    """The three inventory sections of a loaded ``catalog.yaml``."""
    parsed = ParsedInventory()
    if not isinstance(data, dict):
        return parsed
    mapping: dict[str, Any] = data  # pyright: ignore[reportUnknownVariableType]
    images_dir = _string(mapping.get("supply_images_dir"))
    if images_dir:
        parsed.images_dir = images_dir
    if mapping.get("cost") is not None:
        if isinstance(mapping["cost"], dict):
            parsed.cost = parse_cost(mapping["cost"])  # pyright: ignore[reportUnknownArgumentType]
        else:
            parsed.warnings.append("catalog.yaml: 'cost' is not a mapping; not read.")
    filaments = _items(mapping, "filaments", parsed.warnings)
    if filaments is not None:
        parsed.filaments = {k: parse_filament(row, k) for k, row in filaments}
    supplies = _items(mapping, "supplies", parsed.warnings)
    if supplies is not None:
        parsed.supplies = {}
        for key, row in supplies:
            parsed.supplies[key] = parse_supply(row, key, parsed.warnings)
            image = _string(row.get("image"))
            if image and "/" not in image and "\\" not in image and image[0] != ".":
                parsed.images[key] = image
    return parsed


# --------------------------------------------------------------------------
# The database.
# --------------------------------------------------------------------------


def default_cost() -> Snapshot:
    """What a catalog with no cost settings prices with."""
    return parse_cost({})


def cost_snapshot(row: CostSettings | None) -> Snapshot:
    """The cost settings in snapshot form; the defaults when unseeded."""
    if row is None:
        return default_cost()
    out: Snapshot = {}
    for name in COST_FIELDS:
        value = getattr(row, name)
        if name == "currency":
            out[name] = value
        elif name == "filament_per_kg_by_type":
            out[name] = {
                k.upper(): float(Decimal(str(v))) for k, v in sorted(value.items())
            }
        else:
            out[name] = _decimal_out(value)
    return out


def filament_snapshot(row: Filament) -> Snapshot:
    """A filament in snapshot form."""
    return {
        "name": row.name,
        "material": row.material,
        "brand": row.brand,
        "price_per_kg": _decimal_out(row.price_per_kg),
        "notes": row.notes,
        "colors": [
            {"name": c.get("name") or "", "hex": c.get("hex")} for c in row.colors
        ],
    }


def purchase_snapshot(row: SupplyPurchase) -> Snapshot:
    """A purchase in snapshot form."""
    return {
        "date": row.purchased_on.isoformat() if row.purchased_on else None,
        "url": row.url,
        "notes": row.notes,
        "package_price": _decimal_out(row.package_price),
        "package_quantity": _decimal_out(row.package_quantity),
        "counts_toward_price": row.counts_toward_price,
    }


def supply_snapshot(row: Supply, purchases: list[SupplyPurchase]) -> Snapshot:
    """A supply in snapshot form, purchases newest first."""
    return {
        "name": row.name,
        "unit": row.unit,
        "category": row.category,
        "description": row.description,
        "photo": {"hash": row.photo_hash, "media_type": row.photo_media_type}
        if row.photo_hash
        else None,
        "purchases": sort_purchases([purchase_snapshot(p) for p in purchases]),
    }


def decimal_in(value: object) -> Decimal | None:
    """A snapshot number back to a Decimal for the database."""
    if value is None:
        return None
    return Decimal(str(value))
