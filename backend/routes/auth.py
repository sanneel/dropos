import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import instagram_connect
import workspaces
from config.platform import auth_disabled
from security import (check_new_password, clear_failures, hash_password, issue_token, limiter, locked_out,
                      record_failure, revoke, verify_password)
from tenancy import OWNER_WORKSPACE, use_workspace

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth")


class Credentials(BaseModel):
    email: str
    password: str


class SignUp(Credentials):
    shop_name: str = ""
    language: str = "en"


class PasswordCheck(BaseModel):
    password: str


def _email(value: str) -> str:
    email = value.strip().lower()
    name, _, domain = email.partition("@")
    if not name or "." not in domain or len(email) > 254 or any(c.isspace() for c in email):
        raise HTTPException(400, "Enter a valid email address.")
    return email


def _signed_in(user_id: int, workspace_id: int) -> JSONResponse:
    return JSONResponse({"ok": True, "token": issue_token(user_id, workspace_id)})


@router.get("/status")
async def status():
    if auth_disabled():
        return {"needs_setup": False, "auth_disabled": True}
    return {"needs_setup": await workspaces.owner_shop_unclaimed()}


@router.post("/login")
@limiter.limit("20/minute")
async def login(request: Request, body: Credentials):
    email = body.email.strip().lower()
    if locked_out(email):
        raise HTTPException(429, "Too many failed attempts. Try again later.")
    user = await workspaces.user_by_email(email)
    if not verify_password(body.password, user["password_hash"] if user else None):
        record_failure(email)
        log.warning("Login failed")
        raise HTTPException(401, "Wrong email or password.")
    clear_failures(email)
    return _signed_in(user["id"], user["workspace_id"])


@router.post("/signup")
@limiter.limit("5/minute;20/day")
async def signup(request: Request, body: SignUp):
    email = _email(body.email)
    check_new_password(body.password)
    shop = body.shop_name.strip()[:80] or "My shop"
    language = body.language if body.language in ("en", "ka") else "en"
    try:
        user_id, workspace_id = await workspaces.sign_up(email, hash_password(body.password), shop, language)
    except workspaces.EmailTaken:
        raise HTTPException(409, "This email already has an account. Sign in instead.")
    log.info("New shop: workspace %s", workspace_id)
    return _signed_in(user_id, workspace_id)


@router.post("/setup")
@limiter.limit("5/minute")
async def setup(request: Request, body: Credentials):
    """Creates the owner of workspace 1. Works only while it has none."""
    email = _email(body.email)
    check_new_password(body.password)
    try:
        user_id = await workspaces.create_owner(email, hash_password(body.password))
    except workspaces.EmailTaken:
        raise HTTPException(409, "This email already has an account. Sign in instead.")
    if not user_id:
        raise HTTPException(409, "Setup is already done. Sign in instead.")
    with use_workspace(OWNER_WORKSPACE):
        await workspaces.ensure_default_brand()
    return _signed_in(user_id, OWNER_WORKSPACE)


@router.get("/me")
async def me(request: Request):
    session = request.state.session
    user = await workspaces.user_by_id(session["user_id"]) if session["user_id"] else None
    workspace = await workspaces.get(session["workspace_id"])
    return {"email": user["email"] if user else "", "workspace": {
        "id": workspace["id"], "name": workspace["name"], "language": workspace["language"]}}


@router.post("/logout")
async def logout(request: Request):
    if request.state.session["claims"]:
        await revoke(request.state.session["claims"])
    return {"ok": True}


@router.post("/delete-account")
@limiter.limit("5/minute")
async def delete_account(request: Request, body: PasswordCheck):
    """Deletes the shop, its messages, products, files and the owner's login."""
    session = request.state.session
    user = await workspaces.user_by_id(session["user_id"])
    if not user or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(403, "Wrong password.")
    if session["workspace_id"] == OWNER_WORKSPACE:
        raise HTTPException(409, "This is the platform owner's shop. It cannot be deleted here.")
    await instagram_connect.stop_notifications()
    await workspaces.erase(session["workspace_id"])
    return {"ok": True}
