"""Makes the login for Meta's app reviewers, with a few sample products.

    REVIEW_EMAIL=... REVIEW_PASSWORD=... python backend/create_review_account.py

Running it again sets the password anew and adds nothing twice."""

import asyncio
import os
import sys
from pathlib import Path

import activity
import cook
import shop_settings
import workspaces
from database import db, init_db
from security import hash_password
from tenancy import use_workspace

PHOTOS = Path(__file__).resolve().parent / "sample_photos"
MARK = "review_account"
SHOP = {"store_name": "Nore sample shop", "shop_delivery": "Tbilisi 5 GEL, 1 to 2 days. Regions 9 GEL, 3 to 5 days.",
        "shop_payment": "Bank transfer or cash", "shop_returns": "Within 14 days", "shop_hours": "Every day, 11:00 to 20:00",
        "shop_tone": "Friendly and short"}
PRODUCTS = [
    ("mugs", "Heart mugs for two", 39, "Two ceramic mugs, 300 ml each. The handles form a heart.", "LIVE"),
    ("moon-lamp", "Moon lamp", 59, "Warm light, 15 cm, charges by USB. Wooden stand included.", "LIVE"),
    ("rose", "Rose in a glass dome", 49, "A preserved rose under glass, 20 cm tall, with a small light.", "LIVE"),
    ("bracelets", "Magnetic bracelets", 29, "Two bracelets that hold together with magnets. Fits every wrist.", "REVIEWED"),
    ("necklace", "Engraved necklace", 35, "Steel necklace with up to 10 letters engraved.", "REVIEWED"),
]


async def main(email: str, password: str) -> None:
    await init_db()
    activity.bind(db)
    try:
        user = await workspaces.user_by_email(email)
        if user:
            if not await db.system_fetchval("SELECT 1 FROM workspace_settings WHERE workspace_id=$1 AND key=$2", user["workspace_id"], MARK):
                sys.exit("This email belongs to a real shop. Use another one for the review account.")
            await db.system_execute("UPDATE users SET password_hash=$2 WHERE id=$1", user["id"], hash_password(password))
            workspace_id = user["workspace_id"]
        else:
            _, workspace_id = await workspaces.sign_up(email, hash_password(password), SHOP["store_name"], "en")
            await db.system_execute("INSERT INTO workspace_settings (workspace_id, key, value) VALUES ($1,$2,'true')", workspace_id, MARK)
        with use_workspace(workspace_id):
            await shop_settings.save(SHOP)
            await add_products()
    finally:
        await db.close()
    print(f"Review account is ready: shop {workspace_id}")


async def add_products() -> None:
    have = {r["title"] for r in await db.fetch("SELECT title FROM products WHERE workspace_id=:ws")}
    for photo, name, price, about, stage in reversed(PRODUCTS):
        if name in have:
            continue
        image = await cook.store_photo((PHOTOS / f"{photo}.jpg").read_bytes())
        product_id = await cook.add_own(name, price, about, True, [image])
        await db.update_product_fields(product_id, {"caption": f"{name}\n{about}\n\nWrite to us to order. {price} GEL"})
        if stage != "LIVE":
            await db.set_stage(product_id, stage)


if __name__ == "__main__":
    address, secret = os.getenv("REVIEW_EMAIL", "").strip().lower(), os.getenv("REVIEW_PASSWORD", "")
    if "@" not in address or not 12 <= len(secret.encode()) <= 72:
        sys.exit("Set REVIEW_EMAIL and REVIEW_PASSWORD (12 characters or more) first.")
    asyncio.run(main(address, secret))
