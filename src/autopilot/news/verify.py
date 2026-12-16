"""URL verification and content matching, done right before a buy."""
from __future__ import annotations
import re
import httpx
from .sources import UA_BROWSER


def check_url(url: str) -> tuple[int, str]:
    """GET the cited link as a signed-out browser would. Returns (status, page text lowercased, truncated)."""
    try:
        r = httpx.get(url, headers={"User-Agent": UA_BROWSER, "Accept": "text/html", "Connection": "close"},
                      timeout=httpx.Timeout(15.0, connect=8.0), follow_redirects=True)
        return r.status_code, r.text[:400000].lower()
    except httpx.HTTPError:
        return 0, ""


def mentions(text: str, symbol: str, names: list[str]) -> bool:
    t = text.lower()
    if re.search(rf"(?<![a-z0-9]){re.escape(symbol.lower())}(?![a-z0-9])", t) and len(symbol) >= 3:
        return True
    return any(n and n.lower() in t for n in names)


def norm(s: str) -> str:
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", s).strip().lower()


def quote_in(quote: str, texts: list[str]) -> bool:
    q = norm(quote)
    if len(q) < 12:
        return False
    return any(q in norm(t) for t in texts)
