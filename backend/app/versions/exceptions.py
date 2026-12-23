"""What can go wrong with versions and pushes."""

from app.exceptions import AppExceptionError


class VersionNotFoundError(AppExceptionError):
    """No such version, or no such file in it."""

    def __init__(self) -> None:
        super().__init__("VERSION_NOT_FOUND", "No such version.", status_code=404)


class VersionPurgedError(AppExceptionError):
    """Its files were deleted to make room."""

    def __init__(self, paths: list[str]) -> None:
        super().__init__(
            "VERSION_PURGED",
            "Files of this version were deleted to free space.",
            status_code=410,
            details={"paths": paths[:50]},
        )


class OutOfDateError(AppExceptionError):
    """The project moved on since the version the change started from."""

    def __init__(self, current: int) -> None:
        super().__init__(
            "OUT_OF_DATE",
            f"The project changed meanwhile: it is at version {current}.",
            status_code=409,
            details={"version": current},
        )


class ContentMissingError(AppExceptionError):
    """A push names bytes nobody sent."""

    def __init__(self, hashes: list[str]) -> None:
        super().__init__(
            "CONTENT_MISSING",
            "Some of the files were never uploaded.",
            status_code=409,
            details={"hashes": hashes[:500]},
        )


class InvalidPushError(AppExceptionError):
    """A list of files that contradicts itself."""

    def __init__(self, why: str) -> None:
        super().__init__("INVALID_PUSH", why, status_code=422)


class PurgeChangedError(AppExceptionError):
    """What would be purged is not what was reported."""

    def __init__(self) -> None:
        super().__init__(
            "PURGE_CHANGED",
            "The versions changed since the report. Look at it again.",
            status_code=409,
        )
