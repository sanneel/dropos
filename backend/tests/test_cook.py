"""Finding, adding and posting products, and what one shop sees of another."""
import io
import re
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from PIL import Image

import content_ai
import cook
import fx
import instagram
import link_import
import publishing
import runner
from database import db
from scraper_cssbuy import SearchFailed, SessionExpired
from services import photos, public_images

PNG = io.BytesIO()
Image.new("RGBA", (600, 600), (200, 30, 30, 120)).save(PNG, "PNG")
PNG = PNG.getvalue()


def item(n, title="Star lamp", **extra):
    return {"source": "cssbuy", "source_platform": "1688", "source_id": f"1688_{n}", "title": title, "title_translated": title,
            "price_cny": 40, "orders": 500, "images": [f"https://cdn.example/{n}.jpg"], "url": f"https://detail.1688.com/{n}", **extra}


@pytest.fixture
def supplier(monkeypatch):
    """A CSSBuy that answers with whatever the test puts in."""
    class Supplier:
        products, error, asked = [], None, []

        async def scrape(self, keywords, limit, settings, source=None):
            self.asked.append(keywords[0])
            if self.error:
                raise self.error
            return [dict(p) for p in self.products]
    fake = Supplier()
    fake.products, fake.asked = [], []
    monkeypatch.setenv("CSSBUY_USERNAME", "u")
    monkeypatch.setenv("CSSBUY_PASSWORD", "p")
    monkeypatch.setattr(runner, "scrape", fake.scrape)
    monkeypatch.setattr(cook, "_paused_at", None)
    monkeypatch.setattr(public_images, "transport", httpx.MockTransport(
        lambda r: httpx.Response(200, content=PNG, headers={"content-type": "image/png"})))
    return fake


def search(shop):
    async def go():
        import asyncio
        await cook.run_searches()
        await asyncio.gather(*cook._tasks)
    shop.server.portal.call(go)


def page(shop, tab="find"):
    return shop.get(f"/api/cook?tab={tab}").json()


# ── Searching ─────────────────────────────────────────────────────────────────

def test_a_search_brings_cards(shop, supplier):
    supplier.products = [item(1), item(2, "Moon lamp"), item(3, "Gucci lamp"), item(4, "No photo", images=[]), item(1)]
    assert shop.post("/api/cook/find", json={"text": "lamp"}).json() == {"product": None}
    assert page(shop)["search"]["job"]["state"] == "waiting"
    search(shop)
    now = page(shop)
    assert now["search"]["job"] == {"id": now["search"]["job"]["id"], "text": "lamp", "state": "done", "found": 2, "running": False}
    assert sorted(p["name"] for p in now["items"]) == ["Moon lamp", "Star lamp"]
    card = now["items"][0]
    assert card["cost"] > 0 and card["profit"] == round(card["price"] - card["cost"], 2) and now["counts"]["find"] == 2


def test_the_ai_translates_scores_and_drops_what_does_not_fit(shop, supplier, monkeypatch):
    monkeypatch.setenv("GEMINI_KEY", "k")
    supplier.products = [item(1), item(2, "Moon lamp"), item(3, "Car tyre")]
    seen = {}

    async def gemini(system, prompt, settings, tokens, temperature=0.7, schema=None, images=None):
        if not schema:
            return {"phrase": "star projector lamp"}
        seen.update(prompt=prompt, images=images)
        rows = content_ai.json.loads(prompt)["products"]
        return {"products": [{"id": r["id"], "score": {"Star lamp": 8.4, "Moon lamp": 11, "Car tyre": 2}[r["title"]], "reason": "Easy — to gift",
                              "name": "ლამპა", "about": "ანათებს ოთახს.", "text_on_photo": r["title"] == "Moon lamp",
                              "matches": r["title"] != "Car tyre"} for r in rows] + [{"id": 999, "score": 1}, "junk"]}
    monkeypatch.setattr(content_ai, "_gemini_json", gemini)
    monkeypatch.setitem(content_ai._CALLERS, "gemini", gemini)
    shop.post("/api/cook/find", json={"text": "ვარსკვლავების ლამპა"})
    search(shop)
    assert supplier.asked == ["star projector lamp"] and len(seen["images"]) == 3
    items = page(shop)["items"]
    assert [(p["score"], p["reason"], p["text_on_photo"]) for p in items] == [(10, "Easy, to gift", True), (8.4, "Easy, to gift", False)]
    assert items[0]["name"] == "ლამპა" and items[0]["description"] == "ანათებს ოთახს."


def test_nothing_found_and_a_failed_search_look_different(shop, supplier):
    shop.post("/api/cook/find", json={"text": "lamp"})
    search(shop)
    assert page(shop)["search"]["job"]["state"] == "nothing"
    supplier.error = SearchFailed("browser crashed")
    shop.post("/api/cook/find", json={"text": "lamp"})
    search(shop)
    assert page(shop)["search"]["job"]["state"] == "failed"


def test_an_expired_session_pauses_search_for_everyone_and_tells_the_platform_once(two_shops, supplier):
    a, b = two_shops
    supplier.error = SessionExpired("login")
    a.post("/api/cook/find", json={"text": "lamp"}), b.post("/api/cook/find", json={"text": "vase"})
    search(a)
    assert page(a)["search"]["paused"] and page(b)["search"]["paused"] and page(a)["search"]["job"]["state"] == "paused"
    refused = b.post("/api/cook/find", json={"text": "vase"})
    assert refused.status_code == 409 and refused.json()["detail"] == "Search is paused, paste a link instead."
    alerts = a.server.portal.call(db.system_fetch, "SELECT workspace_id, message FROM activity_log WHERE kind='platform'")
    assert [r["workspace_id"] for r in alerts] == [1]
    assert "CSSBuy" not in a.get("/api/cook").text + refused.text


def test_searches_are_limited_per_shop(two_shops, supplier, monkeypatch):
    a, b = two_shops
    monkeypatch.setenv("SEARCHES_PER_DAY", "1")
    assert a.post("/api/cook/find", json={"text": "lamp"}).status_code == 200
    assert a.post("/api/cook/find", json={"text": "vase"}).status_code == 409, "one at a time"
    search(a)
    assert a.post("/api/cook/find", json={"text": "vase"}).status_code == 429
    assert b.post("/api/cook/find", json={"text": "vase"}).status_code == 200


def test_a_restart_keeps_the_line(shop, supplier):
    supplier.products = [item(1)]
    shop.post("/api/cook/find", json={"text": "lamp"})
    shop.run(cook._next_search)
    shop.run(db.mark_active_jobs_interrupted)
    search(shop)
    assert len(page(shop)["items"]) == 1


# ── Links ─────────────────────────────────────────────────────────────────────

@pytest.fixture
def shop_site(monkeypatch):
    html = """<script type="application/ld+json">{"@type":"Product","name":"Ceramic Vase","description":"Height 30 cm",
              "image":["https://cdn.decor.example/1.jpg"],"offers":{"@type":"Offer","price":"20","priceCurrency":"GEL"}}</script>"""
    transport = httpx.MockTransport(lambda r: httpx.Response(200, html=html) if r.url.path == "/vase" else httpx.Response(403, html="Access denied"))
    original = link_import.import_from_text
    monkeypatch.setattr(link_import, "import_from_text", lambda text: original(text, allow_private=True, transport=transport))
    fx._state.update(rates={"USD": 2.7}, date="2026-01-01", fetched_at=datetime.now().timestamp(), approximate=False)


def test_a_link_becomes_a_card(shop, shop_site):
    card = shop.post("/api/cook/find", json={"text": "look https://decor.test/vase"}).json()["product"]
    assert card["name"] == "Ceramic Vase" and card["cost"] == 20 and card["tab"] == "find"
    shop.post(f"/api/cook/products/{card['id']}/remove")
    assert page(shop)["items"] == []
    assert shop.post("/api/cook/find", json={"text": "https://decor.test/vase"}).json()["product"]["id"] == card["id"]
    assert len(page(shop)["items"]) == 1
    refused = shop.post("/api/cook/find", json={"text": "https://decor.test/wall"})
    assert refused.status_code == 422 and "by hand" in refused.json()["detail"]


# ── Own products and photos ───────────────────────────────────────────────────

def add_own(shop, **fields):
    data = {"name": "Honey", "price": "18.5", "description": "500 g", **fields}
    return shop.post("/api/cook/products", data=data, files=[("photos", ("a.png", PNG, "image/png"))])


def test_an_own_product_is_on_sale_at_once(shop):
    card = add_own(shop).json()
    assert card["tab"] == "on_sale" and card["price"] == 18.5 and card["profit"] is None and card["in_stock"]
    photo = shop.server.get(card["images"][0])
    assert photo.status_code == 200 and Image.open(io.BytesIO(photo.content)).format == "JPEG"
    import reply_ai
    assert [(p["name"], p["price"], p["about"]) for p in shop.run(reply_ai._products_on_sale)] == [("Honey", 18.5, "500 g")]
    changed = shop.patch(f"/api/cook/products/{card['id']}", json={"price": 20, "in_stock": False, "description": ""}).json()
    assert changed["price"] == 20 and not changed["in_stock"] and changed["description"] == ""


def test_bad_uploads_are_refused(shop):
    bad = shop.post("/api/cook/products", data={"name": "x", "price": "1"}, files=[("photos", ("a.png", b"<svg/>", "image/png"))])
    assert bad.status_code == 422
    assert add_own(shop, price="0").status_code == 422 and add_own(shop, name=" ").status_code == 422
    assert shop.server.get("/api/media/1/..%2f..%2fjwt_secret.jpg").status_code in (404, 422)
    assert shop.server.get(f"/api/media/{shop.id}/{'0' * 32}.jpg").status_code == 404


@pytest.mark.parametrize("size", [(3000, 4000), (4000, 3000), (500, 2000), (3000, 600), (800, 800)])
def test_photos_fit_what_instagram_takes(size):
    raw = io.BytesIO()
    Image.new("RGB", size).save(raw, "WEBP")
    done = Image.open(io.BytesIO(photos.for_instagram(raw.getvalue())))
    assert done.format == "JPEG" and 0.8 <= done.width / done.height <= 1.91 and done.width <= 1440


# ── Posting ───────────────────────────────────────────────────────────────────

def post(shop, card, **extra):
    return shop.post(f"/api/cook/products/{card['id']}/post", json={
        "name": card["name"], "price": 25, "caption": "New honey", "images": card["images"], **extra})


def run_posts(shop):
    return shop.server.portal.call(publishing.run_due)


def test_a_post_goes_out_and_the_ai_knows_the_product(shop, monkeypatch):
    shop.connect_instagram("1784100")
    sent = {}

    async def fake_post(product, settings):
        sent.update(product)
        return instagram.PostResult(product["id"], "posted", post_url="https://www.instagram.com/p/abc/", media_id="M1")
    monkeypatch.setattr(instagram, "post_product", fake_post)
    pid = shop.add_product(stage="ENRICHED")
    card = page(shop)["items"][0]
    created = post(shop, card).json()
    assert created["status"] == "scheduled" and page(shop, "saved")["items"][0]["post_at"]
    assert post(shop, card).status_code == 409, "a double click posts once"
    assert run_posts(shop) == 1
    assert sent["caption"] == "New honey" and sent["images"] == card["images"]
    done = shop.get("/api/posts").json()["items"][0]
    assert done["status"] == "posted" and done["url"].endswith("/abc/")
    assert page(shop, "on_sale")["items"][0]["price"] == 25
    import conversations
    assert shop.run(conversations._find_product, [{"media_id": "M1"}], "") == pid


def test_a_scheduled_post_waits(shop):
    card = add_own(shop).json()
    later = datetime.now(timezone.utc) + timedelta(hours=2)
    assert post(shop, card, when=(later + timedelta(days=100)).isoformat()).status_code == 422
    created = post(shop, card, when=later.isoformat()).json()
    assert run_posts(shop) == 0 and page(shop, "on_sale")["items"][0]["post_at"], "it stays on sale while it waits"
    assert shop.post(f"/api/posts/{created['id']}/now").status_code == 200
    assert run_posts(shop) == 1 and shop.get(f"/api/posts/{created['id']}").json()["status"] == "posted"
    assert shop.delete(f"/api/posts/{created['id']}").status_code == 404, "what is out cannot be cancelled here"


def test_a_failed_post_says_why_and_can_be_repeated(shop, monkeypatch):
    shop.connect_instagram("1784100")
    answers = [instagram.PostResult(1, "error", error="Bad ratio"), instagram.PostResult(1, "error", error="dead token", code="reconnect")]

    async def fake_post(product, settings):
        return answers.pop(0)
    monkeypatch.setattr(instagram, "post_product", fake_post)
    created = post(shop, add_own(shop).json()).json()
    run_posts(shop)
    failed = shop.get(f"/api/posts/{created['id']}").json()
    assert (failed["status"], failed["error"], failed["detail"]) == ("failed", "refused", "Bad ratio")
    shop.post(f"/api/posts/{created['id']}/now")
    run_posts(shop)
    assert shop.get(f"/api/posts/{created['id']}").json()["error"] == "reconnect"
    assert shop.get("/api/settings").json()["instagram"]["connected"] is False


def test_a_restart_during_a_post_does_not_post_twice(shop):
    created = post(shop, add_own(shop).json()).json()
    shop.run(publishing._claim)
    shop.run(publishing.give_up_on_stuck)
    assert run_posts(shop) == 0 and shop.get(f"/api/posts/{created['id']}").json()["error"] == "unknown"


def test_production_never_pretends_to_post(shop, monkeypatch):
    card = add_own(shop).json()
    monkeypatch.setattr(publishing, "is_production", lambda: True)
    assert post(shop, card).json()["detail"] == "Connect Instagram to post."


def test_the_caption_never_sees_the_supplier(shop, monkeypatch):
    monkeypatch.setenv("GEMINI_KEY", "k")
    seen = []

    async def gemini(system, prompt, *_, **__):
        seen.append(system + prompt)
        return {"caption": "ახალი ლამპა", "hashtags": ["lamp"]}
    monkeypatch.setitem(content_ai._CALLERS, "gemini", gemini)
    pid = shop.add_product(stage="ENRICHED", url="https://detail.1688.com/9", cost_eur=12.34)
    assert shop.post(f"/api/cook/products/{pid}/caption").json() == {"caption": "ახალი ლამპა\n\n#lamp"}
    assert not re.search(r"1688|12\.34|Tskvili|couple", seen[0])
    monkeypatch.setenv("AI_TASKS_PER_DAY", "1")
    assert shop.post(f"/api/cook/products/{pid}/caption").status_code == 429


# ── Between shops ─────────────────────────────────────────────────────────────

def test_another_shop_sees_none_of_it(two_shops):
    a, b = two_shops
    card = add_own(b).json()
    made = post(b, card, when=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()).json()
    path = f"/api/cook/products/{card['id']}"
    calls = [a.patch(path, json={"price": 1}), a.post(f"{path}/save"), a.post(f"{path}/remove"), a.post(f"{path}/caption"), post(a, card),
             a.post(f"{path}/photos", files=[("photos", ("a.png", PNG, "image/png"))]),
             a.get(f"/api/posts/{made['id']}"), a.post(f"/api/posts/{made['id']}/now"), a.delete(f"/api/posts/{made['id']}")]
    assert [c.status_code for c in calls] == [404] * len(calls)
    assert page(a, "on_sale")["items"] == [] and a.get("/api/posts").json()["items"] == []


def test_the_old_tools_are_closed_for_a_normal_shop(shop):
    for path in ("/api/products", "/api/stats", "/api/jobs", "/api/brands", "/api/analytics", "/api/autopilot", "/api/scheduler/status",
                 "/api/activity", "/api/import/button"):
        assert shop.get(path).status_code == 404, path
    assert shop.post("/api/scan", json={"keywords": ["x"]}).status_code == 404
