import json
import os
from typing import Any, Dict

# Owned by the installation. Read from the environment, never stored per shop,
# never returned by an API.
PLATFORM_ENV = {
    "APIFY_TOKEN": "apify_token",
    "ANTHROPIC_KEY": "anthropic_key",
    "GEMINI_KEY": "gemini_key",
    "CLIPDROP_KEY": "clipdrop_key",
    "GROQ_KEY": "groq_key",
    "OPENAI_KEY": "openai_key",
    "OPENAI_API_KEY": "openai_key",
    "INSTAGRAM_APP_ID": "instagram_app_id",
    "INSTAGRAM_APP_SECRET": "instagram_app_secret",
    "GOOGLE_SHEETS_CREDENTIALS": "google_sheets_credentials",
    "PUBLIC_BASE_URL": "public_base_url",
    "APP_URL": "public_base_url",
    "CSSBUY_USERNAME": "cssbuy_username",
    "CSSBUY_PASSWORD": "cssbuy_password",
    "CSSBUY_SESSION_JSON": "cssbuy_session_json",
    "CAPTCHA_2CAPTCHA_KEY": "captcha_2captcha_key",
    "PLAYWRIGHT_TIMEOUT": "playwright_timeout",
}
PLATFORM_KEYS = set(PLATFORM_ENV.values()) | {
    "instagram_webhook_token", "google_service_account_json", "meta_app_id", "meta_app_secret",
}

# Installation wide defaults a shop setting may override.
SHARED_ENV = {
    "ANTHROPIC_MODEL": "anthropic_model",
    "OPENAI_MODEL": "openai_model",
    "GEMINI_MODEL": "gemini_model",
    "CONTENT_PROVIDER": "content_provider",
    "CSSBUY_SOURCE": "cssbuy_source",
    "SCRAPE_INTERVAL": "scrape_interval",
}

# Environment values from the single shop days. They describe the owner's own shop.
OWNER_ENV = {
    "GOOGLE_SHEETS_ID": "google_sheets_id",
    "INGEST_API_TOKEN": "ingest_api_token",
    "LOCAL_SCRAPING_ONLY": "local_scraping_only",
    "SCAN_KEYWORDS": "scan_keywords",
    "MIN_MARGIN": "min_margin",
    "MIN_SCORE": "min_score",
    "MIN_ORDERS": "min_orders",
    "MIN_RATING": "min_rating",
    "EXCHANGE_RATE": "exchange_rate",
    "SELL_MARKUP_LOW": "sell_markup_low",
    "SELL_MARKUP_MID": "sell_markup_mid",
    "SELL_MARKUP_HIGH": "sell_markup_high",
    "NICHE": "niche",
    "TARGET_AUDIENCE": "target_audience",
    "SELL_PRICE_MIN": "sell_price_min",
    "SELL_PRICE_MAX": "sell_price_max",
    "EXAMPLE_PRODUCTS": "example_products",
}
LEGACY_INSTAGRAM_ENV = {
    "INSTAGRAM_ACCESS_TOKEN": "instagram_access_token",
    "INSTAGRAM_USER_ID": "instagram_user_id",
    "IG_PRIVATE_USERNAME": "ig_private_username",
    "IG_PRIVATE_PASSWORD": "ig_private_password",
    "INSTAGRAM_BACKEND": "instagram_backend",
}

LEGACY_INSTAGRAM_KEYS = {
    "ig_private_username", "ig_private_password", "ig_session_id", "ig_browser_enabled",
    "ig_browser_headed", "ig_poll_minutes", "ig_country", "ig_country_code", "ig_locale",
    "ig_timezone_offset", "ig_proxy", "ig_delay_min", "ig_delay_max", "ig_quiet_start",
    "ig_quiet_end", "ig_post_jitter_min", "instagram_backend",
}

# The Instagram connection lives encrypted in instagram_accounts. It is laid over
# the settings for the posting and reply code and must never reach a client.
CONNECTION_KEYS = {
    "instagram_access_token", "instagram_user_id", "instagram_scoped_id", "instagram_username",
    "instagram_api_host", "instagram_connected_via", "instagram_token_expires_at",
    "instagram_token_refreshed_at", "instagram_scopes", "instagram_needs_reconnect",
}

SHOP_SECRETS = {"ingest_api_token", "import_button_token", "ig_private_password", "ig_session_id", "ig_proxy"}


def _coerce(value: str, fallback: Any) -> Any:
    if fallback is None:
        # Try JSON first to support arrays/bools/numbers from env.
        try:
            return json.loads(value)
        except Exception:
            return value
    if isinstance(fallback, bool):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    if isinstance(fallback, int) and not isinstance(fallback, bool):
        return int(float(value))
    if isinstance(fallback, float):
        return float(value)
    if isinstance(fallback, list):
        parsed = [s.strip() for s in value.split(",") if s.strip()]
        return parsed
    if isinstance(fallback, dict):
        try:
            return json.loads(value)
        except Exception:
            return fallback
    return value


def get_config(key: str, fallback: Any = None) -> Any:
    env_value = os.getenv(key)
    if env_value is None or env_value == "":
        return fallback
    try:
        return _coerce(env_value, fallback)
    except Exception:
        return fallback


def merge_env_with_settings(settings: Dict[str, Any], owner: bool = False, legacy: bool = False) -> Dict[str, Any]:
    """Shop settings plus the platform values from the environment."""
    merged = {k: v for k, v in (settings or {}).items() if k not in PLATFORM_KEYS}
    for env_key, key in PLATFORM_ENV.items():
        merged[key] = os.getenv(env_key, "").strip() or merged.get(key) or ""
    fallbacks = {**SHARED_ENV, **(OWNER_ENV if owner else {}), **(LEGACY_INSTAGRAM_ENV if owner and legacy else {})}
    for env_key, key in fallbacks.items():
        if merged.get(key) in (None, "", [], {}):
            merged[key] = get_config(env_key, merged.get(key))
    return merged


def sanitize_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    """What a signed in shop may read back."""
    hidden = PLATFORM_KEYS | CONNECTION_KEYS | LEGACY_INSTAGRAM_KEYS
    out = {}
    for key, value in (settings or {}).items():
        if key in SHOP_SECRETS and key not in LEGACY_INSTAGRAM_KEYS:
            out[f"{key}_set"] = bool(value)
        elif key not in hidden:
            out[key] = value
    return out
