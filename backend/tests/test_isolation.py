"""One shop must never see, change or receive anything of another."""
import hashlib
import hmac
import json
import re
from pathlib import Path

import pytest

import database
import migrations
from conftest import META_SECRET
from database import db
from tenancy import NoWorkspace


def deliver(server, body, secret=META_SECRET, header=None):
    raw = json.dumps(body).encode()
    signature = header if header is not None else "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return server.post("/api/instagram/webhook", content=raw, headers={"X-Hub-Signature-256": signature})


def dm(account, text, mid="m1", sender="customer-1"):
    return {"object": "instagram", "entry": [{"id": account, "time": 1, "messaging": [
        {"sender": {"id": sender}, "recipient": {"id": account}, "timestamp": 1, "message": {"mid": mid, "text": text}}]}]}


def test_products_of_another_shop_do_not_exist(two_shops):
    a, b = two_shops
    a.use_old_tools(), b.use_old_tools()
    pid = b.add_product(stage="REVIEWED")
    calls = [
        a.get(f"/api/products/{pid}"),
        a.patch(f"/api/products/{pid}", json={"sell_price_eur": 1}),
        a.post(f"/api/products/{pid}/approve"),
        a.post(f"/api/products/{pid}/reject", json={"reason": "x"}),
        a.post(f"/api/products/{pid}/reconsider"),
        a.post(f"/api/products/{pid}/text-edited"),
        a.post(f"/api/products/{pid}/remove-text"),
        a.post(f"/api/products/{pid}/rewrite-caption"),
        a.post(f"/api/products/{pid}/publish-website"),
        a.post(f"/api/products/{pid}/post"),
        a.patch(f"/api/products/{pid}/note", json={"note": "x"}),
        a.post("/api/collage/post", json={"product_ids": [pid, a.add_product()]}),
    ]
    assert [c.status_code for c in calls] == [404] * len(calls)
    assert a.post("/api/products/bulk-status", json={"product_ids": [pid], "stage": "REJECTED"}).json()["moved"] == []
    assert a.post("/api/post", json={"product_ids": [pid]}).json()["queued"] == 0
    assert pid not in [p["id"] for p in a.get("/api/products?stage=REVIEWED").json()["products"]]
    unchanged = b.get(f"/api/products/{pid}").json()
    assert unchanged["stage"] == "REVIEWED" and unchanged["sell_price_eur"] == 49


def test_the_same_supplier_product_can_be_in_two_shops(two_shops):
    a, b = two_shops
    first, second = a.add_product(source_id="1688_1"), b.add_product(source_id="1688_1")
    assert first != second
    assert a.add_product(source_id="1688_1") == first


def test_jobs_brands_and_keywords_are_private(two_shops):
    a, b = two_shops
    a.use_old_tools(), b.use_old_tools()
    job = b.run(db.create_job, ["lamp"])
    brand = b.run(db.default_brand_id)
    b.run(db.add_keywords, brand, ["lamp"])
    keyword = b.run(db.list_keywords, brand)[0]["id"]
    rec = b.run(db.save_recommendation, {"type": "t", "headline": "h"})
    assert a.get(f"/api/jobs/{job}").status_code == a.get(f"/api/jobs/{job}/pipeline").status_code == 404
    assert a.get("/api/jobs").json() == []
    assert a.patch(f"/api/brands/{brand}", json={"name": "x"}).status_code == 404
    assert a.get(f"/api/brands/{brand}/keywords").status_code == 404
    assert a.post("/api/scan", json={"keywords": ["x"], "brand_id": brand}).status_code == 404
    a.delete(f"/api/keywords/{keyword}")
    a.patch(f"/api/keywords/{keyword}?status=retired")
    a.post(f"/api/ai/recommendations/{rec}/dismiss")
    a.delete("/api/jobs")
    assert b.run(db.list_keywords, brand)[0]["status"] == "active"
    assert b.get("/api/ai/recommendations").json()["count"] == 1
    assert b.get(f"/api/jobs/{job}").status_code == 200


def test_settings_do_not_mix_and_the_body_cannot_pick_a_shop(two_shops):
    a, b = two_shops
    assert a.patch("/api/settings", json={"niche": "lamps", "workspace_id": b.id, "advanced_mode": True}).status_code == 200
    assert a.get("/api/settings").json()["niche"] == "lamps"
    assert a.get("/api/settings").json()["advanced_mode"] is False
    assert b.get("/api/settings").json()["niche"] == ""


def test_images_need_their_own_link(two_shops):
    from config.paths import CLEANED_DIR
    a, b = two_shops
    b.use_old_tools()
    pid = b.add_product(images=["https://x.example/1.jpg"])
    (CLEANED_DIR / f"cleaned_{pid}.jpg").write_bytes(b"\xff\xd8jpeg")
    b.run(db.update_product_fields, pid, {"images_json": json.dumps([f"/api/products/{pid}/cleaned-image"])})
    link = b.get(f"/api/products/{pid}").json()["images"][0]
    assert a.server.get(link).status_code == 200, "Instagram can fetch it"
    assert a.get(f"/api/products/{pid}/cleaned-image").status_code == 404
    own = a.add_product()
    signature = link.split("sig=")[1]
    assert a.get(f"/api/products/{own}/cleaned-image?sig={signature}").status_code == 404


def test_a_message_reaches_only_the_shop_it_was_sent_to(two_shops, clean):
    a, b = two_shops
    a.connect_instagram("1784100")
    b.connect_instagram("1784200")
    assert deliver(clean, dm("1784200", "do you have lamps")).status_code == 200
    assert a.texts() == [] and b.texts() == ["do you have lamps"]
    conv = b.get("/api/inbox/conversations").json()["items"][0]["id"]
    message = b.get(f"/api/inbox/conversations/{conv}").json()["messages"][0]["id"]
    path = f"/api/inbox/conversations/{conv}"
    calls = [a.get(path), a.patch(path, json={"status": "done"}), a.delete(path), a.delete(f"{path}/draft"),
             a.post(f"{path}/send", json={"text": "hi"}), a.post(f"{path}/draft/send"),
             a.post(f"{path}/product", json={"product_id": 1}), a._call("PUT", f"{path}/order", json={"name": "x"}),
             a.get(f"/api/inbox/messages/{message}/attachments/0")]
    assert [c.status_code for c in calls] == [404] * len(calls)
    foreign = a.add_product(stage="LIVE")
    assert b.post(f"{path}/product", json={"product_id": foreign}).status_code == 404


def test_unknown_accounts_and_bad_signatures_are_dropped(two_shops, clean):
    a, b = two_shops
    a.connect_instagram("1784100")
    assert deliver(clean, dm("9999", "hello")).status_code == 200
    assert deliver(clean, dm("1784100", "forged"), secret="guess").status_code == 403
    assert deliver(clean, dm("1784100", "unsigned"), header="").status_code == 403
    assert a.texts() == b.texts() == []


def test_without_a_secret_no_webhook_is_accepted(clean, monkeypatch):
    monkeypatch.delenv("META_APP_SECRET")
    assert deliver(clean, dm("1784100", "x"), secret="").status_code == 403


def test_the_old_verify_token_is_gone(clean, monkeypatch):
    ask = "/api/instagram/webhook?hub.mode=subscribe&hub.challenge=42&hub.verify_token="
    assert clean.get(ask + "dropos_webhook_secret").status_code == 403
    assert clean.get(ask).status_code == 403
    monkeypatch.setenv("META_WEBHOOK_VERIFY_TOKEN", "mine")
    assert clean.get(ask + "mine").text == "42"
    assert clean.get(ask + "dropos_webhook_secret").status_code == 403


def test_an_instagram_account_belongs_to_one_shop(two_shops):
    from instagram_accounts import AccountTaken, disconnect
    a, b = two_shops
    a.connect_instagram("1784100")
    with pytest.raises(AccountTaken):
        b.connect_instagram("1784100")
    a.run(disconnect)
    b.connect_instagram("1784100")
    assert not a.get("/api/settings").json()["instagram_connected"]


PLATFORM_SECRETS = {"GEMINI_KEY": "k-gemini", "GROQ_KEY": "k-groq", "CSSBUY_USERNAME": "k-user", "CSSBUY_PASSWORD": "k-pass",
                    "INSTAGRAM_APP_ID": "k-appid", "INSTAGRAM_APP_SECRET": "k-appsecret", "CLIPDROP_KEY": "k-clip",
                    "META_WEBHOOK_VERIFY_TOKEN": "k-verify", "CSSBUY_SESSION_JSON": "k-session"}


def test_platform_settings_never_leave_the_server(two_shops, monkeypatch):
    a, _ = two_shops
    a.use_old_tools()
    for name, value in PLATFORM_SECRETS.items():
        monkeypatch.setenv(name, value)
    a.connect_instagram("1784100")
    a.patch("/api/settings", json={"gemini_key": "mine", "instagram_access_token": "mine", "cssbuy_username": "mine"})
    for path in ("/api/settings", "/api/autopilot", "/api/scheduler/status", "/api/auth/me", "/api/cook"):
        text = a.get(path).text
        assert not [v for v in [*PLATFORM_SECRETS.values(), "TOKEN-1784100", META_SECRET] if v in text], path
        assert "gemini_key" not in text and "cssbuy" not in text.replace("cssbuy_source", "")
    import shop_settings
    loaded = a.run(shop_settings.load)
    assert loaded["gemini_key"] == "k-gemini" and loaded["instagram_access_token"] == "TOKEN-1784100"


LEGACY = [("POST", p) for p in ("private/login", "private/reset", "private/poll", "browser/check", "browser/login-window",
                                "browser/reset", "token")]


def test_direct_login_is_gone(two_shops, monkeypatch):
    a, _ = two_shops
    body = {"access_token": "x", "ig_user_id": "1"}
    assert {a._call(m, f"/api/instagram/{p}", json=body).status_code for m, p in LEGACY} == {404}
    a.patch("/api/settings", json={"ig_private_password": "secret", "ig_private_username": "me"})
    assert "ig_" not in a.get("/api/settings").text
    # and even when the owner turns it on, customers never get it
    monkeypatch.setenv("ENABLE_LEGACY_INSTAGRAM", "true")
    assert {a._call(m, f"/api/instagram/{p}", json=body).status_code for m, p in LEGACY} == {404}


def test_shop_queries_without_a_shop_are_refused():
    with pytest.raises(RuntimeError, match="no workspace filter"):
        database._bind("SELECT * FROM products WHERE id=$1", (1,))
    with pytest.raises(NoWorkspace):
        database._bind("SELECT * FROM products WHERE workspace_id=:ws AND id=$1", (1,))


def test_every_table_with_shop_data_is_guarded_and_erased(clean):
    rows = clean.portal.call(db.system_fetch, """SELECT table_name FROM information_schema.columns
        WHERE table_schema='public' AND column_name='workspace_id' AND table_name <> 'workspace_members'""")
    assert {r["table_name"] for r in rows} == set(migrations.TENANT_TABLES)


CROSS_SHOP = ("UPDATE instagram_syncs s SET status='waiting'", "UPDATE instagram_syncs SET status='waiting' WHERE status='running'", "FROM posts WHERE status='posting'", "kind='search' AND status IN ('queued','scraping') AND id<$1", "WHERE kind='search' AND status IN ('scraping', 'ai_review')", "{where}", "WHERE ig_user_id=$1", "WHERE login_type=$1", "UPDATE webhook_events SET attempts", "FROM webhook_events WHERE", "UPDATE conversations SET ai_locked_until = now()", "UPDATE conversations SET status='needs_you', reason='send_failed' WHERE id",
              "WHERE status='sending' AND sent_at <", "FROM messages m\n            WHERE m.conversation_id = c.id", "WHERE expires_at < now()",
              "FROM conversations WHERE last_message_at <", "UPDATE orders SET name='', phone='', address=''\n                              WHERE status IN", "FROM inbox_messages WHERE NULLIF(received_at")   # built from parts, or meant to find the shop


def test_every_query_in_the_code_names_the_shop():
    """The guard works at run time. This finds a forgotten filter before anybody runs it."""
    backend = Path(database.__file__).parent
    tables = "|".join(migrations.TENANT_TABLES)
    literal = re.compile(r'"""(.*?)"""|"((?:[^"\\\n]|\\.)*)"', re.S)
    missing = []
    for path in [*backend.glob("*.py"), *backend.glob("routes/*.py"), *backend.glob("services/*.py")]:
        if path.name in ("migrations.py", "export_platform_env.py"):
            continue
        for match in literal.finditer(path.read_text(encoding="utf-8")):
            sql = match.group(1) or match.group(2) or ""
            if re.search(rf"\b(SELECT|DELETE|UPDATE|INSERT)\b.*\b(FROM|JOIN|INTO|UPDATE)\s+({tables})\b", sql, re.S) \
                    and "workspace_id" not in sql and not any(c in sql for c in CROSS_SHOP) and not re.search(r"\b(CREATE|ALTER)\b", sql):
                missing.append(f"{path.name}: {sql.strip()[:80]}")
    assert missing == []
