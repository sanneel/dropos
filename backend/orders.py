"""Confirmed orders. A possible order in a chat becomes a sale when the owner confirms it."""

from decimal import Decimal
from typing import Optional

from database import db
from tenancy import current_workspace

_FIRST_NUMBER = 1001
_SELECT = """
    SELECT o.*, p.images_json, c.username FROM orders o
    LEFT JOIN products p ON p.id = o.product_id AND p.workspace_id = o.workspace_id
    LEFT JOIN conversations c ON c.id = o.conversation_id AND c.workspace_id = o.workspace_id
"""
_FILTERS = {"open": "AND o.status IN ('to_pack', 'packing')", "shipped": "AND o.status = 'shipped'", "all": ""}


def _view(row) -> dict:
    return {"id": row["id"], "number": row["number"], "title": row["title"], "total": float(row["total"]),
            "name": row["name"] or row["username"] or "", "phone": row["phone"], "address": row["address"], "status": row["status"],
            "conversation_id": row["conversation_id"], "image": db.first_image(row["images_json"]), "created_at": row["created_at"].isoformat()}


async def confirm(conversation_id: int, fields: dict) -> Optional[int]:
    """None when the chat has no possible order, so a second tap cannot sell twice."""
    ws = current_workspace()
    async with db.transaction() as conn:
        if not await conn.fetchval("""UPDATE conversations SET is_lead=FALSE, reason=CASE WHEN reason='draft' THEN '' ELSE reason END
                                      WHERE workspace_id=$1 AND id=$2 AND is_lead RETURNING id""", ws, conversation_id):
            return None
        await conn.execute("SELECT id FROM workspaces WHERE id=$1 FOR UPDATE", ws)
        order_id = await conn.fetchval("""
            INSERT INTO orders (workspace_id, number, conversation_id, product_id, title, total, name, phone, address)
            VALUES ($1, (SELECT COALESCE(MAX(number) + 1, $2) FROM orders WHERE workspace_id=$1),
                    $3, (SELECT id FROM products WHERE workspace_id=$1 AND id=$4), $5, $6, $7, $8, $9) RETURNING id
        """, ws, _FIRST_NUMBER, conversation_id, fields.get("product_id"), fields["product"], round(Decimal(str(fields["total"])), 2),
            fields["name"], fields["phone"], fields["address"])
        # A suggestion written before this moment still asks for the order's details
        await conn.execute("DELETE FROM messages WHERE workspace_id=$1 AND conversation_id=$2 AND status='draft'", ws, conversation_id)
        await conn.execute("DELETE FROM order_cards WHERE workspace_id=$1 AND conversation_id=$2", ws, conversation_id)
    return order_id


async def listing(show: str = "all", limit: int = 200) -> list[dict]:
    rows = await db.fetch(f"{_SELECT} WHERE o.workspace_id=:ws {_FILTERS[show]} ORDER BY o.id DESC LIMIT $1", limit)
    return [_view(r) for r in rows]


async def get(order_id: int) -> Optional[dict]:
    row = await db.fetchrow(f"{_SELECT} WHERE o.workspace_id=:ws AND o.id=$1", order_id)
    return _view(row) if row else None


async def of_conversation(conversation_id: int) -> Optional[dict]:
    row = await db.fetchrow(f"{_SELECT} WHERE o.workspace_id=:ws AND o.conversation_id=$1 ORDER BY o.id DESC LIMIT 1", conversation_id)
    return _view(row) if row else None


async def forget_customer(conversation_id: int) -> bool:
    """False while something still has to reach this customer."""
    if await db.fetchval("SELECT 1 FROM orders WHERE workspace_id=:ws AND conversation_id=$1 AND status IN ('to_pack', 'packing')", conversation_id):
        return False
    await db.execute("UPDATE orders SET name='', phone='', address='' WHERE workspace_id=:ws AND conversation_id=$1", conversation_id)
    return True


async def counts() -> dict:
    row = await db.fetchrow("""
        SELECT COUNT(*) FILTER (WHERE status IN ('to_pack', 'packing')) AS open, COUNT(*) FILTER (WHERE status='shipped') AS shipped,
               COUNT(*) AS all FROM orders WHERE workspace_id=:ws
    """)
    return dict(row)


async def set_status(order_id: int, status: str) -> None:
    await db.execute("UPDATE orders SET status=$2, updated_at=now() WHERE workspace_id=:ws AND id=$1", order_id, status)


async def best_seller() -> Optional[dict]:
    row = await db.fetchrow("""
        SELECT p.id, COALESCE(NULLIF(p.product_name,''), p.title_translated, '') AS name, p.images_json, s.sold, s.total
        FROM (SELECT product_id, COUNT(*) AS sold, SUM(total) AS total FROM orders
              WHERE workspace_id=:ws AND status <> 'cancelled' AND product_id IS NOT NULL AND created_at > now() - interval '30 days'
              GROUP BY product_id ORDER BY 2 DESC, 3 DESC LIMIT 1) s
        JOIN products p ON p.id = s.product_id AND p.workspace_id=:ws
    """)
    if not row:
        return None
    return {"name": row["name"], "sold": row["sold"], "total": float(row["total"]), "image": db.first_image(row["images_json"])}
