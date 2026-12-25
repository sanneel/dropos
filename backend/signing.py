"""The installation's secret, and links that carry their own permission."""

import hashlib
import hmac
import os
import re
import secrets
from typing import Optional

from config.paths import SECRET_FILE
from config.platform import env

_secret: Optional[str] = None


def jwt_secret() -> str:
    """JWT_SECRET, else a random one kept in the data directory so sessions survive restarts."""
    global _secret
    if _secret is None:
        _secret = env("JWT_SECRET")
        if not _secret and SECRET_FILE.exists():
            _secret = SECRET_FILE.read_text(encoding="utf-8").strip()
        if not _secret:
            _secret = secrets.token_hex(32)
            SECRET_FILE.write_text(_secret, encoding="utf-8")
            os.chmod(SECRET_FILE, 0o600)
    return _secret


def sign(purpose: str, value: str) -> str:
    """Makes a public link unguessable, for images Instagram has to fetch without a login."""
    return hmac.new(jwt_secret().encode(), f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()[:32]


def signature_ok(purpose: str, value: str, signature: str) -> bool:
    return hmac.compare_digest(sign(purpose, value).encode(), str(signature or "").encode())


_CLEANED = re.compile(r"/api/products/(\d+)/cleaned-image(\?.*)?$")


def sign_image(url: str) -> str:
    """Signs a stored cleaned photo link afresh, so a changed secret does not break old rows."""
    return _CLEANED.sub(lambda m: f"/api/products/{m[1]}/cleaned-image?sig={sign('cleaned', m[1])}", str(url or ""))
