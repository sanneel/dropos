"""Confirming an order in the chat, its way to shipped, and the Overview numbers made from it."""
from datetime import datetime, timedelta, timezone

import privacy
from database import db


def _lead(shop, text="I want to order"):
    shop.post("/api/inbox/simulate", json={"text": text})
    chat = shop.chats()[0]["id"]
    shop.patch(f"/api/inbox/conversations/{chat}", json={"is_lead": True})
    return chat


def _confirm(shop, chat, **fields):
    body = {"product": "Leather jacket", "total": 89, "name": "Nino B.", "phone": "555 11 22 33", "address": "Tbilisi, Abashidze 4", **fields}
    return shop.post(f"/api/inbox/conversations/{chat}/confirm-order", json=body)


def test_confirming_makes_one_sale(shop):
    product = shop.add_product(product_name="Leather jacket", sell_price_eur=89)
    chat = _lead(shop)
    first = _confirm(shop, chat, product_id=product)
    assert first.status_code == 200
    assert (first.json()["number"], first.json()["status"], first.json()["total"]) == (1001, "to_pack", 89)
    assert _confirm(shop, chat).status_code == 409
    detail = shop.get(f"/api/inbox/conversations/{chat}").json()
    assert detail["is_lead"] is False and detail["order"] is None and detail["sold"]["number"] == 1001
    assert shop.get("/api/orders").json()["counts"] == {"open": 1, "shipped": 0, "all": 1}


def test_status_and_filters(shop):
    order = _confirm(shop, _lead(shop)).json()["id"]
    for status in ("packing", "shipped"):
        assert shop.patch(f"/api/orders/{order}", json={"status": status}).json()["status"] == status
    assert shop.get("/api/orders?show=open").json()["items"] == []
    assert [o["id"] for o in shop.get("/api/orders?show=shipped").json()["items"]] == [order]
    assert shop.patch(f"/api/orders/{order}", json={"status": "lost"}).status_code == 422


def test_bad_amounts_are_refused(shop):
    chat = _lead(shop)
    assert _confirm(shop, chat, total=-1).status_code == 422
    assert _confirm(shop, chat, product="").status_code == 422
    assert shop.get("/api/orders").json()["items"] == []


def test_orders_stay_inside_their_shop(two_shops):
    a, b = two_shops
    foreign = a.add_product(product_name="Theirs")
    order = _confirm(a, _lead(a)).json()["id"]
    own = _confirm(b, _lead(b), product_id=foreign).json()
    assert own["number"] == 1001 and own["image"] == ""
    assert b.patch(f"/api/orders/{order}", json={"status": "shipped"}).status_code == 404
    assert _confirm(b, a.chats()[0]["id"]).status_code == 404
    assert [o["id"] for o in b.get("/api/orders").json()["items"]] == [own["id"]]
    assert b.get("/api/overview").json()["last_day"]["orders"] == 1


def test_overview_counts_sales_by_day(shop):
    product = shop.add_product(product_name="Leather jacket", images=["https://img.test/a.jpg"])
    now = datetime.now(timezone.utc)
    for days, total, status in ((0, 100, "to_pack"), (2, 50, "shipped"), (9, 40, "shipped"), (3, 999, "cancelled"), (30, 500, "shipped")):
        order = _confirm(shop, _lead(shop), total=total, product_id=product).json()["id"]
        shop.run(db.execute, "UPDATE orders SET created_at=$2, status=$3 WHERE workspace_id=:ws AND id=$1", order, now - timedelta(days=days), status)
    page = shop.get("/api/overview").json()
    assert page["last_day"]["sales"] == 100 and page["last_day"]["orders"] == 1 and page["last_day"]["to_pack"] == 1
    assert (page["sales"]["total"], page["sales"]["before"], len(page["sales"]["days"])) == (50, 40, 7)
    assert len(page["orders"]) == 3
    assert shop.get("/api/best-seller").json()["best_seller"]["name"] == "Leather jacket"


def test_overview_of_a_new_shop_is_empty(shop):
    page = shop.get("/api/overview").json()
    assert page["orders"] == page["waiting"] == page["posts"] == page["to_confirm"] == [] and page["saved"] is None
    assert page["last_day"] == {"sales": 0, "orders": 0, "to_pack": 0, "answered": 0}


def test_overview_shows_who_waits_and_what_to_confirm(shop):
    chat = _lead(shop)
    page = shop.get("/api/overview").json()
    assert [w["id"] for w in page["waiting"]] == [chat] and page["waiting"][0]["text"] == "I want to order"
    assert [w["id"] for w in page["to_confirm"]] == [chat]


def test_forgetting_a_customer(shop):
    chat = _lead(shop)
    order = _confirm(shop, chat).json()["id"]
    assert shop.delete(f"/api/inbox/conversations/{chat}").status_code == 409
    shop.patch(f"/api/orders/{order}", json={"status": "shipped"})
    assert shop.delete(f"/api/inbox/conversations/{chat}").status_code == 200
    left = shop.get("/api/orders").json()["items"][0]
    assert (left["name"], left["phone"], left["address"], left["total"]) == ("", "", "", 89)


def test_old_orders_lose_the_customer(shop, monkeypatch):
    monkeypatch.setenv("MESSAGE_RETENTION_DAYS", "30")
    for status in ("shipped", "to_pack"):
        order = _confirm(shop, _lead(shop)).json()["id"]
        shop.run(db.execute, "UPDATE orders SET status=$2, updated_at=now() - interval '40 days' WHERE workspace_id=:ws AND id=$1", order, status)
    shop.run(privacy.forget_old_messages)
    assert [o["phone"] for o in shop.get("/api/orders").json()["items"]] == ["555 11 22 33", ""]
