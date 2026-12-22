"""What a 3MF says about how to slice it (FR-304).

A project saved by Orca or Bambu Studio records the presets it was set
up with, one filament per slot with its colour, and its plates. The Lab
opens with those chosen, so slicing a file as it was designed is one
click.

A generated file has no such settings. Its colours are in the standard
3MF tags instead: each part points at a ``<base displaycolor>``, and
``model_settings.config`` says which slot prints that part.
"""

import json
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any, BinaryIO

SETTINGS = "Metadata/project_settings.config"
MODEL_SETTINGS = "Metadata/model_settings.config"
MODEL = "3D/3dmodel.model"
MAX_BYTES = 8 * 1024 * 1024
CHUNK = 1024 * 1024
MAX_CHANGES = 400

_PLATE = re.compile(r"<plate>(.*?)</plate>", re.DOTALL)
_EXTRUDER = re.compile(r'key="extruder"\s+value="(\d+)"')
_PART = re.compile(r'<part\s[^>]*?id="(\d+)".*?</part>', re.DOTALL)
_MATERIAL_TAG = re.compile(rb"<(basematerials|base|object)\s([^>]*)>")
_ATTR = re.compile(rb'([\w:]+)="([^"]*)"')
_HEX = re.compile(r"#[0-9a-fA-F]{6}")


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
    bed_type: str | None = None
    # Where its prime tower stood, x and y.
    tower: tuple[str, str] | None = None
    # Process settings saved in it that differ from its preset's.
    changes: dict[str, str] = field(default_factory=dict[str, str])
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


def _object_colours(z: zipfile.ZipFile) -> dict[str, str]:
    """Each object's colour, from the model's standard material tags.

    Read in chunks: a mesh can run to hundreds of megabytes, and only
    the few tags around it matter.
    """
    bases: dict[tuple[str, int], str] = {}
    refs: dict[str, tuple[str, int]] = {}
    group, index = "", 0
    tail = b""
    with z.open(MODEL) as handle:
        while chunk := handle.read(CHUNK):
            text = tail + chunk
            # Keep an unfinished tag for the next chunk, and only that.
            cut = text.rfind(b"<")
            if cut < text.rfind(b">"):
                cut = len(text)
            tail = text[cut:]
            for tag in _MATERIAL_TAG.finditer(text, 0, cut):
                attrs = {
                    k.decode(): v.decode("utf-8", "replace")
                    for k, v in _ATTR.findall(tag[2])
                }
                if tag[1] == b"basematerials":
                    group, index = attrs.get("id", ""), 0
                elif tag[1] == b"base":
                    if colour := _HEX.match(attrs.get("displaycolor", "")):
                        bases[group, index] = colour[0].upper()
                    index += 1
                elif "pid" in attrs and attrs.get("pindex", "0").isdigit():
                    refs[attrs.get("id", "")] = (
                        attrs["pid"],
                        int(attrs.get("pindex", "0")),
                    )
    return {obj: bases[ref] for obj, ref in refs.items() if ref in bases}


def _slot_colours(z: zipfile.ZipFile, model_text: str) -> dict[int, str]:
    """The colour of the first part each slot prints."""
    if MODEL not in z.namelist():
        return {}
    objects = _object_colours(z)
    out: dict[int, str] = {}
    for part in _PART.finditer(model_text):
        slot = _EXTRUDER.search(part[0])
        if slot and part[1] in objects:
            out.setdefault(int(slot[1]), objects[part[1]])
    return out


def _changes(data: dict[str, Any]) -> dict[str, str]:
    """The process settings changed by whoever saved the file.

    The slicers list them: the process's first, as one text, then each
    filament's and the printer's.
    """
    listed = _list(data.get("different_settings_to_system"))
    keys = listed[0].split(";") if listed else []
    out: dict[str, str] = {}
    for key in keys[:MAX_CHANGES]:
        if (value := data.get(key)) is not None:
            first = _list(value)[:1] if isinstance(value, list) else [str(value)]
            out[key] = first[0][:200] if first else ""
    return out


def inspect(handle: BinaryIO) -> Inspection:
    """Read a 3MF's settings; an empty inspection for a bare mesh."""
    out = Inspection()
    try:
        with zipfile.ZipFile(handle) as z:
            settings_text = _read(z, SETTINGS)
            model_text = _read(z, MODEL_SETTINGS)
            tagged = (
                _slot_colours(z, model_text) if model_text and not settings_text else {}
            )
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
    out.bed_type = data.get("curr_bed_type") or None
    out.changes = _changes(data)
    tower = _list(data.get("wipe_tower_x")), _list(data.get("wipe_tower_y"))
    if tower[0] and tower[1]:
        out.tower = tower[0][0], tower[1][0]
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
            color=colours[i] if i < len(colours) else tagged.get(i + 1),
            type=types[i] if i < len(types) else None,
            preset=names[i] if i < len(names) else None,
        )
        for i in range(count)
    ]
    return out
