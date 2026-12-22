"""Installing slicer versions from their upstream releases (FR-318, FR-319).

The worker does it, since it already reaches GitHub for syncs: it
downloads the release's Linux AppImage (or the zip some releases wrap it
in), checks its SHA-256 against the one GitHub publishes, and unpacks
the squashfs image inside it with ``unsquashfs``. Nothing downloaded is
executed here; the first time the slicer runs is the reference slice,
inside the sandbox like any other.
"""

import hashlib
import io
import json
import logging
import shutil
import struct
import subprocess
import tempfile
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from app.config import settings
from app.exceptions import AppExceptionError
from app.slicing import families, presets

logger = logging.getLogger("piezario.slicing")

API = "https://api.github.com"
MAX_DOWNLOAD_BYTES = 1024**3
SQUASHFS_MAGIC = b"hsqs"
ELF_MAGIC = b"\x7fELF"
UNSQUASHFS = shutil.which("unsquashfs") or "/usr/bin/unsquashfs"
_ELF64 = 2


class InstallError(AppExceptionError):
    """A release that cannot be installed; the message says why."""

    def __init__(self, message: str) -> None:
        super().__init__("SLICER_INSTALL_FAILED", message, status_code=422)


@dataclass(frozen=True)
class Release:
    """One upstream release with a file Piezario can install."""

    tag: str
    version: str
    name: str
    published_at: str | None
    prerelease: bool
    html_url: str
    asset_name: str
    asset_url: str
    size: int
    sha256: str | None


def version_of(tag: str) -> str:
    """``v2.5.4`` → ``2.5.4``; ``v02.09.02.65`` → ``02.09.02.65``."""
    return tag[1:] if tag[:1] in {"v", "V"} else tag


def _headers() -> dict[str, str]:
    return {"Accept": "application/vnd.github+json", "User-Agent": "piezario"}


def _release(family: families.Family, raw: dict[str, Any]) -> Release | None:
    for asset in raw.get("assets") or []:
        name = str(asset.get("name") or "")
        if family.asset.match(name):
            digest = str(asset.get("digest") or "")
            return Release(
                tag=str(raw["tag_name"]),
                version=version_of(str(raw["tag_name"])),
                name=str(raw.get("name") or raw["tag_name"]),
                published_at=raw.get("published_at"),
                prerelease=bool(raw.get("prerelease")),
                html_url=str(raw.get("html_url") or ""),
                asset_name=name,
                asset_url=str(asset["browser_download_url"]),
                size=int(asset.get("size") or 0),
                sha256=digest.removeprefix("sha256:")
                if digest.startswith("sha256:")
                else None,
            )
    return None


def releases(family: families.Family, limit: int = 30) -> list[Release]:
    """The family's recent releases that carry a Linux build."""
    try:
        r = httpx.get(
            f"{API}/repos/{family.repo}/releases",
            params={"per_page": 40},
            headers=_headers(),
            timeout=20,
        )
        r.raise_for_status()
    except httpx.HTTPError as exc:
        msg = f"GitHub did not answer for {family.repo}: {exc}"
        raise InstallError(msg) from exc
    out = [rel for raw in r.json() if (rel := _release(family, raw)) is not None]
    return out[:limit]


def release(family: families.Family, tag: str) -> Release:
    """One release by its tag."""
    try:
        r = httpx.get(
            f"{API}/repos/{family.repo}/releases/tags/{tag}",
            headers=_headers(),
            timeout=20,
        )
    except httpx.HTTPError as exc:
        msg = f"GitHub did not answer for {family.repo}: {exc}"
        raise InstallError(msg) from exc
    if r.status_code == httpx.codes.NOT_FOUND:
        msg = f"{family.label} has no release {tag!r}."
        raise InstallError(msg)
    r.raise_for_status()
    found = _release(family, r.json())
    if found is None:
        msg = f"{family.label} {tag} has no Linux build Piezario can use."
        raise InstallError(msg)
    return found


# --------------------------------------------------------------------------
# Download and unpack.
# --------------------------------------------------------------------------


def download(url: str, dest: Path) -> tuple[str, int]:
    """Stream a file to disk; its SHA-256 and size."""
    digest = hashlib.sha256()
    size = 0
    with (
        httpx.stream(
            "GET", url, headers=_headers(), follow_redirects=True, timeout=60
        ) as r,
        dest.open("wb") as out,
    ):
        r.raise_for_status()
        for chunk in r.iter_bytes(1024 * 1024):
            size += len(chunk)
            if size > MAX_DOWNLOAD_BYTES:
                msg = "The download is over 1 GB; refusing it."
                raise InstallError(msg)
            digest.update(chunk)
            out.write(chunk)
    return digest.hexdigest(), size


def appimage_from_zip(archive: Path, dest: Path) -> Path:
    """The one AppImage inside a release's zip."""
    with zipfile.ZipFile(archive) as z:
        members = [m for m in z.infolist() if m.filename.lower().endswith(".appimage")]
        if len(members) != 1:
            msg = "The zip does not hold exactly one AppImage."
            raise InstallError(msg)
        if members[0].file_size > MAX_DOWNLOAD_BYTES:
            msg = "The AppImage in the zip is over 1 GB; refusing it."
            raise InstallError(msg)
        out = dest / "slicer.AppImage"
        with z.open(members[0]) as src, out.open("wb") as dst:
            shutil.copyfileobj(src, dst, 1024 * 1024)
    return out


def squashfs_offset(appimage: Path) -> int:
    """Where the image starts: right after the ELF runtime's section table.

    Read from the header, so finding it does not mean running the file.
    """
    with appimage.open("rb") as f:
        head = f.read(64)
        if head[:4] != ELF_MAGIC or head[4] != _ELF64:
            msg = "The file is not a 64-bit AppImage."
            raise InstallError(msg)
        (shoff,) = struct.unpack_from("<Q", head, 0x28)
        shentsize, shnum = struct.unpack_from("<HH", head, 0x3A)
        offset = shoff + shentsize * shnum
        f.seek(offset)
        if f.read(4) != SQUASHFS_MAGIC:
            msg = "The AppImage holds no squashfs image where one should be."
            raise InstallError(msg)
    return offset


def unpack(appimage: Path, target: Path) -> None:
    """Extract the image into a folder that must not exist yet."""
    offset = squashfs_offset(appimage)
    done = subprocess.run(  # noqa: S603 — fixed argv, no shell
        [
            UNSQUASHFS,
            "-q",
            "-n",
            "-no-xattrs",
            "-o",
            str(offset),
            "-d",
            str(target),
            str(appimage),
        ],
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )
    if done.returncode != 0:
        msg = f"Unpacking failed: {(done.stderr or done.stdout).strip()[-500:]}"
        raise InstallError(msg)
    if not (target / "AppRun").is_file() or not (target / presets.PROFILES).is_dir():
        msg = "The AppImage does not look like a slicer: no AppRun or no profiles."
        raise InstallError(msg)


def install_files(url: str, expected: str | None, target: Path) -> tuple[str, int]:
    """Download, check and unpack one release into ``target``."""
    work = Path(tempfile.mkdtemp(prefix="piezario-slicer-", dir=settings.WORK_DIR))
    staging = target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}")
    try:
        name = url.rsplit("/", 1)[-1]
        fetched = work / name
        sha, size = download(url, fetched)
        if expected and sha != expected:
            msg = "The download's SHA-256 does not match the one GitHub publishes."
            raise InstallError(msg)
        image = (
            appimage_from_zip(fetched, work)
            if name.lower().endswith(".zip")
            else fetched
        )
        unpack(image, staging)
        presets.build_index(staging)
        if target.exists():
            shutil.rmtree(target)
        staging.rename(target)
        return sha, size
    finally:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(staging, ignore_errors=True)


def remove_files(target: Path) -> None:
    """Delete an unpacked version."""
    shutil.rmtree(target, ignore_errors=True)


# --------------------------------------------------------------------------
# The reference slice's input: a 20 mm cube, written here.
# --------------------------------------------------------------------------


CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
RELS_TYPE = "application/vnd.openxmlformats-package.relationships+xml"
MODEL_TYPE = "application/vnd.ms-package.3dmanufacturing-3dmodel+xml"


def cube_3mf(size: float = 20.0) -> bytes:
    """A one-object 3MF with nothing but the mesh."""
    s = size
    vertices = [(x, y, z) for z in (0, s) for y in (0, s) for x in (0, s)]
    faces = [
        (0, 2, 1), (1, 2, 3), (4, 5, 6), (5, 7, 6),
        (0, 1, 4), (1, 5, 4), (2, 6, 3), (3, 6, 7),
        (0, 4, 2), (2, 4, 6), (1, 3, 5), (3, 7, 5),
    ]  # fmt: skip
    v = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in vertices)
    t = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in faces)
    model = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<model unit="millimeter" xmlns="{CORE}">'
        f'<resources><object id="1" type="model"><mesh><vertices>{v}</vertices>'
        f"<triangles>{t}</triangles></mesh></object></resources>"
        '<build><item objectid="1" transform="1 0 0 0 1 0 0 0 1 100 100 0"/>'
        "</build></model>"
    )
    types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        f'<Default Extension="rels" ContentType="{RELS_TYPE}"/>'
        f'<Default Extension="model" ContentType="{MODEL_TYPE}"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", model)
    return buf.getvalue()


def test_presets(folder: str, family: families.Family) -> dict[str, Any]:
    """The system presets the reference slice uses, checked to exist."""
    index = json.loads((presets.version_root(folder) / presets.INDEX_NAME).read_text())
    kinds = index["kinds"]
    for kind, name in (
        ("machine", family.test_machine),
        ("process", family.test_process),
        ("filament", family.test_filament),
    ):
        if name not in kinds.get(kind, {}):
            msg = f"This version has no {kind} preset {name!r} to test with."
            raise InstallError(msg)
    return {
        "machine": f"system:{family.test_machine}",
        "process": f"system:{family.test_process}",
        "filaments": [f"system:{family.test_filament}"],
    }
