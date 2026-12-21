"""Unpacking an uploaded ``.zip`` without trusting it (NFR-009).

The archive's structure is checked before a byte is written, and fails
whole with ``ARCHIVE_UNSAFE`` on any of:

* an absolute path, a drive letter, a backslash, or a ``..`` segment;
* a symlink or other non-regular entry, or an encrypted one;
* more entries, or more unpacked bytes, than the caps allow;
* an entry claiming to expand more than ``MAX_ARCHIVE_RATIO`` times.

Writing then re-checks everything the headers could lie about: each
destination is resolved and must still be inside the target, and bytes
are counted as they are written, so a forged size cannot slip past the
caps. Noise every zip tool adds (``__MACOSX/``, dot files) is skipped
silently; an entry whose extension is not allowed is skipped and
reported, because a license ``.txt`` should not sink a folder of meshes.
"""

import stat
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from app.config import settings
from app.uploads.exceptions import ArchiveUnsafeError

CHUNK = 1024 * 1024
# Below this, a high ratio is just a small text file that compresses well.
RATIO_FLOOR_BYTES = 1024 * 1024


@dataclass
class Unpacked:
    """What came out of an archive."""

    files: list[str] = field(default_factory=list[str])  # posix paths
    skipped: list[str] = field(default_factory=list[str])


def _is_noise(parts: tuple[str, ...]) -> bool:
    return parts[0] == "__MACOSX" or any(p.startswith(".") for p in parts)


def _check_name(name: str) -> tuple[str, ...]:
    if "\\" in name or name.startswith("/") or (len(name) > 1 and name[1] == ":"):
        raise ArchiveUnsafeError(f"'{name}' is not a relative path.")
    parts = PurePosixPath(name).parts
    if not parts or any(p in {"..", "."} for p in parts):
        raise ArchiveUnsafeError(f"'{name}' escapes the archive.")
    return parts


def _check_entry(info: zipfile.ZipInfo) -> None:
    # Many tools write permission bits with no file type; only a type
    # that is present and is neither a file nor a folder is refused.
    kind = stat.S_IFMT(info.external_attr >> 16)
    if kind and kind not in {stat.S_IFREG, stat.S_IFDIR}:
        raise ArchiveUnsafeError(f"'{info.filename}' is a link or special file.")
    if info.flag_bits & 0x1:
        raise ArchiveUnsafeError(f"'{info.filename}' is encrypted.")
    if (
        info.file_size > RATIO_FLOOR_BYTES
        and info.file_size > info.compress_size * settings.MAX_ARCHIVE_RATIO
    ):
        raise ArchiveUnsafeError(f"'{info.filename}' expands suspiciously far.")
    if info.file_size > settings.MAX_UPLOAD_FILE_BYTES:
        raise ArchiveUnsafeError(f"'{info.filename}' is over the per-file cap.")


Planned = list[tuple[zipfile.ZipInfo, tuple[str, ...]]]


def _plan(
    infos: list[zipfile.ZipInfo], allowed: Callable[[str], bool], out: Unpacked
) -> Planned:
    """Check every entry's structure; choose what to write."""
    if len(infos) > settings.MAX_ARCHIVE_ENTRIES:
        raise ArchiveUnsafeError(
            f"The archive has over {settings.MAX_ARCHIVE_ENTRIES} entries."
        )
    planned: Planned = []
    declared = 0
    for info in infos:
        parts = _check_name(info.filename)
        _check_entry(info)
        if info.is_dir() or _is_noise(parts):
            continue
        if not allowed(parts[-1]):
            out.skipped.append("/".join(parts))
            continue
        declared += info.file_size
        planned.append((info, parts))
    if declared > settings.MAX_ARCHIVE_UNPACKED_BYTES:
        raise ArchiveUnsafeError("The archive unpacks to more than the cap.")
    return planned


def _write(zf: zipfile.ZipFile, planned: Planned, root: Path, out: Unpacked) -> None:
    """Write the planned entries, re-checking what headers could lie about."""
    written = 0
    for info, parts in planned:
        target = root.joinpath(*parts).resolve()
        if not target.is_relative_to(root) or target == root:
            raise ArchiveUnsafeError(f"'{info.filename}' escapes the archive.")
        target.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        with zf.open(info) as src, target.open("xb") as dst:
            while chunk := src.read(CHUNK):
                size += len(chunk)
                written += len(chunk)
                if (
                    size > info.file_size
                    or written > settings.MAX_ARCHIVE_UNPACKED_BYTES
                ):
                    raise ArchiveUnsafeError(
                        f"'{info.filename}' is larger than its header says."
                    )
                dst.write(chunk)
        out.files.append("/".join(parts))


def unpack(archive: Path, dest: Path, allowed: Callable[[str], bool]) -> Unpacked:
    """Extract ``archive`` into the empty directory ``dest``."""
    out = Unpacked()
    try:
        zf = zipfile.ZipFile(archive)
    except zipfile.BadZipFile as exc:
        raise ArchiveUnsafeError("The file is not a valid zip archive.") from exc
    with zf:
        _write(zf, _plan(zf.infolist(), allowed, out), dest.resolve(), out)
    return out
