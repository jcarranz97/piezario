"""What a fonts or icons file is, read from its name and bytes.

Ported from the desktop app (``web/lib/fonts.ts``, ``icons.ts`` and
``license.ts``), so a catalog reads the same in both.
"""

import re
from typing import Any

from app.assets.models import AssetTree
from app.imports import frontmatter
from app.imports.derive import description_from_body

FONT_FORMATS = {
    ".ttf": "truetype",
    ".otf": "opentype",
    ".woff": "woff",
    ".woff2": "woff2",
}
_LICENSE = re.compile(r"^(licen[cs]e|copying)(\.(txt|md))?$", re.IGNORECASE)

# The most specific pattern first.
_SIGNATURES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(p, re.IGNORECASE), label)
    for p, label in (
        (r"SIL OPEN FONT LICENSE", "SIL OFL"),
        (r"Apache License", "Apache 2.0"),
        (r"GNU AFFERO GENERAL PUBLIC LICENSE", "AGPL"),
        (r"GNU LESSER GENERAL PUBLIC LICENSE", "LGPL"),
        (r"GNU GENERAL PUBLIC LICENSE[\s\S]{0,200}Version 3", "GPL-3.0"),
        (r"GNU GENERAL PUBLIC LICENSE[\s\S]{0,200}Version 2", "GPL-2.0"),
        (r"GNU GENERAL PUBLIC LICENSE", "GPL"),
        (r"Mozilla Public License", "MPL 2.0"),
        (r"Attribution-NonCommercial-ShareAlike", "CC BY-NC-SA"),
        (r"Attribution-NonCommercial-NoDerivat", "CC BY-NC-ND"),
        (r"Attribution-NonCommercial", "CC BY-NC"),
        (r"Attribution-ShareAlike", "CC BY-SA"),
        (r"Attribution-NoDerivat", "CC BY-ND"),
        (r"CC0|Creative Commons Zero", "CC0"),
        (r"Creative Commons Attribution", "CC BY"),
        (r"released into the public domain", "Unlicense"),
        (
            r"Redistribution and use in source and binary forms[\s\S]{0,600}"
            r"Neither the name",
            "BSD 3-Clause",
        ),
        (r"Redistribution and use in source and binary forms", "BSD 2-Clause"),
        (r"MIT License|Permission is hereby granted, free of charge", "MIT"),
    )
]

# Magic numbers: TrueType (two forms), OpenType, WOFF, WOFF2, a collection.
_FONT_MAGIC = (b"\x00\x01\x00\x00", b"true", b"OTTO", b"wOFF", b"wOF2", b"ttcf")
_SVG = re.compile(rb"<svg[\s>]", re.IGNORECASE)


def _ext(name: str) -> str:
    dot = name.rfind(".")
    return name[dot:].lower() if dot > 0 else ""


def is_font(name: str) -> bool:
    """A font file the browser can load."""
    return _ext(name) in FONT_FORMATS


def is_icon(name: str) -> bool:
    """An SVG."""
    return _ext(name) == ".svg"


def is_readme(name: str) -> bool:
    """A folder's README.md."""
    return name.lower() == "readme.md"


def is_license(name: str) -> bool:
    """LICENSE, LICENCE, COPYING, with an optional .txt or .md."""
    return bool(_LICENSE.match(name))


def is_preset(name: str) -> bool:
    """A slicer preset: the ``.json``, not its ``.info`` sidecar."""
    return _ext(name) == ".json"


def belongs(tree: AssetTree, name: str) -> bool:
    """Whether the tree keeps this file at all."""
    if tree is AssetTree.FONTS:
        return is_font(name) or is_license(name)
    if tree is AssetTree.PROFILES:
        return is_preset(name)
    return is_icon(name) or is_readme(name) or is_license(name)


def looks_right(name: str, data: bytes) -> bool:
    """A font starts with a font's magic; an SVG holds ``<svg`` (FR-298)."""
    if is_font(name):
        return data[:4] in _FONT_MAGIC
    if is_icon(name):
        return bool(_SVG.search(data[:65536]))
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def detect_license(text: str) -> str | None:
    """A short label for a licence we know, or None."""
    head = text[:4000]
    return next((label for pattern, label in _SIGNATURES if pattern.search(head)), None)


def read_meta(name: str, data: bytes) -> dict[str, Any]:
    """What is worth keeping from a README or a LICENSE, read once."""
    if is_license(name):
        return {"license": detect_license(data.decode("utf-8", "replace"))}
    if is_readme(name):
        yaml_text, body = frontmatter.split(data.decode("utf-8", "replace"))
        meta = frontmatter.parse(yaml_text)
        body = body.strip()
        return {
            "description": meta.description or description_from_body(body),
            "tags": meta.tags,
            "source": meta.source,
            "license": meta.license,
            "body": body,
        }
    return {}


def _split_camel(value: str) -> str:
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value)
    return re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", value).strip()


def font_name(name: str) -> tuple[str, str]:
    """``SairaCondensed-Bold.ttf`` → ("Saira Condensed", "Bold") (FR-104)."""
    stem = name[: name.rfind(".")] if "." in name else name
    raw_family, *rest = re.split(r"[-_]", stem)
    family = _split_camel(raw_family) or stem
    style = _split_camel(" ".join(rest)) if rest else "Regular"
    return family, style


def icon_name(name: str) -> str:
    """``instagram-logo.svg`` → "Instagram logo"."""
    stem = name[: name.rfind(".")] if "." in name else name
    words = re.sub(r"[-_]+", " ", stem).strip()
    return words[:1].upper() + words[1:]


def css_id(rel_path: str) -> str:
    """A CSS-safe id, unique across the tree (FR-106)."""
    stem = rel_path[: rel_path.rfind(".")] if "." in rel_path else rel_path
    return "f-" + re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")


def flatten_categories(paths: list[str]) -> dict[str, list[str]]:
    """Each font's categories, with single-font packaging folders dropped.

    A folder whose whole subtree holds exactly one font contributes no
    category, applied repeatedly so ``A/B/only.ttf`` collapses to the
    top (FR-105).
    """
    cats = {p: p.split("/")[:-1] for p in paths}
    changed = True
    while changed:
        changed = False
        per_dir: dict[str, int] = {}
        for c in cats.values():
            if c:
                key = "/".join(c)
                per_dir[key] = per_dir.get(key, 0) + 1
        for p, c in cats.items():
            if not c:
                continue
            key = "/".join(c)
            deeper = any(o != key and o.startswith(key + "/") for o in per_dir)
            if per_dir.get(key) == 1 and not deeper:
                cats[p] = c[:-1]
                changed = True
    return cats
