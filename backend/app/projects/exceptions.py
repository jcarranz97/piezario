"""Project and file errors."""

import uuid

from app.exceptions import AppExceptionError


class ProjectNotFoundError(AppExceptionError):
    """Missing, removed, or in a catalog the caller does not belong to."""

    def __init__(self) -> None:
        super().__init__("PROJECT_NOT_FOUND", "Project not found.", status_code=404)


class ProjectFileNotFoundError(AppExceptionError):
    """Missing, or in a catalog the caller does not belong to."""

    def __init__(self, file_id: uuid.UUID) -> None:
        super().__init__(
            "FILE_NOT_FOUND",
            "File not found.",
            status_code=404,
            details={"file_id": str(file_id)},
        )
