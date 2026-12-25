"""Conversations with customers: storing what Instagram sends us and reading it back.

Status of a conversation:
  ai         the assistant answers, nothing to do
  needs_you  waits for the owner, `reason` says why
  done       the owner dealt with it"""

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import activity
import content_ai
import instagram_accounts
import orders
import shop_settings
from database import db
from meta_api import MetaError, call, graph_version
from tenancy import current_workspace

log = logging.getLogger(__name__)

WINDOW = timedelta(hours=24)
_PHOTO_LASTS = timedelta(days=2)
AI_WAIT = timedelta(seconds=6)      # messages sent in a row get one answer
SIMULATED = "sim_"                  # Instagram ids are numeric, so this never meets a real customer

OWNER_REASONS = ("complaint", "refund", "payment_proof", "person", "angry", "not_in_data", "low_confidence", "media", "send_failed")

_POST_ID_KEYS = ("ig_post_media_id", "media_id", "reel_video_id", "story_media_id", "id")


def now() -> datetime:
    return datetime.now(timezone.utc)


# ── Receiving ──────────────────────────────────────────────────────────────────

async def ingest(entry: dict) -> None:
    """One webhook entry, already routed to the current shop."""
    account = str(entry.get("id") or "")
    events = [e for e in entry.get("messaging") or [] if isinstance(e, dict)]
    # Apps with Facebook Login for Business can get the same events as changes
    events += [c["value"] for c in entry.get("changes") or []
               if isinstance(c, dict) and c.get("field") == "messages" and isinstance(c.get("value"), dict)]
    for event in events:
        await _ingest_event(account, event)


async def _ingest_event(account: str, event: dict) -> None:
    sender = str((event.get("sender") or {}).get("id") or "")
    recipient = str((event.get("recipient") or {}).get("id") or "")
    message = event.get("message") or {}
    if event.get("message_edit"):
        edit = event["message_edit"]
        await db.execute("UPDATE messages SET text=$1 WHERE workspace_id=:ws AND meta_id=$2 AND status <> 'deleted'",
                         str(edit.get("text") or ""), str(edit.get("mid") or ""))
        return
    if message.get("is_deleted"):
        await db.execute("""UPDATE messages SET text='', attachments='[]', status='deleted'
                            WHERE workspace_id=:ws AND meta_id=$1""", str(message.get("mid") or ""))
        return
    if event.get("postback"):
        message = {"mid": event["postback"].get("mid"), "text": event["postback"].get("title")}
    if not message.get("mid"):
        return      # reactions, read receipts and handoff notices
    sent_at = _event_time(event.get("timestamp"))
    if message.get("is_echo") or (sender == account and recipient != account):
        await _own_message(account, recipient, message, sent_at)
    elif sender:
        await receive(account=account, customer_id=sender, meta_id=str(message["mid"]), text=str(message.get("text") or ""),
                      attachments=_attachments(message), reply_to=_reply_to(message), sent_at=sent_at)


def _event_time(value) -> datetime:
    try:
        return min(datetime.fromtimestamp(int(value) / 1000, timezone.utc), now())
    except (TypeError, ValueError, OverflowError, OSError):
        return now()


def _reply_to(message: dict) -> str:
    return str((message.get("reply_to") or {}).get("mid") or "")


def _attachments(message: dict) -> list[dict]:
    """Every kind Instagram can send, reduced to image | video | audio | file | post | story | unsupported."""
    kinds = {"image": "image", "media": "image", "video": "video", "audio": "audio", "file": "file", "share": "post",
             "ig_post": "post", "ig_reel": "post", "reel": "post", "story_mention": "story", "story": "story", "ig_story": "story"}
    out = []
    for item in message.get("attachments") or []:
        payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
        kind = kinds.get(str(item.get("type") or ""), "unsupported")
        out.append({"type": kind, "url": str(payload.get("url") or ""),
                    "media_id": next((str(payload[k]) for k in _POST_ID_KEYS if payload.get(k)), ""),
                    "title": str(payload.get("title") or "")[:300]})
    story = (message.get("reply_to") or {}).get("story")
    if isinstance(story, dict):
        out.append({"type": "story", "url": str(story.get("url") or ""), "media_id": str(story.get("id") or ""), "title": ""})
    if message.get("is_unsupported") or (not out and not message.get("text")):
        out.append({"type": "unsupported", "url": "", "media_id": "", "title": ""})
    return out


async def _find_product(attachments: list[dict], reply_to: str) -> Optional[int]:
    """The product behind a shared post, a story reply, or an answer to a product we sent."""
    ids = [a["media_id"] for a in attachments if a["media_id"]]
    if ids:
        found = await db.fetchval("""
            SELECT id FROM products WHERE workspace_id=:ws AND (instagram_media_id = ANY($1::text[])
                   OR id IN (SELECT product_id FROM posts WHERE workspace_id=:ws AND media_id = ANY($1::text[])))
            ORDER BY id DESC LIMIT 1""", ids)
        if found:
            return found
    if reply_to:
        return await db.fetchval("SELECT product_id FROM messages WHERE workspace_id=:ws AND meta_id=$1", reply_to)
    return None


async def receive(*, account: str, customer_id: str, meta_id: str, text: str, attachments: list | None = None,
                  reply_to: str = "", sent_at: Optional[datetime] = None, channel: str = "dm", username: str = "",
                  thread_ref: str = "") -> Optional[int]:
    """Stores a customer's message once. Returns the conversation id, or None for a repeat."""
    sent_at, attachments = sent_at or now(), attachments or []
    settings = await shop_settings.load()
    can_answer = channel == "dm" and content_ai.reply_ready(settings)
    product_id = await _find_product(attachments, reply_to)
    lead = not can_answer and _looks_like_order(text, settings)
    ws = current_workspace()
    async with db.transaction() as conn:
        conv = await conn.fetchrow("""
            INSERT INTO conversations (workspace_id, ig_user_id, channel, customer_id, username, thread_ref, last_message_at, last_customer_at)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$7)
            ON CONFLICT (workspace_id, channel, customer_id) DO UPDATE SET
                ig_user_id = EXCLUDED.ig_user_id,
                username = COALESCE(NULLIF(EXCLUDED.username, ''), conversations.username),
                thread_ref = COALESCE(NULLIF(EXCLUDED.thread_ref, ''), conversations.thread_ref)
            RETURNING id, is_lead, ai_paused, username, photo_at, status, reason
        """, ws, account, channel, customer_id, username, thread_ref, sent_at)
        new = await conn.fetchval("""
            INSERT INTO messages (workspace_id, conversation_id, direction, author, text, attachments, meta_id, reply_to, product_id, sent_at)
            VALUES ($1,$2,'in','customer',$3,$4,$5,$6,$7,$8) ON CONFLICT (workspace_id, meta_id) DO NOTHING RETURNING id
        """, ws, conv["id"], text[:4000], json.dumps(attachments), meta_id, reply_to, product_id, sent_at)
        if not new:
            return None
        ask_ai = can_answer and not conv["ai_paused"]
        # A matter only the owner can settle keeps waiting, whatever the customer writes next
        keep = conv["status"] == "needs_you" and conv["reason"] in OWNER_REASONS
        status, reason = ("needs_you", conv["reason"]) if keep else ("ai", "") if ask_ai else \
            ("needs_you", "paused" if can_answer else "no_ai" if channel == "dm" else "comment")
        await conn.execute("""
            UPDATE conversations SET unread = unread + 1, status=$2, reason=$3, is_lead = is_lead OR $4,
                last_message_at = GREATEST(last_message_at, $5), last_customer_at = GREATEST(last_customer_at, $5),
                ai_due_at = CASE WHEN $6 THEN now() + $7::interval ELSE ai_due_at END
            WHERE id=$1
        """, conv["id"], status, reason, lead, sent_at, ask_ai, AI_WAIT)
    if lead and not conv["is_lead"]:
        await activity.record("lead_received", "Possible order in the Inbox", meta={"conversation_id": conv["id"]}, level="warn")
    if channel == "dm" and (not conv["username"] or not conv["photo_at"] or now() - conv["photo_at"] > _PHOTO_LASTS):
        await learn_name(conv["id"], customer_id)
    return conv["id"]


def _looks_like_order(text: str, settings: dict) -> bool:
    words = settings.get("lead_keywords") or []
    return any(str(w).strip().lower() in text.lower() for w in words if str(w).strip())


async def learn_name(conversation_id: int, customer_id: str) -> None:
    if customer_id.startswith(SIMULATED):
        await db.execute("UPDATE conversations SET username=$1 WHERE workspace_id=:ws AND id=$2",
                         customer_id.removeprefix(SIMULATED), conversation_id)
        return
    account = await instagram_accounts.get()
    if not instagram_accounts.usable(account):
        return
    host = "graph.instagram.com" if account["login_type"] == "instagram" else "graph.facebook.com"
    try:
        who = await call("GET", f"https://{host}/{graph_version()}/{customer_id}",
                         params={"fields": "name,username,profile_pic", "access_token": account["access_token"]})
    except MetaError as exc:
        log.info("Customer name not available: %s (code %s)", exc.kind, exc.code)
        return
    await db.execute("UPDATE conversations SET username=$1, name=$2, photo_url=$3, photo_at=now() WHERE workspace_id=:ws AND id=$4",
                     str(who.get("username") or ""), str(who.get("name") or ""), str(who.get("profile_pic") or ""), conversation_id)


async def _own_message(account: str, customer_id: str, message: dict, sent_at: datetime) -> None:
    """An echo: either something Nore just sent, or the owner typing in the Instagram app."""
    meta_id, text, attachments = str(message["mid"]), str(message.get("text") or ""), _attachments(message)
    ws = current_workspace()
    async with db.transaction() as conn:
        if not customer_id or await conn.fetchval("SELECT 1 FROM messages WHERE workspace_id=$1 AND meta_id=$2", ws, meta_id):
            return
        conv_id = await conn.fetchval("""
            INSERT INTO conversations (workspace_id, ig_user_id, customer_id, status, last_message_at) VALUES ($1,$2,$3,'done',$4)
            ON CONFLICT (workspace_id, channel, customer_id) DO UPDATE SET ig_user_id = EXCLUDED.ig_user_id RETURNING id
        """, ws, account, customer_id, sent_at)
        # The echo can arrive before Meta's answer to our own send, or after we gave up waiting for it
        ours = await conn.fetchval("""
            SELECT id FROM messages WHERE workspace_id=$4 AND conversation_id=$1 AND direction='out' AND meta_id IS NULL
                AND (status='sending' OR (status='failed' AND error='unknown'))
                AND regexp_replace(text, '\\s+', ' ', 'g') = regexp_replace($2, '\\s+', ' ', 'g')
                AND (attachments <> '[]') = $3 ORDER BY id LIMIT 1
        """, conv_id, text, bool(attachments), ws)
        if ours:
            await conn.execute("UPDATE messages SET meta_id=$2, status='sent', error='' WHERE id=$1", ours, meta_id)
            return
        await conn.execute("""
            INSERT INTO messages (workspace_id, conversation_id, direction, author, text, attachments, meta_id, status, sent_at)
            VALUES ($1,$2,'out','owner',$3,$4,$5,'sent',$6)
        """, ws, conv_id, text[:4000], json.dumps(attachments), meta_id, sent_at)
        await conn.execute("DELETE FROM messages WHERE workspace_id=$2 AND conversation_id=$1 AND status='draft'", conv_id, ws)
        await conn.execute("""UPDATE conversations SET ai_paused=TRUE, ai_due_at=NULL, status='done', reason='', unread=0,
                              last_message_at = GREATEST(last_message_at, $2) WHERE id=$1""", conv_id, sent_at)


async def bring_in(account: str, customer_id: str, username: str, items: list[dict]) -> Optional[int]:
    """Older messages read from Instagram. They never start an AI answer. Returns the conversation id,
    0 when nothing was new, None when the account is no longer connected."""
    ws, items = current_workspace(), sorted(items, key=lambda m: m["sent_at"])
    linked = [await _find_product(m["attachments"], "") if not m["mine"] else None for m in items]
    async with db.transaction() as conn:
        if not await instagram_accounts.hold(conn, account):
            return None
        conv = await conn.fetchrow("""
            INSERT INTO conversations (workspace_id, ig_user_id, customer_id, username, status, last_message_at) VALUES ($1,$2,$3,$4,'done',$5)
            ON CONFLICT (workspace_id, channel, customer_id) DO UPDATE SET username = COALESCE(NULLIF(conversations.username, ''), EXCLUDED.username)
            RETURNING id, (xmax = 0) AS is_new
        """, ws, account, customer_id, username, items[-1]["sent_at"])
        added = 0
        for m, product_id in zip(items, linked):
            # A live message can carry another id than the same message read later
            added += bool(await conn.fetchval("""
                INSERT INTO messages (workspace_id, conversation_id, direction, author, text, attachments, meta_id, product_id, status, sent_at)
                SELECT $1, $2, $3, $4, $5, $6, $7, $8, $9, $10 WHERE NOT EXISTS (
                    SELECT 1 FROM messages WHERE workspace_id=$1 AND conversation_id=$2 AND direction=$3 AND text=$5
                        AND abs(extract(epoch FROM sent_at - $10)) < 3)
                ON CONFLICT (workspace_id, meta_id) DO NOTHING RETURNING id
            """, ws, conv["id"], "out" if m["mine"] else "in", "owner" if m["mine"] else "customer", m["text"][:4000],
                json.dumps(m["attachments"]), m["meta_id"], product_id, "sent" if m["mine"] else "received", m["sent_at"]))
        if not added:
            return 0
        asked = max((m["sent_at"] for m in items if not m["mine"]), default=None)
        waits = not items[-1]["mine"] and items[-1]["sent_at"] > now() - WINDOW
        await conn.execute("""
            UPDATE conversations SET last_message_at = GREATEST(last_message_at, $2), last_customer_at = GREATEST(last_customer_at, $3),
                status = CASE WHEN $4 THEN 'needs_you' ELSE status END, reason = CASE WHEN $4 THEN 'no_ai' ELSE reason END,
                unread = CASE WHEN $4 THEN 1 ELSE unread END WHERE id=$1
        """, conv["id"], items[-1]["sent_at"], asked, waits and conv["is_new"])
    return conv["id"]


# ── Reading ────────────────────────────────────────────────────────────────────

FILTERS = {
    "needs_you": "AND c.status = 'needs_you'",
    "orders": "AND c.is_lead",
    "all": "",
}


_NEVER = datetime.min.replace(tzinfo=timezone.utc)


def window_closes(conv: dict) -> Optional[datetime]:
    """When Instagram stops accepting normal replies. None for comments, which have no window."""
    if conv["channel"] != "dm":
        return None
    return conv["last_customer_at"] + WINDOW if conv["last_customer_at"] else _NEVER


def window_open(conv: dict) -> bool:
    closes = window_closes(conv)
    return closes is None or closes > now()


def person(conv: dict) -> dict:
    return {"id": conv["id"], "title": conv["username"] or conv["name"] or f"Customer {conv['customer_id'][-4:]}", "photo": bool(conv["photo_url"])}


def _public(conv: dict) -> dict:
    closes = window_closes(conv)
    return {
        **person(conv), "channel": conv["channel"],
        "name": conv["name"], "status": conv["status"], "reason": conv["reason"], "unread": conv["unread"],
        "is_lead": conv["is_lead"], "ai_paused": conv["ai_paused"], "ai_working": conv["ai_due_at"] is not None,
        "last_message_at": conv["last_message_at"].isoformat(),
        "window_open": window_open(conv), "window_closes_at": closes.isoformat() if closes and closes is not _NEVER else None,
    }


async def listing(which: str = "all", limit: int = 100) -> list[dict]:
    rows = await db.fetch(f"""
        SELECT c.*, last.text AS last_text, last.attachments AS last_attachments, last.direction AS last_direction
        FROM conversations c LEFT JOIN LATERAL (
            SELECT text, attachments, direction FROM messages m
            WHERE m.conversation_id = c.id AND m.status <> 'draft' ORDER BY m.sent_at DESC, m.id DESC LIMIT 1) last ON TRUE
        WHERE c.workspace_id=:ws {FILTERS.get(which, '')} ORDER BY c.last_message_at DESC, c.id DESC LIMIT $1
    """, limit)
    out = []
    for r in rows:
        kinds = [a["type"] for a in json.loads(r["last_attachments"] or "[]")]
        out.append({**_public(dict(r)), "preview": (r["last_text"] or "")[:120],
                    "preview_type": "" if r["last_text"] or not kinds else kinds[0], "preview_mine": r["last_direction"] == "out"})
    return out


async def counts() -> dict:
    row = await db.fetchrow("""
        SELECT COUNT(*) FILTER (WHERE status='needs_you') AS needs_you, COUNT(*) FILTER (WHERE is_lead) AS orders,
               COUNT(*) FILTER (WHERE is_lead AND status='needs_you') AS open_orders, COUNT(*) AS all
        FROM conversations WHERE workspace_id=:ws
    """)
    return dict(row)


async def get(conversation_id: int) -> Optional[dict]:
    row = await db.fetchrow("SELECT * FROM conversations WHERE workspace_id=:ws AND id=$1", conversation_id)
    return dict(row) if row else None


async def messages(conversation_id: int, limit: int = 100) -> list[dict]:
    rows = await db.fetch("""
        SELECT * FROM (SELECT * FROM messages WHERE workspace_id=:ws AND conversation_id=$1 ORDER BY sent_at DESC, id DESC LIMIT $2) t
        ORDER BY sent_at, id
    """, conversation_id, limit)
    return [{**dict(r), "attachments": json.loads(r["attachments"])} for r in rows]


async def detail(conversation_id: int) -> Optional[dict]:
    conv = await get(conversation_id)
    if not conv:
        return None
    items = []
    for m in await messages(conversation_id):
        items.append({
            "id": m["id"], "mine": m["direction"] == "out", "author": m["author"], "text": m["text"], "status": m["status"],
            "error": m["error"], "sent_at": m["sent_at"].isoformat(), "product_id": m["product_id"],
            # Instagram's links stay on the server, the browser asks for the picture by number
            "attachments": [{"type": a["type"], "title": a.get("title", ""), "has_image": bool(a.get("url")) and a["type"] != "video"}
                            for a in m["attachments"]],
        })
    products = await _product_names([m["product_id"] for m in items if m["product_id"]])
    for m in items:
        m["product"] = products.get(m.pop("product_id"))
    order = await db.fetchrow("SELECT name, phone, address, product FROM order_cards WHERE workspace_id=:ws AND conversation_id=$1",
                              conversation_id)
    return {**_public(conv), "messages": items, "order": dict(order) if order else None,
            "sold": await orders.of_conversation(conversation_id)}


async def _product_names(ids: list[int]) -> dict:
    rows = await db.fetch("""SELECT id, COALESCE(NULLIF(product_name,''), title_translated, '') AS name, sell_price_eur AS price
                             FROM products WHERE workspace_id=:ws AND id = ANY($1::int[])""", ids) if ids else []
    return {r["id"]: {"id": r["id"], "name": r["name"], "price": r["price"]} for r in rows}


# ── Changing ───────────────────────────────────────────────────────────────────

async def mark_read(conversation_id: int) -> None:
    await db.execute("UPDATE conversations SET unread=0 WHERE workspace_id=:ws AND id=$1 AND unread > 0", conversation_id)


async def set_status(conversation_id: int, status: str, reason: str = "") -> None:
    await db.execute("UPDATE conversations SET status=$2, reason=$3 WHERE workspace_id=:ws AND id=$1", conversation_id, status, reason)


async def set_paused(conversation_id: int, paused: bool) -> None:
    await db.execute("""UPDATE conversations SET ai_paused=$2, ai_due_at=CASE WHEN $2 THEN NULL ELSE ai_due_at END
                        WHERE workspace_id=:ws AND id=$1""", conversation_id, paused)


async def drop_draft(conversation_id: int) -> None:
    await db.execute("DELETE FROM messages WHERE workspace_id=:ws AND conversation_id=$1 AND status='draft'", conversation_id)


async def mark_lead(conversation_id: int) -> None:
    if await db.fetchval("UPDATE conversations SET is_lead=TRUE WHERE workspace_id=:ws AND id=$1 AND NOT is_lead RETURNING id",
                         conversation_id):
        await activity.record("lead_received", "Possible order in the Inbox", meta={"conversation_id": conversation_id}, level="warn")


async def save_order(conversation_id: int, fields: dict) -> None:
    """Fills in what is new. An empty value never wipes something the customer already told us."""
    values = [str(fields.get(k) or "").strip()[:300] for k in ("name", "phone", "address", "product")]
    await db.execute("""
        INSERT INTO order_cards (workspace_id, conversation_id, name, phone, address, product) VALUES (:ws,$1,$2,$3,$4,$5)
        ON CONFLICT (conversation_id) DO UPDATE SET
            name = COALESCE(NULLIF(EXCLUDED.name,''), order_cards.name), phone = COALESCE(NULLIF(EXCLUDED.phone,''), order_cards.phone),
            address = COALESCE(NULLIF(EXCLUDED.address,''), order_cards.address),
            product = COALESCE(NULLIF(EXCLUDED.product,''), order_cards.product), updated_at = now()
    """, conversation_id, *values)


async def replace_order(conversation_id: int, fields: dict) -> None:
    await db.execute("DELETE FROM order_cards WHERE workspace_id=:ws AND conversation_id=$1", conversation_id)
    await save_order(conversation_id, fields)
