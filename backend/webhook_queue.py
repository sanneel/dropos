"""Instagram events wait in a table between Meta's call and our work on them.

The webhook only stores the event and answers. A row leaves the table once it
has been handled, so a restart in between loses nothing, and no copy of the
message text stays behind."""

import asyncio
import json
import logging
from typing import Awaitable, Callable, Optional

import instagram_accounts
from database import db
from tenancy import use_workspace

log = logging.getLogger(__name__)

_MAX_ATTEMPTS = 8
_wake = asyncio.Event()
_draining = asyncio.Lock()


async def store(body: dict) -> int:
    """Files every entry under the shop whose account received it. Unknown accounts are dropped."""
    if not isinstance(body, dict) or body.get("object") != "instagram":
        return 0
    entries = [e for e in body.get("entry") or [] if isinstance(e, dict)]
    owners = {i: await instagram_accounts.find_workspace(i) for i in {str(e.get("id") or "") for e in entries}}
    rows = [(owners[str(e.get("id") or "")], json.dumps(e)) for e in entries if owners[str(e.get("id") or "")]]
    if len(rows) < len(entries):
        log.warning("Dropped %d webhook entries for an Instagram account no shop has connected", len(entries) - len(rows))
    if rows:
        async with db.transaction() as conn:
            await conn.executemany("INSERT INTO webhook_events (workspace_id, payload) VALUES ($1,$2)", rows)
        _wake.set()
    return len(rows)


async def _claim() -> Optional[dict]:
    row = await db.system_fetchrow("""
        UPDATE webhook_events SET attempts = attempts + 1, next_try_at = now() + interval '30 seconds' * (attempts + 1)
        WHERE id = (SELECT id FROM webhook_events WHERE next_try_at <= now() AND attempts < $1
                    ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)
        RETURNING id, workspace_id, payload, attempts
    """, _MAX_ATTEMPTS)
    return dict(row) if row else None


async def drain(handle: Callable[[dict], Awaitable[None]]) -> int:
    """Handles everything that is due, one event at a time and in order."""
    done = 0
    async with _draining:
        while event := await _claim():
            try:
                with use_workspace(event["workspace_id"]):
                    await handle(json.loads(event["payload"]))
            except Exception as exc:
                # The error text may quote the message, so only its type is logged
                log.error("Webhook event %s failed, attempt %s: %s", event["id"], event["attempts"], type(exc).__name__)
                continue
            await db.system_execute("DELETE FROM webhook_events WHERE id=$1", event["id"])
            done += 1
    return done


async def run_loop(handle: Callable[[dict], Awaitable[None]]) -> None:
    while True:
        _wake.clear()
        try:
            await drain(handle)
            await db.system_execute("DELETE FROM webhook_events WHERE received_at < now() - interval '7 days'")
        except Exception as exc:
            log.error("Webhook queue stopped for a moment: %s", type(exc).__name__)
        try:
            await asyncio.wait_for(_wake.wait(), timeout=15)
        except asyncio.TimeoutError:
            pass
