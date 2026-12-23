"""A user's own API tokens. A session only: a token cannot make another."""

import uuid

from fastapi import APIRouter, Response, status

from app.dependencies import DbSession, SessionUser
from app.tokens import service
from app.tokens.schemas import TokenIn, TokenMade, TokenOut

router = APIRouter(tags=["tokens"])


@router.get("/tokens", response_model=list[TokenOut])
def list_tokens(db: DbSession, user: SessionUser) -> list[TokenOut]:
    """The caller's tokens (FR-286)."""
    return service.list_tokens(db, user)


@router.post("/tokens", response_model=TokenMade, status_code=status.HTTP_201_CREATED)
def create_token(db: DbSession, user: SessionUser, body: TokenIn) -> TokenMade:
    """Make a token; this answer is the only one that holds it."""
    return service.create(db, user, body)


@router.delete("/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_token(db: DbSession, user: SessionUser, token_id: uuid.UUID) -> Response:
    """Revoke a token."""
    service.revoke(db, user, token_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
