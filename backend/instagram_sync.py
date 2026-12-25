"""Brings in what is on Instagram: the profile, chats and posts when a shop connects,
new and edited posts every half hour.

Meta gives the 20 newest messages of a chat and leaves out message requests that
were quiet for 30 days. A second run reads only what came after the first, so a
chat the owner deleted here does not return.

Docs: https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/conversations-api
"""

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import conversations
import cook
import instagram_accounts
import post_products
import privacy
import shop_facts
import shop_settings
from database import db
from meta_api import MetaError, call, graph_version
from services import public_images
from tenancy import use_workspace

log = logging.getLogger(__name__)

CHATS, MESSAGES, POSTS, PHOTOS = 100, 20, 200, 5
_AT_ONCE = 4
POSTS_EVERY = timedelta(minutes=30)
_LIVE = timedelta(minutes=1)      # newer messages come through the webhook, where the AI answers them
_DETAILS = "id,created_time,from,to,message"
_MORE = "attachments,shares{id,url,link,type,name},story,is_unsupported"
_POST = "id,caption,media_type,media_url,thumbnail_url,permalink,timestamp,children{media_type,media_url}"
_running: set = set()


class Gone(Exception):
    """The account was disconnected while we were reading."""


async def state() -> dict:
    row = await db.fetchrow("SELECT status, chats, posts, facts FROM instagram_syncs WHERE workspace_id=:ws")
    counts = await db.fetchrow("""SELECT
        (SELECT COUNT(*) FROM conversations WHERE workspace_id=:ws) AS chats,
        (SELECT COUNT(*) FROM messages WHERE workspace_id=:ws AND status <> 'draft') AS messages,
        (SELECT COUNT(*) FROM posts WHERE workspace_id=:ws AND status='posted') AS posts,
        (SELECT COUNT(*) FROM products WHERE workspace_id=:ws AND stage='LIVE') AS products,
        (SELECT COUNT(*) FROM shop_facts WHERE workspace_id=:ws AND status='on' AND topic <> 'tone') AS facts""")
    photos = await db.fetch("""SELECT p.id, p.images, p.kind, o.sell_price_eur AS price FROM posts p
        LEFT JOIN products o ON o.workspace_id=p.workspace_id AND o.id=p.product_id AND o.stage='LIVE'
        WHERE p.workspace_id=:ws AND p.media_id <> '' AND p.images <> '[]' ORDER BY p.posted_at DESC, p.id DESC LIMIT 24""")
    learned = await db.fetch("SELECT fact FROM shop_facts WHERE workspace_id=:ws AND status='on' AND topic <> 'tone' ORDER BY said_at DESC, id DESC LIMIT 3")
    return {"photos": [{"id": r["id"], "image": db.first_image(r["images"]), "price": r["price"], "out": r["kind"] in ("other", "old")} for r in photos],
            "learned": [r["fact"] for r in learned],
            "status": row["status"] if row else "none", "chats": row["chats"] if row else "none",
            "posts": row["posts"] if row else "none", "facts": row["facts"] if row else "none", "counts": dict(counts)}


# ── Running ────────────────────────────────────────────────────────────────────

async def _claim() -> Optional[int]:
    return await db.system_fetchval("""UPDATE instagram_syncs SET status='running' WHERE workspace_id = (
        SELECT workspace_id FROM instagram_syncs WHERE status='waiting' LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING workspace_id""")


async def _run(workspace_id: int) -> None:
    with use_workspace(workspace_id):
        account = await instagram_accounts.get()
        chats = await db.fetchval("SELECT chats FROM instagram_syncs WHERE workspace_id=:ws")
        await asyncio.gather(_part("posts", _posts, account), *([_part("chats", _chats, account)] if chats == "waiting" else []))
        await _part("facts", _facts, account)
        await db.execute("UPDATE instagram_syncs SET status='done', posts_at=now() WHERE workspace_id=:ws AND status='running'")


async def _part(name: str, work, account: Optional[dict]) -> None:
    outcome = "done"
    try:
        if not instagram_accounts.usable(account):
            raise Gone()
        outcome = await work(account) or "done"
    except Gone:
        outcome = "reconnect"
    except MetaError as exc:
        outcome = {"auth": "reconnect", "network": "network"}.get(exc.kind, "refused")
        log.warning("Reading the %s of workspace %s failed: %s (code %s)", name, db.workspace(), exc.kind, exc.code)
    except Exception as exc:
        outcome = "refused"
        log.error("Reading the %s of workspace %s failed: %s", name, db.workspace(), type(exc).__name__)
    await db.execute({"posts": "UPDATE instagram_syncs SET posts=$1 WHERE workspace_id=:ws AND status='running'",
                      "chats": "UPDATE instagram_syncs SET chats=$1 WHERE workspace_id=:ws AND status='running'",
                      "facts": "UPDATE instagram_syncs SET facts=$1 WHERE workspace_id=:ws AND status='running'"}[name], outcome)


async def run_due() -> None:
    while (workspace_id := await _claim()) is not None:
        await _run(workspace_id)


async def queue_posts() -> None:
    """Every connected shop whose posts were last read a while ago."""
    await db.system_execute("""UPDATE instagram_syncs s SET status='waiting', posts='waiting' FROM instagram_accounts a
        WHERE a.workspace_id = s.workspace_id AND a.ig_user_id = s.ig_user_id AND a.status='connected' AND s.status='done'
          AND (s.posts_at IS NULL OR s.posts_at < now() - $1::interval)""", POSTS_EVERY)


async def run_loop() -> None:
    await db.system_execute("UPDATE instagram_syncs SET status='waiting' WHERE status='running'")
    while True:
        try:
            await queue_posts()
            while len(_running) < _AT_ONCE and (workspace_id := await _claim()) is not None:
                task = asyncio.create_task(_run(workspace_id))
                _running.add(task)
                task.add_done_callback(_running.discard)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Looking for shops to read failed")
        await asyncio.sleep(1.5)


# ── Reading from Meta ──────────────────────────────────────────────────────────

async def _get(account: dict, path: str, **params) -> dict:
    host = "graph.instagram.com" if account["login_type"] == "instagram" else "graph.facebook.com"
    return await call("GET", f"https://{host}/{graph_version()}/{path}", params={**params, "access_token": account["access_token"]})


async def _list(account: dict, path: str, most: int, **params) -> list[dict]:
    found, after = [], None
    while len(found) < most:
        page = await _get(account, path, limit=min(most, 25), **params, **({"after": after} if after else {}))
        found += [row for row in page.get("data") or [] if isinstance(row, dict) and row.get("id")]
        paging = page.get("paging") or {}
        after = (paging.get("cursors") or {}).get("after") if paging.get("next") else None
        if not after or not page.get("data"):
            break
    return found[:most]


async def _each(rows: list[dict], work) -> None:
    """A few at a time. One that fails is left out, unless all of them do."""
    gate = asyncio.Semaphore(_AT_ONCE)
    problems = []

    async def one(row):
        async with gate:
            try:
                await work(row)
            except MetaError as exc:
                if exc.kind == "auth":
                    raise
                problems.append(exc)
    results = await asyncio.gather(*(one(r) for r in rows), return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException):
            raise result
    if rows and len(problems) == len(rows):
        raise problems[0]


def _time(value) -> datetime:
    text = str(value or "")
    try:
        return datetime.fromtimestamp(int(text), timezone.utc) if text.isdigit() else datetime.strptime(text, "%Y-%m-%dT%H:%M:%S%z")
    except (ValueError, OverflowError, OSError):
        return datetime.min.replace(tzinfo=timezone.utc)


# ── Chats ──────────────────────────────────────────────────────────────────────

async def _chats(account: dict) -> None:
    until = datetime.now(timezone.utc) - _LIVE
    since = await db.fetchval("SELECT chats_until FROM instagram_syncs WHERE workspace_id=:ws")
    days = privacy.retention_days()
    if days:
        since = max(filter(None, (since, until - timedelta(days=days))))
    rows = await _list(account, f"{account['ig_user_id']}/conversations", CHATS, platform="instagram", fields="id,updated_time")

    async def one(row):
        messages = await _messages(account, row["id"], since, until)
        if messages:
            await _store_chat(account, messages)
    await _each([r for r in rows if not since or _time(r.get("updated_time")) >= since], one)
    await db.execute("UPDATE instagram_syncs SET chats_until=$1 WHERE workspace_id=:ws", until)


async def _messages(account: dict, chat_id: str, since: Optional[datetime], until: datetime) -> list[dict]:
    try:
        page = await _get(account, chat_id, fields=f"messages.limit({MESSAGES}){{{_DETAILS},{_MORE}}}")
    except MetaError as exc:
        if exc.kind != "api":
            raise
        page = await _get(account, chat_id, fields="messages")
    found = []
    for row in ((page.get("messages") or {}).get("data") or [])[:MESSAGES]:
        if since and _time(row.get("created_time")) < since or _time(row.get("created_time")) >= until:
            continue
        if not row.get("from"):
            try:
                row = await _get(account, row["id"], fields=_DETAILS)
            except MetaError as exc:
                if exc.kind == "auth":
                    raise
                continue        # deleted, or older than Meta lets us read
        found.append(row)
    return found


async def _store_chat(account: dict, rows: list[dict]) -> None:
    ours = {account["ig_user_id"], account["scoped_id"]} - {"", None}

    def is_ours(who: dict) -> bool:
        return str(who.get("id") or "") in ours or bool(account["username"]) and who.get("username") == account["username"]
    customer, messages = {}, []
    for row in rows:
        sender = row.get("from") or {}
        mine = is_ours(sender)
        others = [sender] if not mine else [p for p in ((row.get("to") or {}).get("data") or []) if not is_ours(p)]
        customer = customer or next((p for p in others if p.get("id")), {})
        messages.append({"meta_id": str(row["id"]), "mine": mine, "text": str(row.get("message") or ""),
                         "attachments": _attachments(row), "sent_at": _time(row.get("created_time"))})
    if not customer:
        return
    found = await conversations.bring_in(account["ig_user_id"], str(customer["id"]), str(customer.get("username") or ""), messages)
    if found is None:
        raise Gone()
    if found:
        await conversations.learn_name(found, str(customer["id"]))


def _attachments(row: dict) -> list[dict]:
    def item(kind, url="", media_id="", title=""):
        return {"type": kind, "url": str(url or ""), "media_id": str(media_id or ""), "title": str(title or "")[:300]}

    def rows(value) -> list:
        value = value.get("data", [value]) if isinstance(value, dict) else value
        return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []
    out = []
    for a in rows(row.get("attachments")):
        image, video = a.get("image_data") or {}, a.get("video_data") or {}
        out.append(item("image", image.get("url")) if image else item("video", video.get("url")) if video else item("file", a.get("file_url")))
    out += [item("post", s.get("url") or s.get("link"), s.get("id"), s.get("name")) for s in rows(row.get("shares"))]
    for s in rows(row.get("story")):
        s = next((s[k] for k in ("reply_to", "mention") if isinstance(s.get(k), dict)), s)
        out.append(item("story", s.get("link"), s.get("id")))
    return out or ([] if row.get("message") else [item("unsupported")])


# ── Posts ──────────────────────────────────────────────────────────────────────

async def _posts(account: dict) -> None:
    rows = await _list(account, f"{account['ig_user_id']}/media", POSTS, fields=_POST)
    known = {r["media_id"]: r for r in await db.fetch("SELECT id, media_id, caption, kind, product_id FROM posts WHERE workspace_id=:ws AND media_id <> ''")}
    for row in rows:
        old, caption = known.get(str(row["id"])), str(row.get("caption") or "")
        if old and (old["kind"] or not old["product_id"]) and caption.split() != old["caption"].split():
            await db.execute("UPDATE posts SET caption=$2, kind='edited', learned=FALSE WHERE workspace_id=:ws AND id=$1", old["id"], caption)
    # A post that Nore is publishing at this moment has no media id here yet
    settled = datetime.now(timezone.utc) - timedelta(minutes=2)

    async def one(row):
        album = [c.get("media_url") for c in (row.get("children") or {}).get("data") or [] if c.get("media_type") == "IMAGE"][:PHOTOS]
        images = [i for i in [await _photo(url) for url in album or [row.get("media_url") if row.get("media_type") != "VIDEO" else ""]] if i]
        images = images or [i for i in [await _photo(row.get("thumbnail_url"))] if i]
        caption = str(row.get("caption") or "")
        async with db.transaction() as conn:
            if not await instagram_accounts.hold(conn, account["ig_user_id"]):
                for image in images:
                    cook.drop_photo(image)
                raise Gone()
            await conn.execute("""
                INSERT INTO posts (workspace_id, product_id, title, caption, images, status, scheduled_at, posted_at, url, media_id)
                VALUES ($1, (SELECT id FROM products WHERE workspace_id=$1 AND instagram_media_id=$2 LIMIT 1),
                        $3, $4, $5, 'posted', $6, $6, $7, $2)
            """, db.workspace(), str(row["id"]), post_products.name_in(caption), caption, json.dumps(images), _time(row.get("timestamp")),
                str(row.get("permalink") or ""))
    await _each([r for r in rows if str(r["id"]) not in known and _time(r.get("timestamp")) < settled], one)
    await post_products.sort_new()


async def _photo(url) -> str:
    """Instagram's own links stop working after a while, so the shop keeps a copy."""
    if not url:
        return ""
    try:
        data, _ = await public_images.fetch(str(url))
        return await cook.store_photo(data)
    except Exception as exc:
        log.info("A post's photo did not load: %s", type(exc).__name__)
        return ""


# ── The profile, and what can be learned from everything ───────────────────────

async def _facts(account: dict) -> str:
    try:
        row = await _get(account, account["ig_user_id"], fields="name,biography,website")
    except MetaError as exc:
        if exc.kind == "auth":
            raise
        row = {}
    profile = "\n".join(str(row[k]) for k in ("name", "biography", "website") if row.get(k))
    return await shop_facts.learn(account["ig_user_id"], profile, await shop_settings.load())
