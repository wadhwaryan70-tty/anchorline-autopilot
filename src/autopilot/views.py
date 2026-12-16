"""One computed view of the pilot from data/*.jsonl, shared by report and dashboard. All numbers come from code."""
from __future__ import annotations
from datetime import datetime, timezone
from . import clock, config, ledger, log, trust


def build() -> dict:
    P = config.pilot()
    start = P["pilot"]["start_nav"]
    navs = log.read_jsonl("nav")
    last = navs[-1] if navs else None
    nav = last["nav"] if last else float(start)
    tr = ledger.trades()
    closed = [t for t in tr if t["status"] == "closed"]
    open_ = [t for t in tr if t["status"] == "open"]
    wins = [t for t in closed if t["pnl"] > 0]
    today = clock.today_et()
    spy_ret = None
    if last and last.get("spy_close") and last.get("spy_start"):
        spy_ret = (last["spy_close"] / last["spy_start"] - 1) * 100
    # NAV series: one point per day (last snapshot that day)
    series = {}
    for r in navs:
        series[r["day"]] = r
    pts = [{"day": d, "nav": r["nav"], "spy": r.get("spy_close"), "spy0": r.get("spy_start")} for d, r in sorted(series.items())]
    positions = last["positions"] if last else []
    largest = max((abs(p["market_value"]) / nav * 100 for p in positions), default=0.0)
    runs = log.read_jsonl("runs")
    health = {}
    for r in runs:
        if r.get("status") == "done":
            health[r["job"]] = r["ts"]
    errors = [e for e in log.read_jsonl("errors")][-20:]
    cond = config.conditions()
    tstate = trust.current(config.sources(), log.read_jsonl("trust_outcomes"))
    costs = {}
    for c in log.read_jsonl("costs"):
        costs[c["day"]] = c
    cum_cost = round(sum(c["total_usd"] for c in costs.values()), 4)
    elsl = clock.entry_sessions_left(today)
    need = max(0, P["pilot"]["completed_trade_target"] - len(closed) - len(open_))
    data_age_h = None
    if last:
        data_age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(last["ts"])).total_seconds() / 3600
    return {
        "as_of": clock.stamp(), "today": today, "start_nav": start, "nav": nav,
        "ret_pct": (nav / start - 1) * 100, "spy_ret_pct": spy_ret,
        "day_chg_pct": ((nav / last["last_equity"] - 1) * 100) if last and last.get("last_equity") else 0.0,
        "trades": tr, "closed": closed, "open": open_, "completed": len(closed),
        "target": P["pilot"]["completed_trade_target"], "win_rate": (len(wins) / len(closed) * 100) if closed else None,
        "realized_pnl": round(sum(t["pnl"] for t in closed), 2),
        "sessions_left": clock.sessions_left(today), "entry_sessions_left": elsl,
        "required_per_session": (need / elsl) if elsl else None,
        "positions": positions, "largest_pct": largest, "series": pts,
        "rejections": log.read_jsonl("rejections")[-40:], "conditions": cond,
        "conditions_log": log.read_jsonl("conditions"), "trust": tstate, "sources": config.sources(),
        "health": health, "errors": errors, "costs": [costs[k] for k in sorted(costs)], "cum_cost": cum_cost,
        "email_log": log.read_jsonl("email_log"), "halted": (config.DATA / "HALT").exists(),
        "stale": data_age_h is None or data_age_h > P["dashboard"]["stale_hours"], "data_age_h": data_age_h,
        "families": config.families(), "showcase": P["dashboard"]["showcase_family"],
        "trust_changes": log.read_jsonl("trust_changes")[-5:],
    }
