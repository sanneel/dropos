"""Sending: text and product photos into a conversation, and what came of it."""

import json
import logging
import uuid
from typing import Optional

import asyncpg

import activity
import conversations
import instagram
import instagram_accounts
import shop_settings
from config.platform import is_production
from database import db
from meta_api import MetaError, call

log = logging.getLogger(__name__)

_MAX_BYTES = 1000       # Instagram's limit for one text message. Georgian letters take three bytes each.


class SendError(Exception):
    """code: window_closed | not_connected | messages_off | reconnect | no_photo | unknown | refused"""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def split_text(text: str, limit: int = _MAX_BYTES) -> list[str]:
    """Cuts at a line, a sentence or a word, never inside a letter."""
    parts, rest = [], text.strip()
    while len(rest.encode()) > limit:
        head = rest.encode()[:limit].decode(errors="ignore")
        cut = max(head.rfind("\n"), *(head.rfind(mark) + 1 for mark in (". ", "! ", "? ")))
        if cut < len(head) // 3:
            cut = head.rfind(" ") if head.rfind(" ") > 0 else len(head)
        parts.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    return [p for p in (*parts, rest) if p]


async def send_text(conv: dict, text: str, author: str) -> None:
    for part in split_text(text):
        await _send(conv, author, text=part)


async def send_product(conv: dict, product: dict, author: str) -> None:
    """The photo first, then name, price and the short text."""
    settings = await shop_settings.load()
    photo = next((u for u in (instagram._publishable_image_url(i, settings) for i in product.get("images") or []) if u), "")
    if photo:
        await _send(conv, author, image=photo, product_id=product["id"])
    await _send(conv, author, text=split_text(product_text(product))[0], product_id=product["id"])


def product_text(product: dict) -> str:
    name = product.get("product_name") or product.get("title_translated") or ""
    short = (product.get("description") or "").strip()
    if len(short) > 200:
        short = short[:200].rsplit(" ", 1)[0].rstrip(",.") + "…"
    return "\n".join(line for line in (f"{name}, {price_text(product.get('sell_price_eur'))}", short) if line)


def price_text(value) -> str:
    return f"{float(value or 0):.2f}".removesuffix(".00") + " ₾"


async def _send(conv: dict, author: str, text: str = "", image: str = "", product_id: Optional[int] = None) -> None:
    if not conversations.window_open(conv):
        raise SendError("window_closed")
    attachments = [{"type": "image", "url": image, "media_id": "", "title": ""}] if image else []
    message_id = await db.fetchval("""
        INSERT INTO messages (workspace_id, conversation_id, direction, author, text, attachments, product_id, status)
        VALUES (:ws,$1,'out',$2,$3,$4,$5,'sending') RETURNING id
    """, conv["id"], author, text, json.dumps(attachments), product_id)
    try:
        meta_id = await _deliver(conv, text, image)
    except SendError as exc:
        await db.execute("UPDATE messages SET status='failed', error=$2 WHERE workspace_id=:ws AND id=$1 AND status='sending'",
                         message_id, exc.code)
        await conversations.set_status(conv["id"], "needs_you", "send_failed")
        raise
    try:
        await db.execute("UPDATE messages SET status='sent', error='', meta_id=$2 WHERE workspace_id=:ws AND id=$1", message_id, meta_id)
    except asyncpg.UniqueViolationError:
        # Its echo was filed as the owner typing in the app. Keep one copy and take the pause back.
        await db.execute("DELETE FROM messages WHERE workspace_id=:ws AND meta_id=$1", meta_id)
        await db.execute("UPDATE messages SET status='sent', meta_id=$2 WHERE workspace_id=:ws AND id=$1", message_id, meta_id)
        await conversations.set_paused(conv["id"], conv["ai_paused"])
    await db.execute("UPDATE conversations SET last_message_at=now() WHERE workspace_id=:ws AND id=$1", conv["id"])


async def _deliver(conv: dict, text: str, image: str) -> Optional[str]:
    if conv["customer_id"].startswith(conversations.SIMULATED):
        if is_production():
            raise SendError("refused")
        return f"{conversations.SIMULATED}{uuid.uuid4().hex}"
    if conv["channel"].startswith("private_"):
        return await _deliver_legacy(conv, text)
    account = await instagram_accounts.get()
    if not instagram_accounts.usable(account):
        raise SendError("not_connected")
    graph = instagram._graph(instagram_accounts.as_settings(account))
    auth = {"Authorization": f"Bearer {account['access_token']}"}
    try:
        if conv["channel"] == "comment":
            comment = await db.fetchval("""SELECT meta_id FROM messages WHERE workspace_id=:ws AND conversation_id=$1
                                           AND direction='in' ORDER BY id DESC LIMIT 1""", conv["id"])
            reply = await call("POST", f"{graph}/{str(comment).removeprefix('c:')}/replies", headers=auth, params={"message": text})
            return f"c:{reply['id']}" if reply.get("id") else None
        content = {"attachments": {"type": "image", "payload": {"url": image}}} if image else {"text": text}
        reply = await call("POST", f"{graph}/{account['ig_user_id']}/messages", headers=auth,
                           json={"recipient": {"id": conv["customer_id"]}, "message": content})
        return str(reply["message_id"]) if reply.get("message_id") else None
    except MetaError as exc:
        log.warning("Message not sent: %s (code %s, subcode %s)", exc.kind, exc.code, exc.subcode)
        if exc.kind == "auth":
            await instagram_accounts.disconnect("revoked")
            await activity.record("config", "Instagram is no longer connected. Connect it again.", level="warn")
            raise SendError("reconnect")
        if exc.kind == "network":
            raise SendError("unknown")
        if exc.subcode == 2534022:
            raise SendError("window_closed")
        raise SendError("messages_off" if exc.code == 200 else "refused")


async def _deliver_legacy(conv: dict, text: str) -> None:
    import instagram_private
    settings = await shop_settings.load()
    if not shop_settings.legacy_allowed():
        raise SendError("not_connected")
    if conv["channel"] == "private_dm":
        ok = await instagram_private.reply_dm(conv["thread_ref"], text, settings)
    else:
        comment = await db.fetchval("""SELECT meta_id FROM messages WHERE workspace_id=:ws AND conversation_id=$1
                                       AND direction='in' ORDER BY id DESC LIMIT 1""", conv["id"])
        ok = await instagram_private.reply_comment(conv["thread_ref"], text, settings, str(comment).removeprefix("pc:"))
    if not ok:
        raise SendError("refused")
    return None


async def give_up_on_stuck() -> None:
    """A restart in the middle of a send leaves it open. We cannot know if it arrived, so the owner looks."""
    rows = await db.system_fetch("""UPDATE messages SET status='failed', error='unknown'
        WHERE status='sending' AND sent_at < now() - interval '5 minutes' RETURNING conversation_id""")
    for row in rows:
        await db.system_execute("UPDATE conversations SET status='needs_you', reason='send_failed' WHERE id=$1", row["conversation_id"])
