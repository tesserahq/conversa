"""OAuth endpoints for channel installations (Slack, etc.)."""

from __future__ import annotations

import logging
from typing import Annotated, Optional

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Response
from fastapi.responses import RedirectResponse
from slack_sdk import WebClient
from sqlalchemy.orm import Session

from app.commands.install_channel_command import InstallChannelCommand
from app.config import get_settings
from app.core.oauth_state import (
    OAUTH_STATE_TTL_SECONDS,
    OAuthStateUnavailable,
    consume_state,
    issue_state,
)
from app.db import DbSession
from tessera_sdk.server.dependencies.auth import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/oauth", tags=["oauth"])

# Bot token scopes required for Slack DM integration
_SLACK_BOT_SCOPES = "chat:write,im:history,im:read"

_SLACK_STATE_COOKIE = "conversa_slack_oauth_state"


@router.post("/slack/install")
def slack_install(
    response: Response,
    current_user=Depends(get_current_user),
) -> dict[str, str]:
    """Build Slack OAuth consent URL for authenticated Tessera user.

    Also sets a cookie that the callback requires, so the install must finish in
    the browser that started it. Cross-origin callers must send credentials.
    """
    settings = get_settings()
    if not settings.slack_client_id:
        raise HTTPException(status_code=503, detail="Slack integration not configured")

    try:
        state = issue_state("slack", str(current_user.id))
    except OAuthStateUnavailable as exc:
        raise HTTPException(
            status_code=503, detail="Could not start the Slack installation"
        ) from exc

    # Lax: Slack returns with a top-level navigation, which still sends the cookie.
    response.set_cookie(
        _SLACK_STATE_COOKIE,
        state,
        max_age=OAUTH_STATE_TTL_SECONDS,
        secure=True,
        httponly=True,
        samesite="lax",
    )
    url = (
        f"https://slack.com/oauth/v2/authorize"
        f"?client_id={settings.slack_client_id}"
        f"&scope={_SLACK_BOT_SCOPES}"
        f"&state={state}"
    )
    return {"authorize_url": url}


@router.get("/slack/callback")
def slack_callback(
    db: DbSession,
    code: str = Query(...),
    state: str = Query(...),
    browser_state: Annotated[Optional[str], Cookie(alias=_SLACK_STATE_COOKIE)] = None,
) -> RedirectResponse:
    """Handle Slack OAuth callback: exchange code, store installation, fire event."""
    settings = get_settings()
    if not settings.slack_client_id or not settings.slack_client_secret:
        raise HTTPException(status_code=503, detail="Slack integration not configured")

    try:
        tessera_user_id = consume_state("slack", state, browser_state)
    except OAuthStateUnavailable as exc:
        raise HTTPException(
            status_code=503, detail="Could not verify the Slack installation"
        ) from exc
    if not tessera_user_id:
        raise HTTPException(status_code=400, detail="Invalid OAuth state parameter")

    client = WebClient()
    try:
        response = client.oauth_v2_access(
            client_id=settings.slack_client_id,
            client_secret=settings.slack_client_secret,
            code=code,
        )
    except Exception as exc:
        logger.exception("Slack OAuth token exchange failed")
        raise HTTPException(
            status_code=502, detail="Slack token exchange failed"
        ) from exc

    if not response.get("ok"):
        logger.error("Slack OAuth error: %s", response.get("error"))
        raise HTTPException(status_code=502, detail="Slack OAuth error")

    team = response.get("team") or {}
    bot = response.get("bot_user_id") or (response.get("authed_user") or {}).get("id")
    access_token = response.get("access_token")
    scopes = response.get("scope") or _SLACK_BOT_SCOPES
    installer_user_id = (response.get("authed_user") or {}).get("id")

    command = InstallChannelCommand(db)
    command.execute(
        channel="slack",
        account_id=team.get("id") or "",
        account_name=team.get("name"),
        bot_user_id=bot,
        installer_user_id=installer_user_id,
        scopes=scopes,
        sensitive_data={"bot_token": access_token},
        tessera_user_id=tessera_user_id,
    )

    success_url = settings.slack_oauth_success_url or "/"
    redirect = RedirectResponse(url=success_url)
    redirect.delete_cookie(
        _SLACK_STATE_COOKIE,
        secure=True,
        httponly=True,
        samesite="lax",
    )
    return redirect
