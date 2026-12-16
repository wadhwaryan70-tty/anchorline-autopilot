"""Daily link check: dashboard, repo, every cited trade URL, and one sample per allowlisted publisher (from this host)."""
from __future__ import annotations
from urllib.parse import urlparse
from . import log
from .news.verify import check_url

DASH = "https://wadhwaryan70-tty.github.io/anchorline-autopilot/"
REPO = "https://github.com/wadhwaryan70-tty/anchorline-autopilot"


def run() -> dict:
    urls = {"dashboard": DASH, "dashboard_karthik": DASH + "karthik/", "dashboard_anand": DASH + "anand/",
            "dashboard_family": DASH + "family/F01/", "repo": REPO}
    for r in log.read_jsonl("trade_evidence"):
        urls[f"trade:{r['symbol']}:{r['client_order_id'][-20:]}"] = r["url"]
    per_domain = {}
    for it in log.read_jsonl("items")[-400:]:
        per_domain.setdefault(urlparse(it["url"]).netloc, it["url"])
    for d, u in per_domain.items():
        urls[f"publisher:{d}"] = u
    out = {k: check_url(u)[0] for k, u in urls.items()}
    fails = {k: v for k, v in out.items() if v != 200}
    log.append("linkcheck", {"results": out, "failures": fails})
    return {"checked": len(out), "failures": fails, "results": out}
