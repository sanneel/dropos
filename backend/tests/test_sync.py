"""What comes in from Instagram when a shop connects, and turning old posts into products."""
import io
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from PIL import Image

import content_ai
import instagram_sync
import meta_api
import post_products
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
    assert state["counts"] == {"chats": 2, "messages": 4, "posts": 3, "products": 1, "facts": 0}
    new, old = shop.chats()
    assert (new["title"], new["status"], new["unread"], new["window_open"], new["ai_working"]) == ("mari", "needs_you", 1, True, False)
    assert (old["title"], old["status"], old["unread"], old["window_open"]) == ("gio", "done", 0, False)
    assert [(m["mine"], m["text"]) for m in shop.chat(0)["messages"]] == [(True, "59 GEL"), (False, "and delivery?")]


def test_a_second_run_adds_nothing_and_does_not_bring_back_a_deleted_chat(shop, meta):
    _sync(shop)
    shop.delete(f"/api/inbox/conversations/{shop.chats()[1]['id']}")
    assert _sync(shop, connect=False)["counts"] == {"chats": 1, "messages": 2, "posts": 3, "products": 1, "facts": 0}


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


def _on_sale(shop):
    return {(p["name"], p["price"], p["in_stock"]) for p in shop.get("/api/cook?tab=on_sale").json()["items"]}


def _found(shop):
    return shop.get("/api/instagram/found-products").json()


def test_without_ai_only_clear_prices_become_products(shop, meta):
    _sync(shop)
    assert _on_sale(shop) == {("Moon lamp", 59, True)}
    found = _found(shop)
    assert [(i["name"], i["price"]) for i in found["items"]] == [("Rose dome", None), ("", None)] and all(i["image"] for i in found["items"])
    assert [(p["name"], p["price"]) for p in found["added"]] == [("Moon lamp", 59)]
    assert shop.chat(1)["messages"][0]["product"]["name"] == "Moon lamp"
    rose, empty = found["items"]
    body = {"items": [{"id": rose["id"], "name": "Rose dome", "price": 70}]}
    assert shop.post("/api/instagram/found-products", json=body).json() == {"added": 1}
    assert shop.post("/api/instagram/found-products", json=body).json() == {"added": 0}
    assert shop.post(f"/api/instagram/found-products/{empty['id']}/skip").status_code == 200
    assert shop.post(f"/api/instagram/found-products/{empty['id']}/skip").status_code == 404
    assert _found(shop)["items"] == [] and ("Rose dome", 70, True) in _on_sale(shop)
    assert shop.post("/api/instagram/found-products", json={"items": [{"id": empty["id"], "name": "x", "price": 0}]}).status_code == 422


@pytest.mark.parametrize("caption", ["მიწოდება 5 ₾", "უფასო მიწოდება 100 ₾-დან", "Giveaway! 100 GEL voucher"])
def test_without_ai_other_amounts_are_not_prices(shop, meta, caption):
    meta.posts = [{**meta.posts[0], "caption": caption}]
    _sync(shop)
    assert _on_sale(shop) == set()


@pytest.fixture
def ai(monkeypatch):
    """Answers by post caption. A caption it does not know makes it fail."""
    monkeypatch.setenv("GEMINI_KEY", "test")
    said, asked = {}, []

    async def gemini(system, prompt, settings, tokens, temperature=0.7, schema=None, images=None):
        if "posts" not in json.loads(prompt):
            return {"facts": []}
        posts = json.loads(prompt)["posts"]
        asked.append((posts, images))
        if any(p["caption"] not in said for p in posts):
            return None
        return {"posts": [{"id": p["id"], "sold_out": False, "price": None, **said[p["caption"]]} for p in posts]}

    async def nothing(*args, **kwargs):
        return None
    for name in content_ai._CALLERS:
        monkeypatch.setitem(content_ai._CALLERS, name, nothing)
    monkeypatch.setattr(content_ai, "_gemini_json", gemini)
    gemini.said, gemini.asked = said, asked
    return gemini


def _posts(meta, ai, *rows):
    meta.posts = []
    for i, (caption, answer) in enumerate(rows):
        ai.said[caption] = answer
        meta.posts.append({"id": f"a{i}", "caption": caption, "media_type": "IMAGE", "media_url": f"https://cdn.test/{i}.jpg", "timestamp": at(days=i + 1)})


def test_ai_sorts_the_posts(shop, meta, ai):
    _posts(meta, ai,
           ("Rose dome, was 90 now 70", {"product": True, "name": "Rose dome", "price": 70}),
           ("Free delivery over 100 ₾", {"product": False, "name": "Delivery", "price": 100}),
           ("Star lamp, write us", {"product": True, "name": "Star lamp"}),
           ("Mug 25 ₾", {"product": True, "name": "Mug", "price": 20}),
           ("Vase 40 ₾ sold", {"product": True, "name": "Vase", "price": 40, "sold_out": True}),
           ("Again! Rose dome 70 ₾", {"product": True, "name": "rose dome", "price": 70}))
    _sync(shop)
    assert _on_sale(shop) == {("rose dome", 70, True), ("Vase", 40, False)}
    assert sorted((i["name"], i["price"]) for i in _found(shop)["items"]) == [("Mug", None), ("Star lamp", None)]
    assert all(len(images) == len(posts) for posts, images in ai.asked)


def test_posts_wait_when_the_ai_fails(shop, meta, ai):
    _posts(meta, ai, ("Lamp 59 ₾", {"product": True, "name": "Lamp", "price": 59}))
    answer = ai.said.pop("Lamp 59 ₾")
    assert _sync(shop)["posts"] == "done" and _on_sale(shop) == set() and len(_found(shop)["items"]) == 1
    ai.said["Lamp 59 ₾"] = answer
    _sync(shop, connect=False)
    assert _on_sale(shop) == {("Lamp", 59, True)}


def _half_an_hour_later(shop):
    shop.run(db.execute, "UPDATE instagram_syncs SET posts_at = now() - interval '31 minutes' WHERE workspace_id=:ws")
    shop.run(instagram_sync.queue_posts)
    shop.run(instagram_sync.run_due)


def test_new_and_edited_posts_follow_by_themselves(shop, meta, ai):
    _posts(meta, ai, ("Lamp 59 ₾", {"product": True, "name": "Lamp", "price": 59}), ("Mug 20 ₾", {"product": True, "name": "Mug", "price": 20}))
    _sync(shop)
    shop.run(instagram_sync.queue_posts)
    assert shop.get("/api/instagram/sync").json()["status"] == "done"
    mug = next(p["id"] for p in shop.get("/api/cook?tab=on_sale").json()["items"] if p["name"] == "Mug")
    shop.patch(f"/api/cook/products/{mug}", json={"price": 22})
    chats = [c for c in meta.calls if c.url.path.endswith("/conversations")]
    _posts(meta, ai, ("Lamp 49 ₾", {"product": True, "name": "Lamp", "price": 49}), ("Mug 18 ₾", {"product": True, "name": "Mug", "price": 18}),
           ("Vase 40 ₾", {"product": True, "name": "Vase", "price": 40}))
    _half_an_hour_later(shop)
    assert _on_sale(shop) == {("Lamp", 49, True), ("Mug", 22, True), ("Vase", 40, True)}
    assert len([c for c in meta.calls if c.url.path.endswith("/conversations")]) == len(chats)
    _posts(meta, ai, ("Lamp 49 ₾ SOLD", {"product": True, "name": "Lamp", "price": 49, "sold_out": True}))
    _half_an_hour_later(shop)
    assert ("Lamp", 49, False) in _on_sale(shop)


def test_a_price_the_owner_typed_stays(shop, meta, ai):
    _posts(meta, ai, ("Lamp, write us", {"product": True, "name": "Lamp"}))
    _sync(shop)
    post = _found(shop)["items"][0]["id"]
    shop.post("/api/instagram/found-products", json={"items": [{"id": post, "name": "Lamp", "price": 65}]})
    _posts(meta, ai, ("Lamp 79 ₾", {"product": True, "name": "Lamp", "price": 79}))
    _half_an_hour_later(shop)
    assert _on_sale(shop) == {("Lamp", 65, True)}


def test_a_removed_product_does_not_come_back(shop, meta, ai):
    _posts(meta, ai, ("Lamp 59 ₾", {"product": True, "name": "Lamp", "price": 59}))
    _sync(shop)
    shop.post(f"/api/cook/products/{_found(shop)['added'][0]['id']}/remove")
    _half_an_hour_later(shop)
    assert _on_sale(shop) == set() and _found(shop) == {"added": [], "items": []}


def test_a_disconnected_shop_is_left_alone(shop, meta):
    _sync(shop)
    shop.post("/api/instagram/oauth/disconnect")
    before = len(meta.calls)
    _half_an_hour_later(shop)
    assert len(meta.calls) == before


def test_shops_do_not_mix(two_shops, meta):
    a, b = two_shops
    _sync(a)
    post = a.get("/api/instagram/found-products").json()["items"][0]["id"]
    assert _found(b) == {"added": [], "items": []} and b.chats() == []
    assert b.post(f"/api/instagram/found-products/{post}/skip").status_code == 404
    assert b.post("/api/instagram/found-products", json={"items": [{"id": post, "name": "Mine", "price": 5}]}).json() == {"added": 0}
    assert b.get("/api/instagram/sync").json()["counts"] == {"chats": 0, "messages": 0, "posts": 0, "products": 0, "facts": 0}


def test_old_chats_are_left_out_when_messages_are_kept_for_some_days(shop, meta, monkeypatch):
    monkeypatch.setenv("MESSAGE_RETENTION_DAYS", "5")
    assert _sync(shop)["counts"]["chats"] == 1


def test_deleting_instagram_data_removes_the_copied_photos(shop, meta):
    for old in shop_dir(shop.id).glob("*.jpg"):
        old.unlink()
    _sync(shop)
    item = _found(shop)["added"][0]
    assert len(list(shop_dir(shop.id).glob("*.jpg"))) == 3
    shop.run(privacy.erase_instagram_data, shop.id)
    assert [p.name for p in shop_dir(shop.id).glob("*.jpg")] == [item["image"].rsplit("/", 1)[-1]]
    assert shop.get("/api/instagram/sync").json()["status"] == "none"


@pytest.mark.parametrize("text,price", [
    ("ფასი: 59₾", 59), ("ფასი 120 ლარი", 120), ("49,90 GEL", 49.9), ("₾ 1,200", 1200), ("1 250 ₾", 1250), ("59 ₾ ... მხოლოდ 59 ლარად", 59),
    ("79₾ 59₾", None), ("size 42", None), ("", None), ("0 ₾", None)])
def test_price_in_a_caption(text, price):
    assert post_products.price_in(text) == price


def test_the_app_loads_on_its_own():
    """The other tests load the files in another order, which can hide an import loop."""
    run = subprocess.run([sys.executable, "-c", "import main"], cwd=Path(instagram_sync.__file__).parent, capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr[-800:]


@pytest.mark.parametrize("text,name", [
    ("🌙 Moon lamp. Warm light\nPrice 59 ₾", "Moon lamp"), ("ფასი: 59 ₾\nვარდი მინაში", "ვარდი მინაში"),
    ("სამაჯურები, იყო 45 ₾, ახლა 35 ₾", "სამაჯურები"), ("#new\n✨", ""), ("", ""), ("Lamp 59 GEL", "Lamp")])
def test_name_in_a_caption(text, name):
    assert post_products.name_in(text) == name


def test_the_popup_sees_the_photos_arrive(two_shops, meta):
    a, b = two_shops
    _sync(a)
    state = a.get("/api/instagram/sync").json()
    assert [(p["price"], p["out"]) for p in state["photos"]] == [(59, False), (None, False), (None, False)]
    assert all(p["image"].startswith(f"/api/media/{a.id}/") for p in state["photos"]) and state["learned"] == []
    assert b.get("/api/instagram/sync").json()["photos"] == []
