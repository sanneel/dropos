"""Connect, disconnect and the calls Meta makes to us."""

import hmac
import json
import logging
import secrets
import time
from typing import Optional

import jwt
from fastapi import APIRouter, BackgroundTasks, Form, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field

import activity
import conversations
import instagram_accounts
import instagram_connect
import instagram_replies
import instagram_sync
import post_products
import privacy
import webhook_queue
from config import platform
from database import db
from meta_api import MetaError, parse_signed_request, webhook_signature_ok
from security import limiter
from signing import jwt_secret
from tenancy import current_workspace, use_workspace

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/instagram")

_STATE_COOKIE = "dropos_ig_state"
_COOKIE_PATH = "/api/instagram/oauth"


def request_base(request: Request) -> str:
    """Public address of this app: the configured one, else how the browser reached us."""
    return instagram_connect.public_base_url() or str(request.base_url).rstrip("/")


@router.post("/oauth/start")
@limiter.limit("20/minute")
async def oauth_start(request: Request):
    """Returns the address the Connect button should open."""
    if not instagram_connect.provider().configured():
        raise HTTPException(409, "Instagram is not set up on this installation yet.")
    redirect = instagram_connect.redirect_uri(request_base(request))
    # The state travels to Meta and back; the cookie stays in this browser.
    # Both must match on return, so nobody else can finish this connection.
    nonce = secrets.token_urlsafe(24)
    state = jwt.encode({"purpose": "ig_oauth", "ws": current_workspace(), "nonce": nonce, "exp": int(time.time()) + 600},
                       jwt_secret(), algorithm="HS256")
    resp = JSONResponse({"url": instagram_connect.provider().authorize_url(state, redirect)})
    resp.set_cookie(_STATE_COOKIE, nonce, max_age=600, httponly=True, samesite="lax",
                    secure=redirect.startswith("https://"), path=_COOKIE_PATH)
    return resp


@router.get("/oauth/callback")
@limiter.limit("30/minute")
async def oauth_callback(request: Request, code: Optional[str] = None, state: Optional[str] = None,
                         error: Optional[str] = None):
    """Meta sends the browser back here. Always ends on the Instagram settings page."""
    def back(outcome: str) -> RedirectResponse:
        resp = RedirectResponse(f"/app?ig={outcome}#settings/instagram", status_code=303)
        resp.delete_cookie(_STATE_COOKIE, path=_COOKIE_PATH)
        return resp

    if error:
        return back("cancelled" if error == "access_denied" else "failed")
    try:
        claims = jwt.decode(state or "", jwt_secret(), algorithms=["HS256"])
    except jwt.PyJWTError:
        return back("expired")
    nonce = request.cookies.get(_STATE_COOKIE) or ""
    if not code or claims.get("purpose") != "ig_oauth" or not nonce \
            or not hmac.compare_digest(str(claims.get("nonce") or "").encode(), nonce.encode()):
        return back("expired")

    with use_workspace(claims["ws"]):
        try:
            return back(await _finish(code, instagram_connect.redirect_uri(request_base(request))))
        except MetaError as exc:
            log.warning("Instagram connect failed for workspace %s: %s (code %s)", claims["ws"], exc.kind, exc.code)
            return back("failed")
        except instagram_accounts.AccountTaken:
            return back("taken")


async def _finish(code: str, redirect: str) -> str:
    source = instagram_connect.provider()
    grant = await source.exchange_code(code, redirect)
    accounts = await source.list_accounts(grant["access_token"])
    if not accounts:
        return "no_account"
    if len(accounts) > 1:
        await instagram_connect.hold_for_choice(grant, accounts)
        return "choose"
    await instagram_connect.finish(grant, accounts[0])
    return "connected"


class Choice(BaseModel):
    id: str


@router.post("/oauth/choose")
async def oauth_choose(body: Choice):
    try:
        if not await instagram_connect.choose(body.id):
            raise HTTPException(410, "This choice has expired. Press Connect Instagram again.")
    except instagram_accounts.AccountTaken:
        raise HTTPException(409, "This Instagram account is already connected to another shop.")
    except MetaError as exc:
        log.warning("Instagram connect failed: %s (code %s)", exc.kind, exc.code)
        raise HTTPException(502, "Meta did not answer as expected. Try again.")
    return {"ok": True}


@router.post("/oauth/disconnect")
async def oauth_disconnect():
    await instagram_connect.disconnect()
    return {"ok": True}


@router.get("/sync")
async def sync_state():
    return await instagram_sync.state()


@router.post("/sync")
@limiter.limit("6/minute")
async def sync_again(request: Request):
    account = await instagram_accounts.get()
    if not instagram_accounts.usable(account):
        raise HTTPException(409, "Instagram is no longer connected. Connect it again in Settings.")
    if (await instagram_sync.state())["status"] in ("none", "done"):
        await instagram_accounts.queue_sync(account["ig_user_id"])
    return await instagram_sync.state()


@router.get("/found-products")
async def found_products():
    return await post_products.found()


class FoundProduct(BaseModel):
    id: int
    name: str = Field(min_length=1, max_length=200)
    price: float = Field(gt=0, lt=100_000)


class FoundProducts(BaseModel):
    items: list[FoundProduct] = Field(max_length=100)


@router.post("/found-products")
async def add_found_products(body: FoundProducts):
    added = 0
    for item in body.items:
        if item.name.strip():
            added += await post_products.make_product(item.id, item.name.strip(), item.price)
    return {"added": added}


@router.post("/found-products/{post_id}/skip")
async def skip_found_product(post_id: int):
    if not await post_products.leave_out(post_id):
        raise HTTPException(404, "Not found")
    return {"ok": True}


async def _signed_workspace(signed_request: str) -> Optional[int]:
    payload = parse_signed_request(signed_request)
    if not payload or not payload.get("user_id"):
        raise HTTPException(400, "Invalid signed request")
    return await db.system_fetchval("""
        SELECT workspace_id FROM instagram_accounts
        WHERE $1 IN (ig_user_id, NULLIF(scoped_id,''), NULLIF(meta_user_id,'')) LIMIT 1
    """, str(payload["user_id"]))


@router.post("/oauth/deauthorize")
async def oauth_deauthorize(bg: BackgroundTasks, signed_request: str = Form("")):
    """Meta calls this when the owner removes nore.ge in their Meta or Instagram settings."""
    workspace_id = await _signed_workspace(signed_request)
    if workspace_id:
        with use_workspace(workspace_id):
            await instagram_accounts.disconnect("revoked")
            await activity.record("config", "Instagram access was removed on Meta's side. Connect it again to keep going.",
                                  level="warn")
    else:
        # The id can belong to the person who logged in, whom we do not know. The tokens tell who left.
        bg.add_task(instagram_connect.check_accounts)
    return {"ok": True}


@router.post("/oauth/data-deletion")
async def oauth_data_deletion(request: Request, signed_request: str = Form("")):
    """Meta calls this when the owner asks for their data to be deleted."""
    code = await privacy.handle_deletion_request(await _signed_workspace(signed_request))
    return {"url": f"{request_base(request)}/data-deletion/{code}", "confirmation_code": code}


@router.get("/webhook")
async def webhook_verify(mode: str = Query("", alias="hub.mode"), token: str = Query("", alias="hub.verify_token"),
                         challenge: str = Query("", alias="hub.challenge")):
    expected = platform.webhook_verify_token()
    if expected and mode == "subscribe" and hmac.compare_digest(token.encode(), expected.encode()):
        return PlainTextResponse(challenge)
    raise HTTPException(403, "Forbidden")


@router.post("/webhook")
async def webhook_receive(request: Request, bg: BackgroundTasks):
    raw = await request.body()
    if not webhook_signature_ok(raw, request.headers.get("X-Hub-Signature-256", "")):
        log.warning("Webhook with a missing or bad signature was refused")
        raise HTTPException(403, "Invalid signature")
    try:
        body = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Invalid JSON")
    if await webhook_queue.store(body):
        bg.add_task(webhook_queue.drain, handle_event)
    return {"ok": True}


async def handle_event(entry: dict) -> None:
    await conversations.ingest(entry)
    if platform.comments_enabled():
        await instagram_replies.process_comments(entry)


@router.get("/reply-log")
async def reply_log(limit: int = 50):
    return await db.get_comment_reply_log(max(1, min(limit, 200)))
