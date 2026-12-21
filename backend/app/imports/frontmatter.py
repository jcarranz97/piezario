"""README frontmatter (FR-067 to FR-074).

A port of the desktop app's ``readModel()`` coercions in
``web/lib/catalog.ts``: every field is optional, a bad value becomes
"unset" rather than an error, and every key this module does not know is
kept verbatim in ``extra`` (FR-074).
"""

import datetime as dt
import math
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

import yaml

_FENCE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)

# Read into columns. `supplies`, `packaging` and `components` are known
# fields too, but their tables arrive with the cost model (Phase 3), so
# until then they ride in `extra`, which a sync rebuilds every time.
KNOWN_KEYS = frozenset(
    {
        "title",
        "description",
        "tags",
        "status",
        "date",
        "materials",
        "material",
        "printers",
        "printer",
        "profiles",
        "profile",
        "source",
        "license",
        "cover",
        "failure_risk",
        "labor_minutes",
        "labor_basis",
        "shipping_cost",
        "packaging_cost",
        "markup_percent",
        "discount_percent",
        "cost_filament",
        "yield",
        "customize",
    }
)


@dataclass
class Frontmatter:
    """Typed frontmatter plus everything else, verbatim."""

    title: str | None = None
    description: str | None = None
    tags: list[str] = field(default_factory=list[str])
    status: str | None = None
    date: dt.date | None = None
    materials: list[str] = field(default_factory=list[str])
    printers: list[str] = field(default_factory=list[str])
    profiles: list[str] = field(default_factory=list[str])
    source: str | None = None
    license: str | None = None
    cover: str | None = None
    failure_risk: str | None = None
    labor_minutes: Decimal | None = None
    labor_basis: str = "part"
    shipping_cost: Decimal | None = None
    markup_percent: Decimal | None = None
    discount_percent: Decimal | None = None
    cost_filament: str | None = None
    yield_units: int = 1
    customize: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict[str, Any])
    warnings: list[str] = field(default_factory=list[str])

    @property
    def is_kit(self) -> bool:
        """A non-empty ``components:`` list makes a kit (FR-095)."""
        components = self.extra.get("components")
        return isinstance(components, list) and len(components) > 0  # pyright: ignore[reportUnknownArgumentType]


def split(text: str) -> tuple[str | None, str]:
    """``(yaml_text, body)``; ``yaml_text`` is None without a fence."""
    text = text.removeprefix("﻿")
    match = _FENCE.match(text)
    if not match:
        return None, text.strip()
    return match.group(1), text[match.end() :].strip()


def as_string(value: object) -> str | None:
    """A trimmed non-empty string; numbers and dates are stringified."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, int | float) and math.isfinite(value):
        return str(value)
    if isinstance(value, dt.date):
        # An unquoted `date: 2026-07-08` arrives as a date object.
        return value.isoformat()[:10]
    return None


def as_date(value: object) -> dt.date | None:
    """A ``date:`` value, whether YAML parsed it or left it a string."""
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    text = as_string(value)
    if text:
        try:
            return dt.date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


def as_decimal(value: object) -> Decimal | None:
    """A finite, non-negative number, or None."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    return number if number.is_finite() and number >= 0 else None


def as_list(value: object) -> list[str]:
    """A list, a comma-separated string or a scalar, as a list.

    Case and order are the author's; duplicates are dropped
    case-insensitively (FR-068).
    """
    if isinstance(value, list):
        raw: list[object] = list(value)  # pyright: ignore[reportUnknownArgumentType]
    elif isinstance(value, str):
        raw = list(value.split(","))
    elif value is None:
        raw = []
    else:
        raw = [value]
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        entry = as_string(item)
        if entry and entry.lower() not in seen:
            seen.add(entry.lower())
            out.append(entry)
    return out


def as_tags(value: object) -> list[str]:
    """Lower-cased, de-duplicated and sorted (FR-068)."""
    return sorted({tag.lower() for tag in as_list(value)})


def _jsonable(value: object) -> Any:  # noqa: ANN401 — JSON is untyped
    """Make YAML output JSON-safe: dates to ISO strings, keys to strings."""
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}  # pyright: ignore[reportUnknownVariableType]
    if isinstance(value, list):
        return [_jsonable(v) for v in value]  # pyright: ignore[reportUnknownVariableType]
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def parse(yaml_text: str | None) -> Frontmatter:
    """Coerce a frontmatter block. Never raises; problems become warnings."""
    meta = Frontmatter()
    if not yaml_text or not yaml_text.strip():
        return meta
    try:
        data = yaml.safe_load(yaml_text)
    except yaml.YAMLError as exc:
        meta.warnings.append(f"frontmatter could not be read: {exc}")
        return meta
    if data is None:
        return meta
    if not isinstance(data, dict):
        meta.warnings.append("frontmatter is not a mapping")
        return meta
    d: dict[str, Any] = {str(k): v for k, v in data.items()}  # pyright: ignore[reportUnknownVariableType]

    meta.title = as_string(d.get("title"))
    meta.description = as_string(d.get("description"))
    meta.tags = as_tags(d.get("tags"))
    meta.status = as_string(d.get("status"))
    meta.date = as_date(d.get("date"))
    # FR-069: the singular spellings predate the lists.
    meta.materials = as_list(d.get("materials", d.get("material")))
    meta.printers = as_list(d.get("printers", d.get("printer")))
    meta.profiles = as_list(d.get("profiles", d.get("profile")))
    meta.source = as_string(d.get("source"))
    meta.license = as_string(d.get("license"))
    meta.cover = as_string(d.get("cover"))
    risk = (as_string(d.get("failure_risk")) or "").lower()
    meta.failure_risk = risk if risk in {"low", "medium", "high"} else None  # FR-070
    meta.labor_minutes = as_decimal(d.get("labor_minutes"))
    basis = (as_string(d.get("labor_basis")) or "").lower()
    meta.labor_basis = "plate" if basis == "plate" else "part"  # FR-071
    meta.shipping_cost = as_decimal(d.get("shipping_cost", d.get("packaging_cost")))
    meta.markup_percent = as_decimal(d.get("markup_percent"))
    meta.discount_percent = as_decimal(d.get("discount_percent"))
    meta.cost_filament = as_string(d.get("cost_filament"))
    units = as_decimal(d.get("yield"))
    # FR-072: an integer of at least 1, else 1.
    meta.yield_units = int(units) if units is not None and units >= 1 else 1
    customize = d.get("customize")
    meta.customize = _jsonable(customize) if isinstance(customize, dict) else None
    meta.extra = {k: _jsonable(v) for k, v in d.items() if k not in KNOWN_KEYS}
    return meta
