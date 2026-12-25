"""nore Cook and Posts."""

from datetime import datetime, timedelta, timezone
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, File, Form, HTTPException, Path, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import AwareDatetime, BaseModel, Field

import ai_usage
import content_ai
import cook
import link_import
import publishing
import shop_settings
from database import db
from models import ProductStage
from security import limiter

router = APIRouter(prefix="/api")

_MAX_UPLOAD = 15 * 1024 * 1024
_IMPORT_ERRORS = {
    "no_url": (422, "This link does not work."),
    "unsafe": (422, "This link does not work."),
    "fetch_failed": (422, "The page did not open. Try again or add the product by hand."),
    "blocked": (422, "This site does not let us read the page. Add the product by hand."),
    "not_product": (422, "There is no product on this page."),
}
_SEARCH_ERRORS = {
    "paused": (409, "Search is paused, paste a link instead."),
    "busy": (409, "A search is already running."),
    "limit": (429, "No searches left for today. Paste a link instead."),
}


async def _product(product_id: int) -> dict:
    product = await db.get_product(product_id)
    if not product:
        raise HTTPException(404, "Not found")
    return product


@router.get("/cook")
async def page(tab: Literal["find", "saved", "on_sale"] = "find", q: str = ""):
    return {"items": await cook.listing(tab, q[:80]), "counts": await cook.counts(), "search": await cook.search_state()}


class Find(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/cook/find")
@limiter.limit("30/minute")
async def find(request: Request, body: Find):
    """A link is read at once, anything else waits in the search line."""
    text = body.text.strip()
    if link_import.extract_url(text):
        try:
            return {"product": await cook.show(await cook.add_link(text))}
        except cook.CannotImport as exc:
            status, message = _IMPORT_ERRORS[str(exc)]
            raise HTTPException(status, message)
    if len(text) < 2:
        raise HTTPException(422, "Write what you want to sell.")
    try:
        await cook.start_search(text[:120])
    except cook.CannotSearch as exc:
        status, message = _SEARCH_ERRORS[str(exc)]
        raise HTTPException(status, message)
    return {"product": None}


async def _photos(files: list[UploadFile]) -> list[str]:
    if len(files) > cook.MAX_PHOTOS:
        raise HTTPException(422, "A product can have 10 photos.")
    stored = []
    for file in files:
        data = await file.read(_MAX_UPLOAD + 1)
        if len(data) > _MAX_UPLOAD:
            raise HTTPException(413, "This photo is too large.")
        try:
            stored.append(await cook.store_photo(data))
        except Exception:
            raise HTTPException(422, "This photo cannot be opened. Use JPEG or PNG.")
    return stored


@router.post("/cook/products")
@limiter.limit("30/minute")
async def add_own(request: Request, name: Annotated[str, Form(max_length=120)], price: Annotated[float, Form(gt=0, le=1_000_000)],
                  description: Annotated[str, Form(max_length=1500)] = "", in_stock: Annotated[bool, Form()] = True,
                  photos: Annotated[Optional[List[UploadFile]], File()] = None):
    if not name.strip():
        raise HTTPException(422, "Write the product's name.")
    images = await _photos(photos or [])
    return await cook.show(await cook.add_own(name.strip(), price, description.strip(), in_stock, images))


class Change(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    price: Optional[float] = Field(None, ge=0, le=1_000_000)
    description: Optional[str] = Field(None, max_length=1500)
    in_stock: Optional[bool] = None


@router.patch("/cook/products/{product_id}")
async def change(product_id: int, body: Change):
    await _product(product_id)
    names = {"name": "product_name", "price": "sell_price_eur"}
    await db.update_product_fields(product_id, {names.get(k, k): v for k, v in body.model_dump(exclude_none=True).items()})
    return await cook.show(product_id)


@router.post("/cook/products/{product_id}/photos")
@limiter.limit("30/minute")
async def add_photos(request: Request, product_id: int, photos: List[UploadFile] = File()):
    product = await _product(product_id)
    if len(product["images"]) + len(photos) > cook.MAX_PHOTOS:
        raise HTTPException(422, "A product can have 10 photos.")
    await cook.add_photos(product, await _photos(photos))
    return await cook.show(product_id)


@router.post("/cook/products/{product_id}/save")
async def save(product_id: int):
    await cook.move(await _product(product_id), ProductStage.REVIEWED.value)
    return {"ok": True}


@router.post("/cook/products/{product_id}/remove")
async def remove(product_id: int):
    if product_id in await publishing.waiting():
        raise HTTPException(409, "This product is waiting to be posted. Cancel the post first.")
    await cook.move(await _product(product_id), ProductStage.REJECTED.value)
    return {"ok": True}


@router.post("/cook/products/{product_id}/caption")
@limiter.limit("20/minute")
async def write_caption(request: Request, product_id: int):
    product = await _product(product_id)
    if not content_ai.content_ready(await shop_settings.load()):
        raise HTTPException(409, "AI writing is not available right now.")
    if not await ai_usage.spend("tasks"):
        raise HTTPException(429, "The AI limit for today is reached.")
    caption = await cook.write_caption(product)
    if not caption:
        raise HTTPException(502, "AI writing is not available right now.")
    return {"caption": caption}


class Post(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    price: float = Field(gt=0, le=1_000_000)
    caption: str = Field(max_length=2200)
    images: List[str] = Field(min_length=1, max_length=10)
    when: Optional[AwareDatetime] = None


@router.post("/cook/products/{product_id}/post")
async def post(product_id: int, body: Post):
    product = await _product(product_id)
    if not set(body.images) <= set(product["images"]):
        raise HTTPException(422, "Choose at least one photo.")
    now = datetime.now(timezone.utc)
    if body.when and not now - timedelta(minutes=5) < body.when < now + timedelta(days=90):
        raise HTTPException(422, "Choose a time in the next 90 days.")
    if product_id in await publishing.waiting():
        raise HTTPException(409, "This product is already waiting to be posted.")
    await db.update_product_fields(product_id, {"product_name": body.name, "sell_price_eur": body.price, "caption": body.caption, "hashtags_json": "[]"})
    try:
        created = await publishing.create({**product, "product_name": body.name}, body.caption, body.images, body.when)
    except publishing.NotConnected:
        raise HTTPException(409, "Connect Instagram to post.")
    if product["stage"] != ProductStage.LIVE.value:
        await db.set_stage(product_id, ProductStage.REVIEWED.value)
    return _post_view(created)


def _post_view(p: dict) -> dict:
    return {k: p[k] for k in ("id", "product_id", "title", "caption", "status", "scheduled_at", "posted_at", "url", "error", "detail")} \
        | {"image": next(iter(p["images"]), "")}


@router.get("/posts")
async def posts():
    return {"items": [_post_view(p) for p in await publishing.listing()]}


@router.get("/posts/{post_id}")
async def one_post(post_id: int):
    found = await publishing.get(post_id)
    if not found:
        raise HTTPException(404, "Not found")
    return _post_view(found)


@router.post("/posts/{post_id}/now")
async def post_now(post_id: int):
    if not await publishing.post_now(post_id):
        raise HTTPException(404, "Not found")
    return {"ok": True}


@router.delete("/posts/{post_id}")
async def cancel_post(post_id: int):
    if not await publishing.cancel(post_id):
        raise HTTPException(404, "Not found")
    return {"ok": True}


@router.get("/media/{workspace_id}/{name}.jpg")
async def media(workspace_id: int, name: Annotated[str, Path(pattern="^[0-9a-f]{32}$")]):
    path = cook.photo_path(workspace_id, name)
    if not path.exists():
        raise HTTPException(404, "Not found")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=31536000, immutable"})
