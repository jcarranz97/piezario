"""Authentication failures."""

from app.exceptions import AppExceptionError


class InvalidCredentialsError(AppExceptionError):
    """Wrong username, email or password. Never says which."""

    def __init__(self) -> None:
        super().__init__(
            "INVALID_CREDENTIALS", "Invalid username or password.", status_code=401
        )


class InvalidTokenError(AppExceptionError):
    """Missing, malformed or expired credentials."""

    def __init__(self) -> None:
        super().__init__(
            "INVALID_TOKEN", "Not signed in, or the session expired.", status_code=401
        )


class InactiveUserError(AppExceptionError):
    """The account was deactivated (FR-010)."""

    def __init__(self) -> None:
        super().__init__(
            "INACTIVE_USER", "This account is deactivated.", status_code=403
        )


class AdminRequiredError(AppExceptionError):
    """An account-administration route called by a non-admin."""

    def __init__(self) -> None:
        super().__init__(
            "ADMIN_REQUIRED", "Only an administrator can do this.", status_code=403
        )


class RateLimitedError(AppExceptionError):
    """Too many login attempts from one address (NFR-012)."""

    def __init__(self) -> None:
        super().__init__(
            "RATE_LIMITED",
            "Too many attempts. Wait a minute and try again.",
            status_code=429,
        )


class TokenNotAllowedError(AppExceptionError):
    """An API token where only a person at the web will do (FR-339)."""

    def __init__(self) -> None:
        super().__init__(
            "TOKEN_NOT_ALLOWED",
            "An API token cannot do this. Do it on the web.",
            status_code=403,
        )
