"""What comes in from Instagram when a shop connects, and turning old posts into products."""
import io
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from PIL import Image

import instagram_sync
import meta_api
import privacy
from config.paths import shop_dir
from database import db
from services import public_images
from test_isolation import deliver, dm

NOW = datetime.now(timezone.utc).replace(microsecond=0)


def at(**ago):
    return (NOW - timedelta(**ago)).strftime("%Y-%m-%dT%H:%M:%S+0000")


def _error(code, status=400):
    return httpx.Response(status, json={"error": {"message": "no", "code": code}})


class Meta:
    """Two chats and three posts of account 178411."""

    def __init__(self):
        self.calls, self.no_chats, self.plain_only, self.dead = [], False, False, False
        shop, mari, gio = ({"id": "178411", "username": "nino.home"}, {"id": "501", "username": "mari"}, {"id": "502", "username": "gio"})
        self.chats = {
            "c1": [self.msg("m2", mari, shop, "and delivery?", at(hours=1)), self.msg("m1", shop, mari, "59 GEL", at(hours=2))],
            "c2": [self.msg("m4", gio, shop, "thanks", at(days=9)),
                   {**self.msg("m3", gio, shop, "", at(days=10)), "shares": {"data": [{"id": "p1", "type": "ig_post", "url": "https://cdn.test/p1.jpg"}]}}],
        }
        self.posts = [
            {"id": "p1", "caption": "🌙 Moon lamp. Warm light\nPrice 59 ₾ #lamp", "media_type": "IMAGE", "media_url": "https://cdn.test/1.jpg",
             "permalink": "https://www.instagram.com/p/1/", "timestamp": at(days=3)},
            {"id": "p2", "caption": "Rose dome, was 90 ₾ now 70 ₾", "media_type": "VIDEO", "media_url": "https://cdn.test/2.mp4",
             "thumbnail_url": "https://cdn.test/2.jpg", "permalink": "https://www.instagram.com/p/2/", "timestamp": at(days=4)},
            {"id": "p3", "media_type": "CAROUSEL_ALBUM", "media_url": "https://cdn.test/3.jpg", "timestamp": at(days=5)},
        ]

    @staticmethod
    def msg(mid, sender, to, text, when):
        return {"id": mid, "created_time": when, "from": sender, "to": {"data": [to]}, "message": text}

    def __call__(self, request):
        self.calls.append(request)
        path, q = request.url.path.removeprefix("/v27.0/"), request.url.params
        if self.dead:
            return _error(190)
        if path == "178411/conversations":
            assert q["platform"] == "instagram"
            return _error(3) if self.no_chats else httpx.Response(200, json={"data": [
                {"id": c, "updated_time": rows[0]["created_time"]} for c, rows in self.chats.items()]})
        if path in self.chats:
            if "{" in q["fields"]:
                return _error(100) if self.plain_only else httpx.Response(200, json={"messages": {"data": self.chats[path]}})
            return httpx.Response(200, json={"messages": {"data": [{"id": m["id"], "created_time": m["created_time"]} for m in self.chats[path]]}})
        for rows in self.chats.values():
            for m in rows:
                if path == m["id"]:
                    return httpx.Response(200, json=m)
        if path == "178411/media":
            return httpx.Response(200, json={"data": self.posts})
        return _error(100)


@pytest.fixture
def meta(clean, monkeypatch):
    fake, picture = Meta(), io.BytesIO()
    Image.new("RGB", (400, 400), "pink").save(picture, "JPEG")
    monkeypatch.setattr(meta_api, "transport", httpx.MockTransport(fake))
    monkeypatch.setattr(public_images, "transport", httpx.MockTransport(
        lambda r: httpx.Response(200, content=picture.getvalue(), headers={"content-type": "image/jpeg"})))
    return fake


def _sync(shop, connect=True):
    if connect:
        shop.connect_instagram("178411", username="nino.home")
    assert shop.post("/api/instagram/sync").status_code == 200
    shop.run(instagram_sync.run_due)
    return shop.get("/api/instagram/sync").json()


@pytest.mark.parametrize("plain", [False, True])
def test_chats_and_posts_come_in(shop, meta, plain):
    meta.plain_only = plain
    state = _sync(shop)
    assert (state["status"], state["chats"], state["posts"]) == ("done", "done", "done")
    assert state["counts"] == {"chats": 2, "messages": 4, "posts": 3, "products": 0}
    new, old = shop.chats()
    assert (new["title"], new["status"], new["unread"], new["window_open"], new["ai_working"]) == ("mari", "needs_you", 1, True, False)
    assert (old["title"], old["status"], old["unread"], old["window_open"]) == ("gio", "done", 0, False)
    assert [(m["mine"], m["text"]) for m in shop.chat(0)["messages"]] == [(True, "59 GEL"), (False, "and delivery?")]


def test_a_second_run_adds_nothing_and_does_not_bring_back_a_deleted_chat(shop, meta):
    _sync(shop)
    shop.delete(f"/api/inbox/conversations/{shop.chats()[1]['id']}")
    assert _sync(shop, connect=False)["counts"] == {"chats": 1, "messages": 2, "posts": 3, "products": 0}


def test_live_messages_are_not_doubled(shop, meta):
    shop.connect_instagram("178411", username="nino.home")
    live = dm("178411", "and delivery?", mid="live-id", sender="501")
    live["entry"][0]["messaging"][0]["timestamp"] = int((NOW - timedelta(hours=1)).timestamp() * 1000)
    deliver(shop.server, live)
    assert len(shop.texts()) == 1
    assert _sync(shop)["counts"]["messages"] == 4


def test_refused_chats_do_not_stop_the_posts(shop, meta):
    meta.no_chats = True
    state = _sync(shop)
    assert (state["status"], state["chats"], state["posts"], state["counts"]["posts"]) == ("done", "refused", "done", 3)
    meta.no_chats = False
    assert _sync(shop, connect=False)["counts"]["chats"] == 2


def test_a_lost_connection_is_reported(shop, meta):
    meta.dead = True
    state = _sync(shop)
    assert (state["chats"], state["posts"]) == ("reconnect", "reconnect")


def test_needs_a_connection(shop, meta):
    assert shop.post("/api/instagram/sync").status_code == 409
    assert shop.get("/api/instagram/sync").json()["status"] == "none"


def test_nothing_is_written_after_disconnecting(shop, meta, monkeypatch):
    real = instagram_sync._store_chat

    async def store(account, rows):
        await db.system_execute("UPDATE instagram_accounts SET status='disconnected'")
        await real(account, rows)
    monkeypatch.setattr(instagram_sync, "_store_chat", store)
    assert _sync(shop)["chats"] == "reconnect" and shop.chats() == []


def test_posts_become_products_only_with_the_owners_price(shop, meta):
    _sync(shop)
    items = shop.get("/api/instagram/found-products").json()["items"]
    assert [(i["name"], i["price"]) for i in items] == [("Moon lamp", 59), ("Rose dome", None), ("", None)] and all(i["image"] for i in items)
    assert shop.get("/api/cook?tab=on_sale").json()["items"] == []
    body = {"items": [{"id": items[0]["id"], "name": "Moon lamp", "price": 65}]}
    assert shop.post("/api/instagram/found-products", json=body).json() == {"added": 1}
    assert shop.post("/api/instagram/found-products", json=body).json() == {"added": 0}
    product, = shop.get("/api/cook?tab=on_sale").json()["items"]
    assert (product["name"], product["price"]) == ("Moon lamp", 65)
    assert len(shop.get("/api/instagram/found-products").json()["items"]) == 2
    assert shop.chat(1)["messages"][0]["product"]["name"] == "Moon lamp"
    assert shop.post("/api/instagram/found-products", json={"items": [{"id": items[1]["id"], "name": "x", "price": 0}]}).status_code == 422


def test_shops_do_not_mix(two_shops, meta):
    a, b = two_shops
    _sync(a)
    post = a.get("/api/instagram/found-products").json()["items"][0]["id"]
    assert b.get("/api/instagram/found-products").json()["items"] == [] and b.chats() == []
    assert b.post("/api/instagram/found-products", json={"items": [{"id": post, "name": "Mine", "price": 5}]}).json() == {"added": 0}
    assert b.get("/api/instagram/sync").json()["counts"] == {"chats": 0, "messages": 0, "posts": 0, "products": 0}


def test_old_chats_are_left_out_when_messages_are_kept_for_some_days(shop, meta, monkeypatch):
    monkeypatch.setenv("MESSAGE_RETENTION_DAYS", "5")
    assert _sync(shop)["counts"]["chats"] == 1


def test_deleting_instagram_data_removes_the_copied_photos(shop, meta):
    for old in shop_dir(shop.id).glob("*.jpg"):
        old.unlink()
    _sync(shop)
    item = shop.get("/api/instagram/found-products").json()["items"][0]
    shop.post("/api/instagram/found-products", json={"items": [{"id": item["id"], "name": "Moon lamp", "price": 59}]})
    assert len(list(shop_dir(shop.id).glob("*.jpg"))) == 3
    shop.run(privacy.erase_instagram_data, shop.id)
    assert [p.name for p in shop_dir(shop.id).glob("*.jpg")] == [item["image"].rsplit("/", 1)[-1]]
    assert shop.get("/api/instagram/sync").json()["status"] == "none"


@pytest.mark.parametrize("text,price", [
    ("ფასი: 59₾", 59), ("ფასი 120 ლარი", 120), ("49,90 GEL", 49.9), ("₾ 1,200", 1200), ("1 250 ₾", 1250), ("59 ₾ ... მხოლოდ 59 ლარად", 59),
    ("79₾ 59₾", None), ("size 42", None), ("", None), ("0 ₾", None)])
def test_price_in_a_caption(text, price):
    assert instagram_sync.price_in(text) == price


def test_the_app_loads_on_its_own():
    """The other tests load the files in another order, which can hide an import loop."""
    run = subprocess.run([sys.executable, "-c", "import main"], cwd=Path(instagram_sync.__file__).parent, capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr[-800:]


@pytest.mark.parametrize("text,name", [
    ("🌙 Moon lamp. Warm light\nPrice 59 ₾", "Moon lamp"), ("ფასი: 59 ₾\nვარდი მინაში", "ვარდი მინაში"),
    ("სამაჯურები, იყო 45 ₾, ახლა 35 ₾", "სამაჯურები"), ("#new\n✨", ""), ("", ""), ("Lamp 59 GEL", "Lamp")])
def test_name_in_a_caption(text, name):
    assert instagram_sync.name_in(text) == name
