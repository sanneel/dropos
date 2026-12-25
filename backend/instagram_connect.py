"""The Connect button, whichever way of logging in this installation uses."""

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import activity
import crypto
import instagram_accounts
import instagram_oauth
import meta_unified
from config.platform import env, login_mode
from database import db
from meta_api import MetaError

log = logging.getLogger(__name__)

CALLBACK_PATH = "/api/instagram/oauth/callback"
_PROVIDERS = {"unified": meta_unified, "instagram": instagram_oauth}
_CHECK_EVERY = 6 * 3600


def provider(login_type: str | None = None):
    return _PROVIDERS[login_type or login_mode()]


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
    await db.execute("DELETE FROM instagram_pending WHERE workspace_id=:ws")
    await activity.record("config", f"Instagram connected as @{account['username']}")
    try:
        await source.subscribe_webhooks(grant["access_token"], account["id"])
    except MetaError as exc:
        # Posting works without it, incoming messages do not.
        log.warning("Webhook subscription failed: %s (code %s)", exc.kind, exc.code)
        await activity.record("config", "Instagram is connected, but messages could not be switched on. "
                              "Disconnect and connect again.", level="error")
    await instagram_accounts.queue_sync(account["id"])


async def hold_for_choice(grant: dict, accounts: list[dict]) -> None:
    """The owner shared several accounts. The token waits, encrypted, until they pick one."""
    expires = grant.get("expires_at")
    secret = crypto.encrypt(json.dumps({**grant, "expires_at": expires.isoformat() if expires else None}))
    await db.execute("""INSERT INTO instagram_pending (workspace_id, grant_encrypted, accounts, expires_at) VALUES (:ws,$1,$2,$3)
        ON CONFLICT (workspace_id) DO UPDATE SET grant_encrypted=EXCLUDED.grant_encrypted, accounts=EXCLUDED.accounts,
            expires_at=EXCLUDED.expires_at""", secret, json.dumps(accounts), datetime.now(timezone.utc) + timedelta(minutes=30))


async def choices() -> list[dict]:
    accounts = await db.fetchval("SELECT accounts FROM instagram_pending WHERE workspace_id=:ws AND expires_at > now()")
    return json.loads(accounts) if accounts else []


async def choose(ig_user_id: str) -> Optional[dict]:
    account = next((a for a in await choices() if a["id"] == ig_user_id), None)
    if not account:
        return None
    secret = await db.fetchval("SELECT grant_encrypted FROM instagram_pending WHERE workspace_id=:ws")
    grant = json.loads(crypto.decrypt(secret))
    if grant["expires_at"]:
        grant["expires_at"] = datetime.fromisoformat(grant["expires_at"])
    await finish(grant, account)
    return account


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
        "choose": await choices(),
        "connected": connected,
        "username": account["username"] if connected else "",
        "expires_at": account["token_expires_at"].isoformat() if connected and account["token_expires_at"] else None,
        "needs_reconnect": bool(account) and not connected and account["status"] != "disconnected",
        "missing_permissions": [s for s in wanted if granted and s not in granted],
    }


async def check_accounts() -> None:
    for source in _PROVIDERS.values():
        await source.check_all()


async def check_loop() -> None:
    while True:
        try:
            await check_accounts()
            await db.system_execute("DELETE FROM instagram_pending WHERE expires_at < now()")
        except Exception as exc:
            log.warning("Instagram token check failed: %s", type(exc).__name__)
        await asyncio.sleep(_CHECK_EVERY)


def public_base_url() -> str:
    base = (env("PUBLIC_BASE_URL") or env("APP_URL") or env("RAILWAY_PUBLIC_DOMAIN")).rstrip("/")
    return base if not base or base.startswith(("http://", "https://")) else f"https://{base}"
