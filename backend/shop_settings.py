"""Settings of one shop: defaults, what the shop saved, the platform values from
the environment and the shop's Instagram connection, as one dict."""

from config.platform import legacy_instagram
from config.runtime import CONNECTION_KEYS, LEGACY_INSTAGRAM_KEYS, PLATFORM_KEYS, merge_env_with_settings
from database import db
import instagram_accounts
from tenancy import is_owner_workspace

DEFAULTS = {
    "store_name": "",
    "niche": "",
    "target_audience": "",
    "example_products": "",
    "sell_price_min": 15,
    "sell_price_max": 80,
    "min_margin": 60.0,
    "min_score": 6.0,
    "min_orders": 100,
    "min_rating": 4.5,
    "sell_markup_low": 3.5,
    "sell_markup_mid": 2.8,
    "sell_markup_high": 2.2,
    "exchange_rate": 0.353,
    "scan_keywords": [],
    "google_sheets_id": "",
    "cssbuy_source": "1688",
    "ingest_api_token": "",
    "local_scraping_only": False,
    "gemini_model": "gemini-2.5-flash-lite",
    "content_provider": "auto",
    "content_rewrite_enabled": True,
    "anthropic_model": "claude-opus-5",
    "openai_model": "gpt-5-mini",
    "ai_context_injection": False,
    "instagram_auto_reply_enabled": False,
    "instagram_reply_rules": [],
    "instagram_dm_reply_enabled": False,
    "instagram_dm_rules": [],
    "post_schedule_enabled": False,
    "post_times": ["19:00", "21:00"],
    "post_timezone": "Asia/Tbilisi",
    "posts_per_slot": 1,
    "autopilot_enabled": False,
    "auto_scan_enabled": True,
    "scan_interval_hours": 12,
    "auto_approve_enabled": True,
    "auto_approve_min_score": 7.0,
    "auto_approve_verdicts": ["top_priority", "strong_candidate"],
    "auto_clean_images": True,
    "auto_reject_pending_days": 0,
    "max_posts_per_day": 2,
    "lead_keywords": ["order", "buy", "price", "how much", "want", "ship", "delivery",
                      "ფასი", "შეკვეთა", "მინდა", "რა ღირს", "ვიყიდი", "მიწოდება"],
    "shop_delivery": "",
    "shop_payment": "",
    "shop_returns": "",
    "shop_hours": "",
    "shop_tone": "",
    "owner_name": "",
    "ai_reply_mode": "suggest",
    "ai_disclosure": True,
    "advanced_mode": False,
    "show_advanced": False,
    "welcome_done": False,
}

LEGACY_DEFAULTS = {
    "instagram_backend": "auto",
    "ig_browser_enabled": False,
    "ig_browser_headed": True,
    "ig_poll_minutes": 5,
    "ig_country": "GE",
    "ig_country_code": 995,
    "ig_locale": "ka_GE",
    "ig_timezone_offset": 14400,
    "ig_delay_min": 1.5,
    "ig_delay_max": 4.0,
    "ig_quiet_start": 1,
    "ig_quiet_end": 7,
    "ig_post_jitter_min": 20,
}


def legacy_allowed() -> bool:
    """The unofficial backends keep one login per process, so only the owner's shop can use them."""
    return legacy_instagram() and is_owner_workspace()


async def load() -> dict:
    saved = await db.get_settings()
    legacy = legacy_allowed()
    base = {**DEFAULTS, **(LEGACY_DEFAULTS if legacy else {}), **saved}
    if not legacy:
        base = {k: v for k, v in base.items() if k not in LEGACY_INSTAGRAM_KEYS and k not in CONNECTION_KEYS}
    merged = merge_env_with_settings(base, owner=is_owner_workspace(), legacy=legacy)
    account = await instagram_accounts.get()
    if account:
        merged.update(instagram_accounts.as_settings(account))
    return merged


async def save(data: dict) -> None:
    """Drops anything a shop does not own, whatever the caller passed in."""
    blocked = PLATFORM_KEYS | (set() if legacy_allowed() else CONNECTION_KEYS | LEGACY_INSTAGRAM_KEYS)
    await db.update_settings({k: v for k, v in data.items() if k not in blocked})
