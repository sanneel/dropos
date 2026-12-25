"""Conversations: what arrives, what is sent, and when Instagram allows it."""
import json
import time

import httpx
import pytest

import conversations
import messaging
import meta_api
from database import db
from services import public_images
from test_isolation import deliver

ME, HER = "17841", "555001"


class Meta:
    """Accepts messages and remembers them. `fail` makes it refuse."""

    def __init__(self):
        self.sent, self.fail, self.before_answer = [], None, None

    def __call__(self, request):
        path = request.url.path
        if path.endswith("/messages"):
            assert request.headers["authorization"] == f"Bearer TOKEN-{ME}" and path == f"/v27.0/{ME}/messages"
            if self.fail == "network":
                raise httpx.ReadTimeout("slow")
            if self.fail:
                return httpx.Response(400, json={"error": {"message": "no", **self.fail}})
            self.sent.append(json.loads(request.content))
            mid = f"out{len(self.sent)}"
            if self.before_answer:
                self.before_answer(mid, self.sent[-1])
            return httpx.Response(200, json={"recipient_id": HER, "message_id": mid})
        if path.endswith(f"/{HER}"):
            return httpx.Response(200, json={"id": HER, "name": "Mariam K", "username": "mariam.k"})
        return httpx.Response(200, json={"success": True})


@pytest.fixture
def meta(shop, monkeypatch):
    fake = Meta()
    monkeypatch.setattr(meta_api, "transport", httpx.MockTransport(fake))
    shop.connect_instagram(ME)
    return fake


_n = iter(range(10 ** 6))


def event(message=None, sender=HER, at=None, **extra):
    recipient = ME if sender != ME else HER
    body = {"sender": {"id": sender}, "recipient": {"id": recipient}, "timestamp": int((at or time.time()) * 1000), **extra}
    if message is not None:
        body["message"] = {"mid": f"in{next(_n)}", **message}
    return {"object": "instagram", "entry": [{"id": ME, "time": 1, "messaging": [body]}]}


def write(shop, text="hello", **kw):
    assert deliver(shop.server, event({"text": text, **kw.pop("message", {})}, **kw)).status_code == 200


def send(shop, text="yes"):
    return shop.post(f"/api/inbox/conversations/{shop.chats()[0]['id']}/send", json={"text": text})


def test_messages_become_one_conversation(shop, meta):
    write(shop, "hello")
    write(shop, "do you deliver?")
    [chat] = shop.chats()
    assert chat["title"] == "mariam.k" and chat["unread"] == 2 and chat["preview"] == "do you deliver?"
    assert chat["status"] == "needs_you" and chat["reason"] == "no_ai", "without an AI key the owner answers"
    detail = shop.chat()
    assert [m["text"] for m in detail["messages"]] == ["hello", "do you deliver?"]
    assert shop.chats()[0]["unread"] == 0, "reading clears the badge"


def test_the_owner_answers(shop, meta):
    write(shop)
    reply = send(shop, "  გამარჯობა!  ").json()
    assert meta.sent == [{"recipient": {"id": HER}, "message": {"text": "გამარჯობა!"}}]
    assert reply["messages"][-1]["status"] == "sent" and reply["messages"][-1]["author"] == "owner" and reply["status"] == "done"
    assert send(shop, "   ").status_code == 400


def test_long_georgian_text_is_split_at_instagrams_limit(shop, meta):
    write(shop)
    text = "ეს არის საკმაოდ გრძელი წინადადება მაღაზიის შესახებ. " * 20
    send(shop, text)
    parts = [m["message"]["text"] for m in meta.sent]
    assert len(parts) > 2 and all(len(p.encode()) <= 1000 and p.endswith(".") for p in parts)
    assert " ".join(parts) == text.strip()
    assert messaging.split_text("ა" * 700) == ["ა" * 333, "ა" * 333, "ა" * 34]


def test_after_24_hours_nothing_is_sent(shop, meta):
    write(shop, at=time.time() - 24 * 3600 - 60)
    chat = shop.chats()[0]
    assert chat["window_open"] is False
    reply = send(shop)
    assert reply.status_code == 409 and "24 hours" in reply.json()["detail"] and meta.sent == []
    write(shop, "still there?")
    assert shop.chats()[0]["window_open"] is True and send(shop).status_code == 200


def test_the_window_closes_exactly_a_day_after_the_customers_last_message(shop, meta):
    write(shop, at=time.time() - 24 * 3600 + 60)
    assert shop.chats()[0]["window_open"] is True
    send(shop)
    shop.run(db.execute, "UPDATE conversations SET last_customer_at = now() - interval '24 hours' WHERE workspace_id=:ws")
    assert shop.chats()[0]["window_open"] is False, "our own answer does not extend it"


def test_a_reply_from_the_instagram_app_is_kept_and_pauses_the_assistant(shop, meta):
    write(shop, "is it in stock?")
    deliver(shop.server, event({"text": "yes, today", "is_echo": True}, sender=ME))
    chat = shop.chat()
    assert [(m["author"], m["text"]) for m in chat["messages"]] == [("customer", "is it in stock?"), ("owner", "yes, today")]
    assert chat["ai_paused"] is True and chat["status"] == "done"
    shop.patch(f"/api/inbox/conversations/{chat['id']}", json={"ai_paused": False})
    assert shop.chat()["ai_paused"] is False


@pytest.mark.parametrize("when", ["before", "after"])
def test_the_echo_of_our_own_message_changes_nothing(shop, meta, when):
    write(shop)

    def echo(mid, sent):
        payload = event({"text": sent["message"]["text"], "is_echo": True}, sender=ME)
        payload["entry"][0]["messaging"][0]["message"]["mid"] = mid
        return payload
    if when == "before":     # Meta's notification wins the race against its own answer
        meta.before_answer = lambda mid, sent: shop_events.append(echo(mid, sent))
        shop_events = []
        original = messaging.call

        async def call(*args, **kwargs):
            answer = await original(*args, **kwargs)
            for payload in shop_events:
                await conversations.ingest(payload["entry"][0])
            return answer
        messaging.call = call
        try:
            send(shop, "yes  it is")
        finally:
            messaging.call = original
    else:
        send(shop, "yes  it is")
        deliver(shop.server, echo("out1", meta.sent[0]))
    chat = shop.chat()
    assert [m["text"] for m in chat["messages"]] == ["hello", "yes  it is"]
    assert chat["messages"][-1]["status"] == "sent" and chat["ai_paused"] is False


def test_a_timeout_is_not_called_a_failure_and_the_echo_settles_it(shop, meta):
    write(shop)
    meta.fail = "network"
    reply = send(shop, "are you there")
    assert reply.status_code == 502 and "Check in the Instagram app" in reply.json()["detail"]
    chat = shop.chat()
    assert chat["messages"][-1]["error"] == "unknown" and chat["reason"] == "send_failed"
    deliver(shop.server, event({"text": "are you there", "is_echo": True}, sender=ME))
    assert [m["status"] for m in shop.chat()["messages"]] == ["received", "sent"]


@pytest.mark.parametrize("error, status, words", [
    ({"code": 200}, 409, "Allow access to messages"),
    ({"code": 10, "error_subcode": 2534022}, 409, "24 hours"),
    ({"code": 100}, 502, "did not accept"),
])
def test_refusals_are_explained(shop, meta, error, status, words):
    write(shop)
    meta.fail = error
    reply = send(shop)
    assert reply.status_code == status and words in reply.json()["detail"]
    assert shop.chat()["messages"][-1]["status"] == "failed"


def test_a_withdrawn_token_asks_to_reconnect(shop, meta):
    write(shop)
    meta.fail = {"code": 190}
    assert "Connect it again" in send(shop).json()["detail"]
    assert shop.get("/api/settings").json()["instagram"]["needs_reconnect"] is True


KINDS = [
    ({"attachments": [{"type": "image", "payload": {"url": "https://cdn.example/a.jpg"}}]}, "image"),
    ({"attachments": [{"type": "video", "payload": {"url": "https://cdn.example/a.mp4"}}]}, "video"),
    ({"attachments": [{"type": "audio", "payload": {"url": "https://cdn.example/a.mp4"}}]}, "audio"),
    ({"attachments": [{"type": "share", "payload": {"url": "https://cdn.example/a.jpg"}}]}, "post"),
    ({"attachments": [{"type": "ig_post", "payload": {"ig_post_media_id": "9", "url": "https://cdn.example/a.jpg"}}]}, "post"),
    ({"attachments": [{"type": "ig_reel", "payload": {"reel_video_id": "9", "url": "x", "title": "t"}}]}, "post"),
    ({"attachments": [{"type": "story_mention", "payload": {"url": "https://cdn.example/a.jpg"}}]}, "story"),
    ({"text": "nice", "reply_to": {"story": {"id": "77", "url": "https://cdn.example/s.jpg"}}}, "story"),
    ({"attachments": [{"type": "something_new", "payload": None}]}, "unsupported"),
    ({"is_unsupported": True}, "unsupported"),
    ({}, "unsupported"),
]


@pytest.mark.parametrize("message, kind", KINDS)
def test_every_kind_of_message_is_shown(shop, meta, message, kind):
    deliver(shop.server, event(message))
    [m] = shop.chat()["messages"]
    assert [a["type"] for a in m["attachments"]] == [kind]
    assert "cdn.example" not in json.dumps(m)
    if "text" not in message:
        assert shop.chats()[0]["preview_type"] == kind


def test_events_that_are_not_messages_do_not_break_anything(shop, meta):
    write(shop, "price?")
    mid = shop.run(db.fetchval, "SELECT meta_id FROM messages WHERE workspace_id=:ws")
    for extra in ({"reaction": {"mid": mid, "action": "react", "emoji": "❤"}}, {"read": {"mid": mid}},
                  {"referral": {"ref": "x"}}, {"message": {"admin_text": "handoff"}}, {}):
        assert deliver(shop.server, event(**({"message": None} if "message" not in extra else {}), **{k: v for k, v in extra.items() if k != "message"})).status_code == 200
    odd = {"object": "instagram", "entry": [{"id": ME}, {"id": ME, "messaging": ["x", None]}, {"id": ME, "changes": [{"field": "messages"}]}]}
    assert deliver(shop.server, odd).status_code == 200
    assert shop.run(db.fetchval, "SELECT COUNT(*) FROM webhook_events WHERE workspace_id=:ws") == 0
    assert shop.texts() == ["price?"]
    deliver(shop.server, event(postback={"mid": "pb1", "title": "Where are you?", "payload": "X"}))
    assert shop.texts() == ["price?", "Where are you?"]


def test_edits_and_unsent_messages_are_followed(shop, meta):
    write(shop, "secret adress")
    mid = shop.run(db.fetchval, "SELECT meta_id FROM messages WHERE workspace_id=:ws")
    deliver(shop.server, event(message_edit={"mid": mid, "text": "secret address", "num_edit": 1}))
    assert shop.texts() == ["secret address"]
    payload = event({"is_deleted": True})
    payload["entry"][0]["messaging"][0]["message"]["mid"] = mid
    deliver(shop.server, payload)
    [m] = shop.chat()["messages"]
    assert m["status"] == "deleted" and m["text"] == ""


def test_events_wrapped_as_changes_are_understood(shop, meta):
    value = event({"text": "hi"})["entry"][0]["messaging"][0]
    deliver(shop.server, {"object": "instagram", "entry": [{"id": ME, "changes": [{"field": "messages", "value": value}]}]})
    assert shop.texts() == ["hi"]


def test_a_shared_post_or_an_answer_to_a_product_names_the_product(shop, meta):
    lamp = shop.add_product(stage="LIVE", product_name="Moon lamp")
    shop.run(db.update_product_fields, lamp, {"instagram_media_id": "media-9"})
    deliver(shop.server, event({"attachments": [{"type": "ig_post", "payload": {"ig_post_media_id": "media-9", "url": "x"}}]}))
    assert shop.chat()["messages"][0]["product"] == {"id": lamp, "name": "Moon lamp", "price": 49}
    shop.post(f"/api/inbox/conversations/{shop.chats()[0]['id']}/product", json={"product_id": lamp})
    write(shop, "how much?", message={"reply_to": {"mid": "out1"}})
    assert shop.chat()["messages"][-1]["product"]["id"] == lamp


def test_insert_product_sends_photo_then_price(shop, meta, monkeypatch):
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://dropos.test")
    lamp = shop.add_product(stage="LIVE", product_name="Moon lamp", description="Soft light for the bedroom.")
    write(shop)
    reply = shop.post(f"/api/inbox/conversations/{shop.chats()[0]['id']}/product", json={"product_id": lamp}).json()
    photo, text = (m["message"] for m in meta.sent)
    assert photo["attachments"]["type"] == "image" and photo["attachments"]["payload"]["url"].startswith("https://dropos.test/api/image?jpeg=1")
    assert text == {"text": "Moon lamp, 49 ₾\nSoft light for the bedroom."}
    assert [m["product"]["id"] for m in reply["messages"][1:]] == [lamp, lamp]


def test_pictures_are_fetched_by_the_server(shop, meta, monkeypatch):
    deliver(shop.server, event({"attachments": [{"type": "image", "payload": {"url": "https://cdn.example/a.jpg"}}]}))
    monkeypatch.setattr(public_images, "transport", httpx.MockTransport(
        lambda r: httpx.Response(200, content=b"jpeg", headers={"content-type": "image/jpeg"})))
    message = shop.chat()["messages"][0]
    assert message["attachments"][0]["has_image"]
    picture = shop.get(f"/api/inbox/messages/{message['id']}/attachments/0")
    assert picture.content == b"jpeg" and picture.headers["cache-control"].startswith("private")
    assert shop.get(f"/api/inbox/messages/{message['id']}/attachments/5").status_code == 404


def test_filters_and_status(shop, meta):
    write(shop, "a", sender="1")
    write(shop, "how much is it?", sender="2")
    listed = shop.get("/api/inbox/conversations").json()
    assert listed["counts"] == {"needs_you": 2, "orders": 1, "open_orders": 1, "all": 2}
    [order] = shop.chats("orders")
    shop.patch(f"/api/inbox/conversations/{order['id']}", json={"status": "done"})
    assert len(shop.chats("needs_you")) == 1 and len(shop.chats("orders")) == 1
    assert shop.get("/api/inbox/conversations?show=nonsense").status_code == 422
    shop.delete(f"/api/inbox/conversations/{order['id']}")
    assert len(shop.chats()) == 1


def test_the_simulator_works_without_any_keys_but_not_in_production(shop, monkeypatch):
    assert shop.post("/api/inbox/simulate", json={"text": "hello"}).status_code == 200
    assert send(shop, "hi there").json()["messages"][-1]["status"] == "sent"
    monkeypatch.setenv("APP_ENV", "production")
    assert shop.post("/api/inbox/simulate", json={"text": "hello"}).status_code == 404
    assert send(shop, "hi there").status_code == 502


def test_comments_are_ignored_unless_enabled(shop, meta, monkeypatch):
    body = {"object": "instagram", "entry": [{"id": ME, "changes": [{"field": "comments", "value": {
        "id": "c1", "text": "price?", "from": {"id": "9", "username": "gio"}, "media": {"id": "m1"}}}]}]}
    deliver(shop.server, body)
    assert shop.chats() == []
    monkeypatch.setenv("ENABLE_COMMENTS", "true")
    deliver(shop.server, body)
    [chat] = shop.chats()
    assert chat["channel"] == "comment" and chat["title"] == "gio" and chat["window_open"] is True
