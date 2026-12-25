"""The Connect button, whichever way of logging in this installation uses."""

import logging

import activity
import instagram_accounts
import instagram_oauth
from config.platform import env, login_mode
from meta_api import MetaError

log = logging.getLogger(__name__)

CALLBACK_PATH = "/api/instagram/oauth/callback"
_PROVIDERS = {"instagram": instagram_oauth}


def provider(login_type: str | None = None):
    return _PROVIDERS.get(login_type or login_mode(), instagram_oauth)


def redirect_uri(base_url: str) -> str:
    return f"{str(base_url).rstrip('/')}{CALLBACK_PATH}"


async def finish(grant: dict, account: dict) -> None:
    """Stores the account and turns on message notifications."""
    source = provider()
    identity = await source.identity(grant["access_token"])
    await instagram_accounts.connect(
        ig_user_id=account["id"], username=account["username"], scoped_id=account.get("scoped_id") or "",
        token=grant["access_token"], login_type=source.LOGIN_TYPE, expires_at=grant.get("expires_at"),
        scopes=grant.get("scopes") or [], **identity)
    await activity.record("config", f"Instagram connected as @{account['username']}")
    try:
        await source.subscribe_webhooks(grant["access_token"], account["id"])
    except MetaError as exc:
        # Posting works without it, incoming messages do not.
        log.warning("Webhook subscription failed: %s (code %s)", exc.kind, exc.code)
        await activity.record("config", "Instagram is connected, but messages could not be switched on. "
                              "Disconnect and connect again.", level="error")


async def stop_notifications() -> None:
    account = await instagram_accounts.get()
    if not account or not account["access_token"] or account["login_type"] not in _PROVIDERS:
        return
    try:
        await provider(account["login_type"]).unsubscribe_webhooks(account["access_token"], account["ig_user_id"])
    except MetaError as exc:
        log.info("Could not unsubscribe from Instagram notifications: %s", exc.kind)


async def disconnect() -> None:
    await stop_notifications()
    await instagram_accounts.disconnect()
    await activity.record("config", "Instagram disconnected")


async def status() -> dict:
    account = await instagram_accounts.get()
    connected = instagram_accounts.usable(account)
    wanted = provider(account["login_type"]).scopes() if connected and account["login_type"] in _PROVIDERS else []
    granted = account["scopes"] if connected else []
    return {
        "ready": provider().configured(),
        "connected": connected,
        "username": account["username"] if connected else "",
        "expires_at": account["token_expires_at"].isoformat() if connected and account["token_expires_at"] else None,
        "needs_reconnect": bool(account) and not connected and account["status"] != "disconnected",
        "missing_permissions": [s for s in wanted if granted and s not in granted],
    }


def public_base_url() -> str:
    base = (env("PUBLIC_BASE_URL") or env("APP_URL") or env("RAILWAY_PUBLIC_DOMAIN")).rstrip("/")
    return base if not base or base.startswith(("http://", "https://")) else f"https://{base}"
