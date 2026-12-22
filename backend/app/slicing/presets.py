"""Slicer presets: the slicer's own and the catalog's (FR-299, FR-300).

Neither is stored as a row. The slicer's are listed from an index
written once when a version is installed; the catalog's are the
``profiles/`` tree's files, which sync already imports as assets. Both
are resolved on request: a preset is merged down its ``inherits`` chain
into the complete settings the slicer's command line needs, because the
command line does not resolve a parent it was not handed.

A reference is ``system:<name>`` for one of the slicer's presets and
``asset:<uuid>`` for one of the catalog's.
"""

import json
import re
import uuid
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.assets.models import AssetTree, CatalogAsset
from app.config import settings

KINDS = ("machine", "process", "filament")
INDEX_NAME = "piezario-presets.json"
INDEX_FORMAT = 3
PROFILES = Path("resources") / "profiles"
# The vendor every Orca-family slicer files its generic filaments under.
SHARED_VENDOR = "OrcaFilamentLibrary"
MAX_DEPTH = 12


class PresetError(Exception):
    """A preset that cannot be resolved; the message says which and why."""


# --------------------------------------------------------------------------
# The slicer's own presets.
# --------------------------------------------------------------------------


def version_root(folder: str) -> Path:
    """An installed version's folder, from its path under MEDIA_ROOT."""
    return Path(settings.MEDIA_ROOT).resolve() / folder


def build_index(root: Path) -> dict[str, Any]:
    """List every preset a slicer ships, once, when it is installed.

    For each kind and name, every file that declares it (names repeat
    across vendors), with what choosing between them needs.
    """
    base = root / PROFILES
    index: dict[str, dict[str, list[dict[str, Any]]]] = {k: {} for k in KINDS}
    # Old name -> [vendor, current name], from the profiles' own
    # ``renamed_from``: what lets a preset saved with an older version find
    # its parent. By vendor, since one vendor renames what another keeps.
    aliases: dict[str, dict[str, list[list[str]]]] = {k: {} for k in KINDS}
    pieces: dict[str, dict[str, str]] = {k: {} for k in KINDS}
    for path in sorted(base.rglob("*.json")):
        rel = path.relative_to(base)
        if len(rel.parts) < 2:  # noqa: PLR2004 — a vendor's own bundle file
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        kind = data.get("type") if isinstance(data, dict) else None
        if kind is None and isinstance(data, dict) and rel.parts[1] in KINDS:
            # Not a preset but a piece of some, pulled in with "include":
            # Bambu Studio keeps each printer's start G-code in one.
            pieces[rel.parts[1]][f"{rel.parts[0]}/{data.get('name')}"] = rel.as_posix()
            continue
        if kind not in KINDS or not isinstance(data.get("name"), str):
            continue
        for old in str(data.get("renamed_from") or "").split(";"):
            if old.strip() and old.strip() != data["name"]:
                aliases[kind].setdefault(old.strip(), []).append(
                    [rel.parts[0], data["name"]]
                )
        index[kind].setdefault(data["name"], []).append(
            {
                "path": rel.as_posix(),
                "vendor": rel.parts[0],
                "visible": data.get("instantiation") == "true",
                "inherits": data.get("inherits") or None,
                "compatible_printers": data.get("compatible_printers") or [],
                "condition": data.get("compatible_printers_condition") or "",
                "printer_model": data.get("printer_model") or None,
            }
        )
    out = {"format": INDEX_FORMAT, "kinds": index, "aliases": aliases, "pieces": pieces}
    (root / INDEX_NAME).write_text(json.dumps(out), encoding="utf-8")
    return out


@lru_cache(maxsize=8)
def _index(folder: str) -> dict[str, Any]:
    path = version_root(folder) / INDEX_NAME
    try:
        index = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        msg = "This slicer version has no preset index; install it again."
        raise PresetError(msg) from exc
    if index.get("format") != INDEX_FORMAT:  # an older Piezario's: build it again
        index = build_index(version_root(folder))
    return index


def _pick(
    entries: list[dict[str, Any]], name: str, vendor: str | None
) -> dict[str, Any]:
    """Of several files declaring one name, the one meant.

    The chosen printer's vendor first, then the shared filament library,
    then the file whose own name is the preset's (not an ``_old`` copy).
    """

    def rank(e: dict[str, Any]) -> tuple[int, int, int]:
        stem = Path(e["path"]).stem
        return (
            0 if vendor and e["vendor"] == vendor else 1,
            0 if e["vendor"] == SHARED_VENDOR else 1,
            0 if stem == name else 1,
        )

    return min(entries, key=rank)


def canonical(
    folder: str, kind: str, name: str, vendor: str | None = None
) -> str | None:
    """The name a system preset has in this version, following renames.

    With a vendor, that vendor's own rename wins over another vendor's
    preset that still has the old name: Snapmaker's "Generic PLA" became
    "Generic PLA @U1 0.4 nozzle" while Bambu's "Generic PLA" stayed.
    """
    index = _index(folder)
    kinds = index["kinds"].get(kind, {})
    here = kinds.get(name) or []
    renames = [
        (v, new)
        for v, new in index["aliases"].get(kind, {}).get(name, [])
        if new in kinds
    ]
    if vendor:
        if any(e["vendor"] in {vendor, SHARED_VENDOR} for e in here):
            return name
        for v, new in renames:
            if v == vendor:
                return new
    if here:
        return name
    return renames[0][1] if renames else None


def _system(
    folder: str, kind: str, name: str, vendor: str | None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A system preset's file and its index entry, by its current name."""
    entries = _index(folder)["kinds"].get(kind, {}).get(name)
    if not entries:
        msg = f"The slicer has no {kind} preset named {name!r}."
        raise PresetError(msg)
    entry = _pick(entries, name, vendor)
    data = json.loads(
        (version_root(folder) / PROFILES / entry["path"]).read_text(
            encoding="utf-8-sig"
        )
    )
    return data, entry


# --------------------------------------------------------------------------
# The catalog's presets.
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class CatalogPreset:
    """One ``profiles/<family>/<scope>/<kind>/<file>.json``."""

    asset_id: uuid.UUID
    kind: str
    scope: str
    name: str
    inherits: str | None
    data: dict[str, Any] = field(hash=False, compare=False)


@lru_cache(maxsize=512)
def _read_asset(storage_key: str, content_hash: str) -> dict[str, Any]:  # noqa: ARG001 — the hash keys the cache
    with storage.open_blob(storage_key) as handle:
        data = json.loads(handle.read(4 * 1024 * 1024).decode("utf-8-sig"))
    if not isinstance(data, dict):
        msg = "not a preset"
        raise TypeError(msg)
    return data


def catalog_presets(
    db: Session, catalog_id: uuid.UUID, family: str
) -> list[CatalogPreset]:
    """The catalog's presets for one slicer family, by kind and name."""
    rows = db.scalars(
        select(CatalogAsset)
        .where(
            CatalogAsset.catalog_id == catalog_id,
            CatalogAsset.tree == AssetTree.PROFILES,
            CatalogAsset.active,
            CatalogAsset.rel_path.like(f"{family}/%"),
        )
        .order_by(CatalogAsset.rel_path)
    )
    out: list[CatalogPreset] = []
    for a in rows:
        parts = a.rel_path.split("/")
        if len(parts) != 4 or parts[2] not in KINDS:  # noqa: PLR2004 — family/scope/kind/file
            continue
        try:
            data = _read_asset(a.storage_key, a.content_hash)
        except (OSError, UnicodeDecodeError, ValueError, TypeError):
            continue
        raw = data.get("name")
        name = raw if isinstance(raw, str) and raw else Path(parts[3]).stem
        out.append(
            CatalogPreset(
                asset_id=a.id,
                kind=parts[2],
                scope=parts[1],
                name=name,
                inherits=data.get("inherits") or None,
                data=data,
            )
        )
    return out


# --------------------------------------------------------------------------
# Resolving.
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Context:
    """What a reference is resolved against: a catalog and an installed slicer."""

    db: Session
    catalog_id: uuid.UUID | None
    family: str
    folder: str


@dataclass
class Resolved:
    """A preset merged down to everything the slicer needs."""

    ref: str
    kind: str
    name: str
    source: str  # "system" or "catalog"
    settings: dict[str, Any]
    # The nearest system preset it descends from: what the slicer's
    # compatibility checks compare against.
    system_name: str | None
    vendor: str | None


def _included(
    folder: str, kind: str, preset: dict[str, Any], vendor: str | None
) -> dict[str, Any]:
    """The pieces a preset includes; its own values come over them."""
    out: dict[str, Any] = {}
    index = _index(folder)
    for name in preset.get("include") or []:
        path = index["pieces"].get(kind, {}).get(f"{vendor}/{name}")
        if path is None:  # some are kept as presets of their own
            entries = index["kinds"].get(kind, {}).get(name)
            if not entries:
                msg = f"{preset.get('name')!r} includes {name!r}, which is missing."
                raise PresetError(msg)
            path = _pick(entries, name, vendor)["path"]
        text = (version_root(folder) / PROFILES / path).read_text(encoding="utf-8-sig")
        piece = json.loads(text)
        out.update({k: v for k, v in piece.items() if k not in _PIECE_KEYS})
    return out


# What a piece says about itself, not about the preset that includes it.
_PIECE_KEYS = {"name", "type", "from", "instantiation", "inherits", "setting_id"}


def _merge(
    ctx: Context, kind: str, first: dict[str, Any], vendor: str | None, *, own_too: bool
) -> tuple[dict[str, Any], str | None, str | None]:
    """Merge a preset with its ancestors; the child's values win."""
    own = (
        {
            p.name: p
            for p in catalog_presets(ctx.db, ctx.catalog_id, ctx.family)
            if p.kind == kind
        }
        if own_too and ctx.catalog_id
        else {}
    )
    chain = [first]
    system_name: str | None = None
    found_vendor = vendor
    parent = first.get("inherits") or None
    while parent:
        if len(chain) > MAX_DEPTH:
            msg = f"{first.get('name')!r} inherits too deeply; is there a loop?"
            raise PresetError(msg)
        if parent in own and own[parent].data is not first:
            data = own[parent].data
        else:
            current = canonical(ctx.folder, kind, parent, found_vendor)
            if current is None:
                msg = f"The slicer has no {kind} preset named {parent!r}."
                raise PresetError(msg)
            data, entry = _system(ctx.folder, kind, current, found_vendor)
            found_vendor = found_vendor or entry["vendor"]
            system_name = system_name or current
        chain.append(data)
        parent = data.get("inherits") or None
    merged: dict[str, Any] = {}
    for layer in reversed(chain):
        merged.update(_included(ctx.folder, kind, layer, found_vendor))
        merged.update(layer)
    merged.pop("include", None)
    return merged, system_name, found_vendor


def resolve(ctx: Context, kind: str, ref: str, vendor: str | None = None) -> Resolved:
    """Turn a reference into complete settings."""
    source, _, value = ref.partition(":")
    if source == "system":
        current = canonical(ctx.folder, kind, value, vendor)
        if current is None:
            msg = f"The slicer has no {kind} preset named {value!r}."
            raise PresetError(msg)
        data, entry = _system(ctx.folder, kind, current, vendor)
        merged, _parent, found = _merge(
            ctx, kind, data, vendor or entry["vendor"], own_too=False
        )
        return Resolved(ref, kind, current, "system", merged, current, found)
    if source == "asset" and ctx.catalog_id is not None:
        try:
            asset_id = uuid.UUID(value)
        except ValueError as exc:
            msg = f"{ref!r} is not a preset reference."
            raise PresetError(msg) from exc
        match = next(
            (
                p
                for p in catalog_presets(ctx.db, ctx.catalog_id, ctx.family)
                if p.asset_id == asset_id and p.kind == kind
            ),
            None,
        )
        if match is None:
            msg = f"The catalog has no {kind} preset {ref!r} for {ctx.family}."
            raise PresetError(msg)
        merged, system_name, found = _merge(ctx, kind, match.data, vendor, own_too=True)
        return Resolved(ref, kind, match.name, "catalog", merged, system_name, found)
    msg = f"{ref!r} is not a preset reference."
    raise PresetError(msg)


def for_cli(r: Resolved) -> dict[str, Any]:
    """The settings as the slicer's command line accepts them.

    Learnt by slicing, not documented upstream: a system preset must say
    ``from: system`` or the printer has no name to check a process
    against; a catalog preset keeps naming its nearest system parent for
    the same check; and a process's ``wipe_tower_filament`` of ``"0"``
    (the GUI's "default") crashes the command line, so it is left out.
    """
    out = dict(r.settings)
    out["type"] = r.kind
    out["name"] = r.name
    if r.source == "system":
        out["from"] = "system"
        out.pop("inherits", None)
    else:
        out["from"] = "User"
        if r.system_name:
            out["inherits"] = r.system_name
        else:
            out.pop("inherits", None)
    if r.kind == "process" and str(out.get("wipe_tower_filament")) == "0":
        out.pop("wipe_tower_filament")
    return out


# --------------------------------------------------------------------------
# Facts and compatibility.
# --------------------------------------------------------------------------


def _first(value: object) -> object:
    return value[0] if isinstance(value, list) and value else value


def _float(value: object) -> float | None:
    try:
        return float(str(_first(value)))
    except (TypeError, ValueError):
        return None


def machine_facts(r: Resolved) -> dict[str, Any]:
    """What a machine preset says about the printer."""
    s = r.settings
    xs: list[float] = []
    ys: list[float] = []
    for point in s.get("printable_area") or []:
        x, _, y = str(point).partition("x")
        if (fx := _float(x)) is not None and (fy := _float(y)) is not None:
            xs.append(fx)
            ys.append(fy)
    nozzles = s.get("nozzle_diameter") or []
    return {
        "printer_model": s.get("printer_model") or None,
        "nozzle": _float(nozzles),
        "extruders": len(nozzles) if isinstance(nozzles, list) else 1,
        "bed": [max(xs) - min(xs), max(ys) - min(ys)] if xs and ys else None,
        "height": _float(s.get("printable_height")),
        "vendor": r.vendor,
    }


def filament_uses(process: dict[str, Any]) -> dict[int, list[str]]:
    """What a process prints with a filament of its own choosing, by slot.

    A process may send the support interface to filament 2 whatever the
    file uses. The slicer's GUI has that filament because the user added
    it; the command line falls back to the first without a word.
    """
    supports = str(process.get("enable_support")) == "1" or bool(
        _float(process.get("raft_layers"))
    )
    tower = str(process.get("enable_prime_tower")) == "1"
    active = {
        "support": supports,
        "support_interface": supports,
        "wall": True,
        "sparse_infill": True,
        "solid_infill": True,
        "wipe_tower": tower,
    }
    out: dict[int, list[str]] = {}
    for use, on in active.items():
        slot = int(_float(process.get(f"{use}_filament")) or 0)
        if on and slot > 0:  # 0 is "the part's own"
            out.setdefault(slot, []).append(use)
    return out


def preset_facts(r: Resolved) -> dict[str, Any]:
    """The handful of facts a process or filament is chosen by."""
    s = r.settings
    if r.kind == "process":
        return {"layer_height": _float(s.get("layer_height")), "uses": filament_uses(s)}
    return {
        "type": _first(s.get("filament_type")) or None,
        "color": _first(s.get("default_filament_colour"))
        or _first(s.get("filament_colour"))
        or None,
    }


_EPSILON = 1e-6
_MODEL = re.compile(r'printer_model\s*==\s*"([^"]+)"')
_NOZZLE = re.compile(r"nozzle_diameter\[0\]\s*==\s*([\d.]+)")
_NOTES = re.compile(r"printer_notes\s*=~\s*/\.\*([^/]*?)\.\*/")


def compatible(
    compatible_printers: list[str],
    condition: str,
    machine_name: str | None,
    machine: dict[str, Any],
    notes: str = "",
) -> bool:
    """Whether a process or filament suits the machine.

    The explicit list decides when there is one. A condition is checked
    for the three shapes vendor profiles use — the model, the first
    nozzle, a printer note — and anything else in it is not held
    against the preset.
    """
    if compatible_printers:
        return machine_name in compatible_printers
    if not condition:
        return True
    models = _MODEL.findall(condition)
    if (
        models
        and machine.get("printer_model") not in models
        and " or " not in condition
    ):
        return False
    nozzles = _NOZZLE.findall(condition)
    nozzle = machine.get("nozzle")
    if (
        nozzles
        and nozzle is not None
        and all(abs(float(n) - nozzle) > _EPSILON for n in nozzles)
    ):
        return False
    wanted_notes = _NOTES.findall(condition)
    return not (
        wanted_notes
        and " or " not in condition
        and not all(n in notes for n in wanted_notes)
    )
