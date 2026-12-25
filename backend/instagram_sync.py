"""Brings in what is already on Instagram when a shop connects: recent chats and posts.

Meta gives the 20 newest messages of a chat and leaves out message requests that
were quiet for 30 days. A second run reads only what came after the first, so a
chat the owner deleted here does not return.

Docs: https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/conversations-api
"""

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

import conversations
import cook
import instagram_accounts
import link_import
import privacy
from database import db
from meta_api import MetaError, call, graph_version
from services import public_images
from tenancy import use_workspace

log = logging.getLogger(__name__)

CHATS, MESSAGES, POSTS = 60, 20, 60
_AT_ONCE = 4
_DETAILS = "id,created_time,from,to,message"
_MORE = "attachments,shares{id,url,link,type,name},story,is_unsupported"
_POST = "id,caption,media_type,media_url,thumbnail_url,permalink,timestamp"
_running: set = set()


class Gone(Exception):
    """The account was disconnected while we were reading."""


async def state() -> dict:
    row = await db.fetchrow("SELECT status, chats, posts FROM instagram_syncs WHERE workspace_id=:ws")
    counts = await db.fetchrow("""SELECT
        (SELECT COUNT(*) FROM conversations WHERE workspace_id=:ws) AS chats,
        (SELECT COUNT(*) FROM messages WHERE workspace_id=:ws AND status <> 'draft') AS messages,
        (SELECT COUNT(*) FROM posts WHERE workspace_id=:ws AND status='posted') AS posts,
        (SELECT COUNT(*) FROM products WHERE workspace_id=:ws AND stage='LIVE') AS products""")
    return {"status": row["status"] if row else "none", "chats": row["chats"] if row else "none",
            "posts": row["posts"] if row else "none", "counts": dict(counts)}


# ── Running ────────────────────────────────────────────────────────────────────

async def _claim() -> Optional[int]:
    return await db.system_fetchval("""UPDATE instagram_syncs SET status='running' WHERE workspace_id = (
        SELECT workspace_id FROM instagram_syncs WHERE status='waiting' LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING workspace_id""")


async def _run(workspace_id: int) -> None:
    with use_workspace(workspace_id):
        account = await instagram_accounts.get()
        await asyncio.gather(_part("posts", _posts, account), _part("chats", _chats, account))
        await db.execute("UPDATE instagram_syncs SET status='done' WHERE workspace_id=:ws AND status='running'")


async def _part(name: str, work, account: Optional[dict]) -> None:
    outcome = "done"
    try:
        if not instagram_accounts.usable(account):
            raise Gone()
        await work(account)
    except Gone:
        outcome = "reconnect"
    except MetaError as exc:
        outcome = {"auth": "reconnect", "network": "network"}.get(exc.kind, "refused")
        log.warning("Reading the %s of workspace %s failed: %s (code %s)", name, db.workspace(), exc.kind, exc.code)
    except Exception as exc:
        outcome = "refused"
        log.error("Reading the %s of workspace %s failed: %s", name, db.workspace(), type(exc).__name__)
    await db.execute({"posts": "UPDATE instagram_syncs SET posts=$1 WHERE workspace_id=:ws AND status='running'",
                      "chats": "UPDATE instagram_syncs SET chats=$1 WHERE workspace_id=:ws AND status='running'"}[name], outcome)


async def run_due() -> None:
    while (workspace_id := await _claim()) is not None:
        await _run(workspace_id)


async def run_loop() -> None:
    await db.system_execute("UPDATE instagram_syncs SET status='waiting' WHERE status='running'")
    while True:
        try:
            while len(_running) < _AT_ONCE and (workspace_id := await _claim()) is not None:
                task = asyncio.create_task(_run(workspace_id))
                _running.add(task)
                task.add_done_callback(_running.discard)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Looking for shops to read failed")
        await asyncio.sleep(1)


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
    started = datetime.now(timezone.utc)
    since = await db.fetchval("SELECT chats_until FROM instagram_syncs WHERE workspace_id=:ws")
    days = privacy.retention_days()
    if days:
        since = max(filter(None, (since, started - timedelta(days=days))))
    rows = await _list(account, f"{account['ig_user_id']}/conversations", CHATS, platform="instagram", fields="id,updated_time")

    async def one(row):
        messages = await _messages(account, row["id"], since)
        if messages:
            await _store_chat(account, messages)
    await _each([r for r in rows if not since or _time(r.get("updated_time")) >= since], one)
    await db.execute("UPDATE instagram_syncs SET chats_until=$1 WHERE workspace_id=:ws", started)


async def _messages(account: dict, chat_id: str, since: Optional[datetime]) -> list[dict]:
    try:
        page = await _get(account, chat_id, fields=f"messages.limit({MESSAGES}){{{_DETAILS},{_MORE}}}")
    except MetaError as exc:
        if exc.kind != "api":
            raise
        page = await _get(account, chat_id, fields="messages")
    found = []
    for row in ((page.get("messages") or {}).get("data") or [])[:MESSAGES]:
        if since and _time(row.get("created_time")) < since:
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


# ── Posts and the products in them ─────────────────────────────────────────────

async def _posts(account: dict) -> None:
    rows = await _list(account, f"{account['ig_user_id']}/media", POSTS, fields=_POST)
    known = {r["media_id"] for r in await db.fetch("SELECT media_id FROM posts WHERE workspace_id=:ws AND media_id <> ''")}
    # A post that Nore is publishing at this moment has no media id here yet
    settled = datetime.now(timezone.utc) - timedelta(minutes=2)

    async def one(row):
        image = await _photo(row.get("media_url") if row.get("media_type") != "VIDEO" else "") or await _photo(row.get("thumbnail_url"))
        caption = str(row.get("caption") or "")
        async with db.transaction() as conn:
            if not await instagram_accounts.hold(conn, account["ig_user_id"]):
                cook.drop_photo(image)
                raise Gone()
            await conn.execute("""
                INSERT INTO posts (workspace_id, product_id, title, caption, images, status, scheduled_at, posted_at, url, media_id)
                VALUES ($1, (SELECT id FROM products WHERE workspace_id=$1 AND instagram_media_id=$2 LIMIT 1),
                        $3, $4, $5, 'posted', $6, $6, $7, $2)
            """, db.workspace(), str(row["id"]), name_in(caption), caption, json.dumps([image] if image else []), _time(row.get("timestamp")),
                str(row.get("permalink") or ""))
    await _each([r for r in rows if str(r["id"]) not in known and _time(r.get("timestamp")) < settled], one)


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


_AMOUNT = r"\d{1,3}(?:[ ,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
_PRICE = re.compile(rf"(?<![\d.,])({_AMOUNT})\s*(?:₾|ლარ\w*|ლ(?!\w)|gel\b|lari\b)|(?:₾|\bgel)\s*({_AMOUNT})", re.I)


def price_in(caption: str) -> Optional[float]:
    """Only when the text names a single amount. Two could be an old price or the delivery."""
    found = {link_import.parse_number(m.group(1) or m.group(2), "GEL") for m in _PRICE.finditer(caption or "")}
    price = found.pop() if len(found) == 1 else None
    return price if price and 0 < price < 100_000 else None


def name_in(caption: str) -> str:
    for line in (caption or "").splitlines():
        line = re.sub(r"[#@]\S+", "", line)
        price = _PRICE.search(line)
        line = line[:price.start()] if price else line
        line = re.sub(r"[^\w\s.,'\"„“”&()%/+-]", "", line)
        line = re.sub(r"\s+", " ", re.split(r"[.!?,:]\s", line)[0]).strip(" .,-:/")
        if re.search(r"[^\W\d_]{2}", line) and line.lower() not in ("ფასი", "price", "цена"):
            return line if len(line) <= 60 else line[:60].rsplit(" ", 1)[0]
    return ""


async def without_product() -> list[dict]:
    rows = await db.fetch("""SELECT id, title, caption, images, url FROM posts WHERE workspace_id=:ws AND status='posted'
        AND media_id <> '' AND product_id IS NULL ORDER BY posted_at DESC, id DESC LIMIT $1""", POSTS)
    return [{"id": r["id"], "name": r["title"], "price": price_in(r["caption"]), "image": db.first_image(r["images"]), "url": r["url"]} for r in rows]


async def make_product(post_id: int, name: str, price: float) -> bool:
    """The owner confirmed the name and the price. Returns False when it is a product already."""
    post = await db.fetchrow("""SELECT caption, images, url, media_id FROM posts WHERE workspace_id=:ws AND id=$1 AND status='posted'
                                AND media_id <> '' AND product_id IS NULL""", post_id)
    if not post:
        return False
    about = re.sub(r"\s*#\S+", "", post["caption"]).strip()[:2000]
    image = db.first_image(post["images"])
    product_id = await cook.add_own(name, price, about, True, [image] if image else [])
    if not await db.fetchval("""UPDATE posts SET product_id=$2, title=$3 WHERE workspace_id=:ws AND id=$1 AND product_id IS NULL
                                RETURNING id""", post_id, product_id, name):
        await db.execute("DELETE FROM products WHERE workspace_id=:ws AND id=$1", product_id)
        return False
    await db.update_product_fields(product_id, {"instagram_url": post["url"], "instagram_media_id": post["media_id"]})
    await db.execute("""UPDATE messages SET product_id=$1 WHERE workspace_id=:ws AND product_id IS NULL AND direction='in'
                        AND attachments LIKE '%' || $2 || '%'""", product_id, f'"media_id": "{post["media_id"]}"')
    return True
