"""The Overview page and confirmed orders."""

from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

import conversations
import orders
import overview

router = APIRouter(prefix="/api")


@router.get("/overview")
async def read_overview():
    return await overview.load()


@router.get("/best-seller")
async def best_seller():
    return {"best_seller": await orders.best_seller()}


class NewOrder(BaseModel):
    product_id: Optional[int] = None
    product: str = Field(min_length=1, max_length=300)
    total: float = Field(ge=0, le=1_000_000, allow_inf_nan=False)
    name: str = Field("", max_length=300)
    phone: str = Field("", max_length=300)
    address: str = Field("", max_length=300)


@router.post("/inbox/conversations/{conversation_id}/confirm-order")
async def confirm(conversation_id: int, body: NewOrder):
    if not await conversations.get(conversation_id):
        raise HTTPException(404, "Not found")
    order_id = await orders.confirm(conversation_id, body.model_dump())
    if not order_id:
        raise HTTPException(409, "This order is already confirmed.")
    return await orders.get(order_id)


@router.get("/orders")
async def list_orders(show: Literal["open", "shipped", "all"] = "all"):
    return {"items": await orders.listing(show), "counts": await orders.counts()}


class Status(BaseModel):
    status: Literal["to_pack", "packing", "shipped", "cancelled"]


@router.patch("/orders/{order_id}")
async def change(order_id: int, body: Status):
    if not await orders.get(order_id):
        raise HTTPException(404, "Not found")
    await orders.set_status(order_id, body.status)
    return await orders.get(order_id)
