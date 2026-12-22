"""What a 3MF says about how to slice it (FR-304).

A project saved by Orca or Bambu Studio records the presets it was set
up with, one filament per slot with its colour, and its plates. The Lab
opens with those chosen, so slicing a file as it was designed is one
click.
"""

import json
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any, BinaryIO

SETTINGS = "Metadata/project_settings.config"
MODEL_SETTINGS = "Metadata/model_settings.config"
MAX_BYTES = 8 * 1024 * 1024

_PLATE = re.compile(r"<plate>(.*?)</plate>", re.DOTALL)
_EXTRUDER = re.compile(r'key="extruder"\s+value="(\d+)"')


@dataclass
class Slot:
    """One filament the file expects."""

    slot: int
    color: str | None = None
    type: str | None = None
    preset: str | None = None


@dataclass
class Inspection:
    """The file's own choices; any of them may be missing."""

    machine: str | None = None
    process: str | None = None
    printer_model: str | None = None
    plates: int = 1
    slots: list[Slot] = field(default_factory=list[Slot])


def _read(z: zipfile.ZipFile, name: str) -> str | None:
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_BYTES:
        return None
    return z.read(info).decode("utf-8", "replace")


def _list(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value]  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    return [str(value)] if value else []


def inspect(handle: BinaryIO) -> Inspection:
    """Read a 3MF's settings; an empty inspection for a bare mesh."""
    out = Inspection()
    try:
        with zipfile.ZipFile(handle) as z:
            settings_text = _read(z, SETTINGS)
            model_text = _read(z, MODEL_SETTINGS)
    except zipfile.BadZipFile:
        return out
    data: dict[str, Any] = {}
    if settings_text:
        try:
            parsed = json.loads(settings_text)
            data = parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            data = {}
    out.machine = data.get("printer_settings_id") or None
    out.process = data.get("print_settings_id") or None
    out.printer_model = data.get("printer_model") or None
    colours = _list(data.get("filament_colour"))
    types = _list(data.get("filament_type"))
    names = _list(data.get("filament_settings_id"))
    count = max(len(colours), len(names), 1)
    if model_text:
        plates = _PLATE.findall(model_text)
        out.plates = max(len(plates), 1)
        used = [int(n) for n in _EXTRUDER.findall(model_text)]
        count = max(count, *used) if used else count
    out.slots = [
        Slot(
            slot=i + 1,
            color=colours[i] if i < len(colours) else None,
            type=types[i] if i < len(types) else None,
            preset=names[i] if i < len(names) else None,
        )
        for i in range(count)
    ]
    return out
