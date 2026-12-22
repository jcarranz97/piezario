"""What each plate of a sliced ``.gcode.3mf`` takes to print.

``slice_info.config`` has a plate's time, weight and filaments. How much
of the time is preparation (heating, homing, the purge line) and how
often the filament changes are only in the plate's G-code, which is read
a line at a time: a plate can run to tens of megabytes.
"""

import re
import zipfile
from collections.abc import Iterable
from typing import Any, BinaryIO

from app.slices import extract

_OBJECT = re.compile(r'<object\b[^>]*\bname="([^"]*)"', re.IGNORECASE)
_DURATION = re.compile(r"(?:(\d+)d\s*)?(?:(\d+)h\s*)?(?:(\d+)m\s*)?(\d+)s")
_TOOL = re.compile(rb"T(\d{1,2})\s*(?:;.*)?$")
_EXTRUDES = re.compile(rb"^G[123]\s[^;]*\bE\.?\d")
MAX_NAMES = 20


def _seconds(text: str) -> int | None:
    m = _DURATION.search(text)
    if m is None:
        return None
    d, h, mins, s = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mins) * 60 + s


def gcode_facts(lines: Iterable[bytes]) -> dict[str, int | None]:
    """Preparation time, layers and filament changes of one plate.

    Orca and its forks write the preparation time under the name
    "estimated first layer printing time". A change is counted when a
    part is printed with another filament than before, so the start
    code's own tool selections are not changes.
    """
    prepare: int | None = None
    layers: int | None = None
    changes = 0
    tool = 0
    printing: int | None = None
    custom = True
    check = True
    for line in lines:
        head = line[:1]
        if head == b";":
            if line.startswith((b";TYPE:", b"; FEATURE: ")):
                custom = line.split(b":", 1)[1].strip() == b"Custom"
                check = True
            elif line.startswith(b"; estimated first layer printing time (normal"):
                prepare = _seconds(line.decode("ascii", "replace").rsplit("=", 1)[-1])
            elif line.startswith(b"; total layers count"):
                value = line.rsplit(b"=", 1)[-1].strip()
                layers = int(value) if value.isdigit() else None
        elif head == b"T":
            if m := _TOOL.match(line):
                tool = int(m[1])
                check = True
        elif check and not custom and _EXTRUDES.match(line):
            check = False
            if printing is not None and tool != printing:
                changes += 1
            printing = tool
    return {"prepare_seconds": prepare, "layers": layers, "filament_changes": changes}


def read(handle: BinaryIO) -> list[dict[str, Any]]:
    """Every plate of a sliced ``.3mf``, in order; empty if it is not one."""
    out: list[dict[str, Any]] = []
    try:
        with zipfile.ZipFile(handle) as z:
            names = set(z.namelist())
            if extract.SLICE_INFO not in names:
                return []
            if z.getinfo(extract.SLICE_INFO).file_size > extract.MAX_ENTRY_BYTES:
                return []
            xml = z.read(extract.SLICE_INFO).decode("utf-8", "replace")
            for position, (body, one) in enumerate(extract.each_plate(xml), 1):
                index = extract.plate_index(body) or position
                plate: dict[str, Any] = {
                    "plate": index,
                    "names": _OBJECT.findall(body)[:MAX_NAMES],
                    "seconds": one.seconds,
                    "grams": float(one.grams) if one.grams is not None else None,
                    "filaments": one.filaments,
                }
                gcode = f"Metadata/plate_{index}.gcode"
                if gcode in names:
                    with z.open(gcode) as lines:
                        plate |= gcode_facts(lines)
                out.append(plate)
    except zipfile.BadZipFile:
        return []
    return sorted(out, key=lambda p: p["plate"])
