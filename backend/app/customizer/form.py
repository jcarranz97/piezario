"""The form a project's generator takes, and a submitted form as argv.

Carried from the desktop app's ``customizeSchema`` and ``toArgv``
(``web/lib/customize.ts``). The form is the script's click options as
introspection read them (FR-272), presented by the README's
``customize:`` block. ``to_argv`` is the trust boundary (FR-273): every
value came from a browser or the bot, so it accepts only what the
schema declares, refuses non-numbers, and passes a file only for an
option bound to the catalog with ``from_catalog``. The caller sends an
id; the file is resolved here and copied into the run.
"""

import posixpath
import re
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets import derive
from app.assets.models import AssetTree, CatalogAsset
from app.customizer import rundir, spec as specs
from app.customizer.exceptions import CustomizerParamInvalidError
from app.customizer.schemas import (
    ChoiceOut,
    DependsOn,
    MultiFieldOut,
    MultiPartOut,
    ParamGroup,
    ParamOut,
)
from app.inventory.models import Filament
from app.projects.models import Project

HEX = re.compile(r"^#[0-9a-f]{6}$", re.IGNORECASE)
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# Only here to catch what is not a real number: a seed is a number too.
MAX_MAGNITUDE = 1e12
MAX_TEXT = 200
MAX_ENTRIES = 200
# A prefix shared by this many Advanced fields becomes a group.
MIN_GROUP = 2


@dataclass
class Form:
    """The fields, plus what resolving catalog ids needs."""

    basic: list[ParamOut]
    advanced: list[ParamGroup]
    help: str
    readme_defaults: dict[str, Any]  # by field name
    assets: dict[str, CatalogAsset]  # font and icon ids → rows

    def params(self) -> list[ParamOut]:
        """Every field, Basic first."""
        return self.basic + [p for g in self.advanced for p in g.params]


def _record(value: object) -> dict[str, Any]:
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}


def _assets(db: Session, project: Project, tree: AssetTree) -> list[CatalogAsset]:
    return list(
        db.scalars(
            select(CatalogAsset)
            .where(
                CatalogAsset.catalog_id == project.catalog_id,
                CatalogAsset.tree == tree,
                CatalogAsset.active,
            )
            .order_by(CatalogAsset.rel_path)
        )
    )


def _font_choices(fonts: list[CatalogAsset]) -> list[ChoiceOut]:
    out: list[ChoiceOut] = []
    for a in fonts:
        family, style = derive.font_name(a.name)
        label = family if style == "Regular" else f"{family} {style}"
        ext = a.name[a.name.rfind(".") :].lower()
        out.append(
            ChoiceOut(
                label=label,
                value=str(a.id),
                font_format=derive.FONT_FORMATS.get(ext),
                content_hash=a.content_hash,
            )
        )
    return sorted(out, key=lambda c: c.label.lower())


def _icon_choices(icons: list[CatalogAsset]) -> list[ChoiceOut]:
    return [
        ChoiceOut(label=a.rel_path.removesuffix(".svg"), value=str(a.id)) for a in icons
    ]


def _filament_choices(db: Session, project: Project) -> list[ChoiceOut]:
    """Stocked colours, deduplicated by hex: presets, not a limit."""
    seen: dict[str, ChoiceOut] = {}
    rows = db.scalars(
        select(Filament)
        .where(Filament.catalog_id == project.catalog_id, Filament.active)
        .order_by(Filament.key)
    )
    for f in rows:
        for color in f.colors or []:
            raw = color.get("hex")
            hexv = str(raw).strip().lower() if raw else ""
            if HEX.match(hexv) and hexv not in seen:
                seen[hexv] = ChoiceOut(
                    label=str(color.get("name") or hexv), value=hexv, hex=hexv
                )
    return list(seen.values())


def _multi(raw: dict[str, Any] | None, label: str) -> MultiFieldOut:
    if raw:
        parts = [
            MultiPartOut(**_record(p))
            for p in raw.get("parts") or []
            if _record(p).get("key")
        ]
        if parts:
            return MultiFieldOut(
                add_label=str(raw.get("add_label") or "Add"),
                empty_label=raw.get("empty_label"),
                separator=str(raw.get("separator") or ""),
                parts=parts,
            )
    return MultiFieldOut(
        add_label=f"Add {label.lower()}",
        parts=[MultiPartOut(key="value", label=label, type="text")],
    )


def _group(params: list[ParamOut]) -> list[ParamGroup]:
    """Advanced fields by shared prefix; strays go under General, last."""

    def prefix(opt: str) -> str:
        parts = opt.removeprefix("--").split("-")
        return parts[0] if len(parts) > 1 else ""

    counts: dict[str, int] = {}
    for p in params:
        if prefix(p.opt):
            counts[prefix(p.opt)] = counts.get(prefix(p.opt), 0) + 1
    groups: dict[str, list[ParamOut]] = {}
    for p in params:
        pre = prefix(p.opt)
        grouped = bool(pre) and counts.get(pre, 0) >= MIN_GROUP
        title = pre.capitalize() if grouped else "General"
        groups.setdefault(title, []).append(p)
    order = sorted(groups, key=lambda t: t == "General")
    return [ParamGroup(title=t, params=groups[t]) for t in order]


class _Builder:
    """Builds one field at a time from the raw introspected option."""

    def __init__(self, db: Session, project: Project, spec: specs.Spec) -> None:
        self.db = db
        self.project = project
        self.spec = spec
        self.basic = {b.opt: b for b in spec.basic}
        self.assets: dict[str, CatalogAsset] = {}
        self._cache: dict[str, list[ChoiceOut]] = {}

    def catalog_choices(self, source: str) -> list[ChoiceOut]:
        if source not in self._cache:
            if source == "filaments":
                self._cache[source] = _filament_choices(self.db, self.project)
            else:
                tree = AssetTree.FONTS if source == "fonts" else AssetTree.ICONS
                rows = _assets(self.db, self.project, tree)
                if source == "fonts":
                    rows = [a for a in rows if derive.is_font(a.name)]
                    self._cache[source] = _font_choices(rows)
                else:
                    rows = [a for a in rows if a.name.lower().endswith(".svg")]
                    self._cache[source] = _icon_choices(rows)
                self.assets.update({str(a.id): a for a in rows})
        return self._cache[source]

    def build(self, raw: dict[str, Any], multi: dict[str, Any]) -> ParamOut | None:
        opt = str(raw.get("opt") or "")
        override = self.spec.fields.get(opt)
        if not opt or opt in specs.APP_OWNED or (override and override.hide):
            return None
        source = self.spec.from_catalog.get(opt)
        kind = str(raw.get("type") or "text")
        # A file parameter nobody bound to the catalog is never offered,
        # which is also what stops a run ever accepting a path for it.
        if kind == "path" and not source:
            return None
        field = self.basic.get(opt)
        declared = (
            [ChoiceOut(label=c.label, value=c.value) for c in field.choices]
            if field and field.choices
            else None
        )
        from_script = [
            ChoiceOut(label=str(c), value=c) for c in raw.get("choices") or []
        ] or None
        bound = self.catalog_choices(source) if source else None
        choices = [*(declared or []), *bound] if bound else declared or from_script
        label = (
            (field and field.label)
            or (override and override.label)
            or specs.label_of(opt)
        )
        multiple = (
            _multi(_record(multi.get(opt)), label) if raw.get("multiple") else None
        )
        seed = self.spec.defaults.get(opt, raw.get("default"))
        entries: list[str] = []
        value: Any = None
        if multiple:
            seeds = cast("list[object]", seed) if isinstance(seed, list) else [seed]
            entries = [str(s) for s in seeds if s is not None]
        elif not isinstance(seed, list):
            value = seed
        # A starting value the control cannot show starts empty instead,
        # which means the script's own default applies.
        if value is not None and source == "fonts":
            if not any(str(c.value) == str(value) for c in choices or []):
                value = None
        elif value is not None and source == "filaments":
            value = (
                value.lower() if isinstance(value, str) and HEX.match(value) else None
            )
        return ParamOut(
            name=str(raw.get("name") or opt.removeprefix("--").replace("-", "_")),
            opt=opt,
            secondary=raw.get("secondary"),
            label=label,
            help=(override and override.help) or str(raw.get("help") or ""),
            type=kind,
            choices=choices,
            default=value,
            default_hint=raw.get("default_hint"),
            required=bool(raw.get("required")),
            placeholder=(field and field.placeholder)
            or (override and override.placeholder),
            source=source,
            multiple=multiple,
            entries=entries,
        )


def build(db: Session, project: Project) -> Form | None:
    """The form, or None when the project has no readable one."""
    spec = specs.parse(project.customize)
    schema = project.customize_schema
    if spec is None or not schema:
        return None
    builder = _Builder(db, project, spec)
    multi = _record(schema.get("multi_fields"))
    built = [builder.build(_record(raw), multi) for raw in schema.get("params") or []]
    params = [p for p in built if p is not None]
    by_opt = {p.opt: p for p in params}
    for opt, dep in _record(schema.get("dependent_defaults")).items():
        param, controller = by_opt.get(opt), by_opt.get(str(dep.get("on")))
        if not param or not controller or controller is param:
            continue
        mapping = {str(k): v for k, v in _record(dep.get("map")).items()}
        param.depends_on = DependsOn(name=controller.name, map=mapping)
        if controller.default is not None and str(controller.default) in mapping:
            param.default = mapping[str(controller.default)]
    basic = [by_opt[b.opt] for b in spec.basic if b.opt in by_opt]
    basic_opts = {p.opt for p in basic}
    defaults = {
        p.name: (p.entries if p.multiple else p.default)
        for p in params
        if p.opt in spec.defaults
    }
    return Form(
        basic=basic,
        advanced=_group([p for p in params if p.opt not in basic_opts]),
        help=str(schema.get("help") or ""),
        readme_defaults=defaults,
        assets=builder.assets,
    )


# --- a submitted form as argv ---------------------------------------------


@dataclass
class Argv:
    """What to run, and the catalog files it names."""

    argv: list[str]
    params: dict[str, Any]
    placed: list[rundir.Placed]


def _split(entry: str, parts: int, separator: str) -> list[str]:
    """From the right, once per gap, as the script reads it back."""
    if parts <= 1 or not separator:
        return [entry]
    cells: list[str] = []
    rest = entry
    for _ in range(parts - 1):
        at = rest.rfind(separator)
        if at < 0:
            break
        cells.insert(0, rest[at + len(separator) :])
        rest = rest[:at]
    cells.insert(0, rest)
    return cells + [""] * (parts - len(cells))


class _Resolver:
    def __init__(self, form: Form, project: Project) -> None:
        self.form = form
        self.workdir = rundir.workdir(project)
        self.placed: dict[str, rundir.Placed] = {}

    def asset_path(self, asset: CatalogAsset, tree: str) -> str:
        rel = f"{tree}/{asset.rel_path}"
        self.placed[rel] = rundir.Placed(rel, asset.storage_key, asset.content_hash)
        return posixpath.relpath(rel, self.workdir)

    def catalog(self, source: str, text: str, param: ParamOut) -> str:
        """A catalog id as the file (or colour) the script receives."""
        if source == "filaments":
            hexv = text.lower()
            if not HEX.match(hexv):
                raise CustomizerParamInvalidError(
                    param.name, f"{param.label} must be a colour like #c0392b."
                )
            return hexv
        asset = self.form.assets.get(text)
        if asset is not None:
            return self.asset_path(asset, source)
        if source == "icons" and any(str(c.value) == text for c in param.choices or []):
            return text  # a name the README declared, like "hearts"
        what = "font" if source == "fonts" else "icon"
        raise CustomizerParamInvalidError(
            param.name, f"{param.label}: no such {what} in the catalog."
        )


def _clean_text(param: ParamOut, text: str) -> str:
    if len(text) > MAX_TEXT:
        raise CustomizerParamInvalidError(param.name, f"{param.label} is too long.")
    if CONTROL.search(text):
        raise CustomizerParamInvalidError(
            param.name, f"{param.label} contains characters it cannot use."
        )
    return text


def _rows(param: ParamOut, raw: object, res: _Resolver) -> list[str]:
    """A repeatable option: one flag per non-blank row."""
    rows = cast("list[object]", raw) if isinstance(raw, list) else [raw]
    rows = [r for r in rows if r is not None]
    if len(rows) > MAX_ENTRIES:
        raise CustomizerParamInvalidError(
            param.name, f"{param.label}: too many entries."
        )
    multi = param.multiple
    assert multi is not None  # noqa: S101 — only called for repeatable options
    bound = any(p.source for p in multi.parts)
    out: list[str] = []
    for row in rows:
        entry = _clean_text(param, str(row).strip())
        if not entry:
            continue
        if bound:
            cells = _split(entry, len(multi.parts), multi.separator)
            for i, part in enumerate(multi.parts):
                if part.source and cells[i]:
                    cells[i] = res.catalog(part.source, cells[i], param)
            while len(cells) > 1 and not cells[-1].strip():
                cells.pop()
            entry = multi.separator.join(cells)
        out += [param.opt, entry]
    return out


def _number(param: ParamOut, text: str) -> str:
    try:
        num = float(text)
    except ValueError:
        num = float("nan")
    if num != num or abs(num) > MAX_MAGNITUDE:  # noqa: PLR0124 — NaN check
        raise CustomizerParamInvalidError(
            param.name, f"{param.label} must be a number."
        )
    if param.type == "integer":
        if not num.is_integer():
            raise CustomizerParamInvalidError(
                param.name, f"{param.label} must be a whole number."
            )
        return str(int(num))
    return repr(num) if not num.is_integer() else str(int(num))


def _one(param: ParamOut, raw: object, res: _Resolver) -> list[str]:  # noqa: PLR0911
    """One single-valued option as zero, one or two argv items."""
    if param.type == "flag":
        on = raw is True or raw in {"true", "on", "1"}
        if on:
            return [param.opt]
        # An off switch is said out loud: the script's default may be on.
        return [param.secondary] if param.secondary else []
    text = raw.strip() if isinstance(raw, str) else "" if raw is None else str(raw)
    if isinstance(raw, bool):
        text = "true" if raw else "false"
    # Blank leaves it to the script, except text, where blank is a value.
    if not text and (param.type != "text" or param.source):
        return []
    if param.source:
        return [param.opt, res.catalog(param.source, text, param)]
    if param.type in {"float", "integer"}:
        return [param.opt, _number(param, text)]
    if param.choices:
        match = next((c for c in param.choices if str(c.value) == text), None)
        if match is None:
            raise CustomizerParamInvalidError(
                param.name, f"{param.label}: {text} is not one of the options."
            )
        return [param.opt, str(match.value)]
    return [param.opt, _clean_text(param, text)]


def to_argv(form: Form, project: Project, values: dict[str, Any]) -> Argv:
    """Validate submitted values and build argv (FR-273).

    The README's ``defaults`` fill any field not sent, so a caller
    without the form (the bot) gets what the form would have started
    from. Unknown names are dropped: a stale field after a script edit
    should not fail the run.
    """
    merged = {**form.readme_defaults, **values}
    res = _Resolver(form, project)
    argv: list[str] = []
    kept: dict[str, Any] = {}
    # In the form's order, not the caller's: the same values sent in
    # another order are the same run, and hash the same (FR-276).
    for param in form.params():
        if param.name not in merged:
            continue
        raw = merged[param.name]
        kept[param.name] = raw
        argv += _rows(param, raw, res) if param.multiple else _one(param, raw, res)
    return Argv(argv=argv, params=kept, placed=list(res.placed.values()))
