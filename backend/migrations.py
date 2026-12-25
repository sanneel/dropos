"""Turns a single shop database into a multi shop one, and keeps new ones up to date.

Runs on every start inside the init transaction. Schema steps are idempotent, data
moves are recorded in schema_migrations so they happen once. Nothing is dropped:
the old settings and admin_users tables stay as they were, unused."""

import json
import logging
import os
from datetime import datetime, timezone

import crypto
from config.runtime import CONNECTION_KEYS, PLATFORM_ENV, PLATFORM_KEYS

log = logging.getLogger(__name__)

# Tables from the single shop version. Their rows belong to workspace 1.
_ORIGINAL_TABLES = (
    "products", "products_raw", "pipeline_products", "jobs", "post_log", "comment_reply_log",
    "ai_recommendations", "brands", "brand_keywords", "activity_log", "inbox_messages", "enrichment_log",
)
# Deleting a workspace empties all of these. The guard in database.py covers them too.
TENANT_TABLES = _ORIGINAL_TABLES + ("workspace_settings", "instagram_accounts", "instagram_pending", "webhook_events",
                                   "conversations", "messages", "order_cards", "ai_usage", "posts", "orders", "instagram_syncs", "shop_facts")

_UNIQUE_PER_WORKSPACE = (
    ("products", "source_id"),
    ("inbox_messages", "external_id"),
    ("comment_reply_log", "comment_id"),
    ("brands", "slug"),
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _once(conn, name: str) -> bool:
    return bool(await conn.fetchval(
        "INSERT INTO schema_migrations (name, applied_at) VALUES ($1, now()) ON CONFLICT DO NOTHING RETURNING name", name))


async def run(conn) -> None:
    await _accounts_schema(conn)
    await _meta_schema(conn)
    await _inbox_schema(conn)
    await _cook_schema(conn)
    await _orders_schema(conn)
    await _sync_schema(conn)
    await _scope_tables(conn)
    await _unique_per_workspace(conn)
    if await _once(conn, "move_single_shop_to_workspace_1"):
        await _move_single_shop(conn)
    if await _once(conn, "inbox_messages_to_conversations"):
        await _move_inbox(conn)
    if await _once(conn, "posted_products_to_posts"):
        await _move_posts(conn)
    await _admin_from_env(conn)


async def _accounts_schema(conn) -> None:
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL);

        CREATE TABLE IF NOT EXISTS workspaces (
            id         SERIAL PRIMARY KEY,
            name       TEXT NOT NULL,
            language   TEXT NOT NULL DEFAULT 'en' CHECK (language IN ('en', 'ka')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE TABLE IF NOT EXISTS users (
            id            SERIAL PRIMARY KEY,
            email         TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE TABLE IF NOT EXISTS workspace_members (
            user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            role         TEXT NOT NULL DEFAULT 'owner',
            PRIMARY KEY (user_id, workspace_id)
        );
        CREATE TABLE IF NOT EXISTS revoked_sessions (
            jti        TEXT PRIMARY KEY,
            expires_at TIMESTAMPTZ NOT NULL
        );
        CREATE TABLE IF NOT EXISTS workspace_settings (
            workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            key          TEXT NOT NULL,
            value        TEXT,
            PRIMARY KEY (workspace_id, key)
        );
        CREATE TABLE IF NOT EXISTS instagram_accounts (
            id                 SERIAL PRIMARY KEY,
            workspace_id       INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            ig_user_id         TEXT NOT NULL UNIQUE,
            scoped_id          TEXT NOT NULL DEFAULT '',
            username           TEXT NOT NULL DEFAULT '',
            token_encrypted    TEXT NOT NULL DEFAULT '',
            token_expires_at   TIMESTAMPTZ,
            token_refreshed_at TIMESTAMPTZ,
            login_type         TEXT NOT NULL CHECK (login_type IN ('unified', 'instagram', 'pasted')),
            scopes             TEXT NOT NULL DEFAULT '[]',
            meta_user_id       TEXT NOT NULL DEFAULT '',
            client_business_id TEXT NOT NULL DEFAULT '',
            status             TEXT NOT NULL DEFAULT 'connected',
            connected_at       TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS idx_ig_accounts_ws ON instagram_accounts(workspace_id);
    """)
    await conn.execute("INSERT INTO workspaces (id, name) VALUES (1, 'My shop') ON CONFLICT DO NOTHING")
    await conn.execute("SELECT setval('workspaces_id_seq', (SELECT MAX(id) FROM workspaces))")


async def _meta_schema(conn) -> None:
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS instagram_pending (
            workspace_id    INTEGER PRIMARY KEY REFERENCES workspaces(id) ON DELETE CASCADE,
            grant_encrypted TEXT NOT NULL,
            accounts        TEXT NOT NULL,
            expires_at      TIMESTAMPTZ NOT NULL
        );
        CREATE TABLE IF NOT EXISTS webhook_events (
            id           BIGSERIAL PRIMARY KEY,
            workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            payload      TEXT NOT NULL,
            attempts     INTEGER NOT NULL DEFAULT 0,
            next_try_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            received_at  TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS idx_webhook_events_due ON webhook_events(next_try_at, id);
        CREATE TABLE IF NOT EXISTS deletion_requests (
            code         TEXT PRIMARY KEY,
            status       TEXT NOT NULL CHECK (status IN ('done', 'manual')),
            requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            finished_at  TIMESTAMPTZ
        );
    """)


async def _inbox_schema(conn) -> None:
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS conversations (
            id               BIGSERIAL PRIMARY KEY,
            workspace_id     INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            ig_user_id       TEXT NOT NULL DEFAULT '',
            channel          TEXT NOT NULL DEFAULT 'dm' CHECK (channel IN ('dm', 'comment', 'private_dm', 'private_comment')),
            customer_id      TEXT NOT NULL,
            username         TEXT NOT NULL DEFAULT '',
            name             TEXT NOT NULL DEFAULT '',
            thread_ref       TEXT NOT NULL DEFAULT '',
            status           TEXT NOT NULL DEFAULT 'ai' CHECK (status IN ('ai', 'needs_you', 'done')),
            reason           TEXT NOT NULL DEFAULT '',
            unread           INTEGER NOT NULL DEFAULT 0,
            is_lead          BOOLEAN NOT NULL DEFAULT FALSE,
            ai_paused        BOOLEAN NOT NULL DEFAULT FALSE,
            ai_due_at        TIMESTAMPTZ,
            ai_locked_until  TIMESTAMPTZ,
            last_message_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_customer_at TIMESTAMPTZ,
            created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (workspace_id, channel, customer_id)
        );
        CREATE INDEX IF NOT EXISTS idx_conversations_list ON conversations(workspace_id, last_message_at DESC);
        CREATE INDEX IF NOT EXISTS idx_conversations_due ON conversations(ai_due_at) WHERE ai_due_at IS NOT NULL;

        CREATE TABLE IF NOT EXISTS messages (
            id              BIGSERIAL PRIMARY KEY,
            workspace_id    INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            conversation_id BIGINT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            direction       TEXT NOT NULL CHECK (direction IN ('in', 'out')),
            author          TEXT NOT NULL CHECK (author IN ('customer', 'ai', 'owner')),
            text            TEXT NOT NULL DEFAULT '',
            attachments     TEXT NOT NULL DEFAULT '[]',
            meta_id         TEXT,
            reply_to        TEXT NOT NULL DEFAULT '',
            product_id      INTEGER,
            status          TEXT NOT NULL DEFAULT 'received'
                            CHECK (status IN ('received', 'draft', 'sending', 'sent', 'failed', 'deleted')),
            error           TEXT NOT NULL DEFAULT '',
            sent_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (workspace_id, meta_id)
        );
        CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, id);

        CREATE TABLE IF NOT EXISTS order_cards (
            conversation_id BIGINT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
            workspace_id    INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            name            TEXT NOT NULL DEFAULT '',
            phone           TEXT NOT NULL DEFAULT '',
            address         TEXT NOT NULL DEFAULT '',
            product         TEXT NOT NULL DEFAULT '',
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE TABLE IF NOT EXISTS ai_usage (
            workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            day          DATE NOT NULL,
            replies      INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (workspace_id, day)
        );
    """)


async def _cook_schema(conn) -> None:
    await conn.execute("""
        ALTER TABLE products ADD COLUMN IF NOT EXISTS instagram_url TEXT DEFAULT '';
        ALTER TABLE products ADD COLUMN IF NOT EXISTS instagram_media_id TEXT DEFAULT '';
        ALTER TABLE jobs ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT '';
        ALTER TABLE ai_usage ADD COLUMN IF NOT EXISTS tasks INTEGER NOT NULL DEFAULT 0;
        CREATE TABLE IF NOT EXISTS posts (
            id           BIGSERIAL PRIMARY KEY,
            workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            product_id   INTEGER REFERENCES products(id) ON DELETE SET NULL,
            title        TEXT NOT NULL DEFAULT '',
            caption      TEXT NOT NULL DEFAULT '',
            images       TEXT NOT NULL DEFAULT '[]',
            status       TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled', 'posting', 'posted', 'failed')),
            scheduled_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            posted_at    TIMESTAMPTZ,
            url          TEXT NOT NULL DEFAULT '',
            media_id     TEXT NOT NULL DEFAULT '',
            error        TEXT NOT NULL DEFAULT '',
            detail       TEXT NOT NULL DEFAULT '',
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS idx_posts_shop ON posts(workspace_id, id DESC);
        CREATE INDEX IF NOT EXISTS idx_posts_due ON posts(scheduled_at) WHERE status = 'scheduled';
    """)


async def _orders_schema(conn) -> None:
    await conn.execute("""
        ALTER TABLE conversations ADD COLUMN IF NOT EXISTS photo_url TEXT NOT NULL DEFAULT '';
        ALTER TABLE conversations ADD COLUMN IF NOT EXISTS photo_at TIMESTAMPTZ;
        CREATE TABLE IF NOT EXISTS orders (
            id              BIGSERIAL PRIMARY KEY,
            workspace_id    INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            number          INTEGER NOT NULL,
            conversation_id BIGINT REFERENCES conversations(id) ON DELETE SET NULL,
            product_id      INTEGER REFERENCES products(id) ON DELETE SET NULL,
            title           TEXT NOT NULL,
            total           NUMERIC(12, 2) NOT NULL CHECK (total >= 0),
            name            TEXT NOT NULL DEFAULT '',
            phone           TEXT NOT NULL DEFAULT '',
            address         TEXT NOT NULL DEFAULT '',
            status          TEXT NOT NULL DEFAULT 'to_pack' CHECK (status IN ('to_pack', 'packing', 'shipped', 'cancelled')),
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (workspace_id, number)
        );
        CREATE INDEX IF NOT EXISTS idx_orders_shop ON orders(workspace_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_orders_conversation ON orders(conversation_id);
    """)


async def _sync_schema(conn) -> None:
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS instagram_syncs (
            workspace_id INTEGER PRIMARY KEY REFERENCES workspaces(id) ON DELETE CASCADE,
            ig_user_id   TEXT NOT NULL,
            status       TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'running', 'done')),
            chats        TEXT NOT NULL DEFAULT 'waiting',
            posts        TEXT NOT NULL DEFAULT 'waiting',
            chats_until  TIMESTAMPTZ
        );
        ALTER TABLE instagram_syncs ADD COLUMN IF NOT EXISTS posts_at TIMESTAMPTZ;
        ALTER TABLE posts ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT '';
        ALTER TABLE posts ADD COLUMN IF NOT EXISTS found_price DOUBLE PRECISION;
        ALTER TABLE posts ADD COLUMN IF NOT EXISTS learned BOOLEAN NOT NULL DEFAULT FALSE;
        ALTER TABLE instagram_syncs ADD COLUMN IF NOT EXISTS facts TEXT NOT NULL DEFAULT 'done';
        ALTER TABLE instagram_syncs ADD COLUMN IF NOT EXISTS learned_message BIGINT NOT NULL DEFAULT 0;
        ALTER TABLE instagram_syncs ADD COLUMN IF NOT EXISTS profile TEXT NOT NULL DEFAULT '';
        CREATE TABLE IF NOT EXISTS shop_facts (
            id           SERIAL PRIMARY KEY,
            workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            topic        TEXT NOT NULL,
            fact         TEXT NOT NULL,
            product_id   INTEGER REFERENCES products(id) ON DELETE CASCADE,
            said_at      TIMESTAMPTZ NOT NULL,
            chats        INTEGER[] NOT NULL DEFAULT '{}',
            status       TEXT NOT NULL CHECK (status IN ('on', 'ask', 'off')),
            by_owner     BOOLEAN NOT NULL DEFAULT FALSE,
            replaces     INTEGER REFERENCES shop_facts(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_shop_facts ON shop_facts(workspace_id, topic);
        CREATE INDEX IF NOT EXISTS idx_posts_media ON posts(workspace_id, media_id) WHERE media_id <> '';
    """)


async def _move_posts(conn) -> None:
    """What was posted before posts had their own table."""
    await conn.execute("""
        INSERT INTO posts (workspace_id, product_id, title, caption, images, status, scheduled_at, posted_at, url, media_id)
        SELECT workspace_id, id, COALESCE(NULLIF(product_name, ''), title_translated, title, ''), COALESCE(caption, ''),
               COALESCE(NULLIF(images_json, ''), '[]'), 'posted', COALESCE(NULLIF(posted_at, '')::timestamptz, now()),
               COALESCE(NULLIF(posted_at, '')::timestamptz, now()), instagram_url, COALESCE(instagram_media_id, '')
        FROM products WHERE stage='LIVE' AND COALESCE(instagram_url, '') <> '' ORDER BY id
    """)


async def _move_inbox(conn) -> None:
    """Copies the flat message list into conversations. The old rows stay."""
    channel = """CASE split_part(external_id, ':', 1) WHEN 'pm' THEN 'private_dm' WHEN 'pc' THEN 'private_comment'
                 ELSE CASE kind WHEN 'comment' THEN 'comment' ELSE 'dm' END END"""
    await conn.execute(f"""
        INSERT INTO conversations (workspace_id, ig_user_id, channel, customer_id, username, thread_ref, status, is_lead,
                                   last_message_at, last_customer_at, created_at)
        SELECT m.workspace_id, COALESCE(MAX(a.ig_user_id), ''), {channel}, m.sender_id, COALESCE(MAX(m.sender_name), ''),
               COALESCE((ARRAY_AGG(m.media_id ORDER BY m.id DESC))[1], ''),
               CASE WHEN bool_and(m.handled = 1) THEN 'done' ELSE 'needs_you' END, bool_or(m.is_lead = 1),
               MAX(m.received_at::timestamptz), MAX(m.received_at::timestamptz), MIN(m.received_at::timestamptz)
        FROM inbox_messages m LEFT JOIN instagram_accounts a ON a.workspace_id = m.workspace_id
        WHERE m.sender_id <> '' GROUP BY m.workspace_id, {channel}, m.sender_id
        ON CONFLICT DO NOTHING
    """)
    await conn.execute(f"""
        INSERT INTO messages (workspace_id, conversation_id, direction, author, text, meta_id, status, sent_at)
        SELECT m.workspace_id, c.id, part.direction, part.author, part.text, part.meta_id, part.status, m.received_at::timestamptz
        FROM inbox_messages m
        JOIN conversations c ON c.workspace_id = m.workspace_id AND c.customer_id = m.sender_id AND c.channel = {channel}
        CROSS JOIN LATERAL (VALUES
            (1, 'in', 'customer', m.text, regexp_replace(m.external_id, '^m:', ''), 'received'),
            (2, 'out', 'ai', m.auto_reply, NULL, 'sent')) AS part(n, direction, author, text, meta_id, status)
        WHERE part.n = 1 OR COALESCE(part.text, '') <> ''
        ORDER BY m.id, part.n
        ON CONFLICT DO NOTHING
    """)


async def _scope_tables(conn) -> None:
    for table in _ORIGINAL_TABLES:
        exists = await conn.fetchval("""SELECT 1 FROM information_schema.columns
            WHERE table_schema=current_schema() AND table_name=$1 AND column_name='workspace_id'""", table)
        if exists:
            continue
        # The default files existing rows under workspace 1. Dropping it afterwards makes
        # an insert that forgets the workspace fail instead of landing in the owner's shop.
        await conn.execute(f"ALTER TABLE {table} ADD COLUMN workspace_id INTEGER NOT NULL DEFAULT 1 REFERENCES workspaces(id)")
        await conn.execute(f"ALTER TABLE {table} ALTER COLUMN workspace_id DROP DEFAULT")
        await conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_ws ON {table}(workspace_id)")
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_products_ws_stage ON products(workspace_id, stage)")


async def _unique_per_workspace(conn) -> None:
    for table, column in _UNIQUE_PER_WORKSPACE:
        names = await conn.fetch("""
            SELECT con.conname FROM pg_constraint con
            JOIN pg_attribute att ON att.attrelid = con.conrelid AND con.conkey = ARRAY[att.attnum]
            WHERE con.conrelid = $1::regclass AND con.contype = 'u' AND att.attname = $2
        """, table, column)
        for row in names:
            await conn.execute(f'ALTER TABLE {table} DROP CONSTRAINT "{row["conname"]}"')
        await conn.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS uq_{table}_ws_{column} ON {table}(workspace_id, {column})")

    if await _once(conn, "number_duplicate_brand_names"):
        await conn.execute("""
            UPDATE brands b SET name = b.name || ' (' || b.id || ')'
            FROM (SELECT id, ROW_NUMBER() OVER (PARTITION BY workspace_id, LOWER(name) ORDER BY id) AS n FROM brands) d
            WHERE d.id = b.id AND d.n > 1
        """)
    await conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_brands_ws_name ON brands(workspace_id, LOWER(name))")


def _parse(value):
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


async def _move_single_shop(conn) -> None:
    old = {r["key"]: r["value"] for r in await conn.fetch("SELECT key, value FROM settings")}
    values = {k: _parse(v) for k, v in old.items()}

    for key, value in old.items():
        if key in PLATFORM_KEYS or key in CONNECTION_KEYS:
            continue
        await conn.execute("""INSERT INTO workspace_settings (workspace_id, key, value) VALUES (1,$1,$2)
                              ON CONFLICT DO NOTHING""", key, value)
    await conn.execute("""INSERT INTO workspace_settings (workspace_id, key, value) VALUES (1,'advanced_mode','true')
                          ON CONFLICT (workspace_id, key) DO UPDATE SET value='true'""")
    if values.get("store_name"):
        await conn.execute("UPDATE workspaces SET name=$1 WHERE id=1", str(values["store_name"])[:80])

    env_names = {}
    for name, key in PLATFORM_ENV.items():
        env_names.setdefault(key, name)
    env_names["instagram_webhook_token"] = "META_WEBHOOK_VERIFY_TOKEN"
    missing = sorted(env_names[k] for k in env_names if values.get(k) and not os.getenv(env_names[k])
                     and not (k == "instagram_webhook_token" and values[k] == "dropos_webhook_secret"))
    if missing:
        log.warning("These platform settings are no longer read from the database. Set them in the environment: %s. "
                    "`python backend/export_platform_env.py` writes them to a file for you.", ", ".join(missing))

    token = "".join(str(values.get("instagram_access_token") or "").split())
    user_id = str(values.get("instagram_user_id") or "").strip()
    if token and user_id:
        def when(key):
            try:
                return datetime.fromisoformat(str(values.get(key)))
            except ValueError:
                return None
        scopes = values.get("instagram_scopes")
        await conn.execute("""
            INSERT INTO instagram_accounts (workspace_id, ig_user_id, scoped_id, username, token_encrypted,
                token_expires_at, token_refreshed_at, login_type, scopes)
            VALUES (1,$1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT DO NOTHING
        """, user_id, str(values.get("instagram_scoped_id") or ""), str(values.get("instagram_username") or ""),
            crypto.encrypt(token), when("instagram_token_expires_at"), when("instagram_token_refreshed_at"),
            "instagram" if values.get("instagram_api_host") == "instagram" else "pasted",
            json.dumps(scopes if isinstance(scopes, list) else []))
        # The token now lives encrypted in instagram_accounts, so the readable copy goes.
        await conn.execute("UPDATE settings SET value='' WHERE key='instagram_access_token'")

    await conn.execute("""
        INSERT INTO users (email, password_hash, created_at)
        SELECT email, password_hash, COALESCE(NULLIF(created_at,'')::timestamptz, now()) FROM admin_users
        ON CONFLICT (email) DO NOTHING
    """)
    await conn.execute("""
        INSERT INTO workspace_members (user_id, workspace_id, role)
        SELECT u.id, 1, 'owner' FROM users u JOIN admin_users a ON a.email = u.email
        ON CONFLICT DO NOTHING
    """)


async def _admin_from_env(conn) -> None:
    email, pw_hash = os.getenv("ADMIN_EMAIL"), os.getenv("ADMIN_PASSWORD_HASH")
    if not (email and pw_hash):
        return
    uid = await conn.fetchval("""
        INSERT INTO users (email, password_hash) VALUES ($1,$2)
        ON CONFLICT (email) DO UPDATE SET password_hash = EXCLUDED.password_hash RETURNING id
    """, email.strip().lower(), pw_hash.strip())
    await conn.execute("INSERT INTO workspace_members (user_id, workspace_id) VALUES ($1,1) ON CONFLICT DO NOTHING", uid)
