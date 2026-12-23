"""Making, listing, revoking and recognizing tokens."""

import datetime as dt
import hashlib
import secrets
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit_log import service as audit
from app.audit_log.models import ActionChannel
from app.config import settings
from app.exceptions import AppExceptionError
from app.models import utcnow
from app.tokens.models import ApiToken
from app.tokens.schemas import TokenIn, TokenMade, TokenOut
from app.users.models import User

PREFIX = "pz_"
SHOWN = 8  # characters of a token told in a list
TOUCH = dt.timedelta(minutes=1)


class TokenNotFoundError(AppExceptionError):
    """No such token of the caller's."""

    def __init__(self) -> None:
        super().__init__("TOKEN_NOT_FOUND", "No such token.", status_code=404)


def _hash(token: str) -> str:
    # Random and long: there is nothing for a slow hash to protect.
    return hashlib.sha256(token.encode()).hexdigest()


def _audit(db: Session, user: User, row: ApiToken, action: str) -> None:
    audit.record(
        db,
        actor_user_id=user.id,
        channel=ActionChannel.WEB,
        action=action,
        target_type="api_token",
        target_id=row.id,
        details={"name": row.name, "for": row.channel.value},
    )


def create(db: Session, user: User, body: TokenIn) -> TokenMade:
    """A new token, shown whole this once."""
    token = PREFIX + secrets.token_urlsafe(32)
    row = ApiToken(
        user_id=user.id,
        name=body.name,
        prefix=token[:SHOWN],
        token_hash=_hash(token),
        channel=ActionChannel(body.channel),
    )
    db.add(row)
    db.flush()
    _audit(db, user, row, "API_TOKEN_CREATED")
    db.commit()
    return TokenMade(
        **TokenOut.model_validate(row).model_dump(),
        token=token,
        api_url=settings.PUBLIC_API_URL.removesuffix("/").removesuffix("/api/v1")
        or None,
    )


def list_tokens(db: Session, user: User) -> list[TokenOut]:
    """The user's tokens still good, the latest first."""
    return [
        TokenOut.model_validate(row)
        for row in db.scalars(
            select(ApiToken)
            .where(ApiToken.user_id == user.id, ApiToken.revoked_at.is_(None))
            .order_by(ApiToken.created_at.desc())
        )
    ]


def revoke(db: Session, user: User, token_id: uuid.UUID) -> None:
    """Stop a token from working, for good."""
    row = db.get(ApiToken, token_id)
    if row is None or row.user_id != user.id or row.revoked_at is not None:
        raise TokenNotFoundError
    row.revoked_at = utcnow()
    _audit(db, user, row, "API_TOKEN_REVOKED")
    db.commit()


def recognize(db: Session, token: str) -> tuple[User, ActionChannel] | None:
    """Whose token it is, and what for; None when it is no good."""
    row = db.scalar(
        select(ApiToken).where(
            ApiToken.token_hash == _hash(token), ApiToken.revoked_at.is_(None)
        )
    )
    user = db.get(User, row.user_id) if row is not None else None
    if row is None or user is None:
        return None
    now = utcnow()
    if row.last_used_at is None or now - row.last_used_at > TOUCH:
        row.last_used_at = now
        db.commit()
    return user, row.channel
