"""Encryption of Instagram tokens at rest.

TOKEN_ENCRYPTION_KEY may hold several comma separated Fernet keys: the first one
encrypts, all of them decrypt, so a key can be rotated without reconnecting shops."""

import os

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from config.paths import data_path

_cached: tuple[str, MultiFernet] | None = None


def _keys() -> str:
    raw = (os.getenv("TOKEN_ENCRYPTION_KEY") or "").strip()
    if raw:
        return raw
    from config.platform import is_production
    if is_production():
        raise RuntimeError("TOKEN_ENCRYPTION_KEY is not set")
    path = data_path("token_encryption.key", is_file=True)
    if not path.exists():
        path.write_text(Fernet.generate_key().decode(), encoding="utf-8")
        path.chmod(0o600)
    return path.read_text(encoding="utf-8").strip()


def _box() -> MultiFernet:
    global _cached
    raw = _keys()
    if _cached is None or _cached[0] != raw:
        _cached = (raw, MultiFernet([Fernet(k.strip().encode()) for k in raw.split(",") if k.strip()]))
    return _cached[1]


def encrypt(value: str) -> str:
    return _box().encrypt(value.encode()).decode() if value else ""


def decrypt(value: str) -> str:
    """Empty when the value is missing or was encrypted with a key we no longer have."""
    if not value:
        return ""
    try:
        return _box().decrypt(value.encode()).decode()
    except InvalidToken:
        return ""
