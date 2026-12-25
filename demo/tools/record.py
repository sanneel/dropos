"""Saves what a running Nore (AUTH_DISABLED=1, filled by seed.py) answers to its own pages, for the static demo.

    python demo/tools/record.py http://localhost:8000
"""

import json
import sys
from pathlib import Path

import httpx

DEMO = Path(__file__).resolve().parent.parent
PATHS = ["/api/auth/status", "/api/auth/me", "/api/settings", "/api/inbox/counts", "/api/posts", "/api/overview", "/api/best-seller", "/api/facts",
         *(f"/api/orders?show={show}" for show in ("open", "shipped", "all")),
         *(f"/api/inbox/conversations?show={show}" for show in ("needs_you", "orders", "all")),
         *(f"/api/cook?tab={tab}" for tab in ("find", "saved", "on_sale"))]

with httpx.Client(base_url=sys.argv[1].rstrip("/"), timeout=20) as http:
    def get(path):
        reply = http.get(path)
        reply.raise_for_status()
        return reply.json()

    fixtures = {path: get(path) for path in PATHS}
    for chat in fixtures["/api/inbox/conversations?show=all"]["items"]:
        fixtures[f"/api/inbox/conversations/{chat['id']}"] = get(f"/api/inbox/conversations/{chat['id']}")
fixtures["/api/auth/me"] = {"email": "demo@nore.ge"}
fixtures["/api/settings"].pop("runtime", None)
fixtures["/api/settings"]["features"]["simulator"] = False
(DEMO / "fixtures.json").write_text(json.dumps(fixtures, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
print(f"recorded {len(fixtures)} answers")
