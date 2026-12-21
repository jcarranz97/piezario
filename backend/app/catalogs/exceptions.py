"""Catalog and membership failures."""

import uuid

from app.exceptions import AppExceptionError


class CatalogNotFoundError(AppExceptionError):
    """Missing, deleted, or the caller is not a member (FR-170)."""

    def __init__(self, ref: uuid.UUID | str) -> None:
        super().__init__(
            "CATALOG_NOT_FOUND",
            "Catalog not found.",
            status_code=404,
            details={"catalog": str(ref)},
        )


class CatalogSlugTakenError(AppExceptionError):
    """FR-022."""

    def __init__(self, slug: str) -> None:
        super().__init__(
            "CATALOG_SLUG_TAKEN",
            f"The address /{slug} is taken.",
            status_code=409,
            details={"slug": slug},
        )


class CatalogSlugReservedError(AppExceptionError):
    """The slug collides with an application route."""

    def __init__(self, slug: str) -> None:
        super().__init__(
            "CATALOG_SLUG_RESERVED",
            f"The address /{slug} is used by the application.",
            status_code=422,
            details={"slug": slug},
        )


class NotCatalogOwnerError(AppExceptionError):
    """An editor attempted an owner-only action (FR-027)."""

    def __init__(self) -> None:
        super().__init__(
            "NOT_CATALOG_OWNER",
            "Only an owner of this catalog can do this.",
            status_code=403,
        )


class LastOwnerError(AppExceptionError):
    """The change would leave the catalog with no owner (FR-028)."""

    def __init__(self) -> None:
        super().__init__(
            "LAST_OWNER",
            "A catalog must keep at least one owner.",
            status_code=409,
        )


class AlreadyMemberError(AppExceptionError):
    """The user already belongs to the catalog."""

    def __init__(self, username: str) -> None:
        super().__init__(
            "ALREADY_MEMBER",
            f"{username} is already a member.",
            status_code=409,
            details={"username": username},
        )


class MemberNotFoundError(AppExceptionError):
    """The user is not a member of the catalog."""

    def __init__(self, user_id: uuid.UUID) -> None:
        super().__init__(
            "MEMBER_NOT_FOUND",
            "That user is not a member of this catalog.",
            status_code=404,
            details={"user": str(user_id)},
        )
