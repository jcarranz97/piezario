"""Making a 3MF something the slicer's command line can load (FR-302).

A file that looks like a Bambu project — its ``Application`` metadata says
``BambuStudio-…`` or it assigns objects to plates — is read by the command
line as one, and the command line then takes the printer, process and
filament names, the bed size and more from the project's own settings,
``Metadata/project_settings.config``, without checking that they exist.
Files written by a slicer always have them. Files written by a generator
(the catalog's ``bambu3mf.py``, which claims the Bambu dialect so Bambu
Studio keeps its plates) do not, and the command line crashes.

So such a file is given project settings before it is sliced: the
presets chosen in the Lab, merged the way a slicer saves them, with a
filament's values listed once per slot.

A file that has settings has them replaced the same way. What the presets
do not mention would otherwise come from the file, and a file saved for
another printer slices with that printer's bed and tower, or not at all.
"""

import json
import re
import shutil
import zipfile
from itertools import chain
from pathlib import Path
from typing import Any

from app.slicing import inspect3mf, onbed

SETTINGS = "Metadata/project_settings.config"
MODEL = "3D/3dmodel.model"
MODEL_SETTINGS = "Metadata/model_settings.config"
_BAMBU_APP = re.compile(rb'<metadata name="Application">\s*BambuStudio-', re.IGNORECASE)
_BAMBU_VERSION = re.compile(
    rb'(<metadata name="Application">\s*BambuStudio-)([\d.]+)', re.IGNORECASE
)
HEAD_BYTES = 4096
TOWER_ROOM = 60  # mm a tower needs from the bed's far edges
DEFAULT_BED = "Textured PEI Plate"
BED_TYPES = {
    DEFAULT_BED,
    "High Temp Plate",
    "Engineering Plate",
    "Cool Plate",
    "Supertack Plate",
    "Textured Cool Plate",
}
# Where a project lists what differs from its presets.
CHANGED = "different_settings_to_system"
DEFAULT_COLOUR = "#F2754E"  # the slicers' own

# Keys that describe a preset rather than set anything.
_IDENTITY = {
    "name",
    "from",
    "inherits",
    "type",
    "instantiation",
    "setting_id",
    "filament_id",
    "version",
    "description",
    "compatible_printers",
    "compatible_printers_condition",
    "compatible_prints",
    "compatible_prints_condition",
}


class AlreadySlicedError(Exception):
    """A ``.gcode.3mf``: G-code already, nothing left to slice."""


def is_sliced(z: zipfile.ZipFile) -> bool:
    """Whether a 3MF already holds G-code."""
    return any(
        n.startswith("Metadata/plate_") and n.endswith(".gcode") for n in z.namelist()
    )


def _bambu_dialect(z: zipfile.ZipFile) -> bool:
    names = set(z.namelist())
    if MODEL_SETTINGS in names and b"<plate>" in z.read(MODEL_SETTINGS):
        return True
    if MODEL in names:
        with z.open(MODEL) as handle:
            return bool(_BAMBU_APP.search(handle.read(HEAD_BYTES)))
    return False


def project_settings(
    files: list[dict[str, Any]], colours: list[str | None] | None = None
) -> dict[str, Any]:
    """Machine, process and per-slot filament settings, as a project saves them.

    The colours are the file's own, by slot, so the sliced file shows
    them in a slicer rather than its default orange.
    """
    machine, process, *filaments = files
    out: dict[str, Any] = {}
    for preset in (machine, process):
        out.update({k: v for k, v in preset.items() if k not in _IDENTITY})
    for key in {k for f in filaments for k in f} - _IDENTITY:
        values = [f.get(key) for f in filaments]
        known = next(v for v in values if v is not None)
        if isinstance(known, list):
            merged: list[Any] = []
            for v in values:
                merged.extend(
                    v if isinstance(v, list) else [v if v is not None else known[0]]
                )  # pyright: ignore[reportUnknownArgumentType]
            out[key] = merged
        else:
            out[key] = known
    variants = [f.get("filament_extruder_variant") for f in filaments]
    if any(isinstance(v, list) for v in variants):
        # Bambu Studio's filaments list their values once per kind of
        # extruder; this says whose each is.
        out["filament_self_index"] = [
            str(i) for i, v in enumerate(variants, 1) for _ in v or [None]
        ]
    if CHANGED in process:
        # The process's, then each filament's, then the printer's.
        out[CHANGED] = [*process[CHANGED], *[""] * (len(filaments) + 1)]
    out["printer_settings_id"] = machine["name"]
    out["print_settings_id"] = process["name"]
    out["filament_settings_id"] = [f["name"] for f in filaments]
    if colours and any(colours):
        known = [*colours, *[None] * len(filaments)][: len(filaments)]
        out["filament_colour"] = [c or DEFAULT_COLOUR for c in known]
    return out


def bed_type(path: Path, machine: dict[str, Any]) -> str:
    """The build plate to slice for, which decides the bed's temperature.

    Left unsaid, the command line takes a cool plate: PLA at 35 °C, and
    PETG on a cold bed. The file's own plate counts when it was saved for
    this printer; otherwise it is the printer's usual one.
    """
    if path.suffix == ".3mf":
        with path.open("rb") as handle:
            seen = inspect3mf.inspect(handle)
        if seen.bed_type in BED_TYPES and seen.printer_model == machine.get(
            "printer_model"
        ):
            return str(seen.bed_type)
    usual = machine.get("default_bed_type")
    return str(usual) if usual in BED_TYPES else DEFAULT_BED


def tower_spots(path: Path, bed: tuple[float, float]) -> list[tuple[str, str] | None]:
    """Where to try the prime tower, in order; None is the preset's own.

    The command line does not look for room as the desktop does: it fails
    when the tower leaves the bed or meets a part. The file's own spot is
    the likeliest, then the bed's edges.
    """
    tower = None
    if path.suffix == ".3mf":
        with path.open("rb") as handle:
            tower = inspect3mf.inspect(handle).tower
    w, h = bed
    near, far = "15", f"{w - TOWER_ROOM:g}"
    middle, back = f"{h * 0.55:g}", f"{h - TOWER_ROOM:g}"
    corners = [(near, middle), (far, middle), (far, near), (near, back), (near, near)]
    return [tower, *corners]


def _relabelled(head: bytes, reads: str | None, oldest: str | None = None) -> bytes:
    """A model whose version the command line would refuse, as one it reads.

    It turns away a project saved by a newer Bambu Studio for its number
    alone, though it reads what is in it. From ``oldest`` on, an older one
    is relabelled too: by its number Bambu Studio decides which settings
    to put back as they used to be, and those given here are current.
    """
    m = _BAMBU_VERSION.search(head)
    if reads is None or m is None:
        return head
    saved = _version(m[2].decode())
    if saved <= _version(reads) and (oldest is None or saved < _version(oldest)):
        return head
    return head[: m.start(2)] + reads.encode() + head[m.end(2) :]


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in text.split(".") if n.isdigit())


# Before this, the number also says how several plates are laid out.
OLD_PLATES = "1.5.9"


def prepare(
    path: Path,
    files: list[dict[str, Any]],
    reads: str | None = None,
    *,
    renew: bool = False,
) -> bool:
    """Give a 3MF in place the settings it is to be sliced with.

    ``reads`` is the newest Bambu Studio version the command line accepts.
    With ``renew`` an older project is labelled with it too, so the slicer
    leaves the settings as they are. True when it was changed. Raises
    ``AlreadySlicedError`` for a
    ``.gcode.3mf``.
    """
    try:
        with zipfile.ZipFile(path) as z:
            if is_sliced(z):
                raise AlreadySlicedError
            if SETTINGS not in z.namelist() and not _bambu_dialect(z):
                return False
    except zipfile.BadZipFile:
        return False  # the slicer reports it in its own words
    with path.open("rb") as handle:
        seen = inspect3mf.inspect(handle)
    settings = project_settings(files, [s.color for s in seen.slots])
    if seen.tower:  # where it stood among the parts is the file's to say
        settings["wipe_tower_x"] = [seen.tower[0]]
        settings["wipe_tower_y"] = [seen.tower[1]]
    oldest = None
    if renew:
        oldest = "0" if seen.plates == 1 else OLD_PLATES
    with zipfile.ZipFile(path) as z:
        lifts = onbed.lifts(z)
    tmp = path.with_suffix(".tmp")
    with (
        zipfile.ZipFile(path) as src,
        zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst,
    ):
        for info in src.infolist():
            if info.filename == SETTINGS:
                continue
            with src.open(info) as r, dst.open(info.filename, "w") as w:
                if info.filename == MODEL:
                    head = _relabelled(r.read(HEAD_BYTES), reads, oldest)
                    if lifts:
                        rest = iter(lambda r=r: r.read(onbed.PIECE), b"")
                        w.writelines(onbed.raised(chain([head], rest), lifts))
                    else:
                        w.write(head)
                shutil.copyfileobj(r, w, 1024 * 1024)
        dst.writestr(SETTINGS, json.dumps(settings, indent=1))
    tmp.replace(path)
    return True
