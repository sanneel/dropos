"""Deleting what we hold about an Instagram account, and proof that it happened."""

import logging
import secrets
from typing import Optional

import alerts
from database import db

log = logging.getLogger(__name__)

# Children before parents.
_INSTAGRAM_DATA = ("posts", "order_cards", "messages", "conversations", "webhook_events", "inbox_messages", "comment_reply_log", "instagram_pending", "instagram_accounts")


async def erase_instagram_data(workspace_id: int) -> None:
    """The connection, its token and every message that came through it."""
    async with db.transaction() as conn:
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
