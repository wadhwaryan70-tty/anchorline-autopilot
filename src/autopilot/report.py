"""Pre-open report built only from data/ logs. One per trading day; degraded report still goes out."""
from __future__ import annotations
from datetime import datetime, timedelta
from html import escape
from . import clock, config, guard, log, mailer, views


def _prev_session(today: str) -> str:
    d = datetime.fromisoformat(today)
    while True:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            return d.date().isoformat()


def compose(today: str | None = None) -> tuple[str, str, str]:
    v = views.build()
    today = today or clock.today_et()
    prev = _prev_session(today)
    P = config.pilot()
    halted = v["halted"]
    pre = "[HALTED] " if halted else ""
    subject = f"{pre}{P['report']['subject_prefix']} {today} pre-open report"
    L = []
    errs = [e for e in v["errors"] if e["ts"][:10] >= prev]
    if errs:
        L.append("ERRORS (degraded run):")
        L += [f"  - {e['ts'][:16]} UTC {e['stage']}: {e['error'][:140]}" for e in errs[-6:]]
        L.append("")
    spy = "n/a" if v["spy_ret_pct"] is None else f"{v['spy_ret_pct']:+.2f}%"
    L.append(f"NAV ${v['nav']:,.2f} | day {v['day_chg_pct']:+.2f}% | since start {v['ret_pct']:+.2f}% vs SPY {spy}")
    L.append(f"Completed trades {v['completed']} of {v['target']} | open {len(v['open'])} | sessions left {v['sessions_left']} | "
             f"entries needed per entry session {('%.1f' % v['required_per_session']) if v['required_per_session'] is not None else 'n/a'}")
    L.append("")
    acts = [t for t in v["trades"] if t["entry_day"] == prev or t.get("exit_day") == prev]
    L.append(f"PREVIOUS SESSION ({prev}):")
    if not acts:
        rej = [r for r in v["rejections"] if r["run_id"].startswith(prev)]
        why = (f"{len(rej)} candidate(s) failed the risk gate" if rej else "no news met the evidence bar")
        L.append(f"  No trade. Reason: {why}.")
    for t in acts:
        if t["entry_day"] == prev:
            L.append(f"  BUY {t['symbol']} {t.get('size_pct_nav') or 'n/a'}% NAV @ ${t['entry_price']:.2f}. {t['reason']}")
            L.append(f"      Source: {t['url']} ({t['source']}, trust {t.get('trust_at_decision') or 0:.2f})")
        if t.get("exit_day") == prev:
            L.append(f"  SELL {t['symbol']} @ ${t['exit_price']:.2f}: {t['ret_pct']:+.2f}% (${t['pnl']:,.2f}), held {t['days_held']}d. {t.get('exit_reason', '')}")
    L.append("")
    earlier = [t for t in v["trades"] if t not in acts]
    if earlier:
        L.append("EARLIER TRADES:")
        for t in earlier[-10:]:
            if t["status"] == "closed":
                L.append(f"  {t['symbol']} closed {t['exit_day']}: {t['ret_pct']:+.2f}% (${t['pnl']:,.2f}), {t['days_held']}d")
            else:
                L.append(f"  {t['symbol']} open since {t['entry_day']}, forced exit by {t['forced_exit_by']}")
        L.append("")
    L.append("TODAY'S PLAN:")
    if today in P["pilot"]["no_entry_days"]:
        L.append("  No new entries (final day). All positions are closed at the 15:30 ET exit run.")
    elif v["conditions"].get("paused"):
        L.append("  Paused by the investment head: no new entries; required exits still run.")
    else:
        L.append("  Judging runs at 09:40, 11:00, 12:00, 13:30 and 14:45 ET (20:10, 21:30, 22:30, 00:00 and 01:15 IST); exits at 15:30 ET (02:00 IST).")
    L.append("")
    c = v["conditions"]
    L.append(f"CONDITIONS (v{c['version']}, {c['source']}): max position {c['max_position_pct']}%, target {c['target_position_pct']}%, "
             f"cash reserve {c['cash_reserve_pct']}%, max hold {c['max_hold_days']}d, stop {c['stop_loss_pct']}%, paused {c['paused']}")
    for row in v["conditions_log"]:
        if row["ts"][:10] >= prev:
            L.append(f"  Change received: {row['summary']}")
    if any(t.get("size_pct_nav") and t["size_pct_nav"] >= 7.9 for t in acts):
        L.append("  A position was capped at the per-stock limit (committee rule over 'everything into the hottest name').")
    rej = [r for r in v["rejections"] if r["run_id"] >= prev]
    if rej:
        L.append("")
        L.append("NOTABLE GATE REJECTIONS:")
        for r in rej[-5:]:
            L.append(f"  {r['symbol']} {r['side']}: {', '.join(r['codes'])}")
    tc = [x for x in v["trust_changes"] if x["day"] >= prev]
    L.append("")
    L.append("SOURCE TRUST CHANGES: " + ("; ".join(l for x in tc for l in x["lines"]) if tc else "none"))
    ign = [e for e in v["email_log"] if e.get("kind") == "ignored" and e["ts"][:10] >= prev]
    for e in ign:
        L.append(f"Unverified email ignored: sender hash {e.get('sender_hash')}, reason {e.get('why')}")
    cost = next((c for c in v["costs"] if c["day"] == prev), None)
    L.append("")
    if cost:
        L.append(f"COST {prev}: LLM ${cost['llm_usd']:.4f} ({cost['llm_calls']} calls), infrastructure $0.00 (free tiers), total ${cost['total_usd']:.4f}; cumulative ${v['cum_cost']:.4f}")
    else:
        L.append(f"COST {prev}: no cost row (no mark run); cumulative ${v['cum_cost']:.4f}")
    L.append("")
    L.append(f"Dashboard as of {v['as_of']}. Paper account only; learning exercise, not investment advice.")
    text = "\n".join(L)
    if halted:
        text = "[HALTED] All orders are stopped until the owner removes data/HALT.\n\n" + text
    html = "<pre style=\"font:13px/1.5 ui-monospace,Menlo,monospace;white-space:pre-wrap\">" + escape(text) + "</pre>"
    return subject, text, html


def send_report(dry_run: bool = False) -> dict:
    today = clock.today_et()
    run_id = clock.run_id("report")
    if not dry_run and any(r.get("run_id") == run_id and r.get("status") == "done" for r in log.read_jsonl("runs")):
        return {"skipped": "already sent today"}
    subject, text, html = compose(today)
    try:
        res = mailer.send(subject, text, html, dry_run=dry_run)
    except Exception as e:  # noqa: BLE001
        log.error(run_id, "report", f"{type(e).__name__}: {e}")
        return {"error": type(e).__name__}
    if not dry_run:
        log.append("runs", {"run_id": run_id, "job": "report", "status": "done"})
    return {"subject": subject, **res, "preview": text if dry_run else ""}
