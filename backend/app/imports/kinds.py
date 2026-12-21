"""File kinds (FR-081) and the capability badges they imply (FR-076)."""

import enum
from collections.abc import Iterable


class FileKind(enum.StrEnum):
    """What a file is, from its last extension."""

    PRINT = "print"
    MESH = "mesh"
    CAD = "cad"
    SCRIPT = "script"
    ELECTRONICS = "electronics"
    FIRMWARE = "firmware"
    IMAGE = "image"
    DOC = "doc"
    OTHER = "other"


_EXTENSIONS: dict[str, FileKind] = {
    **dict.fromkeys((".3mf", ".gcode"), FileKind.PRINT),
    **dict.fromkeys((".stl", ".obj", ".ply", ".glb"), FileKind.MESH),
    **dict.fromkeys(
        (".step", ".stp", ".fcstd", ".f3d", ".blend", ".scad"), FileKind.CAD
    ),
    **dict.fromkeys((".py", ".sh", ".js", ".ts"), FileKind.SCRIPT),
    **dict.fromkeys(
        (
            ".kicad_pcb",
            ".kicad_sch",
            ".kicad_pro",
            ".sch",
            ".brd",
            ".fzz",
            ".gbr",
            ".drl",
        ),
        FileKind.ELECTRONICS,
    ),
    **dict.fromkeys((".ino", ".hex", ".bin", ".uf2", ".elf"), FileKind.FIRMWARE),
    **dict.fromkeys((".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"), FileKind.IMAGE),
    **dict.fromkeys((".md", ".txt", ".pdf", ".csv"), FileKind.DOC),
}


def known_extensions() -> frozenset[str]:
    """Every extension a kind is known for, lowercase with the dot."""
    return frozenset(_EXTENSIONS)


# FR-083: the order file listings are grouped in.
KIND_ORDER = [
    FileKind.PRINT,
    FileKind.MESH,
    FileKind.CAD,
    FileKind.SCRIPT,
    FileKind.ELECTRONICS,
    FileKind.FIRMWARE,
    FileKind.IMAGE,
    FileKind.DOC,
    FileKind.OTHER,
]


def classify(filename: str) -> FileKind:
    """The kind of a file, by its last extension; ``other`` if unknown."""
    dot = filename.rfind(".")
    if dot <= 0:
        return FileKind.OTHER
    return _EXTENSIONS.get(filename[dot:].lower(), FileKind.OTHER)


CAPABILITIES = [
    "printable",
    "parametric",
    "editable",
    "electronics",
    "firmware",
    "kit",
]


def capabilities_for(kinds: Iterable[FileKind], *, kit: bool) -> list[str]:
    """Badges from the kinds present, plus ``kit`` from the frontmatter.

    ``assembly`` (non-printed parts) arrives with supply lines in Phase 3.
    """
    present = set(kinds)
    out: list[str] = []
    if present & {FileKind.PRINT, FileKind.MESH}:
        out.append("printable")
    if FileKind.SCRIPT in present:
        out.append("parametric")
    if FileKind.CAD in present:
        out.append("editable")
    if FileKind.ELECTRONICS in present:
        out.append("electronics")
    if FileKind.FIRMWARE in present:
        out.append("firmware")
    if kit:
        out.append("kit")
    return out
