"""Liveness and build information. The only unauthenticated routes."""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db

router = APIRouter(tags=["system"])


class HealthResponse(BaseModel):
    """Whether the API is up and can reach its database."""

    status: str
    database: str


class VersionResponse(BaseModel):
    """What is deployed."""

    name: str
    version: str
    git_sha: str


@router.get("/health", response_model=HealthResponse)
def health(db: Annotated[Session, Depends(get_db)]) -> HealthResponse | JSONResponse:
    """Report liveness; 503 when the database is unreachable."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return JSONResponse(
            status_code=503,
            content={"status": "degraded", "database": "unreachable"},
        )
    return HealthResponse(status="ok", database="ok")


@router.get("/version", response_model=VersionResponse)
def version() -> VersionResponse:
    """Report the deployed build."""
    return VersionResponse(
        name=settings.APP_NAME, version=settings.VERSION, git_sha=settings.GIT_SHA
    )
