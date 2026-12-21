"""Download errors."""

from app.exceptions import AppExceptionError


class DownloadLinkInvalidError(AppExceptionError):
    """Expired, tampered with, or for a file that has since changed."""

    def __init__(self) -> None:
        super().__init__(
            "DOWNLOAD_LINK_INVALID",
            "This download link has expired. Download the file again.",
            status_code=410,
        )


class ArchiveTooLargeError(AppExceptionError):
    """Over the per-request ceiling (FR-175)."""

    def __init__(self, limit_bytes: int, limit_files: int) -> None:
        super().__init__(
            "ARCHIVE_TOO_LARGE",
            "The project is too large to download as one archive. "
            "Download its files one by one.",
            status_code=413,
            details={"limit_bytes": limit_bytes, "limit_files": limit_files},
        )
