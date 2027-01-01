"""Authenticated Fernet encryption for per-institute secrets stored in DB."""

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


class CryptoError(Exception):
    pass


def _fernet():
    raw = os.getenv("ENCRYPTION_KEY") or getattr(settings, "ENCRYPTION_KEY", "")
    if raw:
        key = raw.encode("utf-8")
    elif not settings.PROD:
        digest = hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest()
        key = base64.urlsafe_b64encode(digest)
    else:
        raise CryptoError("ENCRYPTION_KEY must be set in production.")
    try:
        return Fernet(key)
    except (ValueError, TypeError) as e:
        raise CryptoError("Invalid ENCRYPTION_KEY format (expected Fernet key).") from e


def encrypt_secret(plaintext):
    if not plaintext:
        return ""
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(ciphertext):
    if not ciphertext:
        return ""
    try:
        return _fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError) as e:
        raise CryptoError("Stored secret could not be decrypted.") from e
