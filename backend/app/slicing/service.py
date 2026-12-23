"""Slicer versions, presets and slices (FR-299 to FR-308, FR-318, FR-319).

A slice is queued as a job and polled, like a generation. The worker
resolves the presets, lays out a run folder (the input file and one JSON
per preset), and starts the active slicer of the chosen family in the
sandbox with that version mounted read-only. What comes back is a
``.gcode.3mf`` — the file a printer or a desktop slicer opens — plus
each plate's G-code on its own for the Lab's preview, and the slicer's
own summary of time and grams.
"""

import datetime as dt
import hashlib
import json
import logging
import re
import shutil
import uuid
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import delete, exists, func, select
from sqlalchemy.orm import Session

from app import storage
from app.assets.models import CatalogAsset
from app.audit_log import service as audit
from app.audit_log.models import ActionChannel
from app.catalogs.exceptions import CatalogNotFoundError
from app.catalogs.models import Catalog
from app.changes import copies
from app.changes.models import ProjectChangeFile
from app.config import settings
from app.costing import engine
from app.costing.service import rates_of
from app.customizer import rundir
from app.customizer.models import CustomizerRun, CustomizerRunFile
from app.customizer.runner import Command, Mount, Outcome, RunnerError, get_runner
from app.dependencies import CallerInfo
from app.downloads import signing
from app.downloads.exceptions import DownloadLinkInvalidError
from app.downloads.schemas import DownloadLink
from app.exceptions import AppExceptionError
from app.inventory import store as inventory
from app.inventory.models import Filament
from app.jobs import service as jobs
from app.jobs.models import JobStatus
from app.models import utcnow
from app.permissions import require_member
from app.printers.models import RUNNING, PrintJob, PrintStatus
from app.projects.models import Project, ProjectFile
from app.projects.service import is_editable
from app.slices import extract, plates as slice_plates
from app.slicing import (
    families,
    feedback,
    inspect3mf,
    installer,
    prepare,
    presets,
    process_settings as ps,
)
from app.slicing.models import (
    CatalogPresetChoice,
    ProjectPresetDefaults,
    SliceComment,
    SliceJob,
    SliceJobFile,
    SlicePrint,
    SlicerStatus,
    SlicerVersion,
)
from app.slicing.schemas import (
    LabSourceOut,
    PresetChoiceIn,
    PresetChoiceOut,
    PresetDefaultsIn,
    PresetOut,
    PresetsOut,
    ProcessSettingOut,
    ProcessSettingsOut,
    ProjectDefaultsIn,
    ReleaseOut,
    SliceChangeOut,
    SliceCostOut,
    SliceFileOut,
    SliceIn,
    SliceOut,
    SlicePlateOut,
    SlicerFamilyOut,
    SlicerVersionOut,
    SlotOut,
    SourceFileOut,
    SpoolIn,
    SpoolOut,
)
from app.uploads import service as uploads
from app.users.models import User

logger = logging.getLogger("piezario.slicing")

SLICEABLE = (".3mf", ".stl")
SLICED = ".gcode.3mf"
OUTPUT = "result.gcode.3mf"
RESULT = "result.json"
SEGFAULT = 139
HISTORY = 20
FILES_LIMIT = 300


class SlicingError(AppExceptionError):
    """Anything a slice request cannot proceed with."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(code, message, status_code=status_code)


class NotFoundError(AppExceptionError):
    """A slice, file or version the caller cannot see."""

    def __init__(self, what: str = "slice") -> None:
        super().__init__("NOT_FOUND", f"No such {what}.", status_code=404)


def _family(key: str) -> families.Family:
    fam = families.get(key)
    if fam is None:
        raise SlicingError("SLICER_UNKNOWN", f"Piezario does not run a slicer {key!r}.")
    return fam


def active_version(db: Session, family: str) -> SlicerVersion | None:
    """The version slices of this family run with."""
    return db.scalar(
        select(SlicerVersion).where(
            SlicerVersion.family == family, SlicerVersion.status == SlicerStatus.ACTIVE
        )
    )


def _require_active(db: Session, family: str) -> SlicerVersion:
    v = active_version(db, family)
    if v is None:
        label = _family(family).label
        raise SlicingError(
            "SLICER_NOT_INSTALLED",
            f"No version of {label} is active; an admin installs one "
            "under Admin → Slicers.",
            status_code=409,
        )
    return v


# --------------------------------------------------------------------------
# Admin: versions (FR-318, FR-319).
# --------------------------------------------------------------------------


def list_families(db: Session, *, with_versions: bool) -> list[SlicerFamilyOut]:
    """Every family, its active version and, for admins, the rest."""
    rows = db.scalars(
        select(SlicerVersion)
        .where(SlicerVersion.status != SlicerStatus.REMOVED)
        .order_by(SlicerVersion.created_at.desc())
    ).all()
    out: list[SlicerFamilyOut] = []
    for fam in families.FAMILIES.values():
        mine = [SlicerVersionOut.model_validate(v) for v in rows if v.family == fam.key]
        active = next((v for v in mine if v.status is SlicerStatus.ACTIVE), None)
        out.append(
            SlicerFamilyOut(
                key=fam.key,
                label=fam.label,
                repo=fam.repo,
                active=active,
                versions=mine if with_versions else [],
            )
        )
    return out


def list_releases(db: Session, family: str) -> list[ReleaseOut]:
    """Upstream releases with a Linux build. Admin."""
    fam = _family(family)
    have = set(
        db.scalars(
            select(SlicerVersion.version).where(
                SlicerVersion.family == family,
                SlicerVersion.status.not_in(
                    [SlicerStatus.REMOVED, SlicerStatus.FAILED]
                ),
            )
        )
    )
    return [
        ReleaseOut(
            tag=r.tag,
            version=r.version,
            name=r.name,
            published_at=r.published_at,
            prerelease=r.prerelease,
            html_url=r.html_url,
            asset_name=r.asset_name,
            size=r.size,
            sha256=r.sha256,
            installed=r.version in have,
        )
        for r in installer.releases(fam)
    ]


def start_install(db: Session, admin: User, family: str, tag: str) -> SlicerVersionOut:
    """Queue an install. Admin."""
    fam = _family(family)
    rel = installer.release(fam, tag)
    clash = db.scalar(
        select(SlicerVersion).where(
            SlicerVersion.family == family,
            SlicerVersion.version == rel.version,
            SlicerVersion.status.not_in([SlicerStatus.REMOVED, SlicerStatus.FAILED]),
        )
    )
    if clash is not None:
        raise SlicingError(
            "SLICER_ALREADY_INSTALLED",
            f"{fam.label} {rel.version} is already installed.",
            status_code=409,
        )
    v = SlicerVersion(
        family=family,
        version=rel.version,
        release_url=rel.html_url,
        source_url=rel.asset_url,
        upstream_sha256=rel.sha256,
        size_bytes=rel.size,
        status=SlicerStatus.INSTALLING,
        stage="queued",
        installed_by_user_id=admin.id,
    )
    db.add(v)
    db.flush()
    jobs.enqueue(db, jobs.INSTALL_SLICER, {"version_id": str(v.id)})
    audit.record(
        db,
        actor_user_id=admin.id,
        channel=ActionChannel.WEB,
        action="slicer.install",
        target_type="slicer_version",
        target_id=v.id,
        details={"family": family, "version": rel.version},
    )
    db.commit()
    return SlicerVersionOut.model_validate(v)


def install(db: Session, version_id: uuid.UUID) -> None:
    """Download, check and unpack a version, then test it. Worker."""
    v = db.get(SlicerVersion, version_id)
    if v is None or v.status is not SlicerStatus.INSTALLING or not v.source_url:
        return
    v.stage = "downloading"
    db.commit()
    target = presets.version_root(v.folder)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        sha, size = installer.install_files(v.source_url, v.upstream_sha256, target)
        presets._index.cache_clear()  # noqa: SLF001 — a fresh index for this folder
        v.sha256 = sha
        v.size_bytes = size
        v.installed_at = utcnow()
        _queue_test(db, v)
    except (installer.InstallError, presets.PresetError) as exc:
        _install_failed(
            db, v, exc.message if isinstance(exc, AppExceptionError) else str(exc)
        )
    except OSError as exc:
        _install_failed(db, v, f"Could not write the slicer: {exc}")
    db.commit()


def _install_failed(db: Session, v: SlicerVersion, message: str) -> None:
    v.status = SlicerStatus.FAILED
    v.stage = None
    v.error = message
    installer.remove_files(presets.version_root(v.folder))
    db.flush()


def _queue_test(db: Session, v: SlicerVersion) -> None:
    """The reference slice: a cube, with the family's own presets."""
    fam = _family(v.family)
    chosen = installer.test_presets(v.folder, fam)
    v.status = SlicerStatus.TESTING
    v.stage = "test slice"
    job = SliceJob(
        family=v.family,
        slicer_version_id=v.id,
        presets=chosen,
        input_name="cube-20mm.3mf",
        channel=ActionChannel.WEB,
        cache_key=uuid.uuid4().hex,
        is_test=True,
    )
    db.add(job)
    db.flush()
    jobs.enqueue(db, jobs.RUN_SLICE, {"slice_id": str(job.id)})


def retest(db: Session, admin: User, version_id: uuid.UUID) -> SlicerVersionOut:
    """Run the reference slice again. Admin."""
    v = db.get(SlicerVersion, version_id)
    if v is None or v.status not in {SlicerStatus.INSTALLED, SlicerStatus.ACTIVE}:
        raise NotFoundError("installed version")
    was_active = v.status is SlicerStatus.ACTIVE
    _queue_test(db, v)
    if was_active:
        # Keep slicing with it while the test runs.
        v.status = SlicerStatus.ACTIVE
    audit.record(
        db,
        actor_user_id=admin.id,
        channel=ActionChannel.WEB,
        action="slicer.test",
        target_type="slicer_version",
        target_id=v.id,
    )
    db.commit()
    return SlicerVersionOut.model_validate(v)


def activate(db: Session, admin: User, version_id: uuid.UUID) -> SlicerVersionOut:
    """Make a tested version the one slices use; the old one stays. Admin."""
    v = db.get(SlicerVersion, version_id)
    if v is None or v.status not in {SlicerStatus.INSTALLED, SlicerStatus.ACTIVE}:
        raise NotFoundError("installed version")
    current = active_version(db, v.family)
    if current is not None and current.id != v.id:
        current.status = SlicerStatus.INSTALLED
        db.flush()
    v.status = SlicerStatus.ACTIVE
    v.activated_at = utcnow()
    audit.record(
        db,
        actor_user_id=admin.id,
        channel=ActionChannel.WEB,
        action="slicer.activate",
        target_type="slicer_version",
        target_id=v.id,
        details={"family": v.family, "version": v.version},
    )
    db.commit()
    return SlicerVersionOut.model_validate(v)


def remove(db: Session, admin: User, version_id: uuid.UUID) -> None:
    """Delete an installed version that is not active. Admin."""
    v = db.get(SlicerVersion, version_id)
    if v is None or v.status is SlicerStatus.REMOVED:
        raise NotFoundError("installed version")
    if v.status is SlicerStatus.ACTIVE:
        raise SlicingError(
            "SLICER_ACTIVE",
            "This is the active version; activate another one before removing it.",
            status_code=409,
        )
    if v.status in {SlicerStatus.INSTALLING, SlicerStatus.TESTING}:
        raise SlicingError(
            "SLICER_BUSY", "This version is still being installed.", status_code=409
        )
    installer.remove_files(presets.version_root(v.folder))
    v.status = SlicerStatus.REMOVED
    audit.record(
        db,
        actor_user_id=admin.id,
        channel=ActionChannel.WEB,
        action="slicer.remove",
        target_type="slicer_version",
        target_id=v.id,
        details={"family": v.family, "version": v.version},
    )
    db.commit()


def _tested(db: Session, job: SliceJob) -> None:
    """Record a reference slice's outcome on its version."""
    v = db.get(SlicerVersion, job.slicer_version_id)
    if v is None:
        return
    summary = job.summary or {}
    v.test_result = {
        "slice_id": str(job.id),
        "ok": job.status is JobStatus.DONE,
        "seconds": summary.get("seconds"),
        "grams": summary.get("grams"),
        "error": job.error,
        "at": utcnow().isoformat(),
    }
    v.stage = None
    if v.status is SlicerStatus.ACTIVE:
        return  # a re-test of the active version changes nothing else
    if job.status is JobStatus.DONE:
        v.error = None
        if active_version(db, v.family) is None:
            v.status = SlicerStatus.ACTIVE
            v.activated_at = utcnow()
        else:
            v.status = SlicerStatus.INSTALLED
    elif v.status is SlicerStatus.TESTING and v.installed_at and not v.activated_at:
        _install_failed(db, v, f"The test slice failed: {job.error}")
    else:
        v.status = SlicerStatus.INSTALLED


# --------------------------------------------------------------------------
# Presets.
# --------------------------------------------------------------------------


def _member_catalog(db: Session, caller: CallerInfo, catalog_id: uuid.UUID) -> None:
    require_member(db, catalog_id, caller.user)


def _ctx(
    db: Session, catalog_id: uuid.UUID | None, v: SlicerVersion
) -> presets.Context:
    return presets.Context(db, catalog_id, v.family, v.folder)


def _system_out(kind: str, name: str, entry: dict[str, Any]) -> PresetOut:
    return PresetOut(
        ref=f"system:{name}",
        name=name,
        kind=kind,  # pyright: ignore[reportArgumentType]
        source="system",
        vendor=entry["vendor"],
    )


_CHOICE_FIELDS = {
    "machine": "machines",
    "process": "processes",
    "filament": "filaments",
}


def _chosen(
    db: Session, catalog_id: uuid.UUID, v: SlicerVersion
) -> dict[str, set[str]]:
    """The system presets a catalog offers, by their name in this version."""
    choice = db.get(CatalogPresetChoice, (catalog_id, v.family))
    out: dict[str, set[str]] = {kind: set() for kind in _CHOICE_FIELDS}
    if choice is None:
        return out
    for kind, field in _CHOICE_FIELDS.items():
        for name in getattr(choice, field):
            out[kind].add(presets.canonical(v.folder, kind, name) or name)
    return out


@dataclass(frozen=True)
class _Machine:
    """A chosen machine, and what decides which presets suit it."""

    resolved: presets.Resolved
    name: str
    facts: dict[str, Any]
    notes: str


def _machine(ctx: presets.Context, ref: str) -> _Machine:
    m = presets.resolve(ctx, "machine", ref)
    return _Machine(
        m,
        (m.system_name if m.source == "catalog" else m.name) or m.name,
        presets.machine_facts(m),
        str(m.settings.get("printer_notes") or ""),
    )


def _suits(m: _Machine, compatible: list[str], condition: str) -> bool:
    return presets.compatible(compatible, condition, m.name, m.facts, m.notes)


def _system_suiting(
    folder: str, kind: str, m: _Machine
) -> list[tuple[str, dict[str, Any]]]:
    """The slicer's own presets of a kind that suit a machine."""
    out: list[tuple[str, dict[str, Any]]] = []
    vendor = m.resolved.vendor
    for name, entries in sorted(presets._index(folder)["kinds"].get(kind, {}).items()):  # noqa: SLF001
        visible = [e for e in entries if e["visible"]]
        if not visible:
            continue
        e = presets._pick(visible, name, vendor)  # noqa: SLF001
        if e["vendor"] not in {vendor, presets.SHARED_VENDOR}:  # as the desktop app
            continue
        if _suits(m, e["compatible_printers"], e["condition"]):
            out.append((name, e))
    return out


def list_presets(  # noqa: PLR0913, PLR0917
    db: Session,
    caller: CallerInfo,
    catalog_id: uuid.UUID,
    family: str,
    machine: str | None,
    project_id: uuid.UUID | None = None,
) -> PresetsOut:
    """What the catalog offers for a family; with a machine, what suits it.

    Member. The catalog's own presets, plus the system presets it chose.
    With a project, also which of them its files start with.
    """
    _member_catalog(db, caller, catalog_id)
    project_id = _project_in(db, caller, project_id, catalog_id)
    v = _require_active(db, family)
    ctx = _ctx(db, catalog_id, v)
    index = presets._index(v.folder)["kinds"]  # noqa: SLF001
    own = presets.catalog_presets(db, catalog_id, family)
    chosen = _chosen(db, catalog_id, v)

    def catalog_out(p: presets.CatalogPreset) -> PresetOut:
        return PresetOut(
            ref=f"asset:{p.asset_id}",
            name=p.name,
            kind=p.kind,  # pyright: ignore[reportArgumentType]
            source="catalog",
            scope=p.scope,
        )

    machines = [catalog_out(p) for p in own if p.kind == "machine"]
    machines += [
        _system_out("machine", name, presets._pick(entries, name, None))  # noqa: SLF001
        for name, entries in sorted(index.get("machine", {}).items())
        if name in chosen["machine"]
    ]
    if not machine:
        return PresetsOut(
            family=family,
            version=v.version,
            machine=None,
            machines=machines,
            processes=[],
            filaments=[],
        )
    m = _machine(ctx, machine)
    picked = next((p for p in machines if p.ref == machine), None)
    if picked is None and m.resolved.source == "system":  # chosen once, since dropped
        picked = _system_out("machine", m.resolved.name, {"vendor": m.resolved.vendor})
    if picked is not None:
        picked = picked.model_copy(update={"facts": m.facts})

    def kind_list(kind: str) -> list[PresetOut]:
        out: list[PresetOut] = []
        for p in own:
            if p.kind != kind:
                continue
            try:
                r = presets.resolve(ctx, kind, f"asset:{p.asset_id}", m.resolved.vendor)
            except presets.PresetError:
                continue
            if _suits(
                m,
                list(r.settings.get("compatible_printers") or []),
                str(r.settings.get("compatible_printers_condition") or ""),
            ):
                out.append(
                    catalog_out(p).model_copy(update={"facts": presets.preset_facts(r)})
                )
        out += [
            _system_out(kind, name, e)
            for name, e in _system_suiting(v.folder, kind, m)
            if name in chosen[kind]
        ]
        return out

    out = PresetsOut(
        family=family,
        version=v.version,
        machine=picked,
        machines=machines,
        processes=kind_list("process"),
        filaments=kind_list("filament"),
    )
    _add_defaults(db, out, v, m.resolved.vendor, catalog_id, project_id)
    return out


def _add_defaults(  # noqa: PLR0913, PLR0917
    db: Session,
    out: PresetsOut,
    v: SlicerVersion,
    vendor: str | None,
    catalog_id: uuid.UUID,
    project_id: uuid.UUID | None,
) -> None:
    """Which of the presets offered the catalog and the project start with."""
    choice = db.get(CatalogPresetChoice, (catalog_id, v.family))
    if choice is not None:
        out.default_process = _default_ref(
            v, choice.default_process, vendor, out.processes
        )
        out.default_filament = _default_ref(
            v, choice.default_filament, vendor, out.filaments
        )
    project = db.get(Project, project_id) if project_id else None
    if project is not None:
        named = {_plain(n) for n in project.profiles}
        out.readme_process = next(
            (p.ref for p in out.processes if _plain(p.name) in named), None
        )
        out.readme_filament = next(
            (p.ref for p in out.filaments if _plain(p.name) in named), None
        )
    own = db.get(ProjectPresetDefaults, (project_id, v.family)) if project_id else None
    if own is not None:
        out.project_process = _default_ref(v, own.process, vendor, out.processes)
        out.project_filaments = {
            int(slot): ref
            for slot, name in own.filaments.items()
            if (ref := _default_ref(v, name, vendor, out.filaments))
        }


def _plain(name: str) -> str:
    """A preset's name as typed by hand: any dash, any case."""
    return " ".join(re.sub(r"[\u2010-\u2015]", "-", name).lower().split())


def _default_ref(
    v: SlicerVersion, name: str | None, vendor: str | None, offered: list[PresetOut]
) -> str | None:
    """A default among the presets offered, following renames."""
    if not name or not offered:
        return None
    names = {name, presets.canonical(v.folder, offered[0].kind, name, vendor)}
    return next((p.ref for p in offered if p.name in names), None)


def _member_project(db: Session, caller: CallerInfo, project_id: uuid.UUID) -> Project:
    project = db.get(Project, project_id)
    if project is None or not project.active:
        raise NotFoundError("project")
    try:
        require_member(db, project.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise NotFoundError("project") from exc
    return project


def _project_in(
    db: Session,
    caller: CallerInfo,
    project_id: uuid.UUID | None,
    catalog_id: uuid.UUID,
) -> uuid.UUID | None:
    """404 for a project named with a catalog that is not its own.

    The project itself, for a working copy: its defaults are kept there.
    """
    if project_id is None:
        return None
    project = _member_project(db, caller, project_id)
    if project.catalog_id != catalog_id:
        raise NotFoundError("project")
    return project.origin_id


def save_project_defaults(
    db: Session,
    caller: CallerInfo,
    project_id: uuid.UUID,
    family: str,
    data: ProjectDefaultsIn,
) -> None:
    """Any member may set the presets a project's files start with."""
    project_id = _member_project(db, caller, project_id).origin_id
    _family(family)
    row = db.get(ProjectPresetDefaults, (project_id, family))
    if row is None:
        row = ProjectPresetDefaults(project_id=project_id, family=family, filaments={})
        db.add(row)
    if "process" in data.model_fields_set:
        row.process = (data.process or "").strip() or None
    slots = dict(row.filaments)
    for slot, name in data.filaments.items():
        if name and name.strip():
            slots[str(slot)] = name.strip()
        else:
            slots.pop(str(slot), None)
    row.filaments = slots
    if data.changes is not None:
        row.changes = _clean(family, data.changes)
    row.updated_by_user_id = caller.user.id
    db.commit()


def _clean(family: str, changes: dict[str, str]) -> dict[str, str]:
    try:
        return ps.clean_all(family, changes)
    except ps.SettingError as exc:
        raise SlicingError("SLICE_SETTING_INVALID", str(exc)) from exc


def process_settings(
    db: Session,
    caller: CallerInfo,
    catalog_id: uuid.UUID,
    preset: tuple[str, str, str],
    file: tuple[str, uuid.UUID] | None,
) -> ProcessSettingsOut:
    """A process's settings, and what a file and its project change. Member.

    ``preset`` is the family and the machine's and process's references.
    """
    _member_catalog(db, caller, catalog_id)
    family, machine, process = preset
    v = _require_active(db, family)
    try:
        ctx = _ctx(db, catalog_id, v)
        m = presets.resolve(ctx, "machine", machine)
        values = presets.resolve(ctx, "process", process, m.vendor).settings
    except presets.PresetError as exc:
        raise SlicingError("SLICE_PRESET_INVALID", str(exc)) from exc
    own_values = ps.defaults(presets.version_root(v.folder))
    has = own_values if own_values is not None else values
    listed = [
        ProcessSettingOut(
            key=s.key,
            label=s.label,
            kind=s.kind,
            tab=s.tab,
            group=s.group,
            unit=s.unit,
            low=s.low,
            high=s.high,
            choices=list(ps.choices(family, s)),
            advanced=s.advanced,
            when=[(w.key, list(w.values), w.other) for w in s.when],
            value=ps.one(values[s.key] if s.key in values else has[s.key]),
        )
        for s in ps.SETTINGS.values()
        if s.key in has
    ]
    out = ProcessSettingsOut(settings=listed, own={}, left_out=[], project={})
    if file is None:
        return out
    src = _source(db, caller, *file)
    if src.project.catalog_id != catalog_id:
        raise NotFoundError("file")
    row = db.get(ProjectPresetDefaults, (src.project.id, family))
    out.project = {k: x for k, x in (row.changes if row else {}).items() if k in has}
    if src.rel_path.lower().endswith(".3mf"):
        with storage.open_blob(src.key) as handle:
            changes = inspect3mf.inspect(handle).changes
        for key, value in changes.items():
            usable = ps.fit(family, key, value) if key in has else None
            if usable is None:
                s = ps.SETTINGS.get(key)
                out.left_out.append(s.label if s else key)
            else:
                out.own[key] = usable
    return out


def _own_choice(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, family: str
) -> CatalogPresetChoice:
    """The catalog's choice for a family, to change. Member."""
    _member_catalog(db, caller, catalog_id)
    _family(family)
    choice = db.get(CatalogPresetChoice, (catalog_id, family))
    if choice is None:
        choice = CatalogPresetChoice(
            catalog_id=catalog_id,
            family=family,
            machines=[],
            processes=[],
            filaments=[],
        )
        db.add(choice)
    choice.updated_by_user_id = caller.user.id
    return choice


def save_preset_defaults(
    db: Session,
    caller: CallerInfo,
    catalog_id: uuid.UUID,
    family: str,
    data: PresetDefaultsIn,
) -> None:
    """Any member may set the presets the catalog's Lab starts with."""
    choice = _own_choice(db, caller, catalog_id, family)
    if "process" in data.model_fields_set:
        choice.default_process = (data.process or "").strip() or None
    if "filament" in data.model_fields_set:
        choice.default_filament = (data.filament or "").strip() or None
    db.commit()


def preset_choice(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, family: str
) -> PresetChoiceOut:
    """A catalog's choice of system presets, and what it can choose from."""
    _member_catalog(db, caller, catalog_id)
    v = _require_active(db, family)
    ctx = _ctx(db, None, v)
    chosen = _chosen(db, catalog_id, v)
    index = presets._index(v.folder)["kinds"]  # noqa: SLF001
    suiting: dict[str, set[str]] = {"process": set(), "filament": set()}
    for name in chosen["machine"]:
        if name not in index.get("machine", {}):
            continue
        m = _machine(ctx, f"system:{name}")
        for kind, names in suiting.items():
            names.update(n for n, _e in _system_suiting(v.folder, kind, m))
    return PresetChoiceOut(
        family=family,
        version=v.version,
        machines=sorted(chosen["machine"]),
        processes=sorted(chosen["process"]),
        filaments=sorted(chosen["filament"]),
        all_machines=sorted(
            name
            for name, entries in index.get("machine", {}).items()
            if any(e["visible"] for e in entries)
        ),
        all_processes=sorted(suiting["process"]),
        all_filaments=sorted(suiting["filament"]),
    )


def save_preset_choice(
    db: Session,
    caller: CallerInfo,
    catalog_id: uuid.UUID,
    family: str,
    data: PresetChoiceIn,
) -> PresetChoiceOut:
    """Any member may choose which slicer presets the catalog's Lab offers."""
    choice = _own_choice(db, caller, catalog_id, family)
    choice.machines = sorted({n.strip() for n in data.machines if n.strip()})
    choice.processes = sorted({n.strip() for n in data.processes if n.strip()})
    choice.filaments = sorted({n.strip() for n in data.filaments if n.strip()})
    db.commit()
    return preset_choice(db, caller, catalog_id, family)


# --------------------------------------------------------------------------
# What is being sliced.
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class _Source:
    """A sliceable file, whichever table it lives in."""

    kind: str
    id: uuid.UUID
    rel_path: str
    size: int
    sha: str
    key: str
    project: Project

    @property
    def name(self) -> str:
        return self.rel_path.rsplit("/", 1)[-1]

    def out(self) -> SourceFileOut:
        return SourceFileOut(
            kind=self.kind,  # pyright: ignore[reportArgumentType]
            id=self.id,
            name=self.name,
            rel_path=self.rel_path,
            size_bytes=self.size,
            project_id=self.project.id,
            project_title=self.project.title,
            project_path=self.project.path if self.project.active else None,
            catalog_id=self.project.catalog_id,
        )


def _source(db: Session, caller: CallerInfo, kind: str, file_id: uuid.UUID) -> _Source:
    src: _Source | None = None
    if kind == "project":
        f = db.get(ProjectFile, file_id)
        project = db.get(Project, f.project_id) if f else None
        if f is not None and project is not None and project.active and f.active:
            src = _Source(
                kind,
                f.id,
                f.rel_path,
                f.size_bytes,
                f.content_hash,
                f.storage_key,
                project,
            )
    elif kind == "run":
        rf = db.get(CustomizerRunFile, file_id)
        run = db.get(CustomizerRun, rf.run_id) if rf else None
        project = db.get(Project, run.project_id) if run else None
        if rf is not None and run is not None and run.expired_at is None and project:
            src = _Source(
                kind,
                rf.id,
                rf.rel_path,
                rf.size_bytes,
                rf.content_hash,
                rf.storage_key,
                project,
            )
    if src is None:
        raise NotFoundError("file")
    try:
        require_member(db, src.project.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise NotFoundError("file") from exc
    if not src.rel_path.lower().endswith(SLICEABLE):
        raise SlicingError("SLICE_FILE_KIND", "Only .3mf and .stl files can be sliced.")
    if src.rel_path.lower().endswith(SLICED):
        raise SlicingError(
            "SLICE_ALREADY_SLICED",
            "This file is already sliced: it holds G-code, not a model.",
        )
    return src


def _find_preset(
    ctx: presets.Context, kind: str, name: str | None, vendor: str | None
) -> str | None:
    """A reference for a preset the file names: the catalog's, else the slicer's."""
    if not name:
        return None
    for p in (
        presets.catalog_presets(ctx.db, ctx.catalog_id, ctx.family)
        if ctx.catalog_id
        else []
    ):
        if p.kind == kind and p.name == name:
            return f"asset:{p.asset_id}"
    current = presets.canonical(ctx.folder, kind, name, vendor)
    return f"system:{current}" if current else None


def _suits_file(
    db: Session,
    v: SlicerVersion,
    project: Project,
    machine: str | None,
) -> int:
    """How much a slicer is the one to open a file with; the most wins.

    One whose printer the file names and the catalog offers; then one the
    project's README names a preset of; then one the catalog has set up.
    """
    own = presets.catalog_presets(db, project.catalog_id, v.family)
    chosen = {f"system:{n}" for n in _chosen(db, project.catalog_id, v)["machine"]}
    offered = chosen | {f"asset:{p.asset_id}" for p in own if p.kind == "machine"}
    if machine in offered:
        return 3
    named = {_plain(n) for n in project.profiles}
    if any(_plain(p.name) in named for p in own):
        return 2
    return 1 if offered else 0


def lab_source(
    db: Session, caller: CallerInfo, kind: str, file_id: uuid.UUID
) -> LabSourceOut:
    """A file opened in the Lab, with the presets it asks for. Member."""
    src = _source(db, caller, kind, file_id)
    if src.rel_path.lower().endswith(".3mf"):
        with storage.open_blob(src.key) as handle:
            seen = inspect3mf.inspect(handle)
    else:
        seen = inspect3mf.Inspection(slots=[inspect3mf.Slot(slot=1)])
    family = machine = process = None
    filaments: list[str | None] = [None] * len(seen.slots)
    best = -1
    actives = [v for k in families.FAMILIES if (v := active_version(db, k)) is not None]
    for v in actives:
        ctx = _ctx(db, src.project.catalog_id, v)
        try:
            found = _find_preset(ctx, "machine", seen.machine, None)
        except presets.PresetError:
            continue
        suits = _suits_file(db, v, src.project, found)
        if suits > best:
            best = suits
            family, machine = v.family, found
            process = _find_preset(ctx, "process", seen.process, None)
            filaments = [
                _find_preset(ctx, "filament", s.preset, None) for s in seen.slots
            ]
    return LabSourceOut(
        file=src.out(),
        plates=seen.plates,
        slots=[
            SlotOut(
                slot=s.slot, color=s.color, type=s.type, preset=s.preset, used=s.used
            )
            for s in seen.slots
        ],
        saved_machine=seen.machine,
        saved_process=seen.process,
        family=family,
        machine=machine,
        process=process,
        filaments=filaments,
    )


# --------------------------------------------------------------------------
# Starting and running a slice.
# --------------------------------------------------------------------------


def _resolve_all(
    ctx: presets.Context,
    machine: str,
    process: str,
    filaments: list[str],
    changes: dict[str, str],
) -> tuple[presets.Resolved, presets.Resolved, list[presets.Resolved]]:
    m = presets.resolve(ctx, "machine", machine)
    p = presets.resolve(ctx, "process", process, m.vendor)
    p = replace(p, settings=ps.apply(p.settings, changes))
    fs = [presets.resolve(ctx, "filament", f, m.vendor) for f in filaments]
    return m, p, fs


def _for_cli(
    m: presets.Resolved,
    p: presets.Resolved,
    fs: list[presets.Resolved],
    changes: dict[str, str],
) -> list[dict[str, Any]]:
    """The settings as the command line takes them, saying which were changed.

    A slicer's project says so too, and Bambu Studio goes by it: a tree
    support nobody is known to have asked for becomes a normal one.
    """
    files = [presets.for_cli(r) for r in (m, p, *fs)]
    changed = set(changes)
    if ps.one(p.settings.get("support_type")) == "tree(auto)":
        changed.add("support_type")
    if changed:
        files[1][prepare.CHANGED] = [";".join(sorted(changed))]
    return files


def _changes(job: SliceJob) -> dict[str, str]:
    process = job.presets.get("process")
    return dict(process.get("changes") or {}) if isinstance(process, dict) else {}


# How a slice is run, beyond its file and presets. Raised when that
# changes, so a result made the old way is not handed back as the same.
RECIPE = 5


def _key(
    sha: str,
    v: SlicerVersion,
    files: list[dict[str, Any]],
    spools: list[dict[str, Any] | None],
) -> str:
    data = [RECIPE, sha, str(v.id), files, spools]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _spools(
    db: Session, catalog_id: uuid.UUID, asked: list[SpoolIn | None], count: int
) -> list[dict[str, Any] | None]:
    """The inventory's word on each slot's spool, as kept with the slice."""
    out: list[dict[str, Any] | None] = []
    for spool in [*asked, *[None] * count][:count]:
        if spool is None:
            out.append(None)
            continue
        f = db.get(Filament, spool.filament_id)
        if f is None or not f.active or f.catalog_id != catalog_id:
            raise SlicingError(
                "SLICE_SPOOL_UNKNOWN", "That filament is not in the inventory."
            )
        colour = next((c for c in f.colors if c.get("name") == spool.color), {})
        out.append(
            {
                "filament_id": str(f.id),
                "name": f.name,
                "color": colour.get("name"),
                "hex": _hex(colour.get("hex")),
            }
        )
    return out


def _hex(value: object) -> str | None:
    text = str(value or "").strip()
    return text.upper() if re.fullmatch(r"#[0-9a-fA-F]{6}", text) else None


def list_spools(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID
) -> list[SpoolOut]:
    """Every colour of every filament in the inventory. Member."""
    _member_catalog(db, caller, catalog_id)
    rows = inventory.load(db, catalog_id).filaments.values()
    return [
        SpoolOut(
            filament_id=f.id,
            name=f.name,
            brand=f.brand,
            material=f.material,
            price_per_kg=f.price_per_kg,
            color=c.get("name"),
            hex=_hex(c.get("hex")),
        )
        for f in sorted(rows, key=lambda f: f.name.lower())
        for c in (f.colors or [{}])
    ]


def start(db: Session, caller: CallerInfo, body: SliceIn) -> SliceOut:
    """Queue a slice, or hand back the same one already done. Member."""
    src = _source(db, caller, body.file_kind, body.file_id)
    v = _require_active(db, body.family)
    ctx = _ctx(db, src.project.catalog_id, v)
    changes = _clean(body.family, body.changes)
    try:
        m, p, fs = _resolve_all(
            ctx, body.machine, body.process, body.filaments, changes
        )
    except presets.PresetError as exc:
        raise SlicingError("SLICE_PRESET_INVALID", str(exc)) from exc
    needed = max(presets.filament_uses(p.settings), default=1)
    if len(fs) < needed:
        raise SlicingError(
            "SLICE_FILAMENT_MISSING",
            f"This process prints with filament {needed}; choose one for it.",
        )
    files = _for_cli(m, p, fs, changes)
    spools = _spools(db, src.project.catalog_id, body.spools, len(fs))
    key = _key(src.sha, v, files, spools)
    cached = db.scalar(
        select(SliceJob).where(
            SliceJob.cache_key == key,
            SliceJob.status == JobStatus.DONE,
            SliceJob.expired_at.is_(None),
        )
    )
    if cached is not None:
        cached.last_used_at = utcnow()
        db.commit()
        return _out(db, cached, caller.user.id, cache_hit=True)
    running = db.scalar(
        select(SliceJob).where(
            SliceJob.cache_key == key,
            SliceJob.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
        )
    )
    if running is not None:
        return _out(db, running, caller.user.id)
    job = SliceJob(
        catalog_id=src.project.catalog_id,
        project_id=src.project.id,
        project_file_id=src.id if src.kind == "project" else None,
        run_file_id=src.id if src.kind == "run" else None,
        input_name=src.name,
        requested_by_user_id=caller.user.id,
        channel=caller.channel,
        family=v.family,
        slicer_version_id=v.id,
        presets={
            "machine": {"ref": m.ref, "name": m.name},
            "process": {"ref": p.ref, "name": p.name}
            | ({"changes": changes} if changes else {}),
            "filaments": [
                {"ref": f.ref, "name": f.name} | ({"spool": s} if s else {})
                for f, s in zip(fs, spools, strict=True)
            ],
        },
        cache_key=key,
    )
    db.add(job)
    db.flush()
    jobs.enqueue(db, jobs.RUN_SLICE, {"slice_id": str(job.id)})
    audit.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        action="slice.start",
        target_type="slice_job",
        target_id=job.id,
        catalog_id=src.project.catalog_id,
        details={"file": src.rel_path, "family": v.family, "version": v.version},
    )
    db.commit()
    return _out(db, job)


def _ref(preset: object) -> str:
    return str(preset["ref"]) if isinstance(preset, dict) else str(preset)  # pyright: ignore[reportUnknownArgumentType]


def _input(db: Session, job: SliceJob) -> tuple[str | None, bytes | None, str]:
    """The storage key (or bytes, for the test cube) and the file's suffix."""
    if job.is_test:
        return None, installer.cube_3mf(), ".3mf"
    if job.project_file_id:
        f = db.get(ProjectFile, job.project_file_id)
        if f is not None:
            return f.storage_key, None, Path(f.rel_path).suffix.lower()
    if job.run_file_id:
        rf = db.get(CustomizerRunFile, job.run_file_id)
        if rf is not None:
            return rf.storage_key, None, Path(rf.rel_path).suffix.lower()
    return None, None, ""


def _fail(job: SliceJob, message: str, log: str | None = None) -> None:
    job.status = JobStatus.FAILED
    job.stage = None
    job.error = message[:2000]
    job.log_tail = log[-8000:] if log else job.log_tail
    job.finished_at = utcnow()


# For a slot with no colour of its own; the Lab's viewer has the same.
PALETTE = (
    "#F2754E",
    "#3B82F6",
    "#22C55E",
    "#EAB308",
    "#A855F7",
    "#EC4899",
    "#14B8A6",
    "#F97316",
)


def _colours(path: Path, own: list[str | None]) -> list[str]:
    """Each slot's colour: its filament preset's, the file's, or a stand-in."""
    seen: list[str | None] = []
    if path.suffix == ".3mf":
        with path.open("rb") as handle:
            seen = [s.color for s in inspect3mf.inspect(handle).slots]
    seen += [None] * len(own)
    return [
        preset or in_file or PALETTE[i % len(PALETTE)]
        for i, (preset, in_file) in enumerate(zip(own, seen, strict=False))
    ]


def _write_process(root: Path, process: dict[str, Any], suffix: str) -> None:
    # A 3MF says itself what was changed, for each of its presets.
    said = {
        k: v for k, v in process.items() if k != prepare.CHANGED or suffix != ".3mf"
    }
    (root / "process.json").write_text(json.dumps(said), encoding="utf-8")


def _write_run(  # noqa: PLR0913, PLR0917
    root: Path,
    data: bytes | None,
    key: str | None,
    suffix: str,
    files: list[dict[str, Any]],
    own_colours: list[str | None],
) -> list[str]:
    """The input and the preset files; the slicer's arguments.

    Several filaments are given their colours. Without them the command
    line takes slots that share a preset for one filament, and prints
    without the prime tower the process asks for.
    """
    name = f"input{suffix}"
    if data is not None:
        (root / name).write_bytes(data)
    elif key is not None:
        with storage.open_blob(key) as src, (root / name).open("wb") as out:
            shutil.copyfileobj(src, out, 1024 * 1024)
    machine, process, *filaments = files
    process["curr_bed_type"] = prepare.bed_type(root / name, machine)
    (root / "machine.json").write_text(json.dumps(machine), encoding="utf-8")
    _write_process(root, process, suffix)
    names: list[str] = []
    for i, f in enumerate(filaments, start=1):
        fname = f"filament_{i}.json"
        (root / fname).write_text(json.dumps(f), encoding="utf-8")
        names.append(fname)
    return [
        "/slicer/AppRun",
        "--slice",
        "0",
        "--load-settings",
        "machine.json;process.json",
        "--load-filaments",
        ";".join(names),
        *(
            ["--filament-colour", ";".join(_colours(root / name, own_colours))]
            if len(names) > 1
            else []
        ),
        *(["--arrange", "1"] if suffix == ".stl" else []),
        "--export-3mf",
        OUTPUT,
        name,
    ]


def _prepare_input(
    job: SliceJob,
    v: SlicerVersion,
    root: Path,
    suffix: str,
    files: list[dict[str, Any]],
) -> str | None:
    """Complete the input for the command line; why not, if it cannot be."""
    if suffix != ".3mf":
        return None
    try:
        reads = _family(v.family).reads
        if prepare.prepare(
            root / "input.3mf", files, reads or v.version, renew=reads is None
        ):
            logger.info("slice %s: project settings added to the input", job.id)
    except prepare.AlreadySlicedError:
        return "This file is already sliced: it holds G-code, not a model."
    return None


# Where the slicers say, in their log only, what was wrong with a setting.
_REASON = re.compile(
    r"Param values in 3mf/config error:\s*\n(?P<params>(?:[a-z0-9_]+: .+\n?)+)"
    r"|got error when validate: (?P<check>.+)"
)


def _reason(log: str) -> str | None:
    m = _REASON.search(log)
    if m is None:
        return None
    if m["check"]:
        return m["check"].strip()
    lines: list[str] = []
    for line in m["params"].strip().splitlines():
        key, _, said = line.partition(": ")
        s = ps.SETTINGS.get(key)
        lines.append(f"{s.label if s else key}: {said}")
    return "; ".join(lines)


def _result_error(root: Path, exit_code: int, log: str = "") -> str:
    if reason := _reason(log):
        return f"The slicer refused the settings. {reason}"
    try:
        result = json.loads((root / RESULT).read_text(encoding="utf-8"))
        code = int(result.get("return_code", exit_code))
        text = str(result.get("error_string") or "")
    except (OSError, ValueError, TypeError):
        code, text = exit_code, ""
    if exit_code == SEGFAULT and not text:
        return "The slicer crashed (segmentation fault)."
    return f"The slicer stopped with code {code}: {text or 'no message'}"


def execute(db: Session, slice_id: uuid.UUID) -> None:  # noqa: C901, PLR0915 — one pipeline
    """Run one queued slice in the sandbox and keep what it produced. Worker."""
    job = db.get(SliceJob, slice_id)
    if job is None or job.status in {JobStatus.DONE, JobStatus.FAILED}:
        return
    v = db.get(SlicerVersion, job.slicer_version_id)
    job.status = JobStatus.RUNNING
    job.stage = "preparing"
    job.started_at = utcnow()
    db.commit()
    if v is None or v.status in {SlicerStatus.REMOVED, SlicerStatus.FAILED}:
        _fail(job, "That slicer version is no longer installed.")
        db.commit()
        return
    try:
        ctx = _ctx(db, job.catalog_id, v)
        refs = job.presets
        m, p, fs = _resolve_all(
            ctx,
            _ref(refs["machine"]),
            _ref(refs["process"]),
            [_ref(f) for f in refs["filaments"]],
            _changes(job),
        )
    except presets.PresetError as exc:
        _fail(job, str(exc))
        _finish(db, job)
        return
    key, data, suffix = _input(db, job)
    if key is None and data is None:
        _fail(job, "The file to slice no longer exists.")
        _finish(db, job)
        return
    files = _for_cli(m, p, fs, _changes(job))
    root = rundir.assemble(job.id, [])
    own_colours = [
        ((slot.get("spool") or {}).get("hex") if isinstance(slot, dict) else None)
        or presets.preset_facts(f)["color"]
        for f, slot in zip(fs, refs["filaments"], strict=True)
    ]
    argv = _write_run(root, data, key, suffix, files, own_colours)
    refused = _prepare_input(job, v, root, suffix, files)
    if refused:
        _fail(job, refused)
        rundir.remove(job.id)
        _finish(db, job)
        return

    def progress(stage: str, log: str) -> None:
        stage = "slicing" if stage == "generating" else stage
        if stage != job.stage or (log and log != job.log_tail):
            job.stage = stage
            job.log_tail = log[-8000:] if log else job.log_tail
            db.commit()

    try:
        bed = presets.machine_facts(m)["bed"] or (220.0, 220.0)
        outcome = _run(job, v, root, argv, files, (bed[0], bed[1]), progress)
        job.stage = "saving"
        db.commit()
        out = root / OUTPUT
        if outcome.timed_out:
            _fail(
                job,
                f"The slicer ran longer than {settings.SLICER_TIMEOUT_SECONDS} s.",
                outcome.log,
            )
        elif outcome.exit_code != 0 or not out.is_file():
            _fail(
                job,
                _result_error(root, outcome.exit_code or 0, outcome.log),
                outcome.log,
            )
        else:
            _store(db, job, out, outcome.log)
            _compare(job, presets.version_root(v.folder), out, p.settings)
    except RunnerError as exc:
        _fail(job, str(exc))
    finally:
        rundir.remove(job.id)
    _finish(db, job)


def give_up(db: Session, slice_id: uuid.UUID, why: str) -> None:
    """Fail a slice whose worker never got to say how it went. Commits."""
    job = db.get(SliceJob, slice_id)
    if job is not None and job.status not in {JobStatus.DONE, JobStatus.FAILED}:
        _fail(job, why)
        rundir.remove(job.id)
        _finish(db, job)


# What the command line says when the prime tower has no room where it is.
_NO_ROOM = ("outside of the printable area", "conflicts were detected")


def _run(  # noqa: PLR0913, PLR0917
    job: SliceJob,
    v: SlicerVersion,
    root: Path,
    argv: list[str],
    files: list[dict[str, Any]],
    bed: tuple[float, float],
    progress: Callable[[str, str], None],
) -> Outcome:
    """Run the slicer, moving the prime tower while it has no room."""
    machine, process, *filaments = files
    del machine
    spots: list[tuple[str, str] | None] = [None]
    if len(filaments) > 1 and str(process.get("enable_prime_tower")) == "1":
        source = root / argv[-1]
        spots = prepare.tower_spots(source, bed)
    outcome = None
    for spot in spots:
        placed = process if spot is None else _with_tower(process, spot)
        _write_process(root, placed, Path(argv[-1]).suffix)
        for stale in (OUTPUT, RESULT):
            (root / stale).unlink(missing_ok=True)
        outcome = get_runner().run(
            root,
            Command(
                run_id=str(job.id),  # the run directory's name too
                runtime=settings.SLICER_RUNTIME,
                workdir="",
                image=settings.CUSTOMIZER_RUNTIMES.get(settings.SLICER_RUNTIME),
                argv=argv,
                mounts=(Mount(v.folder, "/slicer"),),
                cpu=settings.SLICER_CPU,
                memory=settings.SLICER_MEMORY,
                timeout=settings.SLICER_TIMEOUT_SECONDS,
            ),
            progress,
        )
        if outcome.timed_out or outcome.exit_code == 0:
            break
        error = _result_error(root, outcome.exit_code or 0)
        if not any(reason in error for reason in _NO_ROOM):
            break
        logger.info("slice %s: no room for the tower at %s", job.id, spot)
    assert outcome is not None  # noqa: S101 — there is always a spot to try
    return outcome


def _with_tower(process: dict[str, Any], spot: tuple[str, str]) -> dict[str, Any]:
    return process | {"wipe_tower_x": [spot[0]], "wipe_tower_y": [spot[1]]}


def _finish(db: Session, job: SliceJob) -> None:
    if job.is_test:
        _tested(db, job)
    db.commit()
    logger.info("slice %s %s", job.id, job.status.value)


def _summary(out: Path) -> dict[str, Any]:
    with out.open("rb") as handle:
        s = extract.read(handle)
        per_plate = slice_plates.read(handle)
    return {
        "sliced": s.sliced,
        "plates": s.plates,
        "grams": float(s.grams) if s.grams is not None else None,
        "seconds": s.seconds,
        "printer": s.printer,
        "nozzle": s.nozzle,
        "supports": s.supports,
        "filaments": [
            {k: (float(x) if isinstance(x, Decimal) else x) for k, x in f.items()}
            for f in s.filaments
        ],
        "per_plate": per_plate,
    }


def _compare(job: SliceJob, root: Path, out: Path, given: dict[str, Any]) -> None:
    """Note the changes the slicer did not take, and learn its own values.

    It puts something else in place of a value it does not accept, and
    says nothing.
    """
    try:
        with zipfile.ZipFile(out) as z:
            used = json.loads(z.read(prepare.SETTINGS))
    except (KeyError, ValueError, zipfile.BadZipFile):
        return
    changes = _changes(job)
    if not changes:
        try:
            ps.learn(root, used, given)
        except OSError:
            logger.exception("slice %s: the slicer's values were not kept", job.id)
        return
    other = {
        k: ps.one(used[k])
        for k, v in changes.items()
        if k in used and not ps.same(used[k], v)
    }
    if other:
        process = job.presets["process"] | {"used": other}
        job.presets = job.presets | {"process": process}


def _store(db: Session, job: SliceJob, out: Path, log: str) -> None:
    try:
        job.summary = _summary(out)
    except extract.UnreadableError as exc:
        _fail(job, f"The slicer's output could not be read: {exc}", log)
        return
    if job.catalog_id is not None:
        parts: list[tuple[str, Path]] = [
            (job.input_name.rsplit(".", 1)[0] + ".gcode.3mf", out)
        ]
        plates_dir = out.parent / "plates"
        plates_dir.mkdir(exist_ok=True)
        with zipfile.ZipFile(out) as z:
            for info in z.infolist():
                name = info.filename
                if name.startswith("Metadata/plate_") and name.endswith(".gcode"):
                    dest = plates_dir / name.rsplit("/", 1)[-1]
                    with z.open(info) as src, dest.open("wb") as dst:
                        shutil.copyfileobj(src, dst, 1024 * 1024)
                    parts.append((dest.name, dest))
        for rel, path in parts:
            sha = storage.sha256_file(path)
            key = storage.blob_key(job.catalog_id, sha)
            storage.save_file(path, key)
            db.add(
                SliceJobFile(
                    job_id=job.id,
                    rel_path=rel,
                    size_bytes=path.stat().st_size,
                    content_hash=sha,
                    storage_key=key,
                )
            )
    job.status = JobStatus.DONE
    job.stage = None
    job.error = None
    job.log_tail = log[-8000:] if log else None
    job.finished_at = utcnow()
    job.last_used_at = job.finished_at


# --------------------------------------------------------------------------
# Reading slices back.
# --------------------------------------------------------------------------


def _plate_of(name: str) -> int | None:
    if name.startswith("plate_") and name.endswith(".gcode"):
        try:
            return int(name[6:-6])
        except ValueError:
            return None
    return None


def _spool_prices(db: Session, job: SliceJob) -> dict[int, Decimal]:
    """What the spools given to the slots cost a kilogram today, by slot."""
    out: dict[int, Decimal] = {}
    for slot, filament_id in job.spools.items():
        f = db.get(Filament, uuid.UUID(filament_id))
        if f is not None and f.price_per_kg is not None:
            out[slot] = f.price_per_kg
    return out


def _cost(
    rates: engine.Rates, summary: dict[str, Any], spools: dict[int, Decimal]
) -> SliceCostOut:
    """Filament and machine time at the catalog's rates (FR-303).

    A slot given a spool is priced by it, the others by their material.
    """
    filament: Decimal | None = Decimal(0)
    for f in summary.get("filaments") or []:
        grams = f.get("grams")
        rate = engine.rate_for(f.get("type"), rates, spools.get(f.get("slot")))
        if grams is None or rate is None:
            filament = None
            break
        filament += Decimal(str(grams)) / 1000 * rate
    if not summary.get("filaments") and summary.get("grams") is not None:
        rate = rates.filament_per_kg
        filament = Decimal(str(summary["grams"])) / 1000 * rate if rate else None
    hourly = engine.machine_rate(rates, rates.risk.get("medium", Decimal(1)))
    seconds = summary.get("seconds")
    machine = (
        hourly.per_hour * Decimal(seconds) / 3600
        if hourly is not None and seconds is not None
        else None
    )
    total = filament + machine if filament is not None and machine is not None else None
    q = Decimal("0.01")
    return SliceCostOut(
        currency=rates.currency,
        filament=filament.quantize(q) if filament is not None else None,
        machine=machine.quantize(q) if machine is not None else None,
        total=total.quantize(q) if total is not None else None,
        note=None if total is not None else "Some rates are not set under Others.",
    )


def _costs(
    db: Session, job: SliceJob
) -> tuple[SliceCostOut | None, list[SlicePlateOut]]:
    """What the whole slice costs, and each of its plates."""
    if job.catalog_id is None or job.status is not JobStatus.DONE or not job.summary:
        return None, []
    if not job.summary.get("sliced"):
        return None, []
    rates = rates_of(inventory.load(db, job.catalog_id))
    spools = _spool_prices(db, job)
    plates = [
        SlicePlateOut(**p, cost=_cost(rates, p, spools))
        for p in job.summary.get("per_plate") or []
    ]
    return _cost(rates, job.summary, spools), plates


def _changes_out(job: SliceJob) -> list[SliceChangeOut]:
    process = job.presets.get("process")
    used = process.get("used") or {} if isinstance(process, dict) else {}
    return [
        SliceChangeOut(
            label=ps.SETTINGS[k].label if k in ps.SETTINGS else k,
            value=ps.describe(k, v),
            used=ps.describe(k, used[k]) if k in used else None,
        )
        for k, v in _changes(job).items()
    ]


def _out(
    db: Session,
    job: SliceJob,
    viewer: uuid.UUID | None = None,
    *,
    cache_hit: bool = False,
) -> SliceOut:
    v = db.get(SlicerVersion, job.slicer_version_id)
    cost, plates = _costs(db, job)
    project = db.get(Project, job.project_id) if job.project_id else None
    kind: Literal["project", "run"] | None = None
    if job.project_file_id:
        kind = "project"
    elif job.run_file_id:
        kind = "run"
    files = (
        []
        if job.expired_at is not None
        else db.scalars(
            select(SliceJobFile)
            .where(SliceJobFile.job_id == job.id)
            .order_by(SliceJobFile.rel_path)
        ).all()
    )
    return SliceOut(
        id=job.id,
        status=job.status,
        stage=job.stage,
        error=job.error,
        log_tail=job.log_tail,
        family=job.family,
        version=v.version if v else "?",
        presets=job.presets,
        changes=_changes_out(job),
        input_name=job.input_name,
        name=job.name,
        project_id=job.project_id,
        project_title=project.title if project else None,
        file_kind=kind,
        file_id=job.project_file_id or job.run_file_id,
        # The plates go out once, with their costs, not twice.
        summary={k: v for k, v in job.summary.items() if k != "per_plate"}
        if job.summary
        else None,
        cost=cost,
        plates=plates,
        files=[
            SliceFileOut(
                id=f.id, name=f.name, size_bytes=f.size_bytes, plate=_plate_of(f.name)
            )
            for f in files
        ],
        cache_hit=cache_hit,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        saved_as=_saved_as(db, job, files),
        **feedback.of(db, job, viewer),
    )


def _member_job(db: Session, caller: CallerInfo, slice_id: uuid.UUID) -> SliceJob:
    job = db.get(SliceJob, slice_id)
    if job is None or job.catalog_id is None:
        raise NotFoundError
    try:
        require_member(db, job.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise NotFoundError from exc
    return job


def get(db: Session, caller: CallerInfo, slice_id: uuid.UUID) -> SliceOut:
    """One slice. Member."""
    return _out(db, _member_job(db, caller, slice_id), caller.user.id)


def _finished(db: Session, caller: CallerInfo, slice_id: uuid.UUID) -> SliceJob:
    job = _member_job(db, caller, slice_id)
    if job.status is not JobStatus.DONE or job.expired_at is not None:
        raise SlicingError("SLICE_NOT_READY", "Only a finished slice can be noted.")
    return job


def comment(
    db: Session, caller: CallerInfo, slice_id: uuid.UUID, body: str
) -> SliceOut:
    """Comment on a slice. Member."""
    job = _finished(db, caller, slice_id)
    feedback.add_comment(db, job, caller.user, body)
    return _out(db, job, caller.user.id)


def uncomment(
    db: Session, caller: CallerInfo, slice_id: uuid.UUID, comment_id: uuid.UUID
) -> SliceOut:
    """Delete one's own comment on a slice. Member."""
    job = _member_job(db, caller, slice_id)
    if not feedback.remove_comment(db, job, caller.user, comment_id):
        raise NotFoundError("comment")
    return _out(db, job, caller.user.id)


def _result_file(files: Iterable[SliceJobFile]) -> SliceJobFile | None:
    """The whole slice, ``.gcode.3mf``, among a slice's files."""
    return next((f for f in files if f.rel_path.endswith(SLICED)), None)


def _saved_as(db: Session, job: SliceJob, files: Iterable[SliceJobFile]) -> str | None:
    """Where in its project the slice was saved, if it still is."""
    result = _result_file(files)
    project = db.get(Project, job.project_id) if job.project_id else None
    if result is None or project is None:
        return None
    return db.scalar(
        select(ProjectFile.rel_path).where(
            ProjectFile.project_id.in_(copies.family(db, project)),
            ProjectFile.active,
            ProjectFile.content_hash == result.content_hash,
        )
    )


def save_to_project(
    db: Session, caller: CallerInfo, slice_id: uuid.UUID, *, replace: bool
) -> SliceOut:
    """Keep a slice as one of its project's files (FR-307). Member.

    It lands in the output folder, as an upload would, and from then on
    it is the project's slice data and drives its cost card.
    """
    job = _finished(db, caller, slice_id)
    result = _result_file(
        db.scalars(select(SliceJobFile).where(SliceJobFile.job_id == job.id))
    )
    project = db.get(Project, job.project_id) if job.project_id else None
    catalog = db.get(Catalog, job.catalog_id)
    if result is None or project is None or not project.active or catalog is None:
        raise NotFoundError("project")
    origin = copies.origin_of(db, project)
    if is_editable(db, origin) and origin.head:
        project = copies.open_change(db, origin, origin.head)
    rel_path = uploads.output_path(project, catalog, result.name)
    existing = db.scalar(
        select(ProjectFile).where(
            ProjectFile.project_id == project.id,
            ProjectFile.rel_path == rel_path,
            ProjectFile.active,
        )
    )
    if existing is None or existing.content_hash != result.content_hash:
        if existing is not None and not replace:
            raise SlicingError(
                "SLICE_SAVE_EXISTS",
                f"The project already has {rel_path}.",
                status_code=409,
            )
        project = uploads.attach_stored(
            db,
            caller,
            project,
            rel_path=rel_path,
            key=result.storage_key,
            sha=result.content_hash,
            size=result.size_bytes,
            spools=job.spools,
        )
    out = _out(db, job, caller.user.id)
    out.saved_change = project.shown_change
    return out


def name_slice(
    db: Session, caller: CallerInfo, slice_id: uuid.UUID, name: str | None
) -> SliceOut:
    """Give a slice a name, or take it away. Member."""
    job = _member_job(db, caller, slice_id)
    job.name = name or None
    db.commit()
    return _out(db, job, caller.user.id)


def remove_rows(db: Session, caller: CallerInfo, job: SliceJob) -> set[str]:
    """Delete a slice's rows, unsaved; the stored files it leaves behind.

    Not while a printer has it to print, or is printing it.
    """
    if db.scalar(
        select(
            exists().where(
                PrintJob.slice_job_id == job.id,
                PrintJob.status.in_([*RUNNING, PrintStatus.QUEUED]),
            )
        )
    ):
        raise SlicingError(
            "SLICE_PRINTING",
            "This slice is in a printer's queue; take it out of there first.",
            status_code=409,
        )
    keys = set(
        db.scalars(
            select(SliceJobFile.storage_key).where(SliceJobFile.job_id == job.id)
        )
    )
    audit.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        action="slice.delete",
        target_type="slice",
        target_id=job.id,
        catalog_id=job.catalog_id,
        details={"input": job.input_name, "process": job.presets["process"]["name"]},
    )
    for table in (SliceJobFile, SlicePrint, SliceComment):
        db.execute(delete(table).where(table.job_id == job.id))
    db.delete(job)
    return keys


def delete_slice(db: Session, caller: CallerInfo, slice_id: uuid.UUID) -> None:
    """Delete a slice for good: its files, prints and comments too. Member."""
    job = _member_job(db, caller, slice_id)
    if job.status in {JobStatus.QUEUED, JobStatus.RUNNING}:
        raise SlicingError(
            "SLICE_RUNNING", "This slice is still running.", status_code=409
        )
    keys = remove_rows(db, caller, job)
    db.commit()
    # Only once the rows are gone for certain, and only what nothing else
    # uses: files are stored by content, so another slice may share them.
    for key in keys:
        if not referenced(db, key):
            storage.delete(key)


def admin_get(db: Session, slice_id: uuid.UUID) -> SliceOut:
    """Any slice, test slices included. Admin."""
    job = db.get(SliceJob, slice_id)
    if job is None:
        raise NotFoundError
    return _out(db, job)


def history(
    db: Session, caller: CallerInfo, kind: str, file_id: uuid.UUID
) -> list[SliceOut]:
    """The slices of one file: the most printed first, then the latest. Member."""
    src = _source(db, caller, kind, file_id)
    if kind == "project":
        # The same file in another change of the project is the same file.
        alike = select(ProjectFile.id).where(
            ProjectFile.project_id.in_(copies.family(db, src.project)),
            ProjectFile.content_hash == src.sha,
        )
        made_of = SliceJob.project_file_id.in_(alike)
    else:
        made_of = SliceJob.run_file_id == src.id
    rows = db.scalars(
        select(SliceJob)
        .where(made_of)
        .order_by(feedback.times_printed().desc(), SliceJob.created_at.desc())
        .limit(HISTORY)
    ).all()
    return [_out(db, j, caller.user.id) for j in rows]


def catalog_files(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, query: str | None
) -> list[SourceFileOut]:
    """The catalog's files that can be sliced, for the Lab's picker. Member."""
    _member_catalog(db, caller, catalog_id)
    stmt = (
        select(ProjectFile, Project)
        .join(Project, Project.id == ProjectFile.project_id)
        .where(
            Project.catalog_id == catalog_id,
            Project.listed(),
            Project.archived_at.is_(None),
            ProjectFile.active,
            (
                func.lower(ProjectFile.rel_path).like("%.3mf")
                & ~func.lower(ProjectFile.rel_path).like(f"%{SLICED}")
            )
            | func.lower(ProjectFile.rel_path).like("%.stl"),
        )
        .order_by(Project.path, ProjectFile.rel_path)
        .limit(FILES_LIMIT)
    )
    if query:
        like = f"%{query.lower()}%"
        stmt = stmt.where(
            func.lower(Project.title).like(like)
            | func.lower(Project.path).like(like)
            | func.lower(ProjectFile.rel_path).like(like)
        )
    return [
        _Source(
            "project", f.id, f.rel_path, f.size_bytes, f.content_hash, f.storage_key, p
        ).out()
        for f, p in db.execute(stmt).all()
    ]


def recent(db: Session, caller: CallerInfo, catalog_id: uuid.UUID) -> list[SliceOut]:
    """The catalog's latest slices. Member."""
    _member_catalog(db, caller, catalog_id)
    rows = db.scalars(
        select(SliceJob)
        .where(SliceJob.catalog_id == catalog_id)
        .order_by(SliceJob.created_at.desc())
        .limit(HISTORY)
    ).all()
    return [_out(db, j, caller.user.id) for j in rows]


def file_link(db: Session, caller: CallerInfo, file_id: uuid.UUID) -> DownloadLink:
    """A signed link to one slice output. Member."""
    f = db.get(SliceJobFile, file_id)
    if f is None:
        raise NotFoundError("file")
    job = _member_job(db, caller, f.job_id)
    if job.expired_at is not None:
        raise NotFoundError("file")
    token, expires = signing.sign("slicefile", str(f.id), f.content_hash)
    base = settings.PUBLIC_API_URL.rstrip("/")
    return DownloadLink(
        url=f"{base}/slice-files/signed/{token}",
        expires_at=dt.datetime.fromtimestamp(expires, tz=dt.UTC),
        filename=f.name,
        size_bytes=f.size_bytes,
    )


def signed_file(db: Session, token: str) -> SliceJobFile:
    """The file a link opens; keeps its slice from expiring."""
    link = signing.verify(token, "slicefile")
    f = db.get(SliceJobFile, uuid.UUID(link.id))
    job = db.get(SliceJob, f.job_id) if f else None
    if f is None or job is None or job.expired_at is not None:
        raise DownloadLinkInvalidError
    if f.content_hash != link.version:
        raise DownloadLinkInvalidError
    job.last_used_at = utcnow()
    db.commit()
    return f


# --------------------------------------------------------------------------
# Expiry.
# --------------------------------------------------------------------------


def referenced(db: Session, key: str, *, changes: bool = True) -> bool:
    """Whether anything still live points at a stored blob.

    The one place that knows: nothing deletes bytes without asking here.
    ``changes`` false leaves the projects' history out, for the purge,
    which judges that part itself.
    """
    in_project = (
        select(ProjectFile.id)
        .join(Project, Project.id == ProjectFile.project_id)
        .where(
            ProjectFile.storage_key == key,
            # What a working copy holds, its change holds.
            Project.copy_of.is_(None),
            # A removed file of a project with changes is in one of them; a
            # repository's keeps what was uploaded to it (FR-045).
            ProjectFile.active | Project.head.is_(None),
        )
    )
    in_change = select(ProjectChangeFile.change_id).where(
        ProjectChangeFile.storage_key == key, ProjectChangeFile.purged.is_(False)
    )
    live_slice = (
        select(SliceJobFile.id)
        .join(SliceJob, SliceJob.id == SliceJobFile.job_id)
        .where(SliceJobFile.storage_key == key, SliceJob.expired_at.is_(None))
    )
    live_run = (
        select(CustomizerRunFile.id)
        .join(CustomizerRun, CustomizerRun.id == CustomizerRunFile.run_id)
        .where(CustomizerRunFile.storage_key == key, CustomizerRun.expired_at.is_(None))
    )
    return bool(
        db.scalar(select(exists(live_slice)))
        or db.scalar(select(exists(live_run)))
        or db.scalar(select(exists(in_project)))
        or (changes and db.scalar(select(exists(in_change))))
        or db.scalar(select(exists().where(CatalogAsset.storage_key == key)))
    )


def expire(db: Session, now: dt.datetime | None = None) -> int:
    """Drop the outputs of slices unused for the expiry period.

    One that was printed or commented on is kept.
    """
    cutoff = (now or utcnow()) - dt.timedelta(days=settings.SLICER_EXPIRE_DAYS)
    stale = db.scalars(
        select(SliceJob).where(
            SliceJob.status == JobStatus.DONE,
            SliceJob.expired_at.is_(None),
            SliceJob.last_used_at < cutoff,
            ~feedback.kept(),
        )
    ).all()
    for job in stale:
        job.expired_at = utcnow()
        db.flush()
        for f in db.scalars(select(SliceJobFile).where(SliceJobFile.job_id == job.id)):
            if not referenced(db, f.storage_key):
                storage.delete(f.storage_key)
    db.commit()
    return len(stale)
