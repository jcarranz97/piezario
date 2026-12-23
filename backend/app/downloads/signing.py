"""Signing download links (FR-169).

A link is ``<payload>.<mac>``: the payload names what it opens — one file
at one content hash, or one project's archive — and when it stops
working. The MAC is HMAC-SHA256 under a key derived from ``SECRET_KEY``
for this purpose alone, so a session token can never pass as a link nor
a link as a session. Binding a file link to its content hash means a
link issued before the file was replaced does not serve the new bytes.
"""

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Literal

from app.config import settings
from app.downloads.exceptions import DownloadLinkInvalidError

Target = Literal["file", "archive", "runfile", "slicefile", "version", "versionfile"]


def _key() -> bytes:
    return hmac.new(
        settings.SECRET_KEY.encode(), b"piezario-download-link", hashlib.sha256
    ).digest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


@dataclass(frozen=True)
class Link:
    """What a verified link opens."""

    target: Target
    id: str
    version: str
    expires_at: int


def sign(target: Target, target_id: str, version: str) -> tuple[str, int]:
    """A token for ``target``, and when it expires (unix seconds)."""
    expires = int(time.time()) + settings.DOWNLOAD_LINK_TTL_SECONDS
    payload = _b64(
        json.dumps(
            {"t": target, "i": target_id, "v": version, "e": expires},
            separators=(",", ":"),
        ).encode()
    )
    mac = _b64(hmac.new(_key(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{mac}", expires


def verify(token: str, target: Target) -> Link:
    """The link's contents, or ``DOWNLOAD_LINK_INVALID``."""
    try:
        payload, mac = token.split(".")
        expected = hmac.new(_key(), payload.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(mac)):
            raise DownloadLinkInvalidError
        data = json.loads(_unb64(payload))
        link = Link(str(data["t"]), str(data["i"]), str(data["v"]), int(data["e"]))  # pyright: ignore[reportArgumentType]
    except (ValueError, KeyError, TypeError) as exc:
        raise DownloadLinkInvalidError from exc
    if link.target != target or link.expires_at < time.time():
        raise DownloadLinkInvalidError
    return link
