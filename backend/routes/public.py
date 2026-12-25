"""Pages anyone can open without logging in."""

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

import privacy

router = APIRouter()

_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title} | nore.ge</title>
<style>body{{font:16px/1.6 system-ui,sans-serif;max-width:640px;margin:0 auto;padding:48px 20px;color:#1d1d1f}}h1{{font-size:26px}}
code{{background:#f3f3f1;padding:2px 6px;border-radius:4px}}</style></head><body><h1>{title}</h1>{body}</body></html>"""


def page(title: str, body: str, status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(_PAGE.format(title=escape(title), body=body), status_code=status_code)


@router.get("/data-deletion/{code}")
async def deletion_status(code: str):
    request = await privacy.deletion_status(code)
    if not request:
        return page("Data deletion request", "<p>We do not know this confirmation code.</p>", 404)
    asked = request["requested_at"].strftime("%d %B %Y")
    text = ("The Instagram connection, its access token and all messages received through it have been deleted from nore.ge."
            if request["status"] == "done" else
            "We could not match this request to a connected Instagram account, so a person is checking it by hand.")
    return page("Data deletion request", f"<p>Received on {asked}. Confirmation code: <code>{escape(code)}</code></p><p>{text}</p>")
