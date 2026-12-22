"""Errors of the customizer (FR-273, FR-274, FR-280)."""

from app.exceptions import AppExceptionError


class CustomizerParamInvalidError(AppExceptionError):
    """A form value the schema does not allow."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(
            "CUSTOMIZER_PARAM_INVALID",
            message,
            status_code=422,
            details={"field": field},
        )


class CustomizerDisabledError(AppExceptionError):
    """Switched off for this project, or on this server."""

    def __init__(self) -> None:
        super().__init__(
            "CUSTOMIZER_DISABLED",
            "The customizer is switched off for this project.",
            status_code=409,
        )


class CustomizerUnavailableError(AppExceptionError):
    """The form could not be read, so nothing can be validated."""

    def __init__(self, reason: str | None) -> None:
        super().__init__(
            "CUSTOMIZER_UNAVAILABLE",
            reason or "This project's form has not been read yet.",
            status_code=409,
        )


class CustomizerInputMissingError(AppExceptionError):
    """A declared input names no file in the catalog."""

    def __init__(self, missing: list[str]) -> None:
        super().__init__(
            "CUSTOMIZER_INPUT_MISSING",
            "Missing inputs: " + ", ".join(missing),
            status_code=422,
            details={"missing": missing},
        )


class CustomizerRunNotFoundError(AppExceptionError):
    """No such run, or not one of the caller's catalogs."""

    def __init__(self) -> None:
        super().__init__("CUSTOMIZER_RUN_NOT_FOUND", "No such run.", status_code=404)


class RunBusyError(AppExceptionError):
    """A run, or a slice of it, that is still going cannot be deleted."""

    def __init__(self) -> None:
        super().__init__(
            "CUSTOMIZER_RUN_BUSY",
            "It is still running; delete it when it finishes.",
            status_code=409,
        )
