"""Settings of the nore.ge installation itself. They come from the environment only
and no API returns them. What a shop can change lives in workspace_settings."""

import os

_TRUE = {"1", "true", "yes", "on"}


def env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in _TRUE


def is_production() -> bool:
    return env("APP_ENV").lower() == "production" or bool(env("RAILWAY_ENVIRONMENT_NAME"))


def auth_disabled() -> bool:
    return flag("AUTH_DISABLED")


def legacy_instagram() -> bool:
    return flag("ENABLE_LEGACY_INSTAGRAM")


def comments_enabled() -> bool:
    return flag("ENABLE_COMMENTS")


def login_mode() -> str:
    return "instagram" if env("META_LOGIN_MODE", "unified").lower() == "instagram" else "unified"


def webhook_verify_token() -> str:
    return env("META_WEBHOOK_VERIFY_TOKEN") or env("INSTAGRAM_WEBHOOK_TOKEN")


def number(name: str, default: int) -> int:
    raw = env(name)
    return int(raw) if raw.isdigit() else default


def backup_days() -> int:
    return number("BACKUP_DAYS", 14)


def app_secrets() -> list[str]:
    """Every secret Meta may sign with. Which one depends on the login type."""
    return [s for s in dict.fromkeys((env("META_APP_SECRET"), env("INSTAGRAM_APP_SECRET"))) if s]


def startup_problems() -> list[str]:
    """What stops a production start. Values are never included."""
    if not is_production():
        return []
    problems = []
    if auth_disabled():
        problems.append("AUTH_DISABLED must not be set in production")
    if not webhook_verify_token():
        problems.append("META_WEBHOOK_VERIFY_TOKEN is missing")
    elif webhook_verify_token() == "dropos_webhook_secret":
        problems.append("META_WEBHOOK_VERIFY_TOKEN still has the old public default")
    secret = "META_APP_SECRET" if login_mode() == "unified" else "INSTAGRAM_APP_SECRET"
    if not env(secret):
        problems.append(f"{secret} is missing")
    if not env("TOKEN_ENCRYPTION_KEY"):
        problems.append("TOKEN_ENCRYPTION_KEY is missing")
    return problems
