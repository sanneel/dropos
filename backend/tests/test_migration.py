"""A database from the single shop version keeps everything, in workspace 1."""
import asyncio
import os
from pathlib import Path

import asyncpg
import pytest

import crypto
import migrations

DUMP = (Path(__file__).parent / "fixtures" / "single_shop.sql").read_text(encoding="utf-8")


@pytest.fixture
def old_database(server):
    url = os.environ["DATABASE_URL"]

    def run(coro):
        return asyncio.run(coro)

    async def with_conn(func):
        conn = await asyncpg.connect(url)
        try:
            # Its own schema, so the running app's tables are not touched
            await conn.execute("DROP SCHEMA IF EXISTS old CASCADE; CREATE SCHEMA old; SET search_path TO old")
            await conn.execute(DUMP.replace("public.", "old."))
            return await func(conn)
        finally:
            await conn.execute("DROP SCHEMA IF EXISTS old CASCADE")
            await conn.close()
    return lambda func: run(with_conn(func))


TABLES = ("products", "products_raw", "jobs", "brands", "brand_keywords", "inbox_messages", "comment_reply_log",
          "activity_log", "post_log", "settings", "admin_users")


async def counts(conn):
    return {t: await conn.fetchval(f"SELECT COUNT(*) FROM {t}") for t in TABLES}


def test_nothing_is_lost_and_a_second_run_changes_nothing(old_database):
    async def go(conn):
        before = await counts(conn)
        await migrations.run(conn)
        assert await counts(conn) == before
        for table in migrations._ORIGINAL_TABLES:
            assert not await conn.fetchval(f"SELECT COUNT(*) FROM {table} WHERE workspace_id <> 1"), table

        settings = dict(await conn.fetch("SELECT key, value FROM workspace_settings WHERE workspace_id=1"))
        assert settings["store_name"] == "Tskvili" and settings["advanced_mode"] == "true"
        assert settings["ingest_api_token"] == "old-ingest-token"
        assert not {"gemini_key", "instagram_access_token", "instagram_webhook_token", "cssbuy_password"} & set(settings)

        account = await conn.fetchrow("SELECT * FROM instagram_accounts")
        assert account["workspace_id"] == 1 and account["login_type"] == "instagram" and account["username"] == "tskvili.ge"
        assert crypto.decrypt(account["token_encrypted"]) == "OLD-TOKEN"
        assert await conn.fetchval("SELECT COUNT(*) FROM settings WHERE value LIKE '%OLD-TOKEN%'") == 0
        assert await conn.fetchval("SELECT value FROM settings WHERE key='gemini_key'") == "old-gemini"

        member = await conn.fetchrow("SELECT u.email, u.password_hash, m.workspace_id FROM users u JOIN workspace_members m ON m.user_id=u.id")
        assert member["email"] == "owner@old.test" and member["workspace_id"] == 1
        assert member["password_hash"] == await conn.fetchval("SELECT password_hash FROM admin_users")
        assert len({r["name"].lower() for r in await conn.fetch("SELECT name FROM brands")}) == before["brands"]

        chats = {r["customer_id"]: r for r in await conn.fetch("SELECT * FROM conversations")}
        assert chats["cust-1"]["channel"] == "dm" and chats["cust-1"]["is_lead"] and chats["cust-1"]["ig_user_id"] == "178410"
        assert chats["cust-2"]["channel"] == "comment" and chats["cust-2"]["username"] == "gio"
        moved = await conn.fetch("SELECT text, meta_id FROM messages WHERE conversation_id=$1 ORDER BY id", chats["cust-1"]["id"])
        assert [tuple(m) for m in moved] == [("is it still available", "1"), ("hello?", "2")]

        await conn.execute("UPDATE workspace_settings SET value='New name' WHERE key='store_name'")
        await conn.execute("DELETE FROM workspace_settings WHERE key='niche'")
        await migrations.run(conn)
        assert await conn.fetchval("SELECT value FROM workspace_settings WHERE key='store_name'") == "New name"
        assert not await conn.fetchval("SELECT 1 FROM workspace_settings WHERE key='niche'")
        assert await conn.fetchval("SELECT COUNT(*) FROM messages") == before["inbox_messages"]
        assert await counts(conn) == before and await conn.fetchval("SELECT COUNT(*) FROM users") == 1
    old_database(go)


def test_a_second_shop_may_hold_the_same_product_and_forgetting_the_shop_fails(old_database):
    async def go(conn):
        await migrations.run(conn)
        await conn.execute("INSERT INTO workspaces (name) VALUES ('Second')")
        await conn.execute("INSERT INTO products (source_id, workspace_id) VALUES ('1688_1', 2)")
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute("INSERT INTO products (source_id, workspace_id) VALUES ('1688_1', 2)")
        with pytest.raises(asyncpg.NotNullViolationError):
            await conn.execute("INSERT INTO products (source_id) VALUES ('x')")
    old_database(go)
