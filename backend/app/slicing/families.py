"""The slicers Piezario runs, one per family of presets (FR-301).

A preset only carries its overrides and names its parent; the parent
lives inside the slicer that ships it. So presets of one family are
sliced by that family's slicer and never mixed with another's.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Family:
    """One slicer, where its releases come from, and how to test one."""

    key: str
    label: str
    repo: str  # GitHub owner/name of the upstream project
    # The Linux x86-64 AppImage, or a zip holding it, among a release's files.
    asset: re.Pattern[str]
    # A system machine, process and filament every version should ship,
    # for the reference slice an install is tested with (FR-319).
    test_machine: str
    test_process: str
    test_filament: str


FAMILIES: dict[str, Family] = {
    f.key: f
    for f in (
        Family(
            key="orca-slicer",
            label="OrcaSlicer",
            repo="OrcaSlicer/OrcaSlicer",
            asset=re.compile(
                r"^OrcaSlicer_Linux_AppImage_Ubuntu2404_V[\w.\-]+\.AppImage$"
            ),
            test_machine="Bambu Lab P1S 0.4 nozzle",
            test_process="0.20mm Standard @BBL X1C",
            test_filament="Generic PLA",
        ),
        Family(
            key="snapmaker-orca",
            label="Snapmaker Orca",
            repo="Snapmaker/OrcaSlicer",
            asset=re.compile(
                r"^Snapmaker_Orca_Linux_(?:ubuntu|AppImage|x86)(?!.*aarch|.*arrch)[\w.\-]*\.(?:AppImage|zip)$",
                re.IGNORECASE,
            ),
            test_machine="Snapmaker U1 (0.4 nozzle)",
            test_process="0.20 Standard @Snapmaker U1 (0.4 nozzle)",
            test_filament="Generic PLA",
        ),
        Family(
            key="bambu-studio",
            label="Bambu Studio",
            repo="bambulab/BambuStudio",
            asset=re.compile(
                r"^BambuStudio_ubu(?:ntu)?-?24[\w.\-]*\.AppImage$", re.IGNORECASE
            ),
            test_machine="Bambu Lab P1S 0.4 nozzle",
            test_process="0.20mm Standard @BBL X1C",
            test_filament="Generic PLA",
        ),
    )
}


def get(key: str) -> Family | None:
    """The family, or None for a name Piezario does not know."""
    return FAMILIES.get(key)
