"""Streaming a project as a zip without building it on disk (FR-171).

Entries are stored, not deflated: meshes and ``.3mf`` files are most of
the bytes, a ``.3mf`` is already a zip, and compressing the rest is not
worth a core of the node's CPU per download.
"""

import io
import zipfile
from collections.abc import Iterator

from app import storage

CHUNK = storage.CHUNK


class _Sink(io.RawIOBase):
    """A write-only stream whose bytes are drained between entries."""

    def __init__(self) -> None:
        self.buffer = bytearray()

    def writable(self) -> bool:
        return True

    def write(self, data: bytes | bytearray | memoryview) -> int:  # pyright: ignore[reportIncompatibleMethodOverride]
        self.buffer.extend(data)
        return len(data)

    def drain(self) -> bytes:
        out = bytes(self.buffer)
        self.buffer.clear()
        return out


def stream_zip(entries: list[tuple[str, str, int]]) -> Iterator[bytes]:
    """Zip ``(name in archive, storage key, size)`` entries as they are read."""
    sink = _Sink()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_STORED, allowZip64=True) as zf:
        for name, key, size in entries:
            info = zipfile.ZipInfo(name)
            info.file_size = size
            info.compress_type = zipfile.ZIP_STORED
            with zf.open(info, "w", force_zip64=size >= 2**31) as dst:
                for chunk in storage.iter_blob(key):
                    dst.write(chunk)
                    if len(sink.buffer) >= CHUNK:
                        yield sink.drain()
            yield sink.drain()
    yield sink.drain()
