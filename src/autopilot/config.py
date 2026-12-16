"""Config loading. pilot.yaml = pilot numbers; limits.yaml = email ceilings; conditions = latest versioned row."""
from __future__ import annotations
import csv, os
from pathlib import Path
import yaml
from dotenv import load_dotenv

ROOT = Path(os.environ.get("AUTOPILOT_ROOT", Path(__file__).resolve().parents[2]))
CONFIG = ROOT / "config"
DATA = ROOT / "data"
SITE = ROOT / "site"


def load_env() -> None:
    load_dotenv(ROOT / ".env", override=False)


def pilot() -> dict:
    return yaml.safe_load((CONFIG / "pilot.yaml").read_text())


def limits() -> dict:
    return yaml.safe_load((CONFIG / "limits.yaml").read_text())


def sources() -> dict:
    return yaml.safe_load((CONFIG / "sources.yaml").read_text())["sources"]


def publisher_ok(url: str) -> bool:
    """Reputable publisher that opens signed out, or a company investor-relations host."""
    from urllib.parse import urlparse
    y = yaml.safe_load((CONFIG / "sources.yaml").read_text())
    host = urlparse(url).netloc.lower().removeprefix("www.")
    if any(host == d or host.endswith("." + d) for d in y.get("publisher_allowlist", [])):
        return True
    return any(host.startswith(p) for p in y.get("company_ir_prefixes", []))


def universe() -> dict[str, dict]:
    with open(CONFIG / "universe.csv") as f:
        rows = list(csv.DictReader(f))
    out = {}
    for r in rows:
        names = [r["name"]] + [a for a in r["aliases"].split("|") if a]
        out[r["symbol"]] = {"symbol": r["symbol"], "name": r["name"], "names": names, "sector": r["sector"]}
    return out


def families() -> list[dict]:
    with open(CONFIG / "families.csv") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["share_pct"] = float(r["share_pct"])
    return rows


DEFAULT_CONDITIONS = {
    "paused": False,
    "sector_blocklist": [],
    "symbol_blocklist": [],
    "symbol_watchlist": [],
}


def conditions() -> dict:
    """Effective conditions = pilot.yaml defaults overlaid by the latest conditions row (from verified email)."""
    from .log import read_jsonl
    p = pilot()
    base = dict(DEFAULT_CONDITIONS)
    base.update({
        "max_position_pct": p["sizing"]["max_position_pct"],
        "target_position_pct": p["sizing"]["target_position_pct"],
        "max_hold_days": p["exits"]["max_hold_days"],
        "max_open_positions": p["sizing"]["max_open_positions"],
        "max_new_entries_per_day": p["sizing"]["max_new_entries_per_day"],
        "cash_reserve_pct": p["sizing"]["cash_reserve_pct"],
        "stop_loss_pct": p["exits"]["stop_loss_pct"],
        "min_confidence": p["risk"]["min_confidence"],
        "report_time_ist": p["report"]["report_time_ist"],
        "version": 0,
        "source": "pilot.yaml defaults",
    })
    rows = read_jsonl("conditions")
    if rows:
        base.update(rows[-1]["effective"])
        base["version"] = rows[-1]["version"]
        base["source"] = rows[-1].get("source", "email")
    return base
