"""Errors of the inventory and the cost settings."""

from app.exceptions import AppExceptionError


class InventoryItemNotFoundError(AppExceptionError):
    """No such filament, supply or purchase in a catalog of the caller's."""

    def __init__(self, what: str) -> None:
        super().__init__(
            "INVENTORY_ITEM_NOT_FOUND", f"That {what} does not exist.", status_code=404
        )


class InventoryKeyExistsError(AppExceptionError):
    """Another live item already has this identifier."""

    def __init__(self, key: str) -> None:
        super().__init__(
            "INVENTORY_KEY_EXISTS",
            f"'{key}' is already in use.",
            status_code=409,
            details={"key": key},
        )


class InventoryKeyInvalidError(AppExceptionError):
    """The identifier has nothing left once normalized (FR-127)."""

    def __init__(self) -> None:
        super().__init__(
            "INVENTORY_KEY_INVALID",
            "The identifier needs at least one letter or digit.",
            status_code=422,
        )


class PurchaseUrlInvalidError(AppExceptionError):
    """Only http and https links are accepted (FR-120)."""

    def __init__(self) -> None:
        super().__init__(
            "PURCHASE_URL_INVALID",
            "The link must start with http:// or https://.",
            status_code=422,
        )


class SupplyPhotoInvalidError(AppExceptionError):
    """Not a PNG, JPEG, WebP or GIF by its content (FR-123)."""

    def __init__(self) -> None:
        super().__init__(
            "SUPPLY_PHOTO_INVALID",
            "The photo must be a PNG, JPEG, WebP or GIF image.",
            status_code=415,
        )


class InventoryFileInvalidError(AppExceptionError):
    """An uploaded catalog.yaml that cannot be read at all."""

    def __init__(self, message: str) -> None:
        super().__init__("INVENTORY_FILE_INVALID", message, status_code=422)


class NotAHostedCatalogError(AppExceptionError):
    """A GitHub-backed catalog reads its catalog.yaml from the repository."""

    def __init__(self) -> None:
        super().__init__(
            "NOT_A_HOSTED_CATALOG",
            "This catalog reads catalog.yaml from its repository: sync instead.",
            status_code=409,
        )


class InventoryDiffNotFoundError(AppExceptionError):
    """The difference is gone: the two already agree, or a sync replaced it."""

    def __init__(self) -> None:
        super().__init__(
            "INVENTORY_DIFF_NOT_FOUND",
            "That difference no longer exists.",
            status_code=404,
        )
