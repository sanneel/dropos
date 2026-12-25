"""Fills an empty Nore database with presentation data.

    DATABASE_URL=postgresql://... python demo/tools/seed.py

Only for building the static demo (see demo/README.md). It refuses a database that already has products.
"""

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEMO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEMO.parent / "backend"))

import activity  # noqa: E402
import conversations  # noqa: E402
import instagram_accounts  # noqa: E402
from database import db, init_db  # noqa: E402
from tenancy import use_workspace  # noqa: E402
import workspaces  # noqa: E402

NOW = datetime.now(timezone.utc).replace(microsecond=0)

# image number, name, cost, price, score, reason, stage
PRODUCTS = [
    (1, "წყვილის ფინჯნები გულის სახელურით", 9, 39, 9.1, "Easy gift, clear photo", "LIVE"),
    (2, "მთვარის ლამპა ფოტოთი", 15, 59, 8.9, "Personal and photogenic", "LIVE"),
    (3, "ვარდი მინის გუმბათში", 13, 49, 8.7, "Classic gift that ships well", "LIVE"),
    (4, "მაგნიტური სამაჯურები", 6, 29, 8.6, "Low cost, high interest", "LIVE"),
    (7, "ყელსაბამი გრავირებით", 8, 35, 8.5, "Good margin, small parcel", "REVIEWED"),
    (8, "სიყვარულის წერილები ქილაში", 7, 29, 8.2, "Sells itself in a video", "REVIEWED"),
    (5, "შეხების ლამპების წყვილი", 24, 89, 9.3, "Strong story, few sellers here", "ENRICHED"),
    (6, "ვარსკვლავიანი ცის რუკა", 11, 45, 8.8, "Personal, no size problems", "ENRICHED"),
    (18, "წყვილის საათების ნაკრები", 27, 99, 8.0, "Looks expensive in the photo", "ENRICHED"),
    (9, "წყვილის ბრელოკები", 5, 19, 7.9, "Cheap to try", "ENRICHED"),
    (10, "დიდი დათუნია გულით", 18, 69, 7.4, "Popular, costly to ship", "ENRICHED"),
    (12, "სურნელოვანი სანთლები", 8, 29, 6.9, "Many shops have these", "ENRICHED"),
]


async def main():
    await init_db()
    activity.bind(db)
    if await db.system_fetchval("SELECT COUNT(*) FROM products WHERE workspace_id=1"):
        sys.exit("This database already has products. Use an empty one.")
    with use_workspace(1):
        await fill()
    await db.close()
    print(f"seeded {len(PRODUCTS)} products")


async def fill():
    await workspaces.ensure_default_brand()
    await workspaces.update(1, "Nino Home", "en")
    await db.update_settings({"store_name": "Nino Home", "owner_name": "Nino", "advanced_mode": False, "welcome_done": True,
                              "shop_delivery": "Tbilisi 5 ₾, 1 to 2 days. Regions 9 ₾, 3 to 5 days.", "shop_payment": "Bank transfer or cash",
                              "shop_returns": "Within 14 days", "shop_hours": "Every day, 11:00 to 20:00", "shop_tone": "Friendly and short"})
    await instagram_accounts.connect(ig_user_id="1784100", username="nino.home", token="demo", login_type="unified")
    job = await db.create_job(["gift"], None)
    ids = {}
    for n, name, cost, price, score, reason, stage in reversed(PRODUCTS):
        await db.insert_product({"source": "demo", "source_id": f"demo_{n}", "title": name, "title_translated": name, "product_name": name, "cost_eur": cost,
                                 "sell_price_eur": price, "score": score, "images": [f"/demo-img/p{n}.svg"], "stage": stage}, job)
        ids[n] = await db.fetchval("SELECT id FROM products WHERE workspace_id=:ws AND source_id=$1", f"demo_{n}")
        await db.update_product_fields(ids[n], {"ai_reason": reason, "caption": f"{name}\nმოგვწერეთ „მინდა“, ფასი {price} ₾"})
    for hours, n, status in ((2, 2, "posted"), (30, 1, "posted"), (54, 3, "posted"), (80, 4, "posted"), (-2, 7, "scheduled"), (-26, 8, "scheduled")):
        name = next(p[1] for p in PRODUCTS if p[0] == n)
        at = NOW - timedelta(hours=hours)
        await db.execute("""INSERT INTO posts (workspace_id, product_id, title, images, status, scheduled_at, posted_at, url)
                            VALUES (:ws,$1,$2,$3,$4,$5,$6,$7)""", ids[n], name, f'["/demo-img/p{n}.svg"]', status, at,
                         at if status == "posted" else None, "https://www.instagram.com/" if status == "posted" else "")
    await chats(ids)
    await sales(ids)


async def chats(ids):
    async def customer(who, name, minutes, text, product=None):
        chat = await conversations.receive(account="1784100", customer_id=who, meta_id=f"{who}_{minutes}", text=text,
                                           sent_at=NOW - timedelta(minutes=minutes), username=name)
        if product:
            await db.execute("UPDATE messages SET product_id=$1 WHERE workspace_id=:ws AND meta_id=$2", ids[product], f"{who}_{minutes}")
        return chat

    async def shop(chat, minutes, text, author="ai", status="sent"):
        await db.execute("""INSERT INTO messages (workspace_id, conversation_id, direction, author, text, status, sent_at)
                            VALUES (:ws,$1,'out',$2,$3,$4,$5)""", chat, author, text, status, NOW - timedelta(minutes=minutes))

    a = await customer("c1", "mariam.k", 14, "გამარჯობა! ეს რა ღირს?", 2)
    await shop(a, 13, "გპასუხობთ ავტომატური ასისტენტი.\nგამარჯობა! მთვარის ლამპა ფოტოთი 59 ₾ ღირს.")
    await customer("c1", "mariam.k", 6, "და თბილისში რამდენ დღეში მოდის?")
    await shop(a, 5, "თბილისში 1 ან 2 დღეში, მიწოდება 5 ₾. გსურთ შეკვეთა?", status="draft")
    b = await customer("c2", "gio_b", 42, "მინდა 2 ცალი სამაჯური, ვაკე, აბაშიძის 10")
    await conversations.save_order(b, {"product": "მაგნიტური სამაჯურები, 2", "name": "გიორგი", "address": "ვაკე, აბაშიძის 10"})
    await conversations.mark_lead(b)
    c = await customer("c3", "ana.tb", 180, "Hi, do you ship to Batumi?")
    await shop(c, 179, "Hi! Yes, regions take 3 to 5 days and delivery is 9 ₾.")
    d = await customer("c4", "luka.m", 200, "ფინჯანი გატეხილი მოვიდა")
    await db.execute("UPDATE conversations SET ai_due_at=NULL, is_lead=(id=$1) WHERE workspace_id=:ws", b)
    await db.execute("DELETE FROM activity_log WHERE workspace_id=:ws AND kind='lead_received' AND meta->>'conversation_id' <> $1", str(b))
    for chat, status, reason in ((a, "needs_you", "draft"), (b, "needs_you", "order"), (c, "done", ""), (d, "needs_you", "complaint")):
        await conversations.set_status(chat, status, reason)



BUYERS = (("ელენე მაისურაძე", "თბილისი, ვაჟა-ფშაველას 12"), ("ნიკა დოლიძე", "ქუთაისი, რუსთაველის 4"), ("სალომე წერეთელი", "ბათუმი, გორგილაძის 30"),
          ("დავით გელაშვილი", "თბილისი, ჭავჭავაძის 41"), ("თამარ ლომიძე", "რუსთავი, მშვიდობის 7"))
# Products sold on each of the last 15 days, today first
SALES = ((2, 1, 3, 2), (2, 1, 4, 2, 3), (2, 2, 1, 3, 4), (1, 3, 2), (2, 4, 1, 2), (3, 2, 1), (2, 2, 1), (4, 1, 2, 3),
         (2, 1, 3), (2, 2, 3), (1, 2, 4), (2, 1, 3, 4), (2, 1), (3, 4, 2), (2, 1, 4))


async def sales(ids):
    number = 1036
    for days in reversed(range(len(SALES))):
        for i, n in enumerate(reversed(SALES[days])):
            left = len(SALES[days]) - i
            name, price = next((p[1], p[3]) for p in PRODUCTS if p[0] == n)
            buyer, address = BUYERS[number % len(BUYERS)]
            status = "shipped" if days or left > 2 else ("to_pack", "packing")[left - 1]
            at = NOW - timedelta(days=days, minutes=25 * left)
            number += 1
            await db.execute("""INSERT INTO orders (workspace_id, number, product_id, title, total, name, phone, address, status, created_at)
                                VALUES (:ws,$1,$2,$3,$4,$5,'555 01 02 03',$6,$7,$8)""", number, ids[n], name, price, buyer, address, status, at)


asyncio.run(main())
