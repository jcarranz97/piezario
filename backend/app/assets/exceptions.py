"""Errors of the fonts and icons trees."""

from app.exceptions import AppExceptionError


class AssetNotFoundError(AppExceptionError):
    """No such file, or not the caller's catalog."""

    def __init__(self) -> None:
        super().__init__(
            "ASSET_NOT_FOUND", "That file does not exist.", status_code=404
        )


class AssetExistsError(AppExceptionError):
    """A different file is already at that path."""

    def __init__(self, path: str) -> None:
        super().__init__(
            "ASSET_EXISTS",
            f"'{path}' already exists with different content.",
            status_code=409,
            details={"path": path},
        )


class AssetFromRepositoryError(AppExceptionError):
    """The repository owns it: change it there and sync."""

    def __init__(self, path: str) -> None:
        super().__init__(
            "ASSET_FROM_REPOSITORY",
            f"'{path}' comes from the repository: change it there and sync.",
            status_code=409,
            details={"path": path},
        )


class AssetNotAllowedError(AppExceptionError):
    """Not a file this tree keeps."""

    def __init__(self, name: str, tree: str) -> None:
        super().__init__(
            "ASSET_TYPE_NOT_ALLOWED",
            f"'{name}' cannot go in {tree}.",
            status_code=415,
            details={"filename": name, "tree": tree},
        )


class AssetContentInvalidError(AppExceptionError):
    """The bytes are not what the name says (FR-298)."""

    def __init__(self, name: str) -> None:
        super().__init__(
            "ASSET_CONTENT_INVALID",
            f"'{name}' is not the kind of file its name says.",
            status_code=422,
            details={"filename": name},
        )


class IconSourceError(AppExceptionError):
    """The online library could not be used (FR-110)."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__("ICON_SOURCE_FAILED", message, status_code=status_code)
