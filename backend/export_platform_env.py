"""Writes platform keys saved by the old single shop version to a .env style file.

    python backend/export_platform_env.py platform.env

They used to be edited in Settings. Now they are read from the environment only."""

import asyncio
import json
import os
import sys

import asyncpg

from config.runtime import PLATFORM_ENV


async def main(path: str) -> None:
    dsn = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL")
    if not dsn:
        sys.exit("Set DATABASE_URL first")
    conn = await asyncpg.connect(dsn, statement_cache_size=0)
    try:
        saved = {r["key"]: r["value"] for r in await conn.fetch("SELECT key, value FROM settings")}
    finally:
        await conn.close()
    names = {}
    for name, key in PLATFORM_ENV.items():
        names.setdefault(key, name)
    names["instagram_webhook_token"] = "META_WEBHOOK_VERIFY_TOKEN"
    lines = [f"{name}={json.dumps(saved[key])}" for key, name in names.items()
             if saved.get(key) not in (None, "", "null") and saved[key] != "dropos_webhook_secret"]
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Wrote {len(lines)} values to {path}. Move them to your host's environment, then delete the file.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    asyncio.run(main(sys.argv[1]))
