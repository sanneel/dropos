"""Sessions, passwords, signed links and rate limits."""

import logging
import secrets
import time
from collections import defaultdict
from datetime import datetime, timezone
from typing import Optional

import bcrypt
import jwt
from fastapi import HTTPException, Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from config.platform import env, is_production
from database import db
from signing import jwt_secret

log = logging.getLogger(__name__)

SESSION_SECONDS = 86400 * 7


def client_ip(request: Request) -> str:
    """Each proxy appends the address it saw, so only the entries our own proxies
    added can be trusted. Anything further left was typed by the caller."""
    hops = int(env("TRUSTED_PROXY_COUNT") or (1 if is_production() else 0))
    forwarded = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if hops and forwarded:
        return forwarded[-min(hops, len(forwarded))]
    return get_remote_address(request)


limiter = Limiter(key_func=client_ip)

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


# Checked when the email is unknown, so the answer takes as long as for a real one.
_NOBODY = "$2b$12$C6UzMDM.H6dfI/f/IKcEeO7ZbPjdJmMPD2XO7eN2wrQkG0mO0Fg1u"


def verify_password(password: str, hashed: Optional[str]) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), (hashed or _NOBODY).strip().encode()) and bool(hashed)
    except ValueError:
        return False


def check_new_password(password: str) -> None:
    if len(password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters.")
    if len(password.encode()) > 72:
        raise HTTPException(400, "Password is too long.")


_failures: dict[str, list[float]] = defaultdict(list)
_LOCKOUT_MAX = 5
_LOCKOUT_WINDOW = 300


def locked_out(email: str) -> bool:
    now = time.time()
    if len(_failures) > 10_000:
        for key in [k for k, times in _failures.items() if now - times[-1] > _LOCKOUT_WINDOW]:
            del _failures[key]
    recent = [t for t in _failures.get(email, []) if now - t < _LOCKOUT_WINDOW]
    if recent:
        _failures[email] = recent
    else:
        _failures.pop(email, None)
    return len(recent) >= _LOCKOUT_MAX


def record_failure(email: str) -> None:
    _failures[email].append(time.time())


def clear_failures(email: str) -> None:
    _failures.pop(email, None)


def issue_token(user_id: int, workspace_id: int) -> str:
    now = int(time.time())
    return jwt.encode({"sub": str(user_id), "ws": int(workspace_id), "purpose": "session",
                       "jti": secrets.token_urlsafe(16), "iat": now, "exp": now + SESSION_SECONDS},
                      jwt_secret(), algorithm="HS256")


async def read_session(request: Request) -> Optional[dict]:
    """The signed in user and shop, or None. Membership is checked on every call, so a
    deleted account or a logout takes effect at once."""
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    try:
        claims = jwt.decode(header[7:], jwt_secret(), algorithms=["HS256"])
        user_id, workspace_id = int(claims["sub"]), int(claims["ws"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        return None
    if claims.get("purpose") != "session":
        return None
    member = await db.system_fetchval("""
        SELECT 1 FROM workspace_members WHERE user_id=$1 AND workspace_id=$2
        AND NOT EXISTS (SELECT 1 FROM revoked_sessions WHERE jti=$3)
    """, user_id, workspace_id, str(claims.get("jti") or ""))
    return {"user_id": user_id, "workspace_id": workspace_id, "claims": claims} if member else None


async def revoke(claims: dict) -> None:
    await db.system_execute("DELETE FROM revoked_sessions WHERE expires_at < now()")
    await db.system_execute("INSERT INTO revoked_sessions (jti, expires_at) VALUES ($1,$2) ON CONFLICT DO NOTHING",
                            claims["jti"], datetime.fromtimestamp(claims["exp"], timezone.utc))
