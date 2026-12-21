"""Writing a README for a project the server owns (FR-293).

The editor works on three parts — the common fields, every other
frontmatter key as YAML, and the markdown body — and this module joins
them into one ``README.md`` and splits one back apart. The file is then
read by the same parser the sync uses, so a project edited here and the
same folder committed to git derive identically.

Rules, as in the desktop app's ``write.ts``: an empty field removes its
key; keys this form does not know are kept, in their order; the retired
singular spellings (``material:``, ``printer:``, ``profile:``) are
rewritten as the lists they became.
"""

import datetime as dt
from typing import Any

import yaml

from app.imports import frontmatter

# The form's fields, in the order they are written.
TEXT_FIELDS = ("title", "description", "status", "source", "license")
LIST_FIELDS = ("tags", "materials", "printers", "profiles")
FORM_KEYS = (*TEXT_FIELDS, "date", *LIST_FIELDS)
_RETIRED = {"material": "materials", "printer": "printers", "profile": "profiles"}


class FrontmatterError(ValueError):
    """The "other fields" YAML is not a mapping, or uses a form key."""


def _load(yaml_text: str | None) -> dict[str, Any]:
    if not yaml_text or not yaml_text.strip():
        return {}
    try:
        data = yaml.safe_load(yaml_text)
    except yaml.YAMLError:
        return {}
    return {str(k): v for k, v in data.items()} if isinstance(data, dict) else {}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]


def _dump(data: dict[str, Any]) -> str:
    return yaml.safe_dump(
        data, sort_keys=False, allow_unicode=True, default_flow_style=False
    ).strip()


def split_readme(text: str) -> tuple[dict[str, Any], str, str]:
    """``(form fields, other frontmatter as YAML, body)``."""
    yaml_text, body = frontmatter.split(text)
    data = _load(yaml_text)
    for old, new in _RETIRED.items():
        if old in data and new not in data:
            data[new] = data.pop(old)
        data.pop(old, None)
    meta = frontmatter.parse(yaml_text)
    fields: dict[str, Any] = {
        "title": meta.title,
        "description": meta.description,
        "status": meta.status,
        "source": meta.source,
        "license": meta.license,
        "date": meta.date.isoformat() if meta.date else None,
        "tags": meta.tags,
        "materials": meta.materials,
        "printers": meta.printers,
        "profiles": meta.profiles,
    }
    other = {k: v for k, v in data.items() if k not in FORM_KEYS}
    return fields, _dump(other) if other else "", body


def _other(other_yaml: str) -> dict[str, Any]:
    """The "other fields" box, as a mapping without the form's keys."""
    other: dict[str, Any] = {}
    if other_yaml.strip():
        try:
            loaded = yaml.safe_load(other_yaml)
        except yaml.YAMLError as exc:
            msg = f"The other fields are not valid YAML: {exc}"
            raise FrontmatterError(msg) from exc
        if loaded is not None and not isinstance(loaded, dict):
            msg = "The other fields must be keys with values, one per line."
            raise FrontmatterError(msg)
        other = {str(k): v for k, v in (loaded or {}).items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    clash = sorted((set(other) & set(FORM_KEYS)) | (set(other) & set(_RETIRED)))
    if clash:
        msg = f"Set {', '.join(clash)} in the form, not among the other fields."
        raise FrontmatterError(msg)
    return other


def join_readme(fields: dict[str, Any], other_yaml: str, body: str) -> str:
    """One README.md from the form's three parts."""
    other = _other(other_yaml)

    data: dict[str, Any] = {}
    for key in TEXT_FIELDS:
        value = (fields.get(key) or "").strip()
        if value:
            data[key] = value
    date = (fields.get("date") or "").strip()
    if date:
        data["date"] = dt.date.fromisoformat(date)
    for key in LIST_FIELDS:
        items = [str(v).strip() for v in fields.get(key) or [] if str(v).strip()]
        if items:
            data[key] = items
    data.update(other)

    body = body.strip()
    if not data:
        return f"{body}\n" if body else ""
    return (
        f"---\n{_dump(data)}\n---\n\n{body}\n" if body else f"---\n{_dump(data)}\n---\n"
    )


def set_frontmatter(text: str, changes: dict[str, Any]) -> str:
    """Set or remove (``None``) frontmatter keys, keeping the rest and the body.

    How a price set on the web reaches a README the server owns.
    """
    yaml_text, body = frontmatter.split(text)
    data = _load(yaml_text)
    for key, value in changes.items():
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
    body = body.strip()
    if not data:
        return f"{body}\n" if body else ""
    return (
        f"---\n{_dump(data)}\n---\n\n{body}\n" if body else f"---\n{_dump(data)}\n---\n"
    )
