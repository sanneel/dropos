"""What Nore learned about the shop, and the owner's yes or no to it."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import shop_facts
import shop_settings

router = APIRouter(prefix="/api/facts")


class Answer(BaseModel):
    right: bool


@router.get("")
async def read_facts():
    return await shop_facts.view(await shop_settings.load())


@router.post("/{fact_id}")
async def answer(fact_id: int, body: Answer):
    if not await shop_facts.decide(fact_id, body.right):
        raise HTTPException(404, "Not found")
    return {"ok": True}
