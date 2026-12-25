"""Every text the screens ask for exists in English and Georgian."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "frontend" / "assets"
PAGES = [p for p in ("core.js", "overview.js", "orders.js", "inbox.js", "cook.js", "posts.js", "settings.js", "guide.js") if (ASSETS / p).exists()]
ROUTES = ("auth.py", "inbox.py", "instagram.py", "cook.py", "orders.py", "facts.py")
NOT_FOR_SHOPS = {"Invalid JSON", "Invalid signed request", "Forbidden", "Invalid signature",
                 "This is the platform owner's shop. It cannot be deleted here."}


def texts():
    source = (ASSETS / "texts.js").read_text()
    rows = re.findall(r"""^  '([\w.]+)': \[(['"])(.+?)\2, '(.+?)'\],$""", source, re.M)
    assert len(rows) == len(re.findall(r"^  '", source, re.M)), "a line in texts.js is not [English, Georgian]"
    return {key: (en.replace("\\'", "'"), ka) for key, _, en, ka in rows}


def test_every_text_has_both_languages():
    source = "".join((ASSETS / p).read_text() for p in PAGES)
    used = set(re.findall(r"\bt\('([\w.]+)'", source)) | set(re.findall(r"\bt\([^()`]*\? '([\w.]+)'", source)) | set(re.findall(r"\bt\([^()`]*: '([\w.]+)'", source))
    known = texts()
    assert used - set(known) == set()
    assert [k for k, (en, ka) in known.items() if set(re.findall(r"\{\w+\}", en)) != set(re.findall(r"\{\w+\}", ka))] == []
    prefixes = tuple(re.findall(r"`([\w.]+\.)\$\{", source))
    assert [k for k in known if k not in used and not k.startswith(prefixes) and f"'{k}'" not in source and not k.startswith(("server.", "shop_", "cook.tab.", "orders.tab."))] == []


def test_errors_a_shop_can_see_are_translated():
    english = {en for en, _ in texts().values()}
    for name in ROUTES:
        path = ROOT / "routes" / name
        if path.exists():
            found = set(re.findall(r'HTTPException\(\d+, "([^"]+)"', path.read_text())) | set(re.findall(r'^    "\w+": \(\d+, "([^"]+)"\)', path.read_text(), re.M))
            assert found - english - NOT_FOR_SHOPS == set(), name


def test_no_double_dashes_or_emoji_in_texts():
    for key, both in texts().items():
        assert not re.search(r"--|\u2014|\u2013|[\U0001F300-\U0001FAFF\u2600-\u27BF]", "".join(both)), key
