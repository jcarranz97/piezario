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
filament's values listed once per slot. They only have to be present;
the presets handed on the command line are what the slice uses.
"""

import json
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any

from app.slicing import inspect3mf

SETTINGS = "Metadata/project_settings.config"
MODEL = "3D/3dmodel.model"
MODEL_SETTINGS = "Metadata/model_settings.config"
_BAMBU_APP = re.compile(rb'<metadata name="Application">\s*BambuStudio-', re.IGNORECASE)
HEAD_BYTES = 4096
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
    out["printer_settings_id"] = machine["name"]
    out["print_settings_id"] = process["name"]
    out["filament_settings_id"] = [f["name"] for f in filaments]
    if colours and any(colours):
        known = [*colours, *[None] * len(filaments)][: len(filaments)]
        out["filament_colour"] = [c or DEFAULT_COLOUR for c in known]
    return out


def prepare(path: Path, files: list[dict[str, Any]]) -> bool:
    """Complete a 3MF in place if the command line would crash on it.

    True when it was changed. Raises ``AlreadySlicedError`` for a
    ``.gcode.3mf``.
    """
    try:
        with zipfile.ZipFile(path) as z:
            if is_sliced(z):
                raise AlreadySlicedError
            if SETTINGS in z.namelist() or not _bambu_dialect(z):
                return False
    except zipfile.BadZipFile:
        return False  # the slicer reports it in its own words
    with path.open("rb") as handle:
        colours = [s.color for s in inspect3mf.inspect(handle).slots]
    tmp = path.with_suffix(".tmp")
    with (
        zipfile.ZipFile(path) as src,
        zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst,
    ):
        for info in src.infolist():
            with src.open(info) as r, dst.open(info.filename, "w") as w:
                shutil.copyfileobj(r, w, 1024 * 1024)
        dst.writestr(SETTINGS, json.dumps(project_settings(files, colours), indent=1))
    tmp.replace(path)
    return True
