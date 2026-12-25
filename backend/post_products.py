"""Turns the shop's Instagram posts into products: leaves out what is not for sale, reads name and price.

posts.kind: ''        not sorted yet
            product   became a product, or was linked to one
            no_price  for sale, but the owner has to give the price
            other     not a product
            old       older than a year, its price may be wrong by now
            edited    the text changed on Instagram, look again"""

import asyncio
import json
import logging
import re
from typing import Optional

import content_ai
import cook
import link_import
import product_ai
import shop_settings
from database import db

log = logging.getLogger(__name__)

_AT_ONCE = 3
_AMOUNT = r"\d{1,3}(?:[ ,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
_PRICE = re.compile(rf"(?<![\d.,])({_AMOUNT})\s*(?:₾|ლარ\w*|ლ(?!\w)|gel\b|lari\b)|(?:₾|\bgel)\s*({_AMOUNT})", re.I)
# Without AI a price next to these words is left to the owner
_UNCLEAR = re.compile(r"მიწოდებ|მიტან|გათამაშ|ვაუჩერ|ფასდაკლ|deliver|shipping|giveaway|voucher|discount|\d\s*(?:₾|ლარ\w*)?\s*-?\s*დან\b", re.I)
_SOLD = re.compile(r"გაყიდულია|აღარ არის|\bsold(?: out)?\b", re.I)


def price_in(caption: str) -> Optional[float]:
    """Only when the text names a single amount. Two could be an old price or the delivery."""
    found = {link_import.parse_number(m.group(1) or m.group(2), "GEL") for m in _PRICE.finditer(caption or "")}
    price = found.pop() if len(found) == 1 else None
    return price if price and 0 < price < 100_000 else None


def written(price, caption: str) -> bool:
    """The AI may pick a price, never make one up."""
    try:
        price = round(float(price), 2)
    except (TypeError, ValueError):
        return False
    amounts = re.findall(rf"(?<![\d.,])(?:{_AMOUNT})", caption or "")
    return 0 < price < 100_000 and price in {round(link_import.parse_number(a, "GEL") or 0, 2) for a in amounts}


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


# ── Sorting ────────────────────────────────────────────────────────────────────

async def sort_new() -> None:
    await db.execute("""UPDATE posts SET kind='old' WHERE workspace_id=:ws AND status='posted' AND media_id <> '' AND kind='' AND product_id IS NULL
                        AND posted_at < now() - interval '1 year'""")
    rows = await db.fetch("""SELECT * FROM posts WHERE workspace_id=:ws AND status='posted' AND media_id <> ''
                             AND (kind='edited' OR kind='' AND product_id IS NULL) ORDER BY posted_at, id""")
    posts = [{**dict(r), "image": db.first_image(r["images"])} for r in rows]
    settings = await shop_settings.load()
    if not content_ai.content_ready(settings):
        for post in posts:
            await _settle(post, _by_rule(post["caption"]))
        return
    batches = [posts[i:i + product_ai.BATCH] for i in range(0, len(posts), product_ai.BATCH)]
    for i in range(0, len(batches), _AT_ONCE):
        group = batches[i:i + _AT_ONCE]
        answers = await asyncio.gather(*(product_ai.sort_posts(b, settings) for b in group))
        for batch, said in zip(group, answers):
            if said is not None:
                for post in batch:
                    await _settle(post, _checked(said.get(post["id"]), post["caption"]))
        if None in answers:
            log.info("The AI could not sort the posts of workspace %s, they wait for the next sync", db.workspace())
            return


def _by_rule(caption: str) -> Optional[dict]:
    price, name = price_in(caption), name_in(caption)
    if not (price and name) or _UNCLEAR.search(caption):
        return None
    return {"product": True, "name": name, "price": price, "sold_out": bool(_SOLD.search(caption))}


def _checked(said: Optional[dict], caption: str) -> dict:
    said = said or {"product": True, "name": "", "price": None, "sold_out": False}
    return {**said, "name": said["name"] or name_in(caption), "price": round(float(said["price"]), 2) if written(said["price"], caption) else None}


async def _settle(post: dict, said: Optional[dict]) -> None:
    if post["product_id"]:
        await _follow_edit(post, said)
    elif said is None:
        await _mark(post["id"], "")
    elif not said["product"]:
        await _mark(post["id"], "other")
    elif not said["price"] or not said["name"]:
        await _mark(post["id"], "no_price", said["name"])
    else:
        await make_product(post["id"], said["name"], said["price"], in_stock=not said["sold_out"], automatic=True)


async def _mark(post_id: int, kind: str, name: str = "") -> None:
    await db.execute("UPDATE posts SET kind=$2, title=COALESCE(NULLIF($3, ''), title) WHERE workspace_id=:ws AND id=$1", post_id, kind, name)


async def _follow_edit(post: dict, said: Optional[dict]) -> None:
    """The price follows the post until the owner sets another one in Nore."""
    product = await db.get_product(post["product_id"])
    if product and said and said["price"] and post["found_price"] is not None and product["sell_price_eur"] == float(post["found_price"]):
        await db.update_product_fields(product["id"], {"sell_price_eur": said["price"]})
        await db.execute("UPDATE posts SET found_price=$2 WHERE workspace_id=:ws AND product_id=$1 AND found_price IS NOT NULL",
                         product["id"], said["price"])
    if product and said and said["sold_out"]:
        await db.update_product_fields(product["id"], {"in_stock": False})
    await _mark(post["id"], "product")


# ── Products from posts ────────────────────────────────────────────────────────

async def make_product(post_id: int, name: str, price: float, *, in_stock: bool = True, automatic: bool = False) -> bool:
    """Returns False when the post belongs to a product already. A price the owner typed is not kept as found_price."""
    post = await db.fetchrow("""SELECT caption, images, url, media_id FROM posts WHERE workspace_id=:ws AND id=$1 AND status='posted'
                                AND media_id <> '' AND product_id IS NULL""", post_id)
    if not post:
        return False
    # The same thing is often posted more than once
    same = automatic and await db.fetchval("""SELECT id FROM products WHERE workspace_id=:ws AND stage='LIVE' AND lower(product_name)=lower($1)
                                              AND sell_price_eur=$2 ORDER BY id LIMIT 1""", name, price)
    about = re.sub(r"\s*#\S+", "", post["caption"]).strip()[:2000]
    product_id = same or await cook.add_own(name, price, about, in_stock, json.loads(post["images"] or "[]"))
    if not await db.fetchval("""UPDATE posts SET product_id=$2, title=$3, kind='product', found_price=$4
                                WHERE workspace_id=:ws AND id=$1 AND product_id IS NULL RETURNING id""", post_id, product_id, name, price if automatic else None):
        if not same:
            await db.execute("DELETE FROM products WHERE workspace_id=:ws AND id=$1", product_id)
        return False
    if not same:
        await db.update_product_fields(product_id, {"instagram_url": post["url"], "instagram_media_id": post["media_id"]})
    await db.execute("""UPDATE messages SET product_id=$1 WHERE workspace_id=:ws AND product_id IS NULL AND direction='in'
                        AND attachments LIKE '%' || $2 || '%'""", product_id, f'"media_id": "{post["media_id"]}"')
    return True


async def found() -> dict:
    """added: products Nore made from posts. items: posts that wait for a price."""
    added = await db.fetch("""SELECT id, product_name, sell_price_eur, images_json FROM products WHERE workspace_id=:ws AND stage='LIVE'
        AND id IN (SELECT product_id FROM posts WHERE workspace_id=:ws AND found_price IS NOT NULL) ORDER BY id DESC LIMIT 100""")
    waiting = await db.fetch("""SELECT id, title, caption, images, kind FROM posts WHERE workspace_id=:ws AND status='posted' AND media_id <> ''
        AND product_id IS NULL AND kind IN ('', 'no_price') ORDER BY posted_at DESC, id DESC LIMIT 60""")
    return {"added": [{"id": r["id"], "name": r["product_name"], "price": r["sell_price_eur"], "image": db.first_image(r["images_json"])} for r in added],
            "items": [{"id": r["id"], "name": r["title"], "price": None if r["kind"] else price_in(r["caption"]), "image": db.first_image(r["images"])} for r in waiting]}


async def leave_out(post_id: int) -> bool:
    return bool(await db.fetchval("""UPDATE posts SET kind='other' WHERE workspace_id=:ws AND id=$1 AND product_id IS NULL
                                     AND kind IN ('', 'no_price') RETURNING id""", post_id))
