"""The numbers on the first page. Days follow the shop's own clock."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import cook
import conversations
import orders
import shop_facts
import shop_settings
from database import db


def _zone(settings: dict) -> ZoneInfo:
    try:
        return ZoneInfo(settings.get("post_timezone") or "Asia/Tbilisi")
    except (KeyError, ValueError):
        return ZoneInfo("Asia/Tbilisi")


async def load() -> dict:
    settings = await shop_settings.load()
    zone = _zone(settings)
    today = datetime.now(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    return {
        "last_day": await _last_day(),
        "waiting": await _waiting(),
        "sales": await _sales(today.date(), str(zone)),
        "orders": await orders.listing(limit=3),
        "posts": await _posts(today),
        "today": await _today(today),
        "to_confirm": await _to_confirm(),
        "saved": next(iter(await cook.listing(cook.SAVED, limit=1)), None),
        "facts_to_check": len((await shop_facts.view(settings))["ask"]),
    }


async def _last_day() -> dict:
    sold = await db.fetchrow("""SELECT COALESCE(SUM(total), 0) AS sales, COUNT(*) AS orders FROM orders
                                WHERE workspace_id=:ws AND status <> 'cancelled' AND created_at > now() - interval '24 hours'""")
    return {"sales": float(sold["sales"]), "orders": sold["orders"],
            "to_pack": await db.fetchval("SELECT COUNT(*) FROM orders WHERE workspace_id=:ws AND status='to_pack'"),
            "answered": await db.fetchval("""SELECT COUNT(*) FROM messages WHERE workspace_id=:ws AND direction='out' AND status='sent'
                                             AND sent_at > now() - interval '24 hours'""")}


async def _waiting() -> list[dict]:
    """Newest first, chats Instagram no longer lets us answer last."""
    rows = await db.fetch("""
        SELECT c.*, last.text AS last_text, last.kind FROM conversations c LEFT JOIN LATERAL (
            SELECT text, attachments::jsonb->0->>'type' AS kind FROM messages m
            WHERE m.conversation_id = c.id AND m.direction='in' ORDER BY m.sent_at DESC, m.id DESC LIMIT 1) last ON TRUE
        WHERE c.workspace_id=:ws AND c.status='needs_you'
        ORDER BY (c.channel = 'dm' AND c.last_customer_at > now() - interval '24 hours') DESC NULLS LAST, c.last_message_at DESC LIMIT 3
    """)
    return [{**conversations.person(dict(r)), "text": (r["last_text"] or "")[:160], "kind": r["kind"] or "",
             "since": (r["last_customer_at"] or r["last_message_at"]).isoformat()} for r in rows]


async def _sales(today, zone: str) -> dict:
    """The last seven full days next to the seven before them."""
    rows = await db.fetch("""SELECT (created_at AT TIME ZONE $1)::date AS day, SUM(total) AS total FROM orders
                             WHERE workspace_id=:ws AND status <> 'cancelled' AND created_at > now() - interval '16 days' GROUP BY 1""", zone)
    by_day = {r["day"]: float(r["total"]) for r in rows}
    days = [{"day": (day := today - timedelta(days=n)).isoformat(), "total": by_day.get(day, 0),
             "before": by_day.get(day - timedelta(days=7), 0)} for n in range(7, 0, -1)]
    return {"days": days, "total": round(sum(d["total"] for d in days), 2), "before": round(sum(d["before"] for d in days), 2)}


async def _posts(today: datetime) -> list[dict]:
    rows = await db.fetch("""
        SELECT id, title, images, status, url, COALESCE(posted_at, scheduled_at) AS at FROM posts
        WHERE workspace_id=:ws AND status <> 'failed' AND COALESCE(posted_at, scheduled_at) >= $1 AND COALESCE(posted_at, scheduled_at) < $2
        ORDER BY at LIMIT 2
    """, today, today + timedelta(days=1))
    return [{"id": r["id"], "title": r["title"], "image": db.first_image(r["images"]), "status": r["status"],
             "url": r["url"], "at": r["at"].isoformat()} for r in rows]


async def _today(today: datetime) -> dict:
    return {"answered": await db.fetchval("""SELECT COUNT(*) FROM messages WHERE workspace_id=:ws AND author='ai' AND status='sent'
                                             AND sent_at >= $1""", today),
            "orders": await db.fetchval("SELECT COUNT(*) FROM activity_log WHERE workspace_id=:ws AND kind='lead_received' AND ts >= $1",
                                        today.astimezone(timezone.utc).isoformat()),
            "scheduled": await db.fetchval("SELECT COUNT(*) FROM posts WHERE workspace_id=:ws AND status='scheduled'")}


async def _to_confirm() -> list[dict]:
    rows = await db.fetch("""
        SELECT c.*, o.product, o.name AS buyer, p.images_json FROM conversations c
        LEFT JOIN order_cards o ON o.conversation_id = c.id AND o.workspace_id = c.workspace_id
        LEFT JOIN LATERAL (SELECT images_json FROM products WHERE workspace_id = c.workspace_id AND o.product <> ''
                           AND product_name = split_part(o.product, ',', 1) ORDER BY id DESC LIMIT 1) p ON TRUE
        WHERE c.workspace_id=:ws AND c.is_lead ORDER BY c.last_message_at DESC LIMIT 3
    """)
    return [{**conversations.person(dict(r)), "product": r["product"] or "",
             "image": db.first_image(r["images_json"])} for r in rows]
