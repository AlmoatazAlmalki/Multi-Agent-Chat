"""Symmetric encryption for secrets we must store and later reuse (per-user GitHub OAuth tokens).

Threat model, stated honestly: the Fernet key lives in the same environment as the DB credentials,
so this protects DB dumps / backups / accidental log leaks — NOT a full-host compromise. That is a
reasonable defense-in-depth tier for a private platform. The SAME key must be configured on both the
api (which stores the token at OAuth callback) and the worker (which decrypts it to push commits).
"""
from __future__ import annotations

import base64
import hashlib
from functools import lru_cache

from cryptography.fernet import Fernet

from .config import settings


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    # Prefer an explicit key; otherwise derive a stable 32-byte key from the JWT secret so the same
    # deployment always encrypts/decrypts consistently without a second secret to manage.
    material = settings.token_enc_key or settings.jwt_secret
    key = base64.urlsafe_b64encode(hashlib.sha256(material.encode()).digest())
    return Fernet(key)


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()
