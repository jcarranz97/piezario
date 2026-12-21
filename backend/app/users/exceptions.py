"""Account-administration failures."""

import uuid

from app.exceptions import AppExceptionError


class WeakPasswordError(AppExceptionError):
    """Fails FR-002."""

    def __init__(self) -> None:
        super().__init__(
            "WEAK_PASSWORD",
            "Use at least 8 characters, with at least one letter and one digit.",
            status_code=400,
        )


class WrongPasswordError(AppExceptionError):
    """The current password given to a password change is wrong."""

    def __init__(self) -> None:
        super().__init__(
            "WRONG_PASSWORD", "The current password is not right.", status_code=400
        )


class UsernameTakenError(AppExceptionError):
    """Usernames are unique, case-insensitively."""

    def __init__(self, username: str) -> None:
        super().__init__(
            "USERNAME_TAKEN",
            f"The username {username!r} is taken.",
            status_code=409,
            details={"username": username},
        )


class EmailTakenError(AppExceptionError):
    """Emails are unique, case-insensitively."""

    def __init__(self, email: str) -> None:
        super().__init__(
            "EMAIL_TAKEN",
            "That email address is already in use.",
            status_code=409,
            details={"email": email},
        )


class UserNotFoundError(AppExceptionError):
    """No such user."""

    def __init__(self, ref: uuid.UUID | str) -> None:
        super().__init__(
            "USER_NOT_FOUND",
            "User not found.",
            status_code=404,
            details={"user": str(ref)},
        )


class LockoutProtectionError(AppExceptionError):
    """The change would leave no active admin (FR-015)."""

    def __init__(self) -> None:
        super().__init__(
            "LOCKOUT_PROTECTION",
            "There must always be at least one active administrator.",
            status_code=403,
        )
