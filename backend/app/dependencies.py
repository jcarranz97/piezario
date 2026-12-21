"""Who is calling. Every authenticated route depends on one of these."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.audit_log.models import ActionChannel
from app.auth.exceptions import AdminRequiredError, InactiveUserError, InvalidTokenError
from app.auth.tokens import decode_access_token
from app.database import get_db
from app.users.models import User, UserRole

# The frontend reads the httpOnly cookie server-side and forwards it as a
# bearer token, so the API itself only ever sees the Authorization header.
_bearer = HTTPBearer(auto_error=False)

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    """Resolve the session JWT to an active user."""
    if credentials is None:
        raise InvalidTokenError
    user_id = decode_access_token(credentials.credentials)
    if user_id is None:
        raise InvalidTokenError
    user = db.get(User, user_id)
    if user is None:
        raise InvalidTokenError
    if not user.active:
        raise InactiveUserError
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_admin(user: CurrentUser) -> User:
    """Account administration only. Grants nothing inside a catalog."""
    if user.role is not UserRole.ADMIN:
        raise AdminRequiredError
    return user


AdminUser = Annotated[User, Depends(require_admin)]


@dataclass(frozen=True)
class CallerInfo:
    """A user plus where the request came from, for the audit log."""

    user: User
    channel: ActionChannel


def get_caller(user: CurrentUser) -> CallerInfo:
    """The caller of a catalog route.

    Phase 5 extends this to personal API tokens (channel ``mcp``); until
    then every caller is a browser session.
    """
    return CallerInfo(user=user, channel=ActionChannel.WEB)


Caller = Annotated[CallerInfo, Depends(get_caller)]
