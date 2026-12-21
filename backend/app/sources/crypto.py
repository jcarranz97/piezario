"""Encrypting GitHub read tokens at rest (FR-205).

The key comes from ``SOURCE_TOKEN_KEY`` in the environment, never the
database, so a dump of PostgreSQL alone does not reveal a token.
"""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings


def _fernet() -> Fernet:
    digest = hashlib.sha256(settings.SOURCE_TOKEN_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(token: str) -> bytes:
    """Encrypt a token for storage."""
    return _fernet().encrypt(token.encode())


def decrypt(ciphertext: bytes) -> str | None:
    """Decrypt a stored token; None if the key changed since it was saved."""
    try:
        return _fernet().decrypt(ciphertext).decode()
    except InvalidToken:
        return None
