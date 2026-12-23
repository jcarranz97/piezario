"""The FastAPI application factory."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.assets.router import router as assets_router
from app.auth.router import router as auth_router
from app.bootstrap import check_secrets, ensure_admin
from app.catalogs.router import router as catalogs_router
from app.config import settings
from app.costing.router import router as costing_router
from app.customizer.router import router as customizer_router
from app.database import SessionLocal
from app.downloads.router import router as downloads_router
from app.exceptions import register_exception_handlers
from app.inventory.router import router as inventory_router
from app.printers.router import router as printers_router
from app.projects.router import router as projects_router
from app.slicing.router import router as slicing_router
from app.sources.router import router as sources_router
from app.system.router import router as system_router
from app.tokens.router import router as tokens_router
from app.uploads.router import router as uploads_router
from app.users.router import router as users_router
from app.versions.router import router as versions_router

API_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Validate configuration and bootstrap the admin before serving."""
    check_secrets(settings)
    with SessionLocal() as db:
        ensure_admin(db, settings)
    yield


def create_app(*, run_lifespan: bool = True) -> FastAPI:
    """Build the app. Tests pass ``run_lifespan=False`` and bootstrap themselves."""
    logging.basicConfig(level=logging.DEBUG if settings.DEBUG else logging.INFO)
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.VERSION,
        lifespan=lifespan if run_lifespan else None,
        docs_url=f"{API_PREFIX}/docs",
        openapi_url=f"{API_PREFIX}/openapi.json",
    )
    register_exception_handlers(app)
    app.include_router(system_router, prefix=API_PREFIX)
    app.include_router(auth_router, prefix=API_PREFIX)
    app.include_router(users_router, prefix=API_PREFIX)
    app.include_router(tokens_router, prefix=API_PREFIX)
    app.include_router(catalogs_router, prefix=API_PREFIX)
    app.include_router(sources_router, prefix=API_PREFIX)
    app.include_router(projects_router, prefix=API_PREFIX)
    app.include_router(uploads_router, prefix=API_PREFIX)
    app.include_router(versions_router, prefix=API_PREFIX)
    app.include_router(downloads_router, prefix=API_PREFIX)
    app.include_router(assets_router, prefix=API_PREFIX)
    app.include_router(inventory_router, prefix=API_PREFIX)
    app.include_router(costing_router, prefix=API_PREFIX)
    app.include_router(customizer_router, prefix=API_PREFIX)
    app.include_router(slicing_router, prefix=API_PREFIX)
    app.include_router(printers_router, prefix=API_PREFIX)
    return app


app = create_app()
