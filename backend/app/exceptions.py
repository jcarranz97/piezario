"""Domain exceptions and the handlers that render the error envelope."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


class AppExceptionError(Exception):
    """Base class for every domain exception.

    Services raise subclasses of this, never ``HTTPException``; the
    handler below turns them into the standard envelope.
    """

    def __init__(
        self,
        error_code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, object] | None = None,
    ) -> None:
        self.error_code = error_code
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)


def envelope(
    code: str, message: str, details: dict[str, object] | None = None
) -> dict[str, object]:
    """Build the ``{success, error}`` body every error response uses."""
    return {
        "success": False,
        "error": {"code": code, "message": message, "details": details or {}},
    }


async def _app_error(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppExceptionError)  # noqa: S101
    return JSONResponse(
        status_code=exc.status_code,
        content=envelope(exc.error_code, exc.message, exc.details),
    )


async def _http_error(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101
    return JSONResponse(
        status_code=exc.status_code,
        content=envelope("HTTP_ERROR", str(exc.detail)),
    )


async def _validation_error(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    return JSONResponse(
        status_code=422,
        content=envelope(
            "VALIDATION_ERROR",
            "The request is not valid.",
            {
                "errors": [
                    {
                        "field": ".".join(str(p) for p in e["loc"][1:]),
                        "message": e["msg"].removeprefix("Value error, "),
                        "type": e["type"],
                    }
                    for e in exc.errors()
                ]
            },
        ),
    )


async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    del exc
    return JSONResponse(
        status_code=500,
        content=envelope("INTERNAL_SERVER_ERROR", "An unexpected error occurred."),
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach the four handlers; called once from the app factory."""
    app.add_exception_handler(AppExceptionError, _app_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(Exception, _unhandled)
