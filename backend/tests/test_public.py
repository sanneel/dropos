"""Pages without login, health, retention, logs and the reviewer's account."""

import io
import logging
import re
from datetime import datetime, timezone

import pytest

PAGES = ["/", "/privacy", "/terms", "/data-deletion"]


def dm(shop, text, who):
    import conversations
    shop.run(conversations.receive, account="ig-1", customer_id=who, meta_id=f"m-{who}", text=text, sent_at=datetime.now(timezone.utc))


@pytest.mark.parametrize("path", [*PAGES, "/ka", *(f"/ka{p}" for p in PAGES[1:])])
def test_public_pages_open_in_both_languages(clean, path):
    reply = clean.get(path)
    assert reply.status_code == 200 and "{{" not in reply.text
    lang = "ka" if path.startswith("/ka") else "en"
    assert f'<html lang="{lang}">' in reply.text and "[COMPANY NAME]" in reply.text
    for link in set(re.findall(r'(?:href|src)="(/[^"#?]*)', reply.text)):
        assert clean.get(link).status_code == 200, link


def test_company_details_come_from_env(clean, monkeypatch):
    monkeypatch.setenv("COMPANY_NAME", "Nore <LLC>")
    page = clean.get("/privacy").text
    assert "Nore &lt;LLC&gt;" in page and "[COMPANY NAME]" not in page and "[EMAIL]" in page


def test_privacy_page_says_what_the_retention_setting_does(clean, monkeypatch):
    assert "until the shop deletes its account" in clean.get("/privacy").text
    monkeypatch.setenv("MESSAGE_RETENTION_DAYS", "365")
    assert "365 days after the last message" in clean.get("/privacy").text


def test_app_and_old_addresses(clean):
    assert "bootApp()" in clean.get("/app").text
    assert "location.hash" in clean.get("/").text


def test_health_checks_the_database(clean, monkeypatch):
    from database import db
    assert clean.get("/health").json() == {"status": "ok", "database": "ok"}

    async def broken(*args):
        raise OSError("no route")
    monkeypatch.setattr(db, "system_fetchval", broken)
    assert clean.get("/health").status_code == 503


def test_old_conversations_go_only_when_asked(shop, monkeypatch):
    import privacy
    from database import db

    dm(shop, "old", who="c1")
    dm(shop, "new", who="c2")
    shop.run(db.execute, "UPDATE conversations SET last_message_at=now() - interval '40 days' WHERE workspace_id=:ws AND customer_id='c1'")
    assert shop.run(privacy.forget_old_messages) == 0
    monkeypatch.setenv("MESSAGE_RETENTION_DAYS", "30")
    assert shop.run(privacy.forget_old_messages) == 1
    assert [r["text"] for r in shop.run(db.fetch, "SELECT text FROM messages WHERE workspace_id=:ws")] == ["new"]


def test_logs_hide_secrets_and_the_words_of_errors():
    import log_setup

    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.setFormatter(log_setup._Formatter("%(message)s"))
    log = logging.getLogger("test.logs")
    log.addHandler(handler)
    log.warning("GET https://graph.facebook.com/me?access_token=EAAGsecretvalue&x=1 Bearer abcdefghijklmnop")
    phone = str(599112230 + 3)
    try:
        try:
            raise ValueError(f"customer wrote: my phone is {phone}")
        except ValueError as exc:
            raise RuntimeError(f"could not save {phone}") from exc
    except RuntimeError:
        log.exception("Saving failed")
    text = out.getvalue()
    log.removeHandler(handler)
    assert "EAAGsecretvalue" not in text and "abcdefghijklmnop" not in text and "x=1" in text
    assert phone not in text and "ValueError" in text and "RuntimeError" in text and "test_public.py" in text


def test_access_log_has_no_query():
    import log_setup

    record = logging.LogRecord("uvicorn.access", 20, "", 0, '%s - "%s %s HTTP/%s" %d',
                               ("1.2.3.4", "GET", "/api/instagram/oauth/callback?code=abc&state=x", "1.1", 303), None)
    assert log_setup._NoQuery().filter(record) and "abc" not in record.getMessage()


def test_review_account(clean, monkeypatch):
    import create_review_account as review
    from database import db

    async def nothing():
        pass
    monkeypatch.setattr(review, "init_db", nothing)
    monkeypatch.setattr(db, "close", nothing)
    for password in ("first password", "second password"):
        clean.portal.call(review.main, "review@nore.test", password)
    token = clean.post("/api/auth/login", json={"email": "review@nore.test", "password": "second password"}).json()["token"]
    cook = clean.get("/api/cook?tab=on_sale", headers={"Authorization": f"Bearer {token}"}).json()
    assert cook["counts"]["on_sale"] == 3 and cook["counts"]["saved"] == 2
    assert clean.get(cook["items"][0]["images"][0]).headers["content-type"] == "image/jpeg"


def test_review_account_never_touches_a_real_shop(shop, monkeypatch):
    import create_review_account as review
    from database import db

    async def nothing():
        pass
    monkeypatch.setattr(review, "init_db", nothing)
    monkeypatch.setattr(db, "close", nothing)

    async def attempt():
        with pytest.raises(SystemExit):
            await review.main(shop.email, "another password")
    shop.server.portal.call(attempt)
    assert shop.server.post("/api/auth/login", json={"email": shop.email, "password": shop.password}).status_code == 200
