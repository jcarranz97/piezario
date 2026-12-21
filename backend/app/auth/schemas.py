"""Login, the current user and password change."""

import uuid

from pydantic import BaseModel

from app.catalogs.models import MemberRole
from app.users.schemas import UserOut


class TokenOut(BaseModel):
    """The session token, for the frontend to put in its cookie."""

    access_token: str
    token_type: str = "bearer"  # noqa: S105 — the OAuth2 scheme name


class Membership(BaseModel):
    """One catalog the user belongs to."""

    catalog_id: uuid.UUID
    slug: str
    name: str
    role: MemberRole


class MeOut(UserOut):
    """The current user and their catalogs."""

    memberships: list[Membership]


class PasswordChange(BaseModel):
    """FR-006: the current password proves it is really them."""

    current_password: str
    new_password: str
