"""Handles: the one namespace for ``/{name}`` addresses.

A catalog lives at ``/{slug}``, and a member page may one day live at
``/{username}``. Both draw from the same namespace, as profile and
organization handles do in printforhelp, so one name can never point at
two things. A handle must be:

* **URL-safe** — lowercase letters and digits, with single ``-`` or ``_``
  separators, never at the start or end and never doubled;
* **3 to 50 characters**;
* **not reserved** — no application route or system word; and
* **unique across users and catalogs**, checked by the services.

Lowercase only, so a handle is its own canonical form and needs no
case-insensitive comparison.
"""

import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.exceptions import AppExceptionError

HANDLE_MIN_LENGTH = 3
HANDLE_MAX_LENGTH = 50
HANDLE_RE = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$")

RESERVED_HANDLES = frozenset(
    {
        # Frontend routes, now and planned.
        "admin",
        "api",
        "catalog",
        "catalogs",
        "login",
        "logout",
        "settings",
        "new",
        "edit",
        "search",
        "u",
        "user",
        "users",
        "me",
        "account",
        "accounts",
        "profile",
        "tokens",
        "media",
        "files",
        "download",
        "downloads",
        "upload",
        "uploads",
        "help",
        "about",
        "docs",
        "health",
        "version",
        # System words.
        "administrator",
        "root",
        "system",
        "support",
        "bot",
        "mcp",
        "anonymous",
        "null",
        "undefined",
        "true",
        "false",
        # Static and infrastructure.
        "static",
        "public",
        "assets",
        "favicon",
        "robots",
        "sitemap",
    }
)

FORMAT_MESSAGE = (
    f"{HANDLE_MIN_LENGTH} to {HANDLE_MAX_LENGTH} characters: lowercase letters "
    "and digits, with single '-' or '_' between them."
)


class HandleReservedError(AppExceptionError):
    """The name would shadow an application route or a system word."""

    def __init__(self, handle: str) -> None:
        super().__init__(
            "HANDLE_RESERVED",
            f"'{handle}' is reserved by the application.",
            status_code=422,
            details={"handle": handle},
        )


def normalize_handle(value: str) -> str:
    """Trim and lowercase; raise ``ValueError`` if the shape is wrong.

    Used as a pydantic validator, so the error becomes a field error.
    """
    handle = value.strip().lower()
    if not (
        HANDLE_MIN_LENGTH <= len(handle) <= HANDLE_MAX_LENGTH
        and HANDLE_RE.match(handle)
    ):
        raise ValueError(FORMAT_MESSAGE)
    return handle


def check_not_reserved(handle: str) -> None:
    """Raise ``HandleReservedError`` for a reserved name."""
    if handle in RESERVED_HANDLES:
        raise HandleReservedError(handle)


def handle_owner(db: Session, handle: str) -> str | None:
    """Return ``"user"`` or ``"catalog"`` if the handle is in use, else None.

    Every username counts, deactivated ones included, because a username
    is never freed. Only live catalogs count: a deleted one frees its slug.
    """
    from app.catalogs.models import Catalog  # noqa: PLC0415 — avoids a cycle
    from app.users.models import User  # noqa: PLC0415

    if db.scalar(select(User.id).where(func.lower(User.username) == handle)):
        return "user"
    if db.scalar(select(Catalog.id).where(Catalog.slug == handle, Catalog.active)):
        return "catalog"
    return None
