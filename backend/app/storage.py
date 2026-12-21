"""The file store: content-addressed blobs on local disk (FR-084).

Bytes never live in PostgreSQL. A blob's key is derived from its sha256,
so identical files are stored once however many rows point at them, and
writing the same content twice is a no-op. That also makes a write safe
to do before the database transaction that references it: a sync that
fails afterwards leaves only blobs nothing points at yet.

The S3 backend (§5) slots in behind the same three functions.
"""

import hashlib
import os
import shutil
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

from app.config import settings

CHUNK = 1024 * 1024


def blob_key(catalog_id: uuid.UUID, sha256: str) -> str:
    """``catalogs/{catalog}/blobs/ab/abcdef…``."""
    return f"catalogs/{catalog_id}/blobs/{sha256[:2]}/{sha256}"


def _path(key: str) -> Path:
    root = Path(settings.MEDIA_ROOT).resolve()
    path = (root / key).resolve()
    # Keys are built here, never taken from a request, but check anyway.
    if not path.is_relative_to(root):
        msg = f"storage key escapes the store: {key!r}"
        raise ValueError(msg)
    return path


def staging_path(name: str) -> Path:
    """Where an upload's bytes collect before they are hashed and stored."""
    path = _path(f"staging/{name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def sha256_file(path: Path) -> str:
    """The hex sha256 of a file, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def exists(key: str) -> bool:
    """Whether a blob is already stored."""
    return _path(key).is_file()


def save_file(source: Path, key: str) -> None:
    """Copy a local file into the store, atomically. No-op if present."""
    target = _path(key)
    if target.is_file():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".incoming-")
    try:
        with os.fdopen(fd, "wb") as out, source.open("rb") as src:
            shutil.copyfileobj(src, out, CHUNK)
        Path(tmp).replace(target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def save_bytes(data: bytes, catalog_id: uuid.UUID) -> tuple[str, str]:
    """Store bytes as a blob: ``(sha256, key)``."""
    sha = hashlib.sha256(data).hexdigest()
    key = blob_key(catalog_id, sha)
    target = _path(key)
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".incoming-")
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(data)
            Path(tmp).replace(target)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
    return sha, key


def open_blob(key: str) -> BinaryIO:
    """Open a stored blob for reading."""
    return _path(key).open("rb")


def size(key: str) -> int:
    """A stored blob's size in bytes."""
    return _path(key).stat().st_size


def iter_blob(key: str) -> Iterator[bytes]:
    """Stream a blob in chunks."""
    with open_blob(key) as handle:
        while chunk := handle.read(CHUNK):
            yield chunk


def delete(key: str) -> None:
    """Remove a blob. The caller checks that nothing else refers to it."""
    _path(key).unlink(missing_ok=True)
