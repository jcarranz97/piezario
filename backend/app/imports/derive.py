"""What is computed, never declared (FR-063 to FR-066, FR-076)."""

import re
from dataclasses import dataclass, field

from app.imports import frontmatter
from app.imports.kinds import FileKind, capabilities_for, classify
from app.imports.walker import WalkedFile, WalkedProject

DESCRIPTION_LIMIT = 240
README_MAX_BYTES = 1_000_000
_COVER_HINT = re.compile(r"^cover\.|preview|_render", re.IGNORECASE)


@dataclass
class ImportedProject:
    """One project, fully derived and ready to store."""

    path: str
    categories: list[str]
    title: str
    description: str | None
    body: str
    has_readme: bool
    meta: frontmatter.Frontmatter
    files: list[WalkedFile]
    kinds: dict[str, FileKind]  # rel_path → kind
    capabilities: list[str]
    cover: str | None  # rel_path of the cover image
    warnings: list[str] = field(default_factory=list[str])


def title_from_name(name: str) -> str:
    """``ysisi-nametag`` → ``Ysisi nametag`` (FR-064)."""
    words = re.sub(r"[-_]+", " ", name).strip()
    return words[:1].upper() + words[1:]


def description_from_body(body: str) -> str | None:
    """The first paragraph that is neither a heading nor an image (FR-065)."""
    for block in re.split(r"\n\s*\n", body):
        text = block.strip()
        if not text or text.startswith(("#", "!")):
            continue
        text = re.sub(r"\s+", " ", text)
        return re.sub(r"[*_`\[\]]", "", text)[:DESCRIPTION_LIMIT] or None
    return None


def pick_cover(files: list[WalkedFile], declared: str | None) -> str | None:
    """Declared → ``cover.*``/``*preview*``/``*_render*`` → first image (FR-066)."""
    return pick_cover_path([f.rel_path for f in files], declared)


def pick_cover_path(paths: list[str], declared: str | None) -> str | None:
    """:func:`pick_cover` over bare relative paths."""
    images = [p for p in paths if classify(p) is FileKind.IMAGE]
    if declared and declared in images:
        return declared
    preferred = next(
        (p for p in images if _COVER_HINT.search(p.rsplit("/", 1)[-1])), None
    )
    return preferred or (images[0] if images else None)


def derive(project: WalkedProject) -> ImportedProject:
    """Read a walked project's README and compute everything else."""
    warnings: list[str] = []
    readme = next(
        (
            f
            for f in project.files
            if not f.is_output and f.rel_path.lower() == "readme.md"
        ),
        None,
    )
    yaml_text, body = None, ""
    if readme is not None:
        if readme.size > README_MAX_BYTES:
            warnings.append("README.md is over 1 MB and was not read.")
        else:
            raw = readme.abs_path.read_bytes().decode("utf-8", errors="replace")
            yaml_text, body = frontmatter.split(raw)
    meta = frontmatter.parse(yaml_text)
    warnings.extend(meta.warnings)

    kinds = {f.rel_path: classify(f.rel_path) for f in project.files}
    return ImportedProject(
        path=project.path,
        categories=project.categories,
        title=meta.title or title_from_name(project.name),
        description=meta.description or description_from_body(body),
        body=body,
        has_readme=readme is not None,
        meta=meta,
        files=project.files,
        kinds=kinds,
        capabilities=capabilities_for(kinds.values(), kit=meta.is_kit),
        cover=pick_cover(project.files, meta.cover),
        warnings=warnings,
    )
