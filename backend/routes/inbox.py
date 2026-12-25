"""The Inbox: conversations, sending, drafts, order cards and the test messages for local use."""

import json
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

import activity
import conversations
import messaging
import orders
import shop_settings
from config.platform import is_production
from database import db
from services import public_images

router = APIRouter(prefix="/api/inbox")

_SEND_ERRORS = {
    "window_closed": (409, "Instagram allows replies for 24 hours after the customer's last message."),
    "not_connected": (409, "Connect Instagram to send messages."),
    "reconnect": (409, "Instagram is no longer connected. Connect it again in Settings."),
    "messages_off": (409, "Instagram blocks messages from apps. Turn on Allow access to messages in the Instagram app."),
    "unknown": (502, "Instagram did not answer. Check in the Instagram app if the message arrived."),
    "refused": (502, "Instagram did not accept the message."),
}


async def _conversation(conversation_id: int) -> dict:
    conv = await conversations.get(conversation_id)
    if not conv:
        raise HTTPException(404, "Not found")
    return conv


async def _send(conv: dict, action) -> dict:
    try:
        await action
    except messaging.SendError as exc:
        status, text = _SEND_ERRORS[exc.code]
        raise HTTPException(status, text)
    await db.execute("""UPDATE conversations SET status='done', reason='', unread=0, ai_due_at=NULL
                        WHERE workspace_id=:ws AND id=$1""", conv["id"])
    await activity.record("reply_sent", "You answered a message", meta={"conversation_id": conv["id"]})
    return await conversations.detail(conv["id"])


@router.get("/conversations")
async def list_conversations(show: Literal["needs_you", "orders", "all"] = "all", limit: int = 100):
    return {"items": await conversations.listing(show, max(1, min(limit, 300))), "counts": await conversations.counts()}


@router.get("/counts")
async def counts():
    return await conversations.counts()


@router.get("/conversations/{conversation_id}")
async def read_conversation(conversation_id: int):
    await _conversation(conversation_id)
    await conversations.mark_read(conversation_id)
    return await conversations.detail(conversation_id)


class Text(BaseModel):
    text: str = Field(max_length=4000)


@router.post("/conversations/{conversation_id}/send")
async def send(conversation_id: int, body: Text):
    conv = await _conversation(conversation_id)
    if not body.text.strip():
        raise HTTPException(400, "Write a message first.")
    await conversations.drop_draft(conversation_id)
    return await _send(conv, messaging.send_text(conv, body.text, "owner"))


@router.post("/conversations/{conversation_id}/draft/send")
async def send_draft(conversation_id: int):
    conv = await _conversation(conversation_id)
    if not conversations.window_open(conv):
        raise HTTPException(*_SEND_ERRORS["window_closed"])
    # Taking the draft out first means two quick taps cannot send it twice
    text = await db.fetchval("""DELETE FROM messages WHERE workspace_id=:ws AND conversation_id=$1 AND status='draft'
                                RETURNING text""", conversation_id)
    if not text:
        raise HTTPException(409, "This suggestion is no longer there.")
    return await _send(conv, messaging.send_text(conv, text, "ai"))


@router.delete("/conversations/{conversation_id}/draft")
async def delete_draft(conversation_id: int):
    await _conversation(conversation_id)
    await conversations.drop_draft(conversation_id)
    return await conversations.detail(conversation_id)


class ProductChoice(BaseModel):
    product_id: int


@router.post("/conversations/{conversation_id}/product")
async def send_product(conversation_id: int, body: ProductChoice):
    conv = await _conversation(conversation_id)
    product = await db.get_product(body.product_id)
    if not product:
        raise HTTPException(404, "Not found")
    await conversations.drop_draft(conversation_id)
    return await _send(conv, messaging.send_product(conv, product, "owner"))


class Change(BaseModel):
    status: Optional[Literal["needs_you", "done"]] = None
    ai_paused: Optional[bool] = None
    is_lead: Optional[bool] = None


@router.patch("/conversations/{conversation_id}")
async def change(conversation_id: int, body: Change):
    await _conversation(conversation_id)
    if body.status:
        await conversations.set_status(conversation_id, body.status)
    if body.ai_paused is not None:
        await conversations.set_paused(conversation_id, body.ai_paused)
    if body.is_lead is not None:
        await db.execute("UPDATE conversations SET is_lead=$2 WHERE workspace_id=:ws AND id=$1", conversation_id, body.is_lead)
    return await conversations.detail(conversation_id)


@router.delete("/conversations/{conversation_id}")
async def delete_conversation(conversation_id: int):
    """For a customer who asks the shop to forget them."""
    await _conversation(conversation_id)
    if not await orders.forget_customer(conversation_id):
        raise HTTPException(409, "Ship or cancel this customer's order first.")
    await db.execute("DELETE FROM conversations WHERE workspace_id=:ws AND id=$1", conversation_id)
    return {"ok": True}


class Order(BaseModel):
    name: str = Field("", max_length=300)
    phone: str = Field("", max_length=300)
    address: str = Field("", max_length=300)
    product: str = Field("", max_length=300)


@router.put("/conversations/{conversation_id}/order")
async def save_order(conversation_id: int, body: Order):
    await _conversation(conversation_id)
    await conversations.replace_order(conversation_id, body.model_dump())
    return await conversations.detail(conversation_id)


@router.get("/conversations/{conversation_id}/photo")
async def photo(conversation_id: int):
    url = (await _conversation(conversation_id))["photo_url"]
    if not url:
        raise HTTPException(404, "Not found")
    data, kind = await public_images.fetch(url)
    return Response(data, media_type=kind, headers={"Cache-Control": "private, max-age=86400"})


@router.get("/messages/{message_id}/attachments/{index}")
async def attachment(message_id: int, index: int):
    """Instagram's picture links expire and do not load on other sites, so the server fetches them."""
    stored = await db.fetchval("SELECT attachments FROM messages WHERE workspace_id=:ws AND id=$1", message_id)
    items = json.loads(stored) if stored else []
    if not 0 <= index < len(items) or not items[index].get("url"):
        raise HTTPException(404, "Not found")
    data, kind = await public_images.fetch(items[index]["url"])
    return Response(data, media_type=kind, headers={"Cache-Control": "private, max-age=3600"})


class TestMessage(BaseModel):
    text: str = Field(max_length=1000)
    sender: str = Field("customer", max_length=40)


@router.post("/simulate")
async def simulate(body: TestMessage):
    """A pretend customer, through the same path as a real one. Not available in production."""
    if is_production():
        raise HTTPException(404, "Not found")
    settings = await shop_settings.load()
    account = settings.get("instagram_user_id") or "simulator"
    await conversations.ingest({"id": account, "messaging": [{
        "sender": {"id": f"{conversations.SIMULATED}{body.sender}"}, "recipient": {"id": account},
        "message": {"mid": f"{conversations.SIMULATED}{uuid.uuid4().hex}", "text": body.text}}]})
    return {"ok": True}
