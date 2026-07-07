"""'Sign in with Google' (login only — deliberately does NOT touch the GitHub connection).

A Google-signed-in user connects GitHub separately from the sidebar; that connection remains the
identity used for repo creation and pushes.
"""
from __future__ import annotations

import logging
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import get_session
from ..oauth_users import find_or_create_oauth_user
from ..security import create_access_token, create_login_state_token, decode_login_state_token

log = logging.getLogger("routers.google_oauth")
router = APIRouter(prefix="/auth/google", tags=["google"])


def _redirect(params: dict) -> RedirectResponse:
    return RedirectResponse(f"{settings.frontend_base_url.rstrip('/')}/?{urlencode(params)}")


@router.get("/login")
async def login_start() -> RedirectResponse:
    if not settings.google_oauth_client_id:
        return _redirect({"auth_error": "google_not_configured"})
    query = urlencode({
        "client_id": settings.google_oauth_client_id,
        "redirect_uri": settings.google_callback_url,
        "response_type": "code",
        "scope": "openid email profile",
        "state": create_login_state_token("google"),
        "prompt": "select_account",
    })
    return RedirectResponse(f"https://accounts.google.com/o/oauth2/v2/auth?{query}")


@router.get("/callback")
async def callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    if error or not code or not state:
        return _redirect({"auth_error": error or "missing_code"})
    try:
        decode_login_state_token(state)
    except jwt.PyJWTError:
        return _redirect({"auth_error": "bad_state"})

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            tok = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "client_id": settings.google_oauth_client_id,
                    "client_secret": settings.google_oauth_client_secret,
                    "code": code,
                    "grant_type": "authorization_code",
                    "redirect_uri": settings.google_callback_url,
                },
            )
            tok.raise_for_status()
            access_token = tok.json().get("access_token")
            if not access_token:
                return _redirect({"auth_error": "no_token"})

            me = await client.get(
                "https://www.googleapis.com/oauth2/v2/userinfo",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            me.raise_for_status()
            info = me.json()
    except httpx.HTTPError as exc:
        log.exception("google oauth exchange failed")
        return _redirect({"auth_error": type(exc).__name__})

    email = info.get("email")
    if not email or not info.get("verified_email", True):
        return _redirect({"auth_error": "no_verified_email"})

    user = await find_or_create_oauth_user(session, email, info.get("name"))
    await session.commit()
    return _redirect({"token": create_access_token(str(user.id)), "login_via": "google"})
