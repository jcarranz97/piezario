"""Sign in, who am I, and changing one's own password or profile."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select

from app.auth.exceptions import (
    InactiveUserError,
    InvalidCredentialsError,
    RateLimitedError,
)
from app.auth.ratelimit import SlidingWindowLimiter
from app.auth.schemas import Membership, MeOut, PasswordChange, TokenOut
from app.auth.tokens import create_access_token
from app.catalogs.models import Catalog, CatalogMember
from app.config import settings
from app.dependencies import CurrentUser, DbSession, SessionUser
from app.users import service as users
from app.users.exceptions import WrongPasswordError
from app.users.models import User
from app.users.passwords import check_password_policy
from app.users.schemas import ProfileUpdate, UserOut
from app.users.security import hash_password, verify_password

router = APIRouter(tags=["auth"])

login_limiter = SlidingWindowLimiter(settings.LOGIN_RATE_LIMIT_PER_MINUTE)

# Verified against when the login matches no user, so a wrong username
# takes as long as a wrong password and the response does not leak which.
_DUMMY_HASH = hash_password("not-a-real-password-0")


@router.post("/auth/login", response_model=TokenOut)
def login(
    request: Request,
    db: DbSession,
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
) -> TokenOut:
    """Exchange a username or email and password for a session (FR-003, FR-004)."""
    client = request.client.host if request.client else "unknown"
    if not login_limiter.hit(client):
        raise RateLimitedError

    user = users.find_by_login(db, form.username)
    if user is None:
        verify_password(form.password, _DUMMY_HASH)
        raise InvalidCredentialsError
    if not verify_password(form.password, user.password_hash):
        raise InvalidCredentialsError
    if not user.active:
        raise InactiveUserError
    return TokenOut(access_token=create_access_token(user.id))


def _me(db: DbSession, user: User) -> MeOut:
    rows = db.execute(
        select(Catalog.id, Catalog.slug, Catalog.name, CatalogMember.role)
        .join(CatalogMember, CatalogMember.catalog_id == Catalog.id)
        .where(CatalogMember.user_id == user.id, CatalogMember.active, Catalog.active)
        .order_by(Catalog.name)
    ).all()
    return MeOut(
        **UserOut.model_validate(user).model_dump(),
        memberships=[
            Membership(catalog_id=r[0], slug=r[1], name=r[2], role=r[3]) for r in rows
        ],
    )


@router.get("/auth/me", response_model=MeOut)
def me(db: DbSession, user: CurrentUser) -> MeOut:
    """The signed-in user and the catalogs they belong to."""
    return _me(db, user)


@router.put("/auth/me/password", status_code=204)
def change_password(db: DbSession, user: SessionUser, body: PasswordChange) -> None:
    """FR-006."""
    if not verify_password(body.current_password, user.password_hash):
        raise WrongPasswordError
    check_password_policy(body.new_password)
    user.password_hash = hash_password(body.new_password)
    db.commit()


@router.put("/users/me", response_model=MeOut)
def update_me(db: DbSession, user: SessionUser, body: ProfileUpdate) -> MeOut:
    """Display name and language."""
    users.update_profile(db, user, body)
    return _me(db, user)
