"""Request and response bodies for accounts."""

import re
import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.users.models import UserRole

USERNAME_RE = re.compile(r"^[a-z0-9_-]{3,64}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+$")
LOCALES = ("es", "en")


def _username(value: str) -> str:
    value = value.strip().lower()
    if not USERNAME_RE.match(value):
        msg = "3 to 64 characters: lowercase letters, digits, '-' and '_'."
        raise ValueError(msg)
    return value


def _email(value: str) -> str:
    # A plain shape check: a LAN tool's addresses may use .local or .lan,
    # which strict validators reject, and the platform never sends email.
    value = value.strip()
    if len(value) > 255 or not EMAIL_RE.match(value):  # noqa: PLR2004
        msg = "Not an email address."
        raise ValueError(msg)
    return value


def _locale(value: str) -> str:
    if value not in LOCALES:
        msg = f"One of {', '.join(LOCALES)}."
        raise ValueError(msg)
    return value


Username = Annotated[str, AfterValidator(_username)]
Email = Annotated[str, AfterValidator(_email)]
Locale = Annotated[str, AfterValidator(_locale)]
DisplayName = Annotated[str | None, Field(max_length=120)]


class UserOut(BaseModel):
    """An account as the admin page and ``/auth/me`` see it."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    username: str
    email: str
    display_name: str | None
    role: UserRole
    preferred_locale: str
    active: bool
    created_at: datetime


class UserList(BaseModel):
    """A page of users."""

    items: list[UserOut]
    total: int
    limit: int
    offset: int


class UserCreate(BaseModel):
    """FR-282: an admin creates the account with an initial password."""

    username: Username
    email: Email
    password: str
    display_name: DisplayName = None
    role: UserRole = UserRole.USER


class PasswordReset(BaseModel):
    """FR-283: an admin sets a new password."""

    new_password: str


class RoleChange(BaseModel):
    """FR-014."""

    role: UserRole


class ProfileUpdate(BaseModel):
    """What a user may change about themselves."""

    display_name: DisplayName = None
    preferred_locale: Locale | None = None
