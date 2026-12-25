"""Connect with "Instagram API with Unified Login" (META_LOGIN_MODE=unified, the default).

The owner logs in on Meta's page, picks a business portfolio and shares one or
more Instagram accounts. We get a Business Integration System User token, so
/me is that system user and never the Instagram account: every call names the
Instagram account id. Permissions come from the login configuration in the Meta
dashboard, not from the login address.

Docs: https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login/get-started
"""

import logging
from datetime import datetime, timezone
from urllib.parse import urlencode

import activity
import instagram_accounts
from config.platform import comments_enabled, env
from meta_api import MetaError, call, expiry, graph_version
from tenancy import use_workspace

log = logging.getLogger(__name__)

LOGIN_TYPE = "unified"
DIALOG_URL = "https://www.facebook.com/dialog/oauth"
GRAPH = "https://graph.facebook.com"


def _url(path: str) -> str:
    return f"{GRAPH}/{graph_version()}/{path}"


def scopes() -> list[str]:
    """What the login configuration in the Meta dashboard has to contain."""
    wanted = ["instagram_basic", "instagram_manage_messages", "instagram_content_publish"]
    return wanted + (["instagram_manage_comments"] if comments_enabled() else [])


def webhook_fields() -> list[str]:
    return ["messages"] + (["comments"] if comments_enabled() else [])


def configured() -> bool:
    return bool(env("META_APP_ID") and env("META_APP_SECRET") and env("META_CONFIG_ID"))


def authorize_url(state: str, redirect: str) -> str:
    return f"{DIALOG_URL}?" + urlencode({
        "client_id": env("META_APP_ID"),
        "config_id": env("META_CONFIG_ID"),
        "redirect_uri": redirect,
        "response_type": "code",
        "state": state,
        "prompt": "login",      # without it a browser already logged in to Facebook never sees the Instagram option
    })


async def exchange_code(code: str, redirect: str) -> dict:
    if not configured():
        raise MetaError("setup", "The Meta app is not set up")
    params = {"client_id": env("META_APP_ID"), "client_secret": env("META_APP_SECRET"), "code": code}
    try:
        data = await call("GET", _url("oauth/access_token"), params=params)
    except MetaError as exc:
        # Meta's Unified Login page shows this call without redirect_uri, while other
        # Facebook Login pages require it. 100 and 191 are its "missing" errors.
        if exc.code not in (100, 191):
            raise
        data = await call("GET", _url("oauth/access_token"), params={**params, "redirect_uri": redirect})
    if not data.get("access_token"):
        raise MetaError("api", "Meta did not return a token")
    return {"access_token": data["access_token"], "expires_at": expiry(data.get("expires_in")), "scopes": []}


async def list_accounts(access_token: str) -> list[dict]:
    accounts, after = [], None
    for _ in range(20):
        params = {"fields": "id,username", "limit": 100, "access_token": access_token}
        page = await call("GET", _url("me/assigned_instagram_accounts"), params={**params, "after": after} if after else params)
        accounts += [{"id": str(a["id"]), "username": a.get("username") or ""} for a in page.get("data") or [] if a.get("id")]
        paging = page.get("paging") or {}
        after = (paging.get("cursors") or {}).get("after") if paging.get("next") else None
        if not after:
            break
    return accounts


async def identity(access_token: str) -> dict:
    me = await call("GET", _url("me"), params={"fields": "client_business_id", "access_token": access_token})
    return {"meta_user_id": str(me.get("id") or ""), "client_business_id": str(me.get("client_business_id") or "")}


async def subscribe_webhooks(access_token: str, ig_user_id: str) -> None:
    await call("POST", _url(f"{ig_user_id}/subscribed_apps"), params={
        "subscribed_fields": ",".join(webhook_fields()), "access_token": access_token})


async def unsubscribe_webhooks(access_token: str, ig_user_id: str) -> None:
    await call("DELETE", _url(f"{ig_user_id}/subscribed_apps"), params={"access_token": access_token})


async def check(account: dict) -> str:
    """These tokens cannot be refreshed, only checked. Runs inside the account's
    workspace. Returns 'ok' | 'expired' | 'revoked' | 'failed'."""
    if account["token_expires_at"] and account["token_expires_at"] <= datetime.now(timezone.utc):
        await instagram_accounts.disconnect("expired")
        return "expired"
    try:
        await call("GET", _url(f"{account['ig_user_id']}/subscribed_apps"), params={"access_token": account["access_token"]})
    except MetaError as exc:
        if exc.kind != "auth":
            return "failed"
        await instagram_accounts.disconnect("revoked")
        return "revoked"
    return "ok"


async def check_all() -> None:
    for account in await instagram_accounts.list_all(LOGIN_TYPE):
        with use_workspace(account["workspace_id"]):
            try:
                outcome = await check(account)
                if outcome in ("expired", "revoked"):
                    log.info("Instagram token of workspace %s: %s", account["workspace_id"], outcome)
                    await activity.record("config", "Instagram is no longer connected. Connect it again.", level="warn")
            except Exception as exc:
                log.warning("Instagram token check failed for workspace %s: %s", account["workspace_id"], type(exc).__name__)
