"""Password hashing (stdlib PBKDF2 — no native deps) and JWT (PyJWT, HS256).

Using stdlib hashlib for password hashing keeps the dependency surface small and avoids native
build issues; PBKDF2-HMAC-SHA256 with a per-password salt is a sound choice for this private platform.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import jwt

from .config import settings

_PBKDF2_ROUNDS = 200_000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${_PBKDF2_ROUNDS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, rounds_s, salt_hex, dk_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(rounds_s))
        return hmac.compare_digest(dk.hex(), dk_hex)
    except (ValueError, AttributeError):
        return False


def create_access_token(subject: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict:
    """Raises jwt.PyJWTError on invalid/expired tokens."""
    return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])


def create_state_token(user_id: str) -> str:
    """Short-lived signed token carried as the OAuth `state` param (CSRF + ties callback to user)."""
    now = datetime.now(timezone.utc)
    payload = {"sub": user_id, "purpose": "github_oauth",
               "iat": int(now.timestamp()), "exp": int((now + timedelta(minutes=10)).timestamp())}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_state_token(token: str) -> str:
    """Return the user id from an OAuth state token; raises jwt.PyJWTError if invalid/expired/wrong purpose."""
    claims = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    if claims.get("purpose") != "github_oauth":
        raise jwt.InvalidTokenError("wrong purpose")
    return claims["sub"]


def create_login_state_token(provider: str) -> str:
    """State for social LOGIN (no user exists yet) — CSRF-protects the callback."""
    now = datetime.now(timezone.utc)
    payload = {"purpose": "oauth_login", "provider": provider,
               "iat": int(now.timestamp()), "exp": int((now + timedelta(minutes=10)).timestamp())}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_login_state_token(token: str) -> str:
    """Return the provider from a login state token; raises jwt.PyJWTError if invalid/expired/wrong purpose."""
    claims = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    if claims.get("purpose") != "oauth_login":
        raise jwt.InvalidTokenError("wrong purpose")
    return claims["provider"]
