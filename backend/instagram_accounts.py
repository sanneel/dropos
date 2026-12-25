"""The Instagram account a shop connected. Tokens are encrypted at rest."""

import json
from datetime import datetime, timezone
from typing import Optional

from config.platform import legacy_instagram
import crypto
from database import db


class AccountTaken(Exception):
    """This Instagram account is already connected to another shop."""


def _row(row) -> Optional[dict]:
    if not row:
        return None
    account = dict(row)
    account["access_token"] = crypto.decrypt(account.pop("token_encrypted") or "")
    account["scopes"] = json.loads(account.get("scopes") or "[]")
    return account


async def get() -> Optional[dict]:
    return _row(await db.fetchrow("SELECT * FROM instagram_accounts WHERE workspace_id=:ws ORDER BY id LIMIT 1"))


async def find_workspace(ig_user_id: str) -> Optional[int]:
    """Routes a webhook to the shop that owns the receiving account."""
    if not ig_user_id:
        return None
    return await db.system_fetchval(
        "SELECT workspace_id FROM instagram_accounts WHERE ig_user_id=$1", str(ig_user_id))


async def list_all(login_type: str) -> list[dict]:
    rows = await db.system_fetch(
        "SELECT * FROM instagram_accounts WHERE login_type=$1 AND status='connected'", login_type)
    return [_row(r) for r in rows]


async def connect(*, ig_user_id: str, username: str, token: str, login_type: str, scoped_id: str = "",
                  expires_at: Optional[datetime] = None, scopes: list | None = None,
                  meta_user_id: str = "", client_business_id: str = "") -> dict:
    """One account per shop: connecting another one replaces it. An account that is
    live in another shop is refused, a disconnected one may move."""
    now = datetime.now(timezone.utc)
    async with db.transaction() as conn:
        ws = db.workspace()
        other = await conn.fetchrow(
            "SELECT workspace_id, status FROM instagram_accounts WHERE ig_user_id=$1 FOR UPDATE", ig_user_id)
        if other and other["workspace_id"] != ws:
            if other["status"] == "connected":
                raise AccountTaken()
            await conn.execute("DELETE FROM instagram_accounts WHERE ig_user_id=$1", ig_user_id)
        await conn.execute(
            "DELETE FROM instagram_accounts WHERE workspace_id=$1 AND ig_user_id<>$2", ws, ig_user_id)
        await conn.execute("""
            INSERT INTO instagram_accounts
                (workspace_id, ig_user_id, scoped_id, username, token_encrypted, token_expires_at, token_refreshed_at,
                 login_type, scopes, meta_user_id, client_business_id, status, connected_at)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,'connected',$7)
            ON CONFLICT (ig_user_id) DO UPDATE SET
                scoped_id=EXCLUDED.scoped_id, username=EXCLUDED.username, token_encrypted=EXCLUDED.token_encrypted,
                token_expires_at=EXCLUDED.token_expires_at, token_refreshed_at=EXCLUDED.token_refreshed_at,
                login_type=EXCLUDED.login_type, scopes=EXCLUDED.scopes, meta_user_id=EXCLUDED.meta_user_id,
                client_business_id=EXCLUDED.client_business_id, status='connected', connected_at=EXCLUDED.connected_at
        """, ws, ig_user_id, scoped_id, username, crypto.encrypt(token), expires_at, now, login_type,
            json.dumps(scopes or []), meta_user_id, client_business_id)
    return await get()


async def queue_sync(ig_user_id: str) -> None:
    """instagram_sync.py picks this up and reads everything."""
    await db.execute("""
        INSERT INTO instagram_syncs (workspace_id, ig_user_id, facts) VALUES (:ws,$1,'waiting')
        ON CONFLICT (workspace_id) DO UPDATE SET ig_user_id=EXCLUDED.ig_user_id, status='waiting', chats='waiting', posts='waiting', facts='waiting',
            chats_until = CASE WHEN instagram_syncs.ig_user_id = EXCLUDED.ig_user_id THEN instagram_syncs.chats_until END
    """, ig_user_id)


async def hold(conn, ig_user_id: str) -> bool:
    """Inside a transaction: the account is connected and cannot be erased before we are done."""
    return bool(await conn.fetchval("""SELECT 1 FROM instagram_accounts WHERE workspace_id=$1 AND ig_user_id=$2
                                       AND status='connected' FOR SHARE""", db.workspace(), ig_user_id))


async def store_token(token: str, expires_at: Optional[datetime]) -> None:
    await db.execute("""UPDATE instagram_accounts SET token_encrypted=$1, token_expires_at=$2, token_refreshed_at=$3
                        WHERE workspace_id=:ws""", crypto.encrypt(token), expires_at, datetime.now(timezone.utc))


async def disconnect(status: str = "disconnected") -> None:
    """The row stays, without its token, so the shop can be told to reconnect."""
    await db.execute("""UPDATE instagram_accounts SET token_encrypted='', token_expires_at=NULL, scopes='[]', status=$1
                        WHERE workspace_id=:ws""", status)


async def forget() -> None:
    await db.execute("DELETE FROM instagram_accounts WHERE workspace_id=:ws")


def usable(account: Optional[dict]) -> bool:
    if not account or account["status"] != "connected" or not account["access_token"]:
        return False
    return account["login_type"] != "pasted" or legacy_instagram()


def as_settings(account: dict) -> dict:
    """The connection in the shape the posting and reply code reads."""
    live = usable(account)
    expires = account.get("token_expires_at")
    refreshed = account.get("token_refreshed_at")
    return {
        "instagram_access_token": account["access_token"] if live else "",
        "instagram_user_id": account["ig_user_id"] if live else "",
        "instagram_scoped_id": account.get("scoped_id") or "",
        "instagram_username": account.get("username") or "",
        "instagram_api_host": "instagram" if account["login_type"] == "instagram" else "facebook",
        "instagram_connected_via": account["login_type"] if live else "",
        "instagram_token_expires_at": expires.isoformat() if live and expires else "",
        "instagram_token_refreshed_at": refreshed.isoformat() if live and refreshed else "",
        "instagram_scopes": account["scopes"] if live else [],
        "instagram_needs_reconnect": not live and account["status"] != "disconnected",
    }
