"""News sources. Symbols come only from source metadata (Alpaca symbols field, the per-ticker RSS query, SEC CIK map)."""
from __future__ import annotations
import hashlib, html, os, re
from datetime import datetime, timedelta, timezone
import feedparser, httpx
from .. import broker, config

UA_BROWSER = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"


def _clean(t: str) -> str:
    t = re.sub(r"<[^>]+>", " ", t or "")
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def _item(source, url, title, published_at, symbols, text, extra=None):
    return {
        "id": hashlib.sha1(url.encode()).hexdigest()[:12],
        "source": source, "url": url, "title": _clean(title), "published_at": published_at,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "symbols": sorted(set(symbols)), "text": _clean(text)[:2000],
        "content_hash": hashlib.sha256(_clean(text).encode()).hexdigest()[:16], **(extra or {}),
    }


def alpaca_news(symbols: list[str], hours: int = 24) -> list[dict]:
    start = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    for i in range(0, len(symbols), 40):
        for n in broker.news(symbols[i:i + 40], start):
            syms = [s for s in n.get("symbols", []) if s in symbols]
            if not syms or not n.get("url") or not config.publisher_ok(n["url"]):
                continue
            # index-list / roundup guard: items tagged with many symbols are rarely about one company
            if len(n.get("symbols", [])) > 4:
                continue
            text = f"{n.get('headline','')}. {n.get('summary','')}"
            out.append(_item("alpaca_news", n["url"], n.get("headline", ""), n.get("created_at"), syms, text,
                             {"publisher": n.get("source", "benzinga")}))
    return out


def yahoo_rss(symbols: list[str], hours: int = 24) -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    out = []
    with httpx.Client(headers={"User-Agent": UA_BROWSER, "Connection": "close"}, timeout=15, follow_redirects=True) as c:
        for s in symbols:
            try:
                r = c.get(f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={s}&region=US&lang=en-US")
                if r.status_code != 200:
                    continue
                feed = feedparser.parse(r.text)
            except httpx.HTTPError:
                continue
            for e in feed.entries:
                try:
                    pub = datetime(*e.published_parsed[:6], tzinfo=timezone.utc)
                except Exception:  # noqa: BLE001
                    continue
                if pub < cutoff or not e.get("link") or not config.publisher_ok(e.link):
                    continue
                out.append(_item("yahoo_rss", e.link, e.get("title", ""), pub.isoformat(), [s],
                                 f"{e.get('title','')}. {e.get('summary','')}"))
    return out


def fetch_all(symbols: list[str], hours: int = 24) -> tuple[list[dict], dict]:
    items, health = [], {}
    for name, fn in (("alpaca_news", alpaca_news),):   # yahoo_rss returned 0 usable items on 16 Dec (D7); kept in code, off
        try:
            got = fn(symbols, hours)
            items.extend(got)
            health[name] = {"ok": True, "items": len(got)}
        except Exception as e:  # noqa: BLE001 - one dead source must not stop the run
            health[name] = {"ok": False, "error": type(e).__name__}
    return items, health
