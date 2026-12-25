"""Direct login and browser automation from the single shop version. Off unless
ENABLE_LEGACY_INSTAGRAM is set, and then only for the owner's own shop."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import activity
import instagram_accounts
import instagram_browser
import instagram_private
import shop_settings
from database import db


async def legacy_only() -> None:
    if not shop_settings.legacy_allowed():
        raise HTTPException(404, "Not found")


router = APIRouter(prefix="/api/instagram", dependencies=[Depends(legacy_only)])


def settings_view(settings: dict) -> dict:
    keys = ("instagram_backend", "ig_private_username", "ig_browser_enabled", "ig_browser_headed", "ig_poll_minutes",
            "ig_country", "ig_country_code", "ig_locale", "ig_timezone_offset", "ig_delay_min", "ig_delay_max",
            "ig_quiet_start", "ig_quiet_end", "ig_post_jitter_min")
    return {
        **{k: settings.get(k) for k in keys},
        "ig_private_password_set": bool(settings.get("ig_private_password")),
        "ig_session_id_set": bool(settings.get("ig_session_id")),
        "ig_private_state": instagram_private.state(),
        "ig_browser_state": instagram_browser.state(),
    }


class PastedToken(BaseModel):
    access_token: str
    ig_user_id: str
    username: str = ""


@router.post("/token")
async def paste_token(body: PastedToken):
    token, user_id = "".join(body.access_token.split()), body.ig_user_id.strip()
    if not token or not user_id.isdigit():
        raise HTTPException(400, "Enter the token and the numeric account id.")
    try:
        await instagram_accounts.connect(ig_user_id=user_id, username=body.username.strip().lstrip("@"),
                                         token=token, login_type="pasted")
    except instagram_accounts.AccountTaken:
        raise HTTPException(409, "This Instagram account is connected to another shop.")
    return {"ok": True}


class PrivateLogin(BaseModel):
    verification_code: Optional[str] = None


@router.post("/private/login")
async def private_login(body: PrivateLogin):
    settings = await shop_settings.load()
    if not instagram_private.configured(settings):
        raise HTTPException(400, "Enter the Instagram username and password first, then Save.")
    # force=True: this is a deliberate human attempt, so it runs even while a
    # challenge is pending (the polling loop deliberately does not).
    client = await instagram_private.get_client(settings, verification_code=(body.verification_code or "").strip(), force=True)
    state = instagram_private.state()
    if client is None:
        raise HTTPException(502, state.get("error") or "Login failed")
    await activity.record("config", f"Instagram direct login OK as @{state.get('username')}")
    return {"ok": True, "state": state}


@router.post("/private/reset")
async def private_reset():
    instagram_private.reset_session()
    return {"ok": True, "state": instagram_private.state()}


@router.post("/private/poll")
async def private_poll():
    settings = await shop_settings.load()
    if not instagram_private.configured(settings):
        raise HTTPException(400, "Direct login is not configured.")
    stats = await instagram_private.process_incoming(db, settings)
    return {"ok": not stats.get("error"), "stats": stats}


@router.post("/browser/check")
async def browser_check():
    result = await instagram_browser.check_session(await shop_settings.load())
    if result.get("ok"):
        await activity.record("config", f"Instagram browser session OK as @{result.get('username') or '?'}")
    return {**result, "state": instagram_browser.state()}


@router.post("/browser/login-window")
async def browser_login_window():
    result = await instagram_browser.open_login_window(await shop_settings.load())
    if not result.get("ok"):
        raise HTTPException(502, result.get("error") or "Could not open the browser")
    return {"ok": True, "state": instagram_browser.state()}


@router.post("/browser/reset")
async def browser_reset():
    await instagram_browser.reset_profile()
    return {"ok": True, "state": instagram_browser.state()}
