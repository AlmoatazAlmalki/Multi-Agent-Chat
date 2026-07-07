"""Per-user GitHub OAuth: connect / callback / status / disconnect.

Each user connects their OWN GitHub account. The access token is stored Fernet-encrypted on the
user row and later used (by the worker) to create repos and push commits under that user's account.
"""
from __future__ import annotations

import logging
from urllib.parse import urlencode
from uuid import UUID

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..crypto import encrypt
from ..db import get_session
from ..deps import get_current_user
from ..models import User
from ..oauth_users import find_or_create_oauth_user
from ..schemas import GithubStatus
from ..security import (
    create_access_token,
    create_login_state_token,
    create_state_token,
    decode_login_state_token,
    decode_state_token,
)

log = logging.getLogger("routers.github_oauth")
router = APIRouter(prefix="/auth/github", tags=["github"])


def _redirect(params: dict) -> RedirectResponse:
    return RedirectResponse(f"{settings.frontend_base_url.rstrip('/')}/?{urlencode(params)}")


@router.get("/authorize")
async def authorize(user: User = Depends(get_current_user)) -> dict:
    """Return the GitHub authorize URL the browser should navigate to (state ties it to this user)."""
    if not settings.github_oauth_client_id:
        raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED,
                            detail="GitHub OAuth is not configured on the server")
    query = urlencode({
        "client_id": settings.github_oauth_client_id,
        "redirect_uri": settings.github_callback_url,
        "scope": settings.github_oauth_scope,
        "state": create_state_token(str(user.id)),
        "allow_signup": "false",
    })
    return {"authorize_url": f"https://github.com/login/oauth/authorize?{query}"}


@router.get("/login")
async def login_start() -> RedirectResponse:
    """'Sign in with GitHub' — no session required. Redirects straight to GitHub."""
    if not settings.github_oauth_client_id:
        return _redirect({"auth_error": "github_not_configured"})
    query = urlencode({
        "client_id": settings.github_oauth_client_id,
        "redirect_uri": settings.github_callback_url,
        # user:email lets us read a private primary email for account matching.
        "scope": f"{settings.github_oauth_scope} user:email",
        "state": create_login_state_token("github"),
    })
    return RedirectResponse(f"https://github.com/login/oauth/authorize?{query}")


async def _exchange_code(client: httpx.AsyncClient, code: str) -> str | None:
    tok = await client.post(
        "https://github.com/login/oauth/access_token",
        headers={"Accept": "application/json"},
        data={
            "client_id": settings.github_oauth_client_id,
            "client_secret": settings.github_oauth_client_secret,
            "code": code,
            "redirect_uri": settings.github_callback_url,
        },
    )
    tok.raise_for_status()
    return tok.json().get("access_token")


async def _primary_email(client: httpx.AsyncClient, access_token: str, gh_user: dict) -> str:
    """Best available email: public profile → primary verified → GitHub noreply fallback."""
    if gh_user.get("email"):
        return gh_user["email"]
    try:
        r = await client.get(
            "https://api.github.com/user/emails",
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json"},
        )
        r.raise_for_status()
        for e in r.json():
            if e.get("primary") and e.get("verified"):
                return e["email"]
    except httpx.HTTPError:
        pass
    return f"{gh_user.get('id')}+{gh_user.get('login')}@users.noreply.github.com"


@router.get("/callback")
async def callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    """One callback, two flows, told apart by the signed state's purpose:
    - CONNECT (purpose=github_oauth): logged-in user linking GitHub for repo pushes.
    - LOGIN   (purpose=oauth_login):  'Sign in with GitHub' — find-or-create the account.
    """
    if error or not code or not state:
        return _redirect({"github": "error", "reason": error or "missing_code"})

    mode: str
    user_id: str | None = None
    try:
        user_id = decode_state_token(state)
        mode = "connect"
    except jwt.PyJWTError:
        try:
            decode_login_state_token(state)
            mode = "login"
        except jwt.PyJWTError:
            return _redirect({"github": "error", "reason": "bad_state"})

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            access_token = await _exchange_code(client, code)
            if not access_token:
                return _redirect({"github": "error", "reason": "no_token"})
            me = await client.get(
                "https://api.github.com/user",
                headers={"Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json"},
            )
            me.raise_for_status()
            gh_user = me.json()
            login = gh_user.get("login")
            email = await _primary_email(client, access_token, gh_user) if mode == "login" else None
    except httpx.HTTPError as exc:
        log.exception("github oauth exchange failed")
        return _redirect({"github": "error", "reason": type(exc).__name__})

    if mode == "connect":
        user = await session.get(User, UUID(user_id))
        if user is None:
            return _redirect({"github": "error", "reason": "unknown_user"})
        user.github_login = login
        user.github_token_enc = encrypt(access_token)
        await session.commit()
        return _redirect({"github": "connected", "login": login or ""})

    # LOGIN: signing in with GitHub also connects it (repo scope already granted).
    user = await find_or_create_oauth_user(session, email, gh_user.get("name") or login)
    user.github_login = login
    user.github_token_enc = encrypt(access_token)
    await session.commit()
    return _redirect({"token": create_access_token(str(user.id)), "login_via": "github"})


@router.get("", response_model=GithubStatus)
async def github_status(user: User = Depends(get_current_user)) -> GithubStatus:
    return GithubStatus(connected=bool(user.github_token_enc), login=user.github_login)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    user.github_login = None
    user.github_token_enc = None
    await session.commit()
