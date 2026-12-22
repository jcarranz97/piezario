"""What a plate's G-code says it was made for.

Read from the file itself, not from what was asked of the slicer: it is
the file that gets printed. The slicers write their settings at the end
(Snapmaker Orca) or the start (Bambu Studio), so both are looked at.
"""

import re
from dataclasses import dataclass
from typing import BinaryIO

EDGE = 256 * 1024
_SETTING = re.compile(
    r"^; (printer_model|nozzle_diameter|first_layer_bed_temperature|curr_bed_type"
    r"|\w+_plate_temp_initial_layer) = (.*)$",
    re.MULTILINE,
)
# Bambu Studio gives a temperature for each plate, and the plate put in.
PLATES = {
    "Cool Plate": "cool_plate_temp_initial_layer",
    "Engineering Plate": "eng_plate_temp_initial_layer",
    "High Temp Plate": "hot_plate_temp_initial_layer",
    "Textured PEI Plate": "textured_plate_temp_initial_layer",
    "Supertack Plate": "supertack_plate_temp_initial_layer",
}


@dataclass(frozen=True)
class Made:
    """The printer a plate was sliced for."""

    printer_model: str | None
    nozzle: float | None
    bed: int | None


def read(handle: BinaryIO, size: int) -> Made:
    """The settings among a file's first and last lines."""
    text = handle.read(EDGE)
    if size > EDGE:
        handle.seek(max(EDGE, size - EDGE))
        text += b"\n" + handle.read()
    found = dict(_SETTING.findall(text.decode("utf-8", "replace")))

    def number(key: str) -> float | None:
        try:
            return float(found[key].split(",")[0])
        except (KeyError, ValueError):
            return None

    plate = PLATES.get(found.get("curr_bed_type", "").strip(), "")
    bed = number("first_layer_bed_temperature")
    if bed is None:
        bed = number(plate)
    return Made(
        found.get("printer_model", "").strip() or None,
        number("nozzle_diameter"),
        int(bed) if bed is not None else None,
    )
