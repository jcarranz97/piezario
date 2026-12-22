"""Reading ``Metadata/slice_info.config`` out of a ``.3mf``.

The same reading as the desktop app's ``parseSliceInfo`` in
``web/lib/threemf.ts``: totals summed across plates, filaments merged by
slot. Regexes rather than an XML parser, for the same reason it gives —
the file is a flat list of ``<metadata key= value=>`` and ``<filament/>``
elements — and because a hostile file then cannot reach an XML parser's
entity expansion at all. Only that one small entry is inflated, and only
if its header says it is small.
"""

import re
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, BinaryIO

SLICE_INFO = "Metadata/slice_info.config"
MAX_ENTRY_BYTES = 4 * 1024 * 1024

_PLATE = re.compile(r"<plate\b[^>]*>(.*?)</plate>", re.IGNORECASE | re.DOTALL)
_FILAMENT = re.compile(r"<filament\b[^>]*/>", re.IGNORECASE)


class UnreadableError(Exception):
    """Not a zip, or a slice_info too large to trust."""


@dataclass
class Summary:
    """What the slicer recorded; ``sliced`` false when nothing was."""

    sliced: bool = False
    plates: int = 0
    grams: Decimal | None = None
    seconds: int | None = None
    printer: str | None = None
    nozzle: str | None = None
    supports: bool | None = None
    filaments: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])


def _meta(body: str, key: str) -> str | None:
    m = re.search(
        rf'<metadata\s+key="{re.escape(key)}"\s+value="([^"]*)"', body, re.IGNORECASE
    )
    return m.group(1) if m else None


def _attr(tag: str, key: str) -> str | None:
    m = re.search(rf'\b{re.escape(key)}="([^"]*)"', tag, re.IGNORECASE)
    return m.group(1) if m else None


def _num(value: str | None) -> Decimal | None:
    if value is None or not value.strip():
        return None
    try:
        parsed = Decimal(value.strip())
    except InvalidOperation:
        return None
    return parsed if parsed.is_finite() and parsed >= 0 else None


def _colour(value: str) -> str:
    """``#0000FFFF`` → ``#0000FF``: the alpha is almost always opaque."""
    hex_ = value.strip().upper()
    if re.fullmatch(r"#[0-9A-F]{8}", hex_) and hex_.endswith("FF"):
        return hex_[:7]
    return hex_[:20]


def _add(a: Decimal | None, b: Decimal | None) -> Decimal | None:
    if b is None:
        return a
    return (a or Decimal(0)) + b


def parse(xml: str) -> Summary:
    """Sum every plate in a slice_info document."""
    plates = _PLATE.findall(xml)
    out = Summary(plates=len(plates))
    if not plates:
        return out
    out.sliced = True
    seconds: Decimal | None = None
    slots: dict[int, dict[str, Any]] = {}
    for body in plates:
        weight = _num(_meta(body, "weight"))
        if weight is None:  # Bambu Studio leaves some empty
            for tag in _FILAMENT.findall(body):
                weight = _add(weight, _num(_attr(tag, "used_g")))
        out.grams = _add(out.grams, weight)
        seconds = _add(seconds, _num(_meta(body, "prediction")))
        out.printer = out.printer or _meta(body, "printer_model_id")
        out.nozzle = out.nozzle or _meta(body, "nozzle_diameters")
        used = _meta(body, "support_used")
        if used is not None and out.supports is None:
            out.supports = used.lower() == "true"
        for tag in _FILAMENT.findall(body):
            slot = _num(_attr(tag, "id"))
            if slot is None:
                continue
            entry = slots.setdefault(
                int(slot),
                {
                    "slot": int(slot),
                    "type": None,
                    "color": None,
                    "grams": None,
                    "metres": None,
                },
            )
            grams = _add(
                None if entry["grams"] is None else Decimal(str(entry["grams"])),
                _num(_attr(tag, "used_g")),
            )
            entry["grams"] = float(grams) if grams is not None else None
            metres = _num(_attr(tag, "used_m"))
            if metres is not None:
                entry["metres"] = float(metres)
            entry["type"] = _attr(tag, "type") or entry["type"]
            color = _attr(tag, "color")
            entry["color"] = _colour(color) if color else entry["color"]
    out.seconds = int(seconds) if seconds is not None else None
    out.printer = out.printer[:200] if out.printer else None
    out.nozzle = out.nozzle[:60] if out.nozzle else None
    out.filaments = [slots[k] for k in sorted(slots)]
    return out


def each_plate(xml: str) -> list[tuple[str, Summary]]:
    """Each plate's own text and summary, in file order."""
    return [(b, parse(f"<plate>{b}</plate>")) for b in _PLATE.findall(xml)]


def plate_index(body: str) -> int | None:
    """The plate's number, as in ``plate_<n>.gcode``."""
    index = _num(_meta(body, "index"))
    return int(index) if index else None


def read(handle: BinaryIO) -> Summary:
    """Open a ``.3mf`` and summarise it. ``UnreadableError`` if it is not one."""
    try:
        with zipfile.ZipFile(handle) as zf:
            try:
                info = zf.getinfo(SLICE_INFO)
            except KeyError:
                return Summary()
            if info.file_size > MAX_ENTRY_BYTES:
                msg = "slice_info.config is too large"
                raise UnreadableError(msg)
            with zf.open(info) as entry:
                data = entry.read(MAX_ENTRY_BYTES + 1)
    except zipfile.BadZipFile as exc:
        msg = "not a readable .3mf"
        raise UnreadableError(msg) from exc
    if len(data) > MAX_ENTRY_BYTES:
        msg = "slice_info.config is too large"
        raise UnreadableError(msg)
    return parse(data.decode("utf-8", errors="replace"))
