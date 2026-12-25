"""Pages anyone can open without logging in. The texts are in backend/pages."""

from html import escape
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, PlainTextResponse

import privacy
from config import platform

router = APIRouter()
_PAGES = Path(__file__).resolve().parent.parent / "pages"
_UPDATED = {"en": "25 December 2026", "ka": "2026 წლის 25 დეკემბერი"}

_TITLES = {
    "landing": ("Nore, Instagram inbox for shops", "Nore, Instagram-ის ჩატები მაღაზიებისთვის"),
    "privacy": ("Privacy policy", "კონფიდენციალურობის პოლიტიკა"),
    "terms": ("Terms of use", "გამოყენების პირობები"),
    "data-deletion": ("How to delete your data", "როგორ წავშალოთ მონაცემები"),
}
_WORDS = {
    "en": {"DESCRIPTION": "Messages, orders and posts of your Instagram shop in one place.",
           "SIGN_IN": "Sign in", "PRIVACY": "Privacy", "TERMS": "Terms", "DELETION": "Data deletion"},
    "ka": {"DESCRIPTION": "თქვენი Instagram მაღაზიის ჩატები, შეკვეთები და პოსტები ერთ სივრცეში.",
           "SIGN_IN": "შესვლა", "PRIVACY": "კონფიდენციალურობა", "TERMS": "პირობები", "DELETION": "მონაცემების წაშლა"},
}
_COMPANY = {"COMPANY_NAME": "[COMPANY NAME]", "COMPANY_ID": "[COMPANY ID]", "EMAIL": "[EMAIL]", "ADDRESS": "[ADDRESS]"}

_CHOICE = "document.querySelectorAll('a[hreflang]').forEach(a => a.onclick = () => localStorage.setItem('nore_lang', a.hreflang));"
# The app used to live at this address, so old bookmarks and signed in owners go on to it
_FORWARD = """if (location.hash || localStorage.getItem('dropos_admin_token')) location.replace('/app' + location.search + location.hash);
else if (document.documentElement.lang === 'en' && (localStorage.getItem('nore_lang') || navigator.language.slice(0, 2)) === 'ka') location.replace('/ka');
"""


def _company() -> dict:
    names = {"EMAIL": "COMPANY_EMAIL", "ADDRESS": "COMPANY_ADDRESS"}
    return {key: escape(platform.env(names.get(key, key)) or blank) for key, blank in _COMPANY.items()}


def _retention(lang: str) -> str:
    days = privacy.retention_days()
    if lang == "ka":
        return f"მიმოწერა: ბოლო შეტყობინებიდან {days} დღე. მომხმარებლის მონაცემები გაგზავნილ ან გაუქმებულ შეკვეთაში: ასევე {days} დღე." if days else \
            "შეტყობინებები: სანამ მაღაზია ანგარიშს წაშლის ან წაშლა მოითხოვება."
    return f"Conversations: {days} days after the last message. The customer's details in a sent or cancelled order: also {days} days." if days else \
        "Messages: until the shop deletes its account or deletion is requested."


def _render(lang: str, title: str, body: str, path: str = "", kind: str = "text", status_code: int = 200) -> HTMLResponse:
    base = "/ka" if lang == "ka" else ""
    other = ("en", path or "/", "English") if lang == "ka" else ("ka", f"/ka{path}", "ქართული")
    values = {
        **_WORDS[lang], **_company(), "LANG": lang, "TITLE": escape(title), "BASE": base, "HOME": base or "/", "KIND": kind,
        "SCRIPT": (_FORWARD if kind == "landing" else "") + _CHOICE,
        "UPDATED": _UPDATED[lang], "RETENTION": _retention(lang), "BACKUP_DAYS": str(platform.backup_days() + 1),
        "SWITCH": f'<a href="{other[1]}" lang="{other[0]}" hreflang="{other[0]}">{other[2]}</a>',
        "ALTERNATE": f'<link rel="alternate" hreflang="{other[0]}" href="{other[1]}">',
    }
    html = (_PAGES / "shell.html").read_text(encoding="utf-8").replace("{{BODY}}", body)
    for key, value in values.items():
        html = html.replace("{{" + key + "}}", value)
    return HTMLResponse(html, status_code=status_code, headers={"Content-Language": lang})


def _page(name: str, lang: str) -> HTMLResponse:
    title = _TITLES[name][lang == "ka"]
    landing = name == "landing"
    return _render(lang, title if landing else f"{title} | Nore", (_PAGES / f"{name}.{lang}.html").read_text(encoding="utf-8"),
                   "" if landing else f"/{name}", "landing" if landing else "text")


def _add(name: str, lang: str) -> None:
    async def show():
        return _page(name, lang)
    path = ("/ka" if lang == "ka" else "") + ("" if name == "landing" else f"/{name}")
    router.add_api_route(path or "/", show, methods=["GET", "HEAD"], include_in_schema=False)


for _name in _TITLES:
    for _lang in ("en", "ka"):
        _add(_name, _lang)


@router.get("/robots.txt")
async def robots():
    return PlainTextResponse("User-agent: *\nAllow: /\nDisallow: /api/\nDisallow: /data-deletion/\n\n"
                             "User-agent: facebookexternalhit\nAllow: /\n")


@router.get("/data-deletion/{code}")
async def deletion_status(code: str):
    request = await privacy.deletion_status(code)
    if not request:
        return _render("en", "Data deletion request | Nore", "<h1>Data deletion request</h1><p>We do not know this confirmation code.</p>",
                       "/data-deletion", status_code=404)
    asked = request["requested_at"].strftime("%d %B %Y")
    en, ka = (("The Instagram connection, its access token and all messages received through it have been deleted from Nore. "
               "Backups that contain them are deleted within {{BACKUP_DAYS}} days.",
               "Instagram-თან კავშირი, წვდომის გასაღები და ამ კავშირით მიღებული ყველა შეტყობინება Nore-დან წაშლილია. "
               "სარეზერვო ასლები, რომლებშიც ისინი შედის, {{BACKUP_DAYS}} დღეში წაიშლება.")
              if request["status"] == "done" else
              ("We could not match this request to a connected Instagram account, so a person is checking it by hand.",
               "მოთხოვნა ვერცერთ დაკავშირებულ Instagram ანგარიშს ვერ დავუკავშირეთ, ამიტომ მას ადამიანი ამოწმებს."))
    return _render("en", "Data deletion request | Nore", f"""<h1>Data deletion request</h1>
<p>Received on {asked}. Confirmation code: <code>{escape(code)}</code></p><p>{en}</p><p lang="ka">{ka}</p>""", "/data-deletion")
