"""One way to call Meta, and the two signatures Meta puts on calls to us."""

import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx

from config.platform import app_secrets, env

transport = None  # tests put an httpx.MockTransport here


class MetaError(Exception):
    """kind: 'auth' (code or token no longer valid) | 'api' | 'network' | 'setup'"""

    def __init__(self, kind: str, message: str, code: Optional[int] = None, subcode: Optional[int] = None):
        super().__init__(message)
        self.kind = kind
        self.code = code
        self.subcode = subcode


def graph_version() -> str:
    version = env("META_GRAPH_VERSION", "v27.0")
    return version if version.startswith("v") else f"v{version}"


def client(timeout: float = 15) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout, transport=transport)


async def call(method: str, url: str, **kwargs) -> dict:
    try:
        async with client() as http:
            resp = await http.request(method, url, **kwargs)
    except httpx.HTTPError:
        raise MetaError("network", "Meta could not be reached")
    try:
        data = resp.json()
    except ValueError:
        data = None
    # Two error shapes: {error:{message,code}} from the Graph API and
    # {error_type,code,error_message} from the Instagram token endpoint.
    if resp.status_code >= 400 or (isinstance(data, dict) and (data.get("error") or data.get("error_type"))):
        body = data if isinstance(data, dict) else {}
        err = body.get("error") if isinstance(body.get("error"), dict) else {}
        message = err.get("message") or body.get("error_message") or f"Meta returned {resp.status_code}"
        auth = err.get("code") == 190 or body.get("error_type") == "OAuthException" or resp.status_code == 401
        raise MetaError("auth" if auth else "api", str(message), err.get("code"), err.get("error_subcode"))
    if not isinstance(data, dict):
        raise MetaError("api", "Meta sent an unreadable reply")
    return data


def expiry(seconds) -> Optional[datetime]:
    """None for a token that does not expire."""
    try:
        seconds = int(seconds)
    except (TypeError, ValueError):
        return None
    return datetime.now(timezone.utc) + timedelta(seconds=seconds) if seconds > 0 else None


def webhook_signature_ok(raw_body: bytes, header: str) -> bool:
    if not header or not header.startswith("sha256="):
        return False
    given = header[7:]
    return any(hmac.compare_digest(hmac.new(s.encode(), raw_body, hashlib.sha256).hexdigest(), given)
               for s in app_secrets())


def parse_signed_request(value: str) -> Optional[dict]:
    """Meta signs its 'access removed' and 'delete data' calls with the app
    secret: '<signature>.<payload>', both base64url. Returns the payload, or None."""
    signature, _, payload = str(value or "").partition(".")
    if not (signature and payload):
        return None

    def expected(secret: str) -> str:
        digest = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()

    if not any(hmac.compare_digest(expected(s), signature.rstrip("=")) for s in app_secrets()):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None
