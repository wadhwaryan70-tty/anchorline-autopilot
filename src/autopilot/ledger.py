"""Fills, trades, NAV snapshots and costs, built from Alpaca reads into data/*.jsonl. Reports read only these logs."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from . import broker, clock, config, log, trust


def poll_fills() -> int:
    """Record every filled ap-* order once (by Alpaca order id)."""
    have = {r["order_id"] for r in log.read_jsonl("fills")}
    after = (datetime.fromisoformat(config.pilot()["pilot"]["window_start"]) - timedelta(days=1)).isoformat() + "Z"
    n = 0
    for o in broker.orders("all", after):
        if not str(o.get("client_order_id", "")).startswith("ap-") or o.get("status") not in ("filled", "partially_filled"):
            continue
        if o["id"] in have or not o.get("filled_avg_price"):
            continue
        log.append("fills", {"order_id": o["id"], "client_order_id": o["client_order_id"], "symbol": o["symbol"],
                             "side": o["side"], "qty": float(o["filled_qty"]), "price": float(o["filled_avg_price"]),
                             "filled_at": o.get("filled_at"), "status": o["status"]})
        n += 1
    return n


def trades() -> list[dict]:
    """Pair buy fills with later sell fills per symbol (FIFO). Pure over the logs."""
    ev = {r["client_order_id"]: r for r in log.read_jsonl("trade_evidence")}
    sells_meta = {r["client_order_id"]: r for r in log.read_jsonl("orders") if r["side"] == "sell"}
    fills = sorted(log.read_jsonl("fills"), key=lambda r: r.get("filled_at") or "")
    open_: dict[str, list] = {}
    out = []
    for f in fills:
        if f["side"] == "buy":
            e = ev.get(f["client_order_id"], {})
            t = {"symbol": f["symbol"], "entry_order": f["order_id"], "entry_cid": f["client_order_id"], "qty": f["qty"],
                 "entry_price": f["price"], "entry_at": f["filled_at"], "entry_day": f["client_order_id"][3:13],
                 "reason": e.get("reason", ""), "event_type": e.get("event_type", ""), "quote": e.get("quote", ""),
                 "url": e.get("url", ""), "title": e.get("title", ""), "source": e.get("source", ""),
                 "trust_at_decision": e.get("trust_at_decision"), "confidence": e.get("confidence"),
                 "size_pct_nav": e.get("size_pct_nav"), "status": "open"}
            open_.setdefault(f["symbol"], []).append(t)
            out.append(t)
        else:
            q = f["qty"]
            for t in open_.get(f["symbol"], []):
                if q <= 0 or t["status"] == "closed":
                    continue
                t.update({"status": "closed", "exit_price": f["price"], "exit_at": f["filled_at"], "exit_order": f["order_id"],
                          "exit_day": f["client_order_id"][3:13],
                          "exit_reason": sells_meta.get(f["client_order_id"], {}).get("reason", "")})
                t["pnl"] = round((t["exit_price"] - t["entry_price"]) * t["qty"], 2)
                t["ret_pct"] = round((t["exit_price"] / t["entry_price"] - 1) * 100, 2)
                t["days_held"] = clock.trading_days_between(t["entry_day"], t["exit_day"])
                q -= t["qty"]
    today = clock.today_et()
    for t in out:
        if t["status"] == "open":
            t["days_held"] = clock.trading_days_between(t["entry_day"], today)
            t["forced_exit_by"] = _add_tdays(t["entry_day"], 3)
    return out


def _add_tdays(day: str, n: int) -> str:
    d = datetime.fromisoformat(day)
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return min(d.date().isoformat(), config.pilot()["pilot"]["flatten_day"])


def update_trust() -> list[str]:
    """Attribute each newly closed trade to its source once; return change lines."""
    done = {r["entry_cid"] for r in log.read_jsonl("trust_outcomes")}
    before = trust.current(config.sources(), log.read_jsonl("trust_outcomes"))
    spy = spy_closes()
    for t in trades():
        if t["status"] != "closed" or t["entry_cid"] in done or not t["source"]:
            continue
        s0, s1 = spy.get(t["entry_day"]), spy.get(t["exit_day"])
        spy_ret = (s1 / s0 - 1) * 100 if s0 and s1 else None
        log.append("trust_outcomes", {"entry_cid": t["entry_cid"], "source": t["source"], "symbol": t["symbol"],
                                      "net_ret_pct": t["ret_pct"], "spy_ret_pct": spy_ret})
    after = trust.current(config.sources(), log.read_jsonl("trust_outcomes"))
    lines = []
    for n, s in after.items():
        b = before.get(n, {}).get("weight")
        if b is not None and abs(s["weight"] - b) > 1e-9:
            lines.append(f"{n}: {b:.2f} -> {s['weight']:.2f} (n={s['n']})")
    return lines


def spy_closes() -> dict:
    start = (datetime.fromisoformat(config.pilot()["pilot"]["window_start"]) - timedelta(days=5)).date().isoformat()
    try:
        return {b["t"][:10]: b["c"] for b in broker.daily_bars(["SPY"], start).get("SPY", [])}
    except RuntimeError:
        return {}


def snapshot(run_id: str) -> dict:
    a = broker.account()
    poss = broker.positions()
    spy = spy_closes()
    row = {"run_id": run_id, "day": clock.today_et(), "nav": float(a["equity"]), "cash": float(a["cash"]),
           "last_equity": float(a.get("last_equity") or a["equity"]),
           "positions": [{"symbol": p["symbol"], "qty": float(p["qty"]), "market_value": float(p["market_value"]),
                          "avg_entry_price": float(p["avg_entry_price"]), "current_price": float(p["current_price"]),
                          "unrealized_plpc": float(p["unrealized_plpc"])} for p in poss],
           "spy_close": spy.get(clock.today_et()) or (list(spy.values())[-1] if spy else None),
           "spy_start": spy.get(_prev_day(config.pilot()["pilot"]["window_start"], spy))}
    log.append("nav", row)
    return row


def _prev_day(day: str, closes: dict):
    ks = sorted(k for k in closes if k < day)
    return ks[-1] if ks else None


def cost_row(day: str) -> dict:
    p = config.pilot()["llm"]
    calls = [r for r in log.read_jsonl("llm_calls") if r["run_id"].startswith(day)]
    tin = sum(r.get("in_tokens", 0) for r in calls)
    tout = sum(r.get("out_tokens", 0) for r in calls)
    usd = tin / 1e6 * p["price_in_per_m"] + tout / 1e6 * p["price_out_per_m"]
    row = {"day": day, "llm_calls": len(calls), "in_tokens": tin, "out_tokens": tout,
           "llm_usd": round(usd, 4), "infra_usd": 0.0, "total_usd": round(usd, 4)}
    log.append("costs", row)
    return row


def mark(dry_run: bool = False) -> dict:
    run_id = clock.run_id("mark")
    if any(r["run_id"] == run_id and r.get("status") == "done" for r in log.read_jsonl("runs")) and not dry_run:
        return {"skipped": "already done"}
    log.append("runs", {"run_id": run_id, "job": "mark", "status": "started"})
    res = {"errors": []}
    try:
        broker.assert_paper_account()
        res["new_fills"] = poll_fills()
        res["trust_changes"] = update_trust()
        if res["trust_changes"]:
            log.append("trust_changes", {"day": clock.today_et(), "lines": res["trust_changes"]})
        res["nav"] = snapshot(run_id)["nav"]
        res["cost"] = cost_row(clock.today_et())
    except broker.NotPaperAccount:
        raise
    except Exception as e:  # noqa: BLE001
        log.error(run_id, "mark", f"{type(e).__name__}: {e}")
        res["errors"].append(type(e).__name__)
    log.append("runs", {"run_id": run_id, "job": "mark", "status": "done", "errors": res["errors"]})
    return res
