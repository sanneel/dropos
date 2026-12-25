"""nore Cook: finding products, saving them and putting them on sale.

Searches of all shops wait in one line, because they share one CSSBuy login."""

import asyncio
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import activity
import alerts
import autopilot
import content_ai
import fx
import link_import
import product_ai
import publishing
import runner
import shop_settings
import workspaces
from config.paths import UPLOADS_DIR, shop_dir
from config.platform import env
from database import db
from filter_engine import dedup, is_banned, profit_filter
from models import ProductStage
from scraper_cssbuy import SearchFailed, SessionExpired
from services import photos
from tenancy import current_workspace, use_workspace

log = logging.getLogger(__name__)

FOUND, SAVED, ON_SALE = "find", "saved", "on_sale"
STAGES = {
    FOUND: (ProductStage.SCRAPED.value, ProductStage.ENRICHED.value),
    SAVED: (ProductStage.REVIEWED.value, ProductStage.TEXT_REMOVAL.value, ProductStage.QUEUED.value),
    ON_SALE: (ProductStage.LIVE.value,),
}
MAX_PHOTOS = 10
_PER_SEARCH = 24
_TRY_AGAIN = timedelta(minutes=30)

_paused_at: Optional[datetime] = None
_tasks: set = set()


def _in_background(coro) -> None:
    task = asyncio.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


# ── What the page shows ───────────────────────────────────────────────────────

def view(p: dict, waiting: dict) -> dict:
    cost, price = float(p.get("cost_eur") or 0), float(p.get("sell_price_eur") or 0)
    return {
        "id": p["id"],
        "name": p.get("product_name") or p.get("title_translated") or p.get("title") or "",
        "images": p["images"],
        "cost": cost,
        "price": price,
        "profit": round(price - cost, 2) if cost and price else None,
        "score": round(float(p.get("score") or 0), 1) or None,
        "reason": p.get("ai_reason") or p.get("emotional_hook") or p.get("viral_angle") or "",
        "description": p.get("description") or "",
        "caption": "\n\n".join(x for x in (p.get("caption"), " ".join(f"#{h.lstrip('#')}" for h in p.get("hashtags") or [] if h)) if x),
        "in_stock": bool(p.get("in_stock")),
        "text_on_photo": bool(p.get("has_chinese_text")),
        "url": p.get("url") or "",
        "instagram_url": p.get("instagram_url") or "",
        "post_at": waiting.get(p["id"]),
        "tab": next((tab for tab, stages in STAGES.items() if p["stage"] in stages), ""),
    }


async def show(product_id: int) -> dict:
    return view(await db.get_product(product_id), await publishing.waiting())


async def listing(tab: str, q: str = "", limit: int = 120) -> list[dict]:
    products = [p for stage in STAGES[tab] for p in await db.get_products(stage=stage, limit=limit, sort="created", q=q)]
    if tab == FOUND:
        # The newest search on top, its best products first
        newest: dict = {}
        for p in products:
            group = p["job_id"] or -p["id"]
            newest[group] = max(newest.get(group, ""), p["created_at"] or "")
        products.sort(key=lambda p: (newest[p["job_id"] or -p["id"]], p.get("score") or 0), reverse=True)
    else:
        products.sort(key=lambda p: (p.get("posted_at") if tab == ON_SALE else p.get("approved_at")) or p["created_at"] or "", reverse=True)
    waiting = await publishing.waiting()
    return [view(p, waiting) for p in products[:limit]]


async def counts() -> dict:
    rows = await db.fetch("SELECT stage, COUNT(*) AS n FROM products WHERE workspace_id=:ws GROUP BY stage")
    by_stage = {r["stage"]: r["n"] for r in rows}
    return {tab: sum(by_stage.get(s, 0) for s in stages) for tab, stages in STAGES.items()}


_STATES = {"queued": "waiting", "scraping": "searching", "ai_review": "checking", "paused": "paused", "error": "failed"}


async def search_state() -> dict:
    """ready: a new search can start. job: the one that runs, or how the last one ended."""
    settings = await shop_settings.load()
    row = await db.fetchrow("""SELECT id, keywords_json, status, after_ai, created_at::timestamptz AS at FROM jobs
                               WHERE workspace_id=:ws AND kind='search' ORDER BY id DESC LIMIT 1""")
    job = None
    if row and datetime.now(timezone.utc) - row["at"] < timedelta(hours=1):
        state = _STATES.get(row["status"]) or ("done" if row["after_ai"] else "nothing")
        job = {"id": row["id"], "text": json.loads(row["keywords_json"])[0], "state": state, "found": row["after_ai"],
               "running": state in ("waiting", "searching", "checking")}
        if state == "waiting":
            job["ahead"] = await db.system_fetchval("SELECT COUNT(*) FROM jobs WHERE kind='search' AND status IN ('queued','scraping') AND id<$1", row["id"])
    return {"paused": not search_works(settings), "left": max(0, _daily_limit() - await _searches_today()), "job": job}


# ── Searching ─────────────────────────────────────────────────────────────────

class CannotSearch(Exception):
    """code: paused | busy | limit"""


def _daily_limit() -> int:
    return int(env("SEARCHES_PER_DAY", "20"))


async def _searches_today() -> int:
    return await db.fetchval("""SELECT COUNT(*) FROM jobs WHERE workspace_id=:ws AND kind='search'
        AND status NOT IN ('paused', 'error') AND created_at::timestamptz > now() - interval '24 hours'""")


def search_works(settings: dict) -> bool:
    if _paused_at and datetime.now(timezone.utc) - _paused_at < _TRY_AGAIN:
        return False
    return autopilot.has_scraper(settings)


async def start_search(text: str) -> None:
    if not search_works(await shop_settings.load()):
        raise CannotSearch("paused")
    if await db.fetchval("SELECT 1 FROM jobs WHERE workspace_id=:ws AND kind='search' AND status IN ('queued','scraping','ai_review')"):
        raise CannotSearch("busy")
    if await _searches_today() >= _daily_limit():
        raise CannotSearch("limit")
    job_id = await db.create_job([text], await db.default_brand_id())
    await db.update_job(job_id, kind="search")


async def _next_search() -> Optional[dict]:
    row = await db.system_fetchrow("""
        UPDATE jobs SET status='scraping' WHERE id = (
            SELECT id FROM jobs WHERE kind='search' AND status='queued' ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)
        RETURNING id, workspace_id, keywords_json""")
    return {"id": row["id"], "workspace_id": row["workspace_id"], "text": json.loads(row["keywords_json"])[0]} if row else None


async def _search(job: dict) -> list[int]:
    global _paused_at
    settings = await shop_settings.load()
    try:
        phrase = await product_ai.search_phrase(job["text"], settings)
        found = await runner.scrape([phrase], 60, settings)
    except SessionExpired:
        first = not _paused_at
        _paused_at = datetime.now(timezone.utc)
        await db.update_job(job["id"], status="paused")
        if first:
            await alerts.notify_platform_owner("CSSBuy asks for a new login. Product search is paused for every shop.")
        return []
    except SearchFailed:
        await db.update_job(job["id"], status="error")
        return []
    _paused_at = None
    ids = await _keep(found, job, settings)
    await db.update_job(job["id"], status="ai_review" if ids else "done", progress=60, scraped=len(found), after_ai=len(ids))
    return ids


async def _keep(found: list, job: dict, settings: dict) -> list[int]:
    good = [p for p in found if p.get("images") and float(p.get("price_cny") or 0) > 0 and not is_banned(p)]
    for p in good:
        profit_filter(p, settings)
    good = dedup(good)[:_PER_SEARCH]
    brand_id = await db.default_brand_id()
    for p in good:
        await db.insert_product({**p, "stage": ProductStage.ENRICHED.value, "keyword": job["text"], "brand_id": brand_id}, job["id"])
    # What an earlier search found and nobody touched moves up to this one
    rows = await db.fetch("""UPDATE products SET job_id=$1 WHERE workspace_id=:ws AND stage='ENRICHED' AND source_id = ANY($2::text[])
                             RETURNING id""", job["id"], [p["source_id"] for p in good])
    return sorted(r["id"] for r in rows)


async def _check(job: dict, ids: list[int]) -> None:
    with use_workspace(job["workspace_id"]):
        try:
            for i in range(0, len(ids), product_ai.BATCH):
                await describe(ids[i:i + product_ai.BATCH], job["text"])
        except Exception:
            log.exception("Checking the products of search %s failed", job["id"])
        await db.update_job(job["id"], status="done", progress=100)


async def describe(ids: list[int], query: str = "") -> None:
    """Score, reason, name and a short text. What the owner already wrote stays."""
    products = [p for p in [await db.get_product(i) for i in ids] if p]
    language = (await workspaces.get(current_workspace()))["language"]
    answers = await product_ai.judge(products, await shop_settings.load(), language, query)
    for p in products:
        said = answers.get(p["id"])
        now = await db.get_product(p["id"])
        if not said or not now:
            continue
        await db.update_product_fields(p["id"], {
            "score": said["score"], "ai_reason": said["reason"], "has_chinese_text": int(said["text_on_photo"]),
            **({} if now.get("product_name") else {"product_name": said["name"]}),
            **({"description": said["about"]} if said["about"] and now["description"] == p["description"] else {}),
            **({"rejection_reason": "Something else than the search"} if query and not said["matches"] else {}),
        })
        if query and not said["matches"]:
            await db.execute("UPDATE products SET stage='REJECTED' WHERE workspace_id=:ws AND id=$1 AND stage='ENRICHED'", p["id"])


async def run_searches() -> int:
    """Everything in line, one after the other."""
    done = 0
    while job := await _next_search():
        with use_workspace(job["workspace_id"]):
            try:
                ids = await _search(job)
            except Exception:
                log.exception("Search %s failed", job["id"])
                await db.update_job(job["id"], status="error")
                ids = []
        if ids:
            _in_background(_check(job, ids))
        done += 1
    return done


async def run_loop() -> None:
    while True:
        try:
            await run_searches()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("The search queue stopped for a moment")
        await asyncio.sleep(2)


# ── Links and own products ────────────────────────────────────────────────────

class CannotImport(Exception):
    """code: no_url | unsafe | fetch_failed | blocked | not_product"""


async def add_link(text: str) -> int:
    result = await link_import.import_from_text(text)
    if not result["ok"]:
        raise CannotImport(result["reason"])
    product = result["product"]
    rates = await fx.get_rates()
    row = link_import.to_dropos_product(product, await shop_settings.load(), rates["rates"], await db.default_brand_id())
    existing = await db.fetchrow("SELECT id, stage FROM products WHERE workspace_id=:ws AND source_id=$1", row["source_id"])
    if existing:
        if existing["stage"] == ProductStage.REJECTED.value:
            await db.set_stage(existing["id"], ProductStage.ENRICHED.value)
        await db.execute("UPDATE products SET created_at=$2 WHERE workspace_id=:ws AND id=$1 AND stage='ENRICHED'",
                         existing["id"], datetime.now(timezone.utc).isoformat())
        return existing["id"]
    await db.insert_product({**row, "stage": ProductStage.ENRICHED.value}, None)
    product_id = await db.fetchval("SELECT id FROM products WHERE workspace_id=:ws AND source_id=$1", row["source_id"])
    _in_background(_describe_later(current_workspace(), product_id))
    return product_id


async def _describe_later(workspace_id: int, product_id: int) -> None:
    with use_workspace(workspace_id):
        try:
            await describe([product_id])
        except Exception:
            log.exception("Checking product %s failed", product_id)


async def add_own(name: str, price: float, description: str, in_stock: bool, images: list[str]) -> int:
    source_id = f"own_{uuid.uuid4().hex}"
    await db.insert_product({"source": "manual", "source_id": source_id, "title": name, "product_name": name, "sell_price_eur": price,
                             "description": description, "images": images, "stage": ProductStage.LIVE.value,
                             "brand_id": await db.default_brand_id()}, None)
    product_id = await db.fetchval("SELECT id FROM products WHERE workspace_id=:ws AND source_id=$1", source_id)
    await db.update_product_fields(product_id, {"in_stock": in_stock})
    return product_id


async def store_photo(data: bytes) -> str:
    """The address cannot be guessed and stays open, because Instagram fetches the photo from it."""
    jpeg = await asyncio.to_thread(photos.for_instagram, data)
    name = f"{uuid.uuid4().hex}.jpg"
    (shop_dir(current_workspace()) / name).write_bytes(jpeg)
    return f"/api/media/{current_workspace()}/{name}"


def drop_photo(url: str) -> None:
    if url:
        (shop_dir(current_workspace()) / url.rsplit("/", 1)[-1]).unlink(missing_ok=True)


def photo_path(workspace_id: int, name: str):
    return UPLOADS_DIR / str(workspace_id) / f"{name}.jpg"


# ── Saving, skipping, writing ─────────────────────────────────────────────────

async def move(product: dict, stage: str) -> None:
    await db.set_stage(product["id"], stage)
    kind = {"REVIEWED": "approved", "REJECTED": "rejected"}[stage]
    await activity.record(kind, f"You {'saved' if kind == 'approved' else 'removed'} “{(product.get('product_name') or product.get('title') or '')[:60]}”",
                          product_id=product["id"])


async def write_caption(product: dict) -> Optional[str]:
    settings = await shop_settings.load()
    brand = await db.get_brand(product["brand_id"]) if settings.get("advanced_mode") and product.get("brand_id") else None
    result = await content_ai.generate_caption(product, settings, brand)
    if not result:
        return None
    return "\n\n".join(x for x in (result["caption"], " ".join(f"#{h}" for h in result["hashtags"])) if x)


async def add_photos(product: dict, images: list[str]) -> None:
    await db.update_product_fields(product["id"], {"images_json": json.dumps([*product["images"], *images])})
