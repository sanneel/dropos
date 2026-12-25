"""Deleting what we hold about an Instagram account, and proof that it happened."""

import asyncio
import logging
import secrets
from typing import Optional

import alerts
from config import platform
from database import db

log = logging.getLogger(__name__)

# Children before parents.
_INSTAGRAM_DATA = ("posts", "order_cards", "messages", "conversations", "webhook_events", "inbox_messages", "comment_reply_log", "instagram_pending", "instagram_accounts")


def retention_days() -> int:
    """0 keeps conversations until the shop or Meta asks for deletion."""
    return platform.number("MESSAGE_RETENTION_DAYS", 0)


async def forget_old_messages() -> int:
    days = retention_days()
    if not days:
        return 0
    async with db.transaction() as conn:
        gone = await conn.fetch("DELETE FROM conversations WHERE last_message_at < now() - make_interval(days => $1) RETURNING id", days)
        await conn.execute("""UPDATE orders SET name='', phone='', address=''
                              WHERE status IN ('shipped', 'cancelled') AND updated_at < now() - make_interval(days => $1)""", days)
        # The table the single shop version used. Its rows live on in conversations.
        await conn.execute("DELETE FROM inbox_messages WHERE NULLIF(received_at,'')::timestamptz < now() - make_interval(days => $1)", days)
    if gone:
        log.info("Deleted %d conversations older than %d days", len(gone), days)
    return len(gone)


async def retention_loop() -> None:
    while True:
        try:
            await forget_old_messages()
        except Exception as exc:
            log.error("Old conversations were not deleted: %s", type(exc).__name__)
        await asyncio.sleep(6 * 3600)


async def erase_instagram_data(workspace_id: int) -> None:
    """The connection, its token and every message that came through it."""
    async with db.transaction() as conn:
        await conn.execute("UPDATE orders SET name='', phone='', address='' WHERE workspace_id=$1", workspace_id)
        for table in _INSTAGRAM_DATA:
            await conn.execute(f"DELETE FROM {table} WHERE workspace_id=$1", workspace_id)
        await conn.execute("UPDATE products SET instagram_media_id='', instagram_url='' WHERE workspace_id=$1", workspace_id)
        # Older versions wrote the first words of a message into these entries
        await conn.execute("DELETE FROM activity_log WHERE workspace_id=$1 AND kind IN ('lead_received', 'reply_sent')", workspace_id)


async def handle_deletion_request(workspace_id: Optional[int]) -> str:
    """Runs Meta's request at once and returns its confirmation code."""
    code = secrets.token_hex(12)
    if workspace_id:
        await erase_instagram_data(workspace_id)
        log.info("Instagram data of workspace %s deleted on Meta's request", workspace_id)
    await db.system_execute("""INSERT INTO deletion_requests (code, status, finished_at)
        VALUES ($1, $2, CASE WHEN $2='done' THEN now() END)""", code, "done" if workspace_id else "manual")
    if not workspace_id:
        await alerts.notify_platform_owner(
            f"Meta sent a data deletion request that matches no connected account. Handle it by hand. Code: {code}")
    return code


async def deletion_status(code: str) -> Optional[dict]:
    row = await db.system_fetchrow("SELECT status, requested_at, finished_at FROM deletion_requests WHERE code=$1", code)
    return dict(row) if row else None
