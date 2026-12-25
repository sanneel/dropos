# Nore

An Instagram inbox for shops. Customers write, AI answers from the shop's own products and prices,
the owner confirms orders, and **Cook** finds new products and posts them. The internal name is still DropOS in places
(`DROPOS_*` variables, the database).

1. The owner signs up and connects Instagram on Meta's page.
2. Direct messages land in the **Inbox**. AI suggests a reply, or sends it if the owner turned that on.
3. When a customer wants to buy, the owner presses **Confirm order** in the chat. That is the sale: it shows in
   **Orders** (To pack, Packing, Shipped, Cancelled) and in the numbers on **Overview**.
4. In **Cook** the owner searches or pastes a link, and posts a product. A customer asks about that post, and the AI already knows the price.

## Run it on your computer

Python 3.10, 3.11 or 3.12. Newer versions work too, but need your own PostgreSQL in `DATABASE_URL`.

```bash
./start.sh        # Windows: start.bat
```

It installs what it needs, starts its own PostgreSQL in `./data/pg` and opens <http://localhost:8000/app>.
The first account you create owns shop 1. Without Meta and AI keys everything still opens: the Inbox has a
**Test message** button that plays the customer, and posts are simulated.

Keys go into `.env`, see [.env.example](.env.example).

## Run it on a server

```bash
cp .env.example .env      # fill in the address, company, Instagram and AI parts
docker compose up -d --build
```

This starts the app, PostgreSQL, Caddy (https for `PUBLIC_BASE_URL`; point the domain at the server first)
and a daily backup. In production the app refuses to start without `META_APP_SECRET`,
`META_WEBHOOK_VERIFY_TOKEN` and `TOKEN_ENCRYPTION_KEY`.

- `/health` answers 503 when the database does not.
- Logs are JSON without message text or tokens: `docker compose logs dropos`.
- Backups are in `./backups`, one database dump and one archive of photos a day, for `BACKUP_DAYS`. Copy that
  folder to another machine too. They do not contain `TOKEN_ENCRYPTION_KEY`; without it every shop has to connect Instagram again.

Restore into an empty database:

```bash
docker compose stop dropos
docker compose exec -T postgres dropdb -U dropos dropos
docker compose exec -T postgres createdb -U dropos dropos
docker compose exec -T postgres pg_restore -U dropos -d dropos < backups/nore_DATE.dump
docker compose run --rm -T dropos tar -xzf - -C /data < backups/nore_DATE.files.tar.gz
docker compose start dropos
```

### Coming from the single shop version

The old data becomes shop 1 at the first start, and nothing is deleted. Keys that used to be typed into
Settings now come from the environment only:

```bash
DATABASE_URL=... python backend/export_platform_env.py platform.env
```

Move the lines into `.env` and delete the file. Make a backup before the first start.

## Instagram

[docs/app-review.md](docs/app-review.md) has the Meta dashboard checklist, how to invite pilot shops, and the texts and
video scripts for App Review.

## The old tools

Brands, keyword lab, analytics, curation, autopilot, Google Sheets and the assistant still work for shops with
`advanced_mode`, which only shop 1 has. Settings > Account > Advanced tools shows them. If the server cannot search CSSBuy, see [LOCAL_SCRAPING.md](LOCAL_SCRAPING.md).

## Tests

```bash
pip install -r backend/requirements.txt -r backend/requirements-dev.txt
cd backend && python -m pytest tests -n 4      # TEST_DATABASE_URL=... to use your own PostgreSQL
```

## Where things are

```
backend/
  main.py               start, sessions, old endpoints
  routes/               auth, inbox, cook, instagram, public pages
  tenancy.py            which shop a query belongs to
  database.py           queries        migrations.py   tables, safe to run twice
  workspaces.py         shops and their owners
  meta_unified.py       connect with Unified Login      instagram_oauth.py   the older Instagram Login
  instagram_sync.py     chats when a shop connects, posts every 30 minutes      post_products.py   products from posts
  shop_facts.py         what Nore learned about the shop, and when a reply may use it
  webhook_queue.py      Meta's events, stored first and handled after
  conversations.py      messages       messaging.py    sending       reply_ai.py    AI replies
  cook.py               search, links, own products     product_ai.py        scores and names
  publishing.py         posts, now or later             privacy.py           deletion and retention
  pages/                landing, privacy, terms, data deletion
  frontend/             the app: texts.js holds every text in both languages
demo/                   a static demo for Vercel, see demo/README.md
deploy/                 Caddy and backup
```
