"""Who is calling. Every authenticated route depends on one of these."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.audit_log.models import ActionChannel
from app.auth.exceptions import (
    AdminRequiredError,
    InactiveUserError,
    InvalidTokenError,
    TokenNotAllowedError,
)
from app.auth.tokens import decode_access_token
from app.database import get_db
from app.tokens import service as tokens
from app.users.models import User, UserRole

# The frontend reads the httpOnly cookie server-side and forwards it as a
# bearer token, so the API itself only ever sees the Authorization header.
_bearer = HTTPBearer(auto_error=False)

DbSession = Annotated[Session, Depends(get_db)]


@dataclass(frozen=True)
class CallerInfo:
    """A user plus where the request came from, for the audit log."""

    user: User
    channel: ActionChannel


def get_caller(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> CallerInfo:
    """The caller, by a browser's session or a personal API token (FR-285)."""
    if credentials is None:
        raise InvalidTokenError
    given = credentials.credentials
    if given.startswith(tokens.PREFIX):
        known = tokens.recognize(db, given)
        if known is None:
            raise InvalidTokenError
        user, channel = known
    else:
        user_id = decode_access_token(given)
        found = db.get(User, user_id) if user_id is not None else None
        if found is None:
            raise InvalidTokenError
        user, channel = found, ActionChannel.WEB
    if not user.active:
        raise InactiveUserError
    return CallerInfo(user=user, channel=channel)


Caller = Annotated[CallerInfo, Depends(get_caller)]


def get_session_caller(caller: Caller) -> CallerInfo:
    """A person at the web: what no token may do, however it got out.

    Managing accounts, tokens and members, and moving a printer (FR-339).
    """
    if caller.channel is not ActionChannel.WEB:
        raise TokenNotAllowedError
    return caller


SessionCaller = Annotated[CallerInfo, Depends(get_session_caller)]


def get_current_user(caller: Caller) -> User:
    """The user behind the request, however they came."""
    return caller.user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_session_user(caller: SessionCaller) -> User:
    """The user signed in at the web."""
    return caller.user


SessionUser = Annotated[User, Depends(get_session_user)]


def require_admin(user: SessionUser) -> User:
    """Account administration only. Grants nothing inside a catalog."""
    if user.role is not UserRole.ADMIN:
        raise AdminRequiredError
    return user


AdminUser = Annotated[User, Depends(require_admin)]
