"""Posts to Instagram: now or at a chosen time. Every post is a row, so a restart loses none."""

import asyncio
import json
import logging
from datetime import datetime
from typing import Optional

import activity
import instagram
import instagram_accounts
import shop_settings
from config.platform import is_production
from database import db
from models import ProductStage
from tenancy import use_workspace

log = logging.getLogger(__name__)

_AT_ONCE = 4
_running: set = set()


class NotConnected(Exception):
    pass


def _row(row) -> dict:
    post = dict(row)
    post["images"] = json.loads(post["images"] or "[]")
    return post


async def can_post(settings: dict) -> bool:
    """Without a connection posts are only simulated, which production never does."""
    return instagram.backend_mode(settings) != "none" or not is_production()


async def create(product: dict, caption: str, images: list[str], when: Optional[datetime] = None) -> dict:
    if not await can_post(await shop_settings.load()):
        raise NotConnected()
    row = await db.fetchrow("""
        INSERT INTO posts (workspace_id, product_id, title, caption, images, scheduled_at)
        VALUES (:ws,$1,$2,$3,$4,COALESCE($5, now())) RETURNING *
    """, product["id"], product.get("product_name") or product.get("title_translated") or "", caption, json.dumps(images), when)
    return _row(row)


async def listing(limit: int = 200) -> list[dict]:
    rows = await db.fetch("""SELECT * FROM posts WHERE workspace_id=:ws
                             ORDER BY COALESCE(posted_at, scheduled_at) DESC, id DESC LIMIT $1""", limit)
    return [_row(r) for r in rows]


async def get(post_id: int) -> Optional[dict]:
    row = await db.fetchrow("SELECT * FROM posts WHERE workspace_id=:ws AND id=$1", post_id)
    return _row(row) if row else None


async def post_now(post_id: int) -> bool:
    """For a scheduled post that should not wait, or one that failed."""
    return bool(await db.fetchval("""UPDATE posts SET status='scheduled', scheduled_at=now(), error='', detail=''
        WHERE workspace_id=:ws AND id=$1 AND status IN ('scheduled', 'failed') RETURNING id""", post_id))


async def cancel(post_id: int) -> bool:
    return bool(await db.fetchval(
        "DELETE FROM posts WHERE workspace_id=:ws AND id=$1 AND status IN ('scheduled', 'failed') RETURNING id", post_id))


async def waiting() -> dict[int, datetime]:
    """Products with a post that has not gone out yet."""
    rows = await db.fetch("""SELECT product_id, MIN(scheduled_at) AS at FROM posts WHERE workspace_id=:ws
                             AND status IN ('scheduled', 'posting') AND product_id IS NOT NULL GROUP BY product_id""")
    return {r["product_id"]: r["at"] for r in rows}


async def failed_count() -> int:
    return await db.fetchval("SELECT COUNT(*) FROM posts WHERE workspace_id=:ws AND status='failed'")


async def remember(product: dict, url: str, media_id: str = "") -> None:
    """For the older ways of posting, which publish first and tell us after."""
    await db.execute("""
        INSERT INTO posts (workspace_id, product_id, title, caption, images, status, posted_at, url, media_id)
        VALUES (:ws,$1,$2,$3,$4,'posted',now(),$5,$6)
    """, product["id"], product.get("product_name") or product.get("title_translated") or "", product.get("caption") or "",
        json.dumps(product.get("images") or []), url or "", media_id or "")


async def _publish(post: dict) -> None:
    settings = await shop_settings.load()
    if not await can_post(settings):
        return await _fail(post, "not_connected")
    result = await instagram.post_product(
        {"id": post["product_id"] or 0, "product_name": post["title"], "caption": post["caption"], "images": post["images"]}, settings)
    if result.status == "error":
        if result.code == "reconnect":
            await instagram_accounts.disconnect("revoked")
        return await _fail(post, result.code, result.error or "")
    await db.execute("""UPDATE posts SET status='posted', posted_at=now(), url=$2, media_id=$3, error='', detail=''
                        WHERE workspace_id=:ws AND id=$1""", post["id"], result.post_url or "", result.media_id or "")
    if post["product_id"]:
        await db.set_stage(post["product_id"], ProductStage.LIVE.value)
        await db.update_product_fields(post["product_id"], {"instagram_url": result.post_url or "",
                                                            "instagram_media_id": result.media_id or ""})
        await db.log_post(post["product_id"])
    await activity.record("posted", f"Posted “{post['title'][:60]}” to Instagram" + (" (simulated)" if result.status == "mock" else ""),
                          product_id=post["product_id"], meta={"url": result.post_url})


async def _fail(post: dict, code: str, detail: str = "") -> None:
    await db.execute("UPDATE posts SET status='failed', error=$2, detail=$3 WHERE workspace_id=:ws AND id=$1",
                     post["id"], code, detail[:500])
    await activity.record("post_failed", f"Instagram post failed for “{post['title'][:60]}”: {detail or code}",
                          product_id=post["product_id"], level="error")


async def _claim() -> Optional[dict]:
    """The next post that is due. One at a time per shop, Instagram dislikes bursts."""
    row = await db.system_fetchrow("""
        UPDATE posts SET status='posting' WHERE id = (
            SELECT id FROM posts p WHERE status='scheduled' AND scheduled_at <= now()
              AND NOT EXISTS (SELECT 1 FROM posts b WHERE b.workspace_id = p.workspace_id AND b.status='posting')
            ORDER BY scheduled_at, id LIMIT 1 FOR UPDATE SKIP LOCKED)
        RETURNING *
    """)
    return _row(row) if row else None


async def _run(post: dict) -> None:
    with use_workspace(post["workspace_id"]):
        try:
            await _publish(post)
        except Exception:
            log.exception("Post %s failed", post["id"])
            await _fail(post, "unknown")


async def run_due() -> int:
    """Starts everything that is due and waits for it. Returns how many went through."""
    done = 0
    while post := await _claim():
        await _run(post)
        done += 1
    return done


async def give_up_on_stuck() -> None:
    """A restart in the middle of a post: nobody knows if it is out, so the owner looks."""
    for row in await db.system_fetch("SELECT * FROM posts WHERE status='posting'"):
        with use_workspace(row["workspace_id"]):
            await _fail(_row(row), "unknown")


async def run_loop() -> None:
    await give_up_on_stuck()
    while True:
        try:
            while len(_running) < _AT_ONCE and (post := await _claim()):
                task = asyncio.create_task(_run(post))
                _running.add(task)
                task.add_done_callback(_running.discard)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Looking for due posts failed")
        await asyncio.sleep(3)
