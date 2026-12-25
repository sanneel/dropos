"""Test setup: backend/ on the import path, a throwaway data directory and a
throwaway PostgreSQL. Set TEST_DATABASE_URL to use your own server (its data is
erased), otherwise the bundled pgserver package starts one."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

import httpx
import pytest

BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

os.environ["DROPOS_DATA_DIR"] = tempfile.mkdtemp(prefix="dropos-test-")
for key in list(os.environ):
    if key.startswith(("INSTAGRAM_", "META_", "IG_", "CSSBUY_", "GEMINI", "GROQ", "OPENAI", "ANTHROPIC", "ADMIN_", "SUPABASE_")) \
            or key in ("AUTH_DISABLED", "PUBLIC_BASE_URL", "APP_URL", "APP_ENV", "ENABLE_COMMENTS", "ENABLE_LEGACY_INSTAGRAM"):
        os.environ.pop(key)
os.environ["JWT_SECRET"] = "test-secret-" + "x" * 32
os.environ["DROPOS_BACKGROUND"] = "0"

META_SECRET = "meta-app-secret"


async def _own_database(url: str, worker: str) -> str:
    """With pytest -n each worker gets a database next to the given one."""
    import asyncpg
    conn = await asyncpg.connect(url)
    try:
        name = f"{url.rsplit('/', 1)[1].split('?')[0]}_{worker}"
        if not await conn.fetchval("SELECT 1 FROM pg_database WHERE datname=$1", name):
            await conn.execute(f'CREATE DATABASE "{name}"')
    finally:
        await conn.close()
    return f"{url.rsplit('/', 1)[0]}/{name}"


def _database_url() -> str:
    url = os.getenv("TEST_DATABASE_URL")
    if url:
        worker = os.getenv("PYTEST_XDIST_WORKER")
        return asyncio.run(_own_database(url, worker)) if worker else url
    try:
        import pgserver
    except ImportError:
        return ""
    return pgserver.get_server(tempfile.mkdtemp(prefix="dropos-test-pg-")).get_uri()


@pytest.fixture(scope="session")
def server():
    """The real app against a real database."""
    url = _database_url()
    if not url:
        pytest.skip("Set TEST_DATABASE_URL or install pgserver")
    os.environ["DATABASE_URL"] = url
    from fastapi.testclient import TestClient
    import bcrypt
    import main
    import security
    security.hash_password = lambda pw: bcrypt.hashpw(pw.encode(), bcrypt.gensalt(rounds=4)).decode()
    security._NOBODY = security.hash_password("nobody")
    from routes import auth
    auth.hash_password = security.hash_password
    with TestClient(main.app, base_url="https://dropos.test", follow_redirects=False) as client:
        yield client


class Shop:
    """A signed in owner, plus direct access to that shop's data."""

    def __init__(self, server, email, name):
        self.server, self.email, self.password = server, email, "correct horse"
        reply = server.post("/api/auth/signup", json={"email": email, "password": self.password, "shop_name": name})
        assert reply.status_code == 200, reply.text
        self.login(reply.json()["token"])

    def login(self, token):
        import jwt
        self.token = token
        self.id = jwt.decode(token, options={"verify_signature": False})["ws"]

    def _call(self, method, path, **kw):
        headers = {"Authorization": f"Bearer {self.token}", **kw.pop("headers", {})}
        return self.server.request(method, path, headers=headers, **kw)

    def get(self, path, **kw):
        return self._call("GET", path, **kw)

    def post(self, path, **kw):
        return self._call("POST", path, **kw)

    def patch(self, path, **kw):
        return self._call("PATCH", path, **kw)

    def delete(self, path, **kw):
        return self._call("DELETE", path, **kw)

    def run(self, func, *args, **kwargs):
        """Runs an async function on the server's loop, inside this shop."""
        from tenancy import use_workspace

        async def go():
            with use_workspace(self.id):
                return await func(*args, **kwargs)
        return self.server.portal.call(go)

    def use_old_tools(self):
        from database import db
        self.run(db.update_settings, {"advanced_mode": True})

    def chats(self, show="all"):
        return self.get(f"/api/inbox/conversations?show={show}").json()["items"]

    def chat(self, index=0):
        return self.get(f"/api/inbox/conversations/{self.chats()[index]['id']}").json()

    def texts(self):
        return [m["text"] for c in self.chats() for m in self.get(f"/api/inbox/conversations/{c['id']}").json()["messages"]]

    def add_product(self, **fields):
        from database import db
        product = {"source": "manual", "source_id": f"p{os.urandom(4).hex()}", "title": "Lamp", "product_name": "Lamp",
                   "stage": "REVIEWED", "sell_price_eur": 49, "cost_eur": 12, "images": ["https://cdn.example/lamp.jpg"],
                   **fields}

        async def go():
            await db.insert_product(product, None)
            return await db.fetchval("SELECT id FROM products WHERE workspace_id=:ws AND source_id=$1", product["source_id"])
        return self.run(go)

    def connect_instagram(self, ig_user_id, username="shop", login_type="unified"):
        import instagram_accounts
        return self.run(instagram_accounts.connect, ig_user_id=ig_user_id, username=username, token=f"TOKEN-{ig_user_id}",
                        login_type=login_type)


@pytest.fixture
def clean(server, monkeypatch):
    """Empty database with only the owner's unclaimed shop, and Meta's secret set."""
    import main
    import meta_api
    import security
    from database import db

    async def wipe():
        async with db.transaction() as conn:
            names = [r["tablename"] for r in await conn.fetch(
                "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename <> 'schema_migrations'")]
            await conn.execute("TRUNCATE " + ", ".join(names) + " RESTART IDENTITY CASCADE")
            import migrations
            await migrations.run(conn)
            await conn.execute("INSERT INTO workspace_settings (workspace_id, key, value) VALUES (1,'advanced_mode','true')")
        import workspaces
        from tenancy import use_workspace
        with use_workspace(1):
            await workspaces.ensure_default_brand()
    server.portal.call(wipe)
    main.limiter.reset()
    security._failures.clear()
    monkeypatch.setenv("META_APP_SECRET", META_SECRET)
    # Tests never reach the real Meta
    monkeypatch.setattr(meta_api, "transport", httpx.MockTransport(
        lambda request: httpx.Response(503, json={"error": {"message": "no Meta in tests", "code": 2}})))
    server.cookies.clear()
    return server


@pytest.fixture
def two_shops(clean):
    return Shop(clean, "nino@shop-a.test", "Shop A"), Shop(clean, "luka@shop-b.test", "Shop B")


@pytest.fixture
def shop(clean):
    return Shop(clean, "nino@shop-a.test", "Shop A")
