"""Reading ``catalog.yaml`` (FR-048).

Only the keys that shape the tree are read here. A malformed file falls
back to defaults with a warning rather than failing the sync: taking a
catalog down over a stray colon is the wrong trade.
"""

from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class ImportConfig:
    """Where the trees start and which folders are noise or output."""

    models_dir: str = "models"
    fonts_dir: str = "fonts"
    icons_dir: str = "icons"
    profiles_dir: str = "profiles"
    exclude: list[str] | None = None  # None: keep the catalog's stored list
    output_dirs: list[str] | None = None
    warnings: list[str] = field(default_factory=list)


def _string_list(value: object) -> list[str] | None:
    if not isinstance(value, list):
        return None
    out = [v.strip() for v in value if isinstance(v, str) and v.strip()]  # pyright: ignore[reportUnknownVariableType]
    return out or None


def _relative_dir(value: object, default: str) -> str:
    """A safe relative directory, or the default for anything else."""
    if not isinstance(value, str) or not value.strip():
        return default
    path = Path(value.strip())
    if path.is_absolute() or ".." in path.parts:
        return default
    return path.as_posix().strip("/") or "."


def read_catalog_config(root: Path) -> ImportConfig:
    """Read ``root/catalog.yaml``; any problem means defaults plus a warning."""
    config = ImportConfig()
    path = root / "catalog.yaml"
    if not path.is_file():
        return config
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        config.warnings.append(
            f"catalog.yaml could not be read ({exc}); defaults used."
        )
        return config
    if data is None:
        return config
    if not isinstance(data, dict):
        config.warnings.append("catalog.yaml is not a mapping; defaults used.")
        return config
    config.models_dir = _relative_dir(data.get("models_dir"), "models")
    config.fonts_dir = _relative_dir(data.get("fonts_dir"), "fonts")
    config.icons_dir = _relative_dir(data.get("icons_dir"), "icons")
    config.profiles_dir = _relative_dir(data.get("profiles_dir"), "profiles")
    config.exclude = _string_list(data.get("exclude"))
    config.output_dirs = _string_list(data.get("output_dirs"))
    return config
