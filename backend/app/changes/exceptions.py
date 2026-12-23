"""What can go wrong with changes, releases and pushes."""

from app.exceptions import AppExceptionError


class ChangeNotFoundError(AppExceptionError):
    """No such change or release, or no such file in it."""

    def __init__(self) -> None:
        super().__init__("CHANGE_NOT_FOUND", "No such change.", status_code=404)


class ChangePurgedError(AppExceptionError):
    """Its files were deleted to make room."""

    def __init__(self, paths: list[str]) -> None:
        super().__init__(
            "CHANGE_PURGED",
            "Files of this change were deleted to free space.",
            status_code=410,
            details={"paths": paths[:50]},
        )


class OutOfDateError(AppExceptionError):
    """The project moved on since the change this one started from."""

    def __init__(self, current: int) -> None:
        super().__init__(
            "OUT_OF_DATE",
            f"The project moved on meanwhile: its latest change is #{current}.",
            status_code=409,
            details={"change": current},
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
            "The project changed since the report. Look at it again.",
            status_code=409,
        )


class AlreadyReleasedError(AppExceptionError):
    """What was to be released is what everybody uses."""

    def __init__(self, path: str, change: int) -> None:
        super().__init__(
            "ALREADY_RELEASED",
            f"Change #{change} of {path} is the one released.",
            status_code=409,
            details={"path": path, "change": change},
        )
