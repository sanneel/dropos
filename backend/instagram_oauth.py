"""Connect with "Instagram API with Instagram Login" (META_LOGIN_MODE=instagram).

Meta no longer lets new apps set this up, but apps that already have it keep it.
New installations use meta_unified.py, which has the same functions.

  1. authorize_url()   where the Connect button sends the browser
  2. exchange_code()   code, then a 1 hour token, then a 60 day token
  3. list_accounts()   the one account that logged in
  4. refresh_loop()    renews the token about once a month

Docs: https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/business-login
"""

import asyncio
import logging
from datetime import datetime, timezone
from urllib.parse import urlencode

import activity
import instagram_accounts
from config.platform import comments_enabled, env
from meta_api import MetaError, call, expiry, graph_version
from tenancy import use_workspace

log = logging.getLogger(__name__)

LOGIN_TYPE = "instagram"
AUTHORIZE_URL = "https://www.instagram.com/oauth/authorize"
TOKEN_URL = "https://api.instagram.com/oauth/access_token"
GRAPH = "https://graph.instagram.com"

_DAY = 86400
_RENEW_WHEN_LEFT = 30 * _DAY
_CHECK_EVERY = 6 * 3600


def scopes() -> list[str]:
    wanted = ["instagram_business_basic", "instagram_business_content_publish", "instagram_business_manage_messages"]
    return wanted + (["instagram_business_manage_comments"] if comments_enabled() else [])


def webhook_fields() -> list[str]:
    return ["messages"] + (["comments"] if comments_enabled() else [])


def configured() -> bool:
    return bool(env("INSTAGRAM_APP_ID") and env("INSTAGRAM_APP_SECRET"))


def authorize_url(state: str, redirect: str) -> str:
    return f"{AUTHORIZE_URL}?" + urlencode({
        "client_id": env("INSTAGRAM_APP_ID"),
        "redirect_uri": redirect,
        "response_type": "code",
        "scope": ",".join(scopes()),
        "state": state,
    })


async def exchange_code(code: str, redirect: str) -> dict:
    if not configured():
        raise MetaError("setup", "The Instagram app is not set up")
    secret = env("INSTAGRAM_APP_SECRET")
    short = await call("POST", TOKEN_URL, data={
        "client_id": env("INSTAGRAM_APP_ID"),
        "client_secret": secret,
        "grant_type": "authorization_code",
        "redirect_uri": redirect,
        "code": str(code).removesuffix("#_"),       # Instagram appends "#_" to the code
    })
    rows = short.get("data")
    first = rows[0] if isinstance(rows, list) and rows else short
    if not first.get("access_token"):
        raise MetaError("api", "Instagram did not return a token")
    long_lived = await call("GET", f"{GRAPH}/access_token", params={
        "grant_type": "ig_exchange_token",
        "client_secret": secret,
        "access_token": first["access_token"],
    })
    granted = first.get("permissions") or ""
    return {
        "access_token": long_lived["access_token"],
        "expires_at": expiry(long_lived.get("expires_in") or 60 * _DAY),
        "scopes": granted if isinstance(granted, list) else [s for s in str(granted).split(",") if s],
    }


async def list_accounts(access_token: str) -> list[dict]:
    me = await call("GET", f"{GRAPH}/{graph_version()}/me", params={
        "fields": "id,user_id,username", "access_token": access_token})
    user_id = str(me.get("user_id") or me.get("id") or "")
    if not user_id:
        raise MetaError("api", "Instagram did not return the account id")
    return [{"id": user_id, "scoped_id": str(me.get("id") or ""), "username": me.get("username") or ""}]


async def identity(access_token: str) -> dict:
    return {}


async def subscribe_webhooks(access_token: str, ig_user_id: str) -> None:
    await call("POST", f"{GRAPH}/{graph_version()}/me/subscribed_apps", params={
        "subscribed_fields": ",".join(webhook_fields()), "access_token": access_token})


async def unsubscribe_webhooks(access_token: str, ig_user_id: str) -> None:
    await call("DELETE", f"{GRAPH}/{graph_version()}/me/subscribed_apps", params={"access_token": access_token})


async def refresh(access_token: str) -> dict:
    """Long lived tokens can be renewed once they are a day old and not yet expired."""
    data = await call("GET", f"{GRAPH}/refresh_access_token", params={
        "grant_type": "ig_refresh_token", "access_token": access_token})
    return {"access_token": data["access_token"], "expires_at": expiry(data.get("expires_in") or 60 * _DAY)}


async def refresh_if_due(account: dict) -> str:
    """Runs inside the account's workspace. Returns what happened:
    'fresh' | 'renewed' | 'expired' | 'revoked' | 'failed'."""
    now = datetime.now(timezone.utc)
    expires, refreshed = account.get("token_expires_at"), account.get("token_refreshed_at")
    if expires and expires <= now:
        await instagram_accounts.disconnect("expired")
        return "expired"
    due = not expires or (expires - now).total_seconds() < _RENEW_WHEN_LEFT
    old_enough = not refreshed or (now - refreshed).total_seconds() > _DAY
    if not (due and old_enough):
        return "fresh"
    try:
        grant = await refresh(account["access_token"])
    except MetaError as exc:
        if exc.kind == "auth":
            await instagram_accounts.disconnect("revoked")
            return "revoked"
        log.warning("Instagram token renewal failed for workspace %s (%s), will try again",
                    account["workspace_id"], exc.kind)
        return "failed"
    await instagram_accounts.store_token(grant["access_token"], grant["expires_at"])
    return "renewed"


async def refresh_all() -> None:
    for account in await instagram_accounts.list_all(LOGIN_TYPE):
        with use_workspace(account["workspace_id"]):
            try:
                outcome = await refresh_if_due(account)
                if outcome in ("expired", "revoked"):
                    await activity.record("config", "Instagram is no longer connected. Connect it again.", level="warn")
                if outcome != "fresh":
                    log.info("Instagram token of workspace %s: %s", account["workspace_id"], outcome)
            except Exception as exc:
                log.warning("Instagram token check failed for workspace %s: %s", account["workspace_id"], type(exc).__name__)


async def refresh_loop() -> None:
    while True:
        try:
            await refresh_all()
        except Exception as exc:
            log.warning("Instagram token check failed: %s", type(exc).__name__)
        await asyncio.sleep(_CHECK_EVERY)
