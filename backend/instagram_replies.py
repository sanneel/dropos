"""Keyword rules, and comments when ENABLE_COMMENTS is set.

A rule is {"keywords": [...], "reply": "..."}. The first one with a keyword in the
text wins, a rule without keywords always matches. Rules for messages run before
the assistant in reply_ai.py."""

import logging
from typing import Optional

import conversations
import messaging
import shop_settings
from database import db

log = logging.getLogger(__name__)


def match_rule(text: str, rules: list) -> Optional[dict]:
    t = (text or "").lower()
    for rule in rules or []:
        if not isinstance(rule, dict):
            continue
        reply = str(rule.get("reply") or "").strip()
        keywords = [str(k).strip().lower() for k in (rule.get("keywords") or []) if str(k).strip()]
        if reply and (not keywords or any(k in t for k in keywords)):
            return {"reply": reply, "keywords": keywords}
    return None


async def process_comments(entry: dict) -> None:
    account = str(entry.get("id") or "")
    for change in entry.get("changes") or []:
        value = change.get("value") or {}
        if change.get("field") != "comments" or not isinstance(value, dict):
            continue
        comment_id = str(value.get("comment_id") or value.get("id") or "")
        author = value.get("from") or {}
        if comment_id and value.get("text") and str(author.get("id") or "") != account:
            await handle_comment(account, comment_id, str(author.get("id") or ""), str(author.get("username") or ""),
                                 str(value["text"]), "comment", str((value.get("media") or {}).get("id") or ""))


async def handle_comment(account: str, comment_id: str, author_id: str, username: str, text: str, channel: str, ref: str) -> None:
    conversation_id = await conversations.receive(account=account, customer_id=author_id, username=username, meta_id=f"c:{comment_id}",
                                                  text=text, channel=channel, thread_ref=ref)
    settings = await shop_settings.load()
    if conversation_id and settings.get("instagram_auto_reply_enabled"):
        await answer_by_rule(conversation_id, text, settings.get("instagram_reply_rules") or [], comment_id)


async def answer_by_rule(conversation_id: int, text: str, rules: list, external_id: str) -> bool:
    rule = match_rule(text, rules)
    if not rule or await db.has_replied_to_comment(external_id):
        return False
    try:
        await messaging.send_text(await conversations.get(conversation_id), rule["reply"], "ai")
    except messaging.SendError as exc:
        log.warning("Rule reply not sent: %s", exc.code)
        return False
    await db.log_comment_reply(external_id, ",".join(rule["keywords"]) or "*", "rule")
    await conversations.set_status(conversation_id, "ai")
    return True
