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

import activity
import instagram_accounts
import instagram_connect
import instagram_replies
import shop_settings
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
        raise HTTPException(409, "Instagram is not set up on this DropOS yet.")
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
        resp = RedirectResponse(f"/?ig={outcome}#settings/instagram", status_code=303)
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
    await instagram_connect.finish(grant, accounts[0])
    return "connected"


@router.post("/oauth/disconnect")
async def oauth_disconnect():
    await instagram_connect.disconnect()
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
async def oauth_deauthorize(signed_request: str = Form("")):
    """Meta calls this when the owner removes DropOS in their Meta or Instagram settings."""
    workspace_id = await _signed_workspace(signed_request)
    if workspace_id:
        with use_workspace(workspace_id):
            await instagram_accounts.disconnect("revoked")
            await activity.record("config", "Instagram access was removed on Meta's side. Connect it again to keep going.",
                                  level="warn")
    return {"ok": True}


@router.post("/oauth/data-deletion")
async def oauth_data_deletion(request: Request, signed_request: str = Form("")):
    """Meta calls this when the owner asks for their data to be deleted."""
    workspace_id = await _signed_workspace(signed_request)
    if workspace_id:
        with use_workspace(workspace_id):
            await instagram_accounts.forget()
            await db.execute("DELETE FROM inbox_messages WHERE workspace_id=:ws")
            await activity.record("config", "Instagram account and messages deleted on the owner's request", level="warn")
    code = secrets.token_urlsafe(9)
    return {"url": f"{request_base(request)}/?deletion={code}", "confirmation_code": code}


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
    bg.add_task(_process, body)
    return {"ok": True}


async def _process(body: dict) -> None:
    for entry in (body.get("entry") or []) if isinstance(body, dict) else []:
        workspace_id = await instagram_accounts.find_workspace(str(entry.get("id") or ""))
        if not workspace_id:
            log.warning("Webhook for an unknown Instagram account dropped")
            continue
        with use_workspace(workspace_id):
            try:
                await instagram_replies.process_webhook({"object": body.get("object"), "entry": [entry]},
                                                        await shop_settings.load(), db)
            except Exception as exc:
                log.error("Webhook processing failed: %s", type(exc).__name__)


@router.get("/reply-log")
async def reply_log(limit: int = 50):
    return await db.get_comment_reply_log(max(1, min(limit, 200)))
