"""The password policy (FR-002)."""

from app.users.exceptions import WeakPasswordError

MIN_LENGTH = 8


def check_password_policy(password: str) -> None:
    """Raise ``WeakPasswordError`` unless the password meets FR-002."""
    if (
        len(password) < MIN_LENGTH
        or not any(c.isalpha() for c in password)
        or not any(c.isdigit() for c in password)
    ):
        raise WeakPasswordError
