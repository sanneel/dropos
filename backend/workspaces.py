"""Creating, listing and deleting shops and their owners."""

import logging
import shutil
from datetime import datetime, timezone
from typing import Optional

import asyncpg

from config.paths import CLEANED_DIR, shop_dir
from database import db
import migrations
from tenancy import OWNER_WORKSPACE, use_workspace

log = logging.getLogger(__name__)


class EmailTaken(Exception):
    pass


async def all_ids() -> list[int]:
    return [r["id"] for r in await db.system_fetch("SELECT id FROM workspaces ORDER BY id")]


async def ids_with_stage(stage: str) -> list[int]:
    rows = await db.system_fetch("SELECT DISTINCT workspace_id FROM products WHERE stage=$1 ORDER BY 1", stage)
    return [r["workspace_id"] for r in rows]


async def get(workspace_id: int) -> dict:
    return dict(await db.system_fetchrow("SELECT id, name, language, created_at FROM workspaces WHERE id=$1", workspace_id))


async def user_by_email(email: str) -> Optional[dict]:
    row = await db.system_fetchrow("""
        SELECT u.id, u.email, u.password_hash, m.workspace_id FROM users u
        JOIN workspace_members m ON m.user_id = u.id WHERE u.email=$1 ORDER BY m.workspace_id LIMIT 1
    """, email.strip().lower())
    return dict(row) if row else None


async def user_by_id(user_id: int) -> Optional[dict]:
    row = await db.system_fetchrow("SELECT id, email, password_hash FROM users WHERE id=$1", user_id)
    return dict(row) if row else None


async def owner_shop_unclaimed() -> bool:
    return not await db.system_fetchval("SELECT 1 FROM workspace_members WHERE workspace_id=$1", OWNER_WORKSPACE)


async def create_owner(email: str, password_hash: str) -> Optional[int]:
    """First run: claims workspace 1. None when somebody already has it."""
    async with db.transaction() as conn:
        await conn.execute("SELECT id FROM workspaces WHERE id=$1 FOR UPDATE", OWNER_WORKSPACE)
        if await conn.fetchval("SELECT 1 FROM workspace_members WHERE workspace_id=$1", OWNER_WORKSPACE):
            return None
        return await _add_user(conn, email, password_hash, OWNER_WORKSPACE)


async def sign_up(email: str, password_hash: str, shop_name: str, language: str) -> tuple[int, int]:
    async with db.transaction() as conn:
        workspace_id = await conn.fetchval(
            "INSERT INTO workspaces (name, language) VALUES ($1,$2) RETURNING id", shop_name, language)
        user_id = await _add_user(conn, email, password_hash, workspace_id)
        await conn.execute("INSERT INTO workspace_settings (workspace_id, key, value) VALUES ($1,'store_name',$2)",
                           workspace_id, shop_name)
    with use_workspace(workspace_id):
        await ensure_default_brand()
    return user_id, workspace_id


async def _add_user(conn, email: str, password_hash: str, workspace_id: int) -> int:
    try:
        user_id = await conn.fetchval("INSERT INTO users (email, password_hash) VALUES ($1,$2) RETURNING id",
                                      email.strip().lower(), password_hash)
    except asyncpg.UniqueViolationError:
        raise EmailTaken()
    await conn.execute("INSERT INTO workspace_members (user_id, workspace_id) VALUES ($1,$2)", user_id, workspace_id)
    return user_id


async def ensure_default_brand() -> None:
    """Scans and scoring always run for a brand, so every shop has at least one."""
    brand_id = await db.default_brand_id()
    if not brand_id:
        import shop_settings
        settings = await shop_settings.load()
        brand_id = await db.create_brand({
            "name": settings.get("store_name") or "My shop",
            "niche": settings.get("niche"), "target_audience": settings.get("target_audience"),
            "example_products": settings.get("example_products"),
            "sell_price_min": settings.get("sell_price_min"), "sell_price_max": settings.get("sell_price_max"),
        })
        await db.add_keywords(brand_id, settings.get("scan_keywords") or [])
    await db.execute("UPDATE products SET brand_id=$1 WHERE workspace_id=:ws AND brand_id IS NULL", brand_id)
    await db.execute("UPDATE jobs SET brand_id=$1 WHERE workspace_id=:ws AND brand_id IS NULL", brand_id)


async def update(workspace_id: int, name: Optional[str] = None, language: Optional[str] = None) -> None:
    await db.system_execute("UPDATE workspaces SET name=COALESCE($2,name), language=COALESCE($3,language) WHERE id=$1",
                            workspace_id, name, language)


async def erase(workspace_id: int) -> None:
    """Deletes a shop with everything in it, and its members who have no other shop."""
    if workspace_id == OWNER_WORKSPACE:
        raise ValueError("The platform owner's shop cannot be deleted")
    async with db.transaction() as conn:
        product_ids = [r["id"] for r in await conn.fetch("SELECT id FROM products WHERE workspace_id=$1", workspace_id)]
        members = [r["user_id"] for r in await conn.fetch(
            "SELECT user_id FROM workspace_members WHERE workspace_id=$1", workspace_id)]
        for table in reversed(migrations.TENANT_TABLES):
            await conn.execute(f"DELETE FROM {table} WHERE workspace_id=$1", workspace_id)
        await conn.execute("DELETE FROM workspaces WHERE id=$1", workspace_id)
        await conn.execute("""DELETE FROM users WHERE id = ANY($1::int[])
                              AND NOT EXISTS (SELECT 1 FROM workspace_members m WHERE m.user_id = users.id)""", members)
    for pid in product_ids:
        (CLEANED_DIR / f"cleaned_{pid}.jpg").unlink(missing_ok=True)
    shutil.rmtree(shop_dir(workspace_id), ignore_errors=True)
    log.info("Workspace %s deleted at %s", workspace_id, datetime.now(timezone.utc).isoformat())
