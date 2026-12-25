"""Sign up, sign in, logout, account deletion and what production refuses."""
import pytest

import crypto
from config import platform
from conftest import Shop
from database import db


def count(server, table, workspace_id):
    return server.portal.call(db.system_fetchval, f"SELECT COUNT(*) FROM {table} WHERE workspace_id=$1", workspace_id)


def test_anyone_can_open_a_shop_and_sign_in_again(clean):
    shop = Shop(clean, "Nino@Shop.test", "Nino's")
    me = shop.get("/api/auth/me").json()
    assert me["email"] == "nino@shop.test" and me["workspace"]["name"] == "Nino's" and me["workspace"]["id"] == 2
    again = clean.post("/api/auth/login", json={"email": "nino@shop.test", "password": shop.password})
    assert again.status_code == 200 and again.json()["token"] != shop.token
    settings = shop.get("/api/settings").json()
    assert settings["advanced_mode"] is False and settings["store_name"] == "Nino's"


@pytest.mark.parametrize("body, code", [
    ({"email": "nope", "password": "long enough"}, 400),
    ({"email": "a@b.test", "password": "short"}, 400),
    ({"email": "a@b.test", "password": "x" * 73}, 400),
])
def test_bad_sign_ups_are_explained(clean, body, code):
    assert clean.post("/api/auth/signup", json=body).status_code == code


def test_one_email_one_account(shop, clean):
    reply = clean.post("/api/auth/signup", json={"email": shop.email.upper(), "password": "another one"})
    assert reply.status_code == 409


def test_sign_up_is_rate_limited_and_the_header_cannot_dodge_it(clean):
    codes = [clean.post("/api/auth/signup", json={"email": f"u{i}@x.test", "password": "long enough"},
                        headers={"X-Forwarded-For": f"10.0.0.{i}"}).status_code for i in range(7)]
    assert codes[:5] == [200] * 5 and 429 in codes[5:]


def test_guessing_a_password_locks_the_account_for_a_while(shop, clean):
    for _ in range(5):
        assert clean.post("/api/auth/login", json={"email": shop.email, "password": "wrong guess"}).status_code == 401
    assert clean.post("/api/auth/login", json={"email": shop.email, "password": shop.password}).status_code == 429


def test_logout_ends_that_session_only(shop, clean):
    other = clean.post("/api/auth/login", json={"email": shop.email, "password": shop.password}).json()["token"]
    assert shop.post("/api/auth/logout").status_code == 200
    assert shop.get("/api/settings").status_code == 401
    shop.login(other)
    assert shop.get("/api/settings").status_code == 200


def test_deleting_the_account_removes_everything_of_that_shop_only(two_shops, clean):
    a, b = two_shops
    for shop in (a, b):
        shop.add_product()
        shop.connect_instagram(f"1784{shop.id}")
    a_id = a.id
    assert a.post("/api/auth/delete-account", json={"password": "wrong"}).status_code == 403
    assert a.post("/api/auth/delete-account", json={"password": a.password}).status_code == 200
    assert a.get("/api/settings").status_code == 401
    assert clean.post("/api/auth/login", json={"email": a.email, "password": a.password}).status_code == 401
    import migrations
    for table in migrations.TENANT_TABLES:
        assert count(clean, table, a_id) == 0, table
    assert count(clean, "products", b.id) == 1 and b.get("/api/settings").json()["instagram_connected"]


def test_the_first_owner_claims_shop_one_once(clean):
    assert clean.get("/api/auth/status").json() == {"needs_setup": True}
    first = clean.post("/api/auth/setup", json={"email": "owner@dropos.test", "password": "long enough"})
    assert first.status_code == 200
    assert clean.post("/api/auth/setup", json={"email": "late@dropos.test", "password": "long enough"}).status_code == 409
    owner = {"Authorization": f"Bearer {first.json()['token']}"}
    assert clean.get("/api/auth/me", headers=owner).json()["workspace"]["id"] == 1
    assert clean.get("/api/settings", headers=owner).json()["advanced_mode"] is True
    assert clean.post("/api/auth/delete-account", headers=owner, json={"password": "long enough"}).status_code == 409


def test_production_will_not_start_half_configured(monkeypatch):
    assert platform.startup_problems() == []
    monkeypatch.setenv("APP_ENV", "production")
    text = " ".join(platform.startup_problems())
    assert "META_WEBHOOK_VERIFY_TOKEN" in text and "META_APP_SECRET" in text and "TOKEN_ENCRYPTION_KEY" in text
    monkeypatch.setenv("META_WEBHOOK_VERIFY_TOKEN", "dropos_webhook_secret")
    monkeypatch.setenv("META_APP_SECRET", "s")
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", "k")
    assert platform.startup_problems() == ["META_WEBHOOK_VERIFY_TOKEN still has the old public default"]
    monkeypatch.setenv("META_WEBHOOK_VERIFY_TOKEN", "random")
    assert platform.startup_problems() == []
    monkeypatch.setenv("AUTH_DISABLED", "1")
    assert platform.startup_problems() == ["AUTH_DISABLED must not be set in production"]


def test_the_app_itself_refuses_that_start(monkeypatch, server):
    import main
    monkeypatch.setenv("APP_ENV", "production")

    async def start():
        async with main.lifespan(main.app):
            pass
    with pytest.raises(RuntimeError, match="cannot start in production"):
        server.portal.call(start)


def test_tokens_are_encrypted_at_rest_and_keys_can_rotate(shop, clean, monkeypatch):
    from cryptography.fernet import Fernet
    shop.connect_instagram("17841")
    stored = clean.portal.call(db.system_fetchval, "SELECT token_encrypted FROM instagram_accounts")
    assert "TOKEN" not in stored and crypto.decrypt(stored) == "TOKEN-17841"
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", old)
    secret = crypto.encrypt("abc")
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", f"{new},{old}")
    assert crypto.decrypt(secret) == "abc"
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", new)
    assert crypto.decrypt(secret) == ""


def test_a_shop_can_be_renamed_and_switched_to_georgian(shop):
    shop.patch("/api/settings", json={"store_name": "  New name ", "language": "ka"})
    settings = shop.get("/api/settings").json()
    assert settings["store_name"] == "New name" and settings["language"] == "ka"
    assert shop.get("/api/auth/me").json()["workspace"]["name"] == "New name"
    assert shop.patch("/api/settings", json={"language": "xx"}).status_code == 422
