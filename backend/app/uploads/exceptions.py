"""Upload errors."""

import uuid

from app.exceptions import AppExceptionError


class UploadNotFoundError(AppExceptionError):
    """Missing, someone else's, or in a catalog the caller left."""

    def __init__(self, upload_id: uuid.UUID) -> None:
        super().__init__(
            "UPLOAD_NOT_FOUND",
            "Upload not found.",
            status_code=404,
            details={"upload_id": str(upload_id)},
        )


class FileTooLargeError(AppExceptionError):
    """Over the per-file or per-archive cap (FR-060)."""

    def __init__(self, limit: int) -> None:
        super().__init__(
            "FILE_TOO_LARGE",
            f"The file is larger than the {limit // 1024**2} MB limit.",
            status_code=413,
            details={"limit_bytes": limit},
        )


class ExtensionNotAllowedError(AppExceptionError):
    """Not on the allowlist (FR-060)."""

    def __init__(self, filename: str) -> None:
        super().__init__(
            "EXTENSION_NOT_ALLOWED",
            f"'{filename}' is not a file type Piezario accepts.",
            status_code=415,
            details={"filename": filename},
        )


class CatalogIsReadOnlyError(AppExceptionError):
    """Text a GitHub-backed catalog takes from its repository (FR-043)."""

    def __init__(self, filename: str) -> None:
        super().__init__(
            "CATALOG_IS_READ_ONLY",
            f"'{filename}' belongs in the repository: this catalog reads its "
            "READMEs, scripts and documents from GitHub.",
            status_code=409,
            details={"filename": filename},
        )


class InvalidUploadPathError(AppExceptionError):
    """A filename or target folder that is not a plain relative path."""

    def __init__(self, value: str) -> None:
        super().__init__(
            "INVALID_UPLOAD_PATH",
            f"'{value}' is not a valid file name or folder.",
            status_code=422,
            details={"value": value},
        )


class UploadOffsetMismatchError(AppExceptionError):
    """A chunk that does not start where the upload stands; resume from there."""

    def __init__(self, received: int) -> None:
        super().__init__(
            "UPLOAD_OFFSET_MISMATCH",
            "The chunk does not continue the upload.",
            status_code=409,
            details={"received_bytes": received},
        )


class UploadNotReceivingError(AppExceptionError):
    """The upload is complete, processing, or cancelled."""

    def __init__(self, status: str) -> None:
        super().__init__(
            "UPLOAD_NOT_RECEIVING",
            "The upload is no longer accepting data.",
            status_code=409,
            details={"status": status},
        )


class ArchiveUnsafeError(AppExceptionError):
    """A zip that fails the hardening checks (NFR-009)."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            "ARCHIVE_UNSAFE",
            f"The archive was rejected: {reason}",
            status_code=422,
            details={"reason": reason},
        )


class UploadCorruptedError(AppExceptionError):
    """The bytes that arrived are not the ones the client hashed."""

    def __init__(self) -> None:
        super().__init__(
            "UPLOAD_CORRUPTED",
            "The file arrived damaged: its checksum does not match. Upload it again.",
            status_code=422,
        )
