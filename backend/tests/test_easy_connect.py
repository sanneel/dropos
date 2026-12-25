"""One-click Instagram connect with Instagram Login (META_LOGIN_MODE=instagram)
and the import routes, through the real app.

Instagram's servers are replaced by a stand-in that answers the way Meta's
documentation says they do."""
import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

import fx
import instagram
import instagram_accounts
import instagram_oauth
import link_import
import meta_api
import shop_settings
from database import db

APP_ID, APP_SECRET = "1234567890", "ig-app-secret"


class Instagram:
    """Stand-in for api.instagram.com and graph.instagram.com."""

    def __init__(self):
        self.calls = []
        self.refresh_reply = (200, {"access_token": "LONG-2", "token_type": "bearer", "expires_in": 5184000})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        url = request.url
        if url.host == "api.instagram.com" and url.path == "/oauth/access_token":
            return httpx.Response(200, json={"data": [{"access_token": "SHORT", "user_id": "111",
                                                       "permissions": ",".join(instagram_oauth.scopes())}]})
        if url.host == "graph.instagram.com" and url.path == "/access_token":
            return httpx.Response(200, json={"access_token": "LONG-1", "token_type": "bearer", "expires_in": 5184000})
        if url.host == "graph.instagram.com" and url.path == "/refresh_access_token":
            return httpx.Response(self.refresh_reply[0], json=self.refresh_reply[1])
        if url.host == "graph.instagram.com" and url.path.endswith("/me/subscribed_apps"):
            return httpx.Response(200, json={"success": True})
        if url.host == "graph.instagram.com" and url.path.endswith("/me"):
            return httpx.Response(200, json={"id": "scoped-1", "user_id": "17841400000000000", "username": "real.shop",
                                             "account_type": "BUSINESS", "followers_count": 321})
        return httpx.Response(400, json={"error": {"message": "unexpected call", "code": 1}})

    def find(self, path_end):
        return next(c for c in self.calls if c.url.path.endswith(path_end))

    def at(self, host, path):
        return next(c for c in self.calls if c.url.host == host and c.url.path == path)


@pytest.fixture
def app(shop, monkeypatch):
    ig = Instagram()
    monkeypatch.setenv("META_LOGIN_MODE", "instagram")
    monkeypatch.setenv("INSTAGRAM_APP_ID", APP_ID)
    monkeypatch.setenv("INSTAGRAM_APP_SECRET", APP_SECRET)
    monkeypatch.setattr(meta_api, "transport", httpx.MockTransport(ig))
    # Fixed exchange rates, so no test depends on the National Bank's feed.
    fx._state.update(rates={"USD": 2.7, "EUR": 3.1}, date="2026-01-01", fetched_at=time.time(), approximate=False)
    shop.use_old_tools()
    return shop, ig


def account(shop):
    return shop.run(instagram_accounts.get)


def age(shop, days_left, last_refresh_days_ago):
    now = datetime.now(timezone.utc)
    shop.run(db.execute, "UPDATE instagram_accounts SET token_expires_at=$1, token_refreshed_at=$2 WHERE workspace_id=:ws",
             now + timedelta(days=days_left), now - timedelta(days=last_refresh_days_ago))


def renew(shop):
    return shop.run(instagram_oauth.refresh_if_due, account(shop))


def connect(shop):
    start = shop.post("/api/instagram/oauth/start").json()["url"]
    state = parse_qs(urlsplit(start).query)["state"][0]
    return shop.server.get("/api/instagram/oauth/callback", params={"code": "abc123#_", "state": state})


def signed(payload):
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
    sig = base64.urlsafe_b64encode(hmac.new(APP_SECRET.encode(), body.encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
    return f"{sig}.{body}"


# ── the Connect button ────────────────────────────────────────────────────────

def test_before_the_platform_setup_the_button_explains_what_is_missing(app, monkeypatch):
    shop, _ = app
    monkeypatch.delenv("INSTAGRAM_APP_SECRET")
    assert shop.post("/api/instagram/oauth/start").status_code == 409
    status = shop.get("/api/settings").json()["instagram"]
    assert status["ready"] is False and status["connected"] is False


def test_connect_sends_the_merchant_to_instagram_with_the_right_request(app):
    shop, _ = app
    resp = shop.post("/api/instagram/oauth/start")
    url = urlsplit(resp.json()["url"])
    query = parse_qs(url.query)
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://www.instagram.com/oauth/authorize"
    assert query["client_id"] == [APP_ID]
    assert query["redirect_uri"] == ["https://dropos.test/api/instagram/oauth/callback"]
    assert query["response_type"] == ["code"]
    assert query["scope"] == ["instagram_business_basic,instagram_business_content_publish,instagram_business_manage_messages"], \
        "comments are off, so no permission is asked for them"
    cookie = resp.headers["set-cookie"]
    assert "dropos_ig_state=" in cookie and "HttpOnly" in cookie and "Secure" in cookie
    assert APP_SECRET not in resp.text


def test_the_start_call_needs_a_signed_in_owner(app):
    shop, _ = app
    server = shop.server
    assert server.post("/api/instagram/oauth/start").status_code == 401
    assert server.post("/api/import/link", json={"text": "https://shop.example/x"}).status_code == 401
    assert server.get("/api/import/button").status_code == 401


def test_coming_back_from_instagram_connects_the_shop(app):
    shop, ig = app
    resp = connect(shop)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/app?ig=connected#settings/instagram"

    exchange = parse_qs(ig.at("api.instagram.com", "/oauth/access_token").content.decode())
    assert exchange["code"] == ["abc123"], 'the "#_" Instagram appends is removed'
    assert exchange["grant_type"] == ["authorization_code"]
    assert exchange["redirect_uri"] == ["https://dropos.test/api/instagram/oauth/callback"]
    assert exchange["client_secret"] == [APP_SECRET]
    long_lived = ig.at("graph.instagram.com", "/access_token")
    assert long_lived.url.params["grant_type"] == "ig_exchange_token"
    assert ig.find("/me/subscribed_apps").url.params["subscribed_fields"] == "messages"

    saved = account(shop)
    assert saved["access_token"] == "LONG-1" and saved["login_type"] == "instagram"
    assert saved["ig_user_id"] == "17841400000000000" and saved["username"] == "real.shop"
    assert saved["token_expires_at"] > datetime.now(timezone.utc) + timedelta(days=58)

    public = shop.get("/api/settings").json()
    assert public["instagram_connected"] is True and public["instagram_mode"] == "graph"
    assert public["instagram"]["connected"] is True and public["instagram"]["username"] == "real.shop"
    assert "LONG-1" not in json.dumps(public), "the token never leaves the server"
    # Posting and replies now talk to Instagram's own host.
    assert instagram._graph(shop.run(shop_settings.load)).startswith("https://graph.instagram.com/v")
    assert instagram._graph({}).startswith("https://graph.facebook.com/v")


def test_a_forged_stale_or_stolen_callback_is_refused(app):
    shop, _ = app
    start = shop.post("/api/instagram/oauth/start").json()["url"]
    state = parse_qs(urlsplit(start).query)["state"][0]

    # another browser (no cookie) cannot finish someone else's connection
    shop.server.cookies.clear()
    assert shop.server.get("/api/instagram/oauth/callback", params={"code": "x", "state": state}).headers["location"].startswith("/app?ig=expired")
    # a made-up state
    assert shop.get("/api/instagram/oauth/callback", params={"code": "x", "state": "nope"}).headers["location"].startswith("/app?ig=expired")
    # a state signed for something else
    token = shop.token
    assert shop.get("/api/instagram/oauth/callback", params={"code": "x", "state": token}).headers["location"].startswith("/app?ig=expired")
    assert account(shop) is None


def test_cancelling_on_instagram_changes_nothing(app):
    shop, _ = app
    resp = shop.get("/api/instagram/oauth/callback", params={"error": "access_denied", "error_reason": "user_denied"})
    assert resp.headers["location"] == "/app?ig=cancelled#settings/instagram"
    assert account(shop) is None


def test_disconnect_forgets_the_token(app):
    shop, ig = app
    connect(shop)
    assert shop.post("/api/instagram/oauth/disconnect").json() == {"ok": True}
    assert account(shop)["access_token"] == ""
    assert any(c.method == "DELETE" and c.url.path.endswith("/me/subscribed_apps") for c in ig.calls)
    status = shop.get("/api/settings").json()["instagram"]
    assert status["connected"] is False and status["needs_reconnect"] is False


# ── the connection keeps itself alive ─────────────────────────────────────────

def test_a_fresh_token_is_left_alone_and_an_ageing_one_is_renewed(app):
    shop, ig = app
    connect(shop)
    assert renew(shop) == "fresh"
    age(shop, days_left=10, last_refresh_days_ago=2)
    assert renew(shop) == "renewed"
    assert account(shop)["access_token"] == "LONG-2"
    refresh = ig.find("/refresh_access_token")
    assert refresh.url.params["grant_type"] == "ig_refresh_token" and refresh.url.params["access_token"] == "LONG-1"
    assert account(shop)["token_expires_at"] > datetime.now(timezone.utc) + timedelta(days=58)


def test_when_instagram_withdraws_access_the_shop_is_asked_to_reconnect(app):
    shop, ig = app
    connect(shop)
    age(shop, days_left=10, last_refresh_days_ago=2)
    ig.refresh_reply = (400, {"error": {"message": "Error validating access token", "type": "OAuthException", "code": 190}})
    assert renew(shop) == "revoked"
    status = shop.get("/api/settings").json()["instagram"]
    assert status["connected"] is False and status["needs_reconnect"] is True
    # one press brings it back
    assert connect(shop).headers["location"].startswith("/app?ig=connected")
    assert shop.get("/api/settings").json()["instagram"]["needs_reconnect"] is False


def test_a_network_hiccup_during_renewal_keeps_the_working_token(app):
    shop, ig = app
    connect(shop)
    age(shop, days_left=10, last_refresh_days_ago=2)
    ig.refresh_reply = (500, {"error": {"message": "temporarily unavailable", "code": 2}})
    assert renew(shop) == "failed"
    assert account(shop)["access_token"] == "LONG-1"


def test_the_renewal_round_covers_every_shop(app, clean):
    from conftest import Shop
    shop, ig = app
    other = Shop(clean, "luka@shop-b.test", "Shop B")
    connect(shop)
    other.connect_instagram("555", login_type="instagram")
    age(shop, 10, 2)
    age(other, 10, 2)
    clean.portal.call(instagram_oauth.check_all)
    assert account(shop)["access_token"] == account(other)["access_token"] == "LONG-2"
    sent = {c.url.params["access_token"] for c in ig.calls if c.url.path == "/refresh_access_token"}
    assert sent == {"LONG-1", "TOKEN-555"}


# ── calls Meta makes to us ────────────────────────────────────────────────────

def test_meta_callbacks_are_honoured_only_when_properly_signed(app):
    shop, _ = app
    connect(shop)
    meta = shop.server          # Meta does not log in

    assert meta.post("/api/instagram/oauth/data-deletion", data={"signed_request": "AAAA.BBBB"}).status_code == 400
    assert account(shop)["access_token"] == "LONG-1"

    # signed, but about some other Instagram account: acknowledged, nothing touched
    assert meta.post("/api/instagram/oauth/deauthorize", data={"signed_request": signed({"user_id": "999"})}).status_code == 200
    assert account(shop)["access_token"] == "LONG-1"

    assert meta.post("/api/instagram/oauth/deauthorize", data={"signed_request": signed({"user_id": "scoped-1"})}).status_code == 200
    assert account(shop)["access_token"] == "" and shop.get("/api/settings").json()["instagram"]["needs_reconnect"] is True

    reply = meta.post("/api/instagram/oauth/data-deletion", data={"signed_request": signed({"user_id": "17841400000000000"})}).json()
    assert reply["confirmation_code"] and reply["url"].startswith("https://dropos.test/")
    assert account(shop) is None


# ── add by link ───────────────────────────────────────────────────────────────

PRODUCT_PAGE = """<html><head><script type="application/ld+json">{"@type":"Product","name":"Ceramic Vase",
"image":["https://cdn.decor.example/1.jpg","https://cdn.decor.example/2.jpg"],
"offers":{"@type":"Offer","price":"149","priceCurrency":"GEL"}}</script></head></html>"""


@pytest.fixture
def shop_site(monkeypatch):
    def handler(request):
        if request.url.path == "/vase":
            return httpx.Response(200, html=PRODUCT_PAGE)
        if request.url.path == "/wall":
            return httpx.Response(403, html="<title>Access denied</title>")
        return httpx.Response(200, html="<title>About</title><h1>Our story</h1>")

    transport = httpx.MockTransport(handler)
    original = link_import.import_from_text

    async def through_fake_site(text, **_):
        return await original(text, allow_private=True, transport=transport)

    monkeypatch.setattr(link_import, "import_from_text", through_fake_site)


def test_a_pasted_link_becomes_a_product_waiting_for_its_caption(app, shop_site):
    shop, _ = app
    res = shop.post("/api/import/link", json={"text": "nice one https://decor.test/vase?utm_source=ig"}).json()
    assert res["ok"] is True and res["already"] is False
    p = res["product"]
    assert p["title"] == "Ceramic Vase" and p["source"] == "link" and p["stage"] == "SCRAPED"
    assert p["cost_eur"] == 149 and p["sell_price_eur"] > 149 and len(p["images"]) == 2
    assert p["brand_id"] == shop.run(db.default_brand_id), "falls back to the default brand"
    assert res["cost"] == {"amount": 149, "currency": "GEL", "max": None} and res["missing"] == []
    assert shop.get("/api/activity").json()["items"][0]["kind"] == "needs_review"

    again = shop.post("/api/import/link", json={"text": "https://decor.test/vase"}).json()
    assert again["already"] is True and again["product"]["id"] == p["id"] and shop.run(db.count_products) == 1


def test_misses_come_back_as_a_reason_not_an_error(app, shop_site):
    shop, _ = app
    assert shop.post("/api/import/link", json={"text": "just words"}).json() == {
        "ok": False, "reason": "no_url", "url": None, "site": "", "shared_title": None}
    assert shop.post("/api/import/link", json={"text": "https://decor.test/about"}).json()["reason"] == "not_product"
    blocked = shop.post("/api/import/link", json={"text": "US $4.56 | Nordic Ceramic Vase Pot https://decor.test/wall"}).json()
    assert blocked["reason"] == "blocked" and blocked["shared_title"] == "Nordic Ceramic Vase Pot"
    assert shop.run(db.count_products) == 0


def test_the_browser_button_adds_a_product_from_another_site(app):
    shop, _ = app
    button = shop.get("/api/import/button").json()
    assert button["href"].startswith("javascript:") and button["base"] == "https://dropos.test"
    token = shop.run(db.get_settings)["import_button_token"]
    assert "import_button_token" not in shop.get("/api/settings").json(), "the button token is not shown back"
    assert shop.get("/api/import/button").json()["href"] == button["href"], "the button stays the same"

    snapshot = """<title>Woven Basket - Store</title><h1>Woven Basket</h1><span class="price" data-fs="28">$24.00</span>
      <img src="https://img.store.example/b1.jpg" width="1200" height="1200">"""
    outsider = shop.server   # no login, like a form post from the shop's page
    ok = outsider.post("/api/import/clip", data={"token": token, "url": "https://store.example/item/9", "html": snapshot})
    assert ok.status_code == 303 and ok.headers["location"].endswith("#review/queue")
    added = shop.get("/api/products").json()["products"][0]
    assert added["title"] == "Woven Basket" and added["source"] == "link"

    assert outsider.post("/api/import/clip", data={"token": "wrong", "url": "https://store.example/item/9", "html": snapshot}).status_code == 403
    assert outsider.post("/api/import/clip", data={"token": token, "url": "javascript:alert(1)", "html": snapshot}).status_code == 400
    empty = outsider.post("/api/import/clip", data={"token": token, "url": "https://store.example/about", "html": "<title>x</title>"})
    assert empty.headers["location"] == "/app?imported=none#scans/link"
    assert shop.run(db.count_products) == 1
