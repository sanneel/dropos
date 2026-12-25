"""One-click connect with Unified Login, the webhook queue and Meta's callbacks.
Answers follow https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login"""
import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

import instagram
import instagram_accounts
import instagram_connect
import meta_api
import shop_settings
import webhook_queue
from conftest import META_SECRET
from database import db
from routes import instagram as routes
from test_isolation import deliver, dm


class Meta:
    def __init__(self):
        self.calls = []
        self.accounts = [{"id": "178411", "username": "real.shop"}]
        self.expires_in = 5184000
        self.needs_redirect_uri = False
        self.dead_tokens = set()

    def find(self, method, path):
        return [c for c in self.calls if c.method == method and c.url.path.endswith(path)]

    def __call__(self, request):
        self.calls.append(request)
        assert request.url.host == "graph.facebook.com" and request.url.path.startswith("/v27.0/")
        q, path = request.url.params, request.url.path.removeprefix("/v27.0/")

        def error(code, status=400):
            return httpx.Response(status, json={"error": {"message": "no", "type": "OAuthException", "code": code}})
        if path == "oauth/access_token":
            if q["client_secret"] != META_SECRET or q["code"] != "good-code":
                return error(1)
            if self.needs_redirect_uri and "redirect_uri" not in q:
                return error(191)
            return httpx.Response(200, json={"access_token": "BISU-1", "token_type": "bearer",
                                             **({"expires_in": self.expires_in} if self.expires_in else {})})
        if q.get("access_token") in self.dead_tokens:
            return error(190)
        if path == "me":
            return httpx.Response(200, json={"id": "system-user-1", "client_business_id": "biz-1"})
        if path == "me/assigned_instagram_accounts":
            half = self.accounts[:1] if "after" not in q else self.accounts[1:]
            paging = {"cursors": {"after": "x"}, **({"next": "https://…"} if "after" not in q and len(self.accounts) > 1 else {})}
            return httpx.Response(200, json={"data": half, "paging": paging})
        if path.endswith("/subscribed_apps"):
            return httpx.Response(200, json={"success": True})
        return error(100)


@pytest.fixture
def meta(shop, monkeypatch):
    fake = Meta()
    monkeypatch.setenv("META_APP_ID", "app-1")
    monkeypatch.setenv("META_CONFIG_ID", "config-1")
    monkeypatch.setattr(meta_api, "transport", httpx.MockTransport(fake))
    return fake


def connect(shop, code="good-code"):
    url = shop.post("/api/instagram/oauth/start").json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    return shop.server.get("/api/instagram/oauth/callback", params={"code": code, "state": state}).headers["location"]


def signed(user_id, secret=META_SECRET):
    body = base64.urlsafe_b64encode(json.dumps({"algorithm": "HMAC-SHA256", "user_id": user_id}).encode()).rstrip(b"=").decode()
    digest = hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()
    return {"signed_request": base64.urlsafe_b64encode(digest).rstrip(b"=").decode() + "." + body}


def account(shop):
    return shop.run(instagram_accounts.get)


def queued(shop):
    return shop.server.portal.call(db.system_fetchval, "SELECT COUNT(*) FROM webhook_events")


def test_login_opens_the_unified_dialog(shop, meta):
    url = urlsplit(shop.post("/api/instagram/oauth/start").json()["url"])
    q = parse_qs(url.query)
    assert url.netloc + url.path == "www.facebook.com/dialog/oauth"
    assert q["client_id"] == ["app-1"] and q["config_id"] == ["config-1"] and q["response_type"] == ["code"]
    assert q["redirect_uri"] == ["https://dropos.test/api/instagram/oauth/callback"]
    assert "scope" not in q, "permissions live in the configuration"


def test_one_account_connects_straight_away(shop, meta):
    assert connect(shop) == "/?ig=connected#settings/instagram"
    saved = account(shop)
    assert saved["ig_user_id"] == "178411" and saved["access_token"] == "BISU-1" and saved["login_type"] == "unified"
    assert saved["client_business_id"] == "biz-1" and saved["meta_user_id"] == "system-user-1"
    assert saved["token_expires_at"] > datetime.now(timezone.utc) + timedelta(days=59)
    [sub] = meta.find("POST", "/178411/subscribed_apps")
    assert sub.url.params["subscribed_fields"] == "messages"
    assert instagram._graph(shop.run(shop_settings.load)) == "https://graph.facebook.com/v27.0"
    status = shop.get("/api/settings").json()["instagram"]
    assert status["connected"] and status["username"] == "real.shop"


def test_a_token_without_expiry_is_kept_without_one(shop, meta):
    meta.expires_in = None
    connect(shop)
    assert account(shop)["token_expires_at"] is None


def test_the_redirect_address_is_added_when_meta_asks_for_it(shop, meta):
    meta.needs_redirect_uri = True
    assert connect(shop).startswith("/?ig=connected")
    first, second = meta.find("GET", "/oauth/access_token")
    assert "redirect_uri" not in first.url.params
    assert second.url.params["redirect_uri"] == "https://dropos.test/api/instagram/oauth/callback"


def test_a_bad_code_connects_nothing(shop, meta):
    assert connect(shop, "bad").startswith("/?ig=failed")
    assert account(shop) is None


def test_no_shared_account_is_explained(shop, meta):
    meta.accounts = []
    assert connect(shop).startswith("/?ig=no_account")


def test_with_several_accounts_the_owner_chooses(shop, meta):
    meta.accounts = [{"id": "1", "username": "one"}, {"id": "2", "username": "two"}]
    assert connect(shop).startswith("/?ig=choose")
    assert account(shop) is None
    settings = shop.get("/api/settings")
    assert [a["username"] for a in settings.json()["instagram"]["choose"]] == ["one", "two"]
    assert "BISU-1" not in settings.text
    assert "BISU" not in shop.run(db.fetchval, "SELECT grant_encrypted FROM instagram_pending WHERE workspace_id=:ws")
    assert shop.post("/api/instagram/oauth/choose", json={"id": "3"}).status_code == 410
    assert shop.post("/api/instagram/oauth/choose", json={"id": "2"}).status_code == 200
    assert account(shop)["username"] == "two"
    assert shop.get("/api/settings").json()["instagram"]["choose"] == []
    assert shop.post("/api/instagram/oauth/choose", json={"id": "1"}).status_code == 410


def test_disconnect_turns_notifications_off(shop, meta):
    connect(shop)
    shop.post("/api/instagram/oauth/disconnect")
    assert meta.find("DELETE", "/178411/subscribed_apps") and account(shop)["access_token"] == ""


def test_a_dead_token_asks_for_a_new_connection_and_is_never_refreshed(shop, meta):
    connect(shop)
    shop.server.portal.call(instagram_connect.check_accounts)
    assert account(shop)["status"] == "connected"
    meta.dead_tokens = {"BISU-1"}
    shop.server.portal.call(instagram_connect.check_accounts)
    assert account(shop)["status"] == "revoked"
    assert shop.get("/api/settings").json()["instagram"]["needs_reconnect"]
    assert not meta.find("GET", "/refresh_access_token")


def test_an_expired_token_is_noticed(shop, meta):
    connect(shop)
    shop.run(db.execute, "UPDATE instagram_accounts SET token_expires_at=now() - interval '1 hour' WHERE workspace_id=:ws")
    shop.server.portal.call(instagram_connect.check_accounts)
    assert account(shop)["status"] == "expired"


def test_deauthorize_finds_the_right_shop(two_shops, clean):
    a, b = two_shops
    a.connect_instagram("1")
    b.connect_instagram("2")
    assert clean.post("/api/instagram/oauth/deauthorize", data=signed("2", "wrong")).status_code == 400
    assert account(b)["status"] == "connected"
    clean.post("/api/instagram/oauth/deauthorize", data=signed("2"))
    assert account(b)["status"] == "revoked" and account(a)["status"] == "connected"


def test_deauthorize_with_an_unknown_id_checks_every_token(shop, meta):
    connect(shop)
    meta.dead_tokens = {"BISU-1"}
    assert shop.server.post("/api/instagram/oauth/deauthorize", data=signed("somebody")).status_code == 200
    assert account(shop)["status"] == "revoked"


def test_data_deletion_really_deletes_and_shows_a_page(two_shops, clean):
    a, b = two_shops
    for shop, ig in ((a, "1"), (b, "2")):
        shop.connect_instagram(ig)
        deliver(clean, dm(ig, "I want to order, my number is 555", mid=f"m{ig}"))
        shop.run(webhook_queue.store, {"object": "instagram", "entry": [{"id": ig}]})
    reply = clean.post("/api/instagram/oauth/data-deletion", data=signed("1")).json()
    assert reply["confirmation_code"].isalnum()
    assert account(a) is None and a.get("/api/inbox?all=true").json()["items"] == []
    assert "555" not in a.get("/api/activity").text
    assert account(b)["status"] == "connected" and len(b.get("/api/inbox?all=true").json()["items"]) == 1
    assert queued(b) == 1
    page = clean.get(urlsplit(reply["url"]).path)
    assert page.status_code == 200 and "have been deleted" in page.text and reply["confirmation_code"] in page.text
    assert clean.get("/data-deletion/nope").status_code == 404


def test_a_deletion_request_we_cannot_match_does_not_claim_success(two_shops, clean):
    a, _ = two_shops
    a.connect_instagram("1")
    reply = clean.post("/api/instagram/oauth/data-deletion", data=signed("stranger")).json()
    assert account(a)["status"] == "connected"
    page = clean.get(urlsplit(reply["url"]).path).text
    assert "by hand" in page and "have been deleted" not in page
    kinds = clean.portal.call(db.system_fetch, "SELECT workspace_id FROM activity_log WHERE kind='platform'")
    assert [r["workspace_id"] for r in kinds] == [1]


def test_events_survive_a_crash_between_receiving_and_handling(shop, clean, monkeypatch):
    shop.connect_instagram("1")
    real = routes.handle_event

    async def crash(entry):
        raise RuntimeError("secret text of the message")
    monkeypatch.setattr(routes, "handle_event", crash)
    assert deliver(clean, dm("1", "hello")).status_code == 200
    assert queued(shop) == 1
    assert clean.portal.call(webhook_queue.drain, real) == 0, "waits before trying again"
    clean.portal.call(db.system_execute, "UPDATE webhook_events SET next_try_at=now()")
    assert clean.portal.call(webhook_queue.drain, real) == 1
    assert queued(shop) == 0
    assert [m["text"] for m in shop.get("/api/inbox?all=true").json()["items"]] == ["hello"]


def test_the_same_message_twice_is_stored_once(shop, clean):
    shop.connect_instagram("1")
    for _ in range(3):
        deliver(clean, dm("1", "hello", mid="same"))
    assert len(shop.get("/api/inbox?all=true").json()["items"]) == 1


def test_one_delivery_may_carry_messages_for_several_shops(two_shops, clean):
    a, b = two_shops
    a.connect_instagram("1")
    b.connect_instagram("2")
    both = dm("1", "for a", mid="x1")
    both["entry"] += dm("2", "for b", mid="x2")["entry"] + dm("3", "for nobody", mid="x3")["entry"]
    deliver(clean, both)
    texts = [[m["text"] for m in s.get("/api/inbox?all=true").json()["items"]] for s in (a, b)]
    assert texts == [["for a"], ["for b"]] and queued(a) == 0
