"""Find-or-create for social login (GitHub / Google).

Linking rule: match by verified email. If a password account with the same email exists, the social
login signs into THAT account (both providers verify emails, so this is the standard, safe merge).
OAuth-created users get a random unguessable password hash — they sign in via OAuth only.
"""
from __future__ import annotations

import secrets

from sqlalchemy import select

from .models import User
from .security import hash_password


async def find_or_create_oauth_user(session, email: str, display_name: str | None) -> User:
    user = await session.scalar(select(User).where(User.email == email))
    if user is not None:
        return user
    user = User(
        email=email,
        display_name=(display_name or email.split("@")[0])[:200],
        password_hash=hash_password(secrets.token_urlsafe(32)),
    )
    session.add(user)
    await session.flush()  # assigns user.id
    return user
