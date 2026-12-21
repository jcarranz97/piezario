"""The ``customize:`` frontmatter block, read leniently.

Carried from the desktop app's ``web/lib/customize-spec.ts``. The block
presents the form — which options are Basic and in what order, their
labels, starting values, and which ones draw from the catalog — while
the script's click command says what the options are. Anything malformed
is dropped rather than raised: a bad entry costs one label, not the form.
"""

from dataclasses import dataclass, field
from typing import Any, Literal, cast

Source = Literal["fonts", "filaments", "icons"]
SOURCES: tuple[Source, ...] = ("fonts", "filaments", "icons")
Scalar = str | int | float | bool

# Output naming and location belong to the runner, never to a form.
APP_OWNED = frozenset({"--outdir", "--name", "--stl", "--fcstd"})


@dataclass(frozen=True)
class Choice:
    """One option of a select."""

    label: str
    value: Scalar
    hex: str | None = None


@dataclass(frozen=True)
class BasicField:
    """One Basic field, in the README's order."""

    opt: str
    label: str | None = None
    placeholder: str | None = None
    choices: list[Choice] | None = None


@dataclass(frozen=True)
class Override:
    """Presentation for any field: label, help, placeholder, or hidden."""

    label: str | None = None
    help: str | None = None
    placeholder: str | None = None
    hide: bool = False


@dataclass(frozen=True)
class Spec:
    """The parsed block."""

    script: str
    defaults: dict[str, Scalar | list[str]] = field(
        default_factory=dict[str, Scalar | list[str]]
    )
    basic: list[BasicField] = field(default_factory=list[BasicField])
    from_catalog: dict[str, Source] = field(default_factory=dict[str, Source])
    fields: dict[str, Override] = field(default_factory=dict[str, Override])


def opt_of(name: str) -> str:
    """``body-color`` and ``--body-color`` are the same option."""
    name = name.strip()
    return name if name.startswith("--") else f"--{name}"


def _record(value: object) -> dict[str, Any]:
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}


def _scalar(value: object) -> bool:
    return isinstance(value, (str, int, float, bool))


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _choices(value: object) -> list[Choice] | None:
    if not isinstance(value, list):
        return None
    out: list[Choice] = []
    for entry in cast("list[object]", value):
        if isinstance(entry, (str, int, float)) and not isinstance(entry, bool):
            out.append(Choice(str(entry), entry))
            continue
        row = _record(entry)
        raw = row.get("value")
        if _scalar(raw):
            out.append(Choice(str(row.get("label", raw)), cast("Scalar", raw)))
    return out or None


def _defaults(raw: dict[str, Any]) -> dict[str, Scalar | list[str]]:
    out: dict[str, Scalar | list[str]] = {}
    for key, value in raw.items():
        if isinstance(value, list):
            rows = [str(v) for v in cast("list[object]", value) if _scalar(v)]
            if rows:
                out[opt_of(key)] = rows
        elif _scalar(value):
            out[opt_of(key)] = cast("Scalar", value)
    return out


def _basic(raw: object) -> list[BasicField]:
    out: list[BasicField] = []
    for entry in cast("list[object]", raw) if isinstance(raw, list) else []:
        if isinstance(entry, str):
            out.append(BasicField(opt_of(entry)))
            continue
        row = _record(entry)
        opt = _text(row.get("opt"))
        if opt:
            out.append(
                BasicField(
                    opt_of(opt),
                    _text(row.get("label")),
                    _text(row.get("placeholder")),
                    _choices(row.get("choices")),
                )
            )
    return out


def parse(block: object) -> Spec | None:
    """The block, or None when it names no usable script."""
    raw = _record(block)
    script = (_text(raw.get("script")) or "").strip()
    # A bare file name beside the README; anything else is not ours to run.
    if not script or "/" in script or "\\" in script or script.startswith("."):
        return None
    fields = {
        opt_of(k): Override(
            _text(_record(v).get("label")),
            _text(_record(v).get("help")),
            _text(_record(v).get("placeholder")),
            _record(v).get("hide") is True,
        )
        for k, v in _record(raw.get("fields")).items()
    }
    from_catalog: dict[str, Source] = {}
    for k, v in _record(raw.get("from_catalog")).items():
        if v in SOURCES:
            from_catalog[opt_of(k)] = cast("Source", v)
    return Spec(
        script=script,
        defaults=_defaults(_record(raw.get("defaults"))),
        basic=_basic(raw.get("basic")),
        from_catalog=from_catalog,
        fields=fields,
    )


def label_of(opt: str) -> str:
    """``--body-color`` → ``Body color``."""
    words = [w for w in opt.removeprefix("--").split("-") if w]
    if not words:
        return opt
    return " ".join([words[0].capitalize(), *words[1:]])
