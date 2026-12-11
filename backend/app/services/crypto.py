"""Encryption at rest for secret environment variables (Fernet, AES-128-CBC + HMAC-SHA256).

The key is SECRETS_ENCRYPTION_KEY (any string; a Fernet key is derived from it with HKDF) or, when unset, a
key derived from JWT_SECRET_KEY. Rotating JWT_SECRET_KEY without setting SECRETS_ENCRYPTION_KEY makes the
stored secrets unreadable; they then have to be entered again (the API reports them as "needs re-entry").
"""

from __future__ import annotations

import base64
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import get_settings

PREFIX = "enc:v1:"


@lru_cache(maxsize=4)
def _fernet(material: str) -> Fernet:
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"testpilot-secrets", info=b"env-vars").derive(
        material.encode("utf-8")
    )
    return Fernet(base64.urlsafe_b64encode(key))


def _current() -> Fernet:
    s = get_settings()
    return _fernet(s.secrets_encryption_key or s.jwt_secret_key)


def encrypt(value: str) -> str:
    return PREFIX + _current().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt(token: str) -> str | None:
    """Returns None when the value cannot be decrypted (key changed or data corrupted)."""
    if not token.startswith(PREFIX):
        return None
    try:
        return _current().decrypt(token[len(PREFIX) :].encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return None
