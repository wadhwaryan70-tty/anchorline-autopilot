"""Jobs: open, midday (trade), exit, mark, report, inbox. Each is idempotent on run_id and fails closed."""
from __future__ import annotations
import os, statistics, traceback
from datetime import datetime, timedelta, timezone
from . import broker, clock, config, judge, log, orders, trust
from .news import sources, store, verify
from .risk import gate

HALT = lambda: config.DATA / "HALT"  # noqa: E731


def run_done(run_id: str) -> bool:
    return any(r["run_id"] == run_id and r.get("status") == "done" for r in log.read_jsonl("runs"))


def alpaca_has_orders(run_id: str) -> bool:
    try:
        after = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        return any(str(o.get("client_order_id", "")).startswith(f"ap-{run_id}-") for o in broker.orders("all", after))
    except RuntimeError:
        return True   # unknown -> treat as used (fail closed)


def limits_merged() -> dict:
    p = config.pilot()
    return {**p["risk"], **p["sizing"]}


def our_buys() -> list[dict]:
    return [o for o in log.read_jsonl("orders") if o["side"] == "buy" and not o.get("dry_run") and o.get("status") != "submit_error"]


def entry_info(symbol: str) -> dict | None:
    b = [o for o in our_buys() if o["symbol"] == symbol]
    return b[-1] if b else None


def account_state() -> dict:
    a = broker.account()
    nav, cash, last = float(a["equity"]), float(a["cash"]), float(a.get("last_equity") or a["equity"])
    start = config.pilot()["pilot"]["start_nav"]
    return {"nav": nav, "cash": cash, "last_equity": last,
            "day_pnl_pct": (nav / last - 1) * 100 if last else 0.0,
            "window_pnl_pct": (nav / start - 1) * 100}


def base_ctx(run_id: str, acct: dict, market_open: bool, today: str, dry_run: bool) -> gate.GateContext:
    cond = config.conditions()
    poss = broker.positions()
    open_orders = broker.orders("open")
    exposure = {p["symbol"]: abs(float(p["market_value"])) for p in poss}
    pending = 0.0
    for o in open_orders:
        if o["side"] == "buy":
            est = float(o.get("notional") or 0) or float(o.get("qty") or 0) * float(o.get("limit_price") or 0)
            pending += est
            exposure[o["symbol"]] = exposure.get(o["symbol"], 0) + est
    entries_today = sum(1 for o in our_buys() if o["run_id"].startswith(today))
    recent = {p["symbol"] for p in poss}
    yday = (datetime.fromisoformat(today) - timedelta(days=4)).date().isoformat()
    for o in log.read_jsonl("orders"):
        if o["side"] == "sell" and o["run_id"][:10] >= yday and clock.trading_days_between(o["run_id"][:10], today) <= 1:
            recent.add(o["symbol"])
    ev = {}
    for o in our_buys():
        if o["run_id"].startswith(today) and o.get("event_id"):
            ev[o["event_id"]] = ev.get(o["event_id"], 0) + 1
    return gate.GateContext(
        is_paper=True, halt=HALT().exists(), market_open=market_open, run_id=run_id,
        run_id_used=False if dry_run else (run_done(run_id) or alpaca_has_orders(run_id)),
        nav=acct["nav"], cash=acct["cash"], pending_buy_notional=pending, exposure=exposure,
        open_positions=len(poss), entries_today=entries_today, event_counts=ev, recent_symbols=recent,
        day_pnl_pct=acct["day_pnl_pct"], window_pnl_pct=acct["window_pnl_pct"],
        no_entry_today=today in config.pilot()["pilot"]["no_entry_days"], conditions=cond, limits=limits_merged())


def sell(ctx, p: dict, why: str, dry_run: bool, liquidation: bool = False, qty: float | None = None) -> None:
    held = float(p["qty"])
    info = entry_info(p["symbol"]) or {}
    q = qty if qty is not None else held
    res = gate.check_exit(p["symbol"], held, q, why, info.get("url", "position exit (no entry record)"), ctx, liquidation=liquidation)
    if res.approved:
        orders.submit(res.approved, dry_run=dry_run)
    else:
        log.append("rejections", {"run_id": ctx.run_id, "symbol": p["symbol"], "side": "sell", "codes": res.codes, "why": why})


def mandatory_exits(ctx, today: str, job: str, dry_run: bool) -> list[str]:
    """Stops, take-profit, hold limit, Friday flatten, drawdown liquidation, drift trim. Code only."""
    acts = []
    P = config.pilot()
    cond = ctx.conditions
    poss = broker.positions()
    if ctx.window_pnl_pct <= -P["risk"]["liquidate_drawdown_pct"]:
        for p in poss:
            sell(ctx, p, f"Drawdown {ctx.window_pnl_pct:.2f}% from start breached {P['risk']['liquidate_drawdown_pct']}%: liquidate", dry_run, liquidation=True)
        if not dry_run:
            HALT().write_text(f"created {log.now_utc()} by drawdown liquidation\n")
        return ["LIQUIDATED_AND_HALTED"]
    hold_target = min(P["exits"]["target_hold_days"], cond.get("max_hold_days", 3))
    for p in poss:
        sym = p["symbol"]
        plpc = float(p.get("unrealized_plpc") or 0) * 100
        info = entry_info(sym)
        days = clock.trading_days_between(info["run_id"][:10], today) if info else 99
        why = None
        if today == P["pilot"]["flatten_day"] and job == "exit":
            why = "Friday flatten: all positions closed by the final exit run"
        elif plpc <= -cond.get("stop_loss_pct", 4.0):
            why = f"Stop loss: {plpc:.2f}% vs -{cond.get('stop_loss_pct', 4.0)}% limit"
        elif plpc >= P["exits"]["take_profit_pct"]:
            why = f"Take profit: {plpc:.2f}% reached +{P['exits']['take_profit_pct']}% review level"
        elif job == "exit" and days >= hold_target:
            why = f"Planned exit: held {days} trading day(s), plan {hold_target}"
        elif days >= cond.get("max_hold_days", 3):
            why = f"Hold limit: {days} trading days"
        if why:
            sell(ctx, p, why, dry_run)
            acts.append(f"SELL {sym}: {why}")
            continue
        mv = abs(float(p["market_value"]))
        if ctx.nav and mv / ctx.nav * 100 > P["sizing"]["trim_above_pct"]:
            price = float(p["current_price"])
            excess = mv - ctx.nav * P["sizing"]["trim_to_pct"] / 100
            q = int(excess // price) + 1
            sell(ctx, p, f"Trim: {mv / ctx.nav * 100:.2f}% of NAV above {P['sizing']['trim_above_pct']}%", dry_run, qty=min(q, float(p["qty"])))
            acts.append(f"TRIM {sym}")
    return acts


def _avg_volume_and_prev(symbols: list[str]) -> tuple[dict, dict]:
    start = (datetime.now(timezone.utc) - timedelta(days=35)).date().isoformat()
    bars = broker.daily_bars(symbols, start)
    today = clock.today_et()
    vol, prev = {}, {}
    for s, b in bars.items():
        past = [x for x in b if x["t"][:10] < today]
        vol[s] = statistics.mean([x["v"] for x in past[-20:]]) if past else 0
        prev[s] = past[-1]["c"] if past else None
    return vol, prev


def _move_since(symbol: str, published_at: str, price_now: float, direction: int = 1) -> float:
    try:
        bars = broker.bars_since([symbol], published_at, "15Min").get(symbol, [])
        if not bars:
            return 0.0
        ref = bars[0]["o"]
        return direction * (price_now / ref - 1) * 100
    except RuntimeError:
        return 99.0   # unknown -> reject as chase (fail closed)


def trade(job: str, dry_run: bool = False) -> dict:
    run_id = clock.run_id(job)
    today = clock.today_et()
    if not dry_run and run_done(run_id):
        return {"run_id": run_id, "skipped": "already done"}
    log.append("runs", {"run_id": run_id, "job": job, "status": "started", "dry_run": dry_run})
    summary = {"run_id": run_id, "job": job, "buys": [], "sells": [], "rejections": 0, "errors": []}
    try:
        acct_raw = broker.assert_paper_account()
        acct = account_state()
        clk = broker.clock()
        market_open = bool(clk.get("is_open"))
        ctx = base_ctx(run_id, acct, market_open, today, dry_run)
        if not market_open and not dry_run:
            summary["note"] = "market closed: no orders"
            log.append("runs", {"run_id": run_id, "job": job, "status": "done", "note": summary["note"]})
            return summary
        summary["sells"] = mandatory_exits(ctx, today, job, dry_run)
        if HALT().exists():
            raise RuntimeError("HALT present: no buys")
        if today in config.pilot()["pilot"]["no_entry_days"]:
            summary["note"] = "no new entries today (Friday rule)"
        else:
            summary.update(find_and_buy(ctx, run_id, job, today, dry_run))
        _ = acct_raw
    except broker.NotPaperAccount:
        raise
    except Exception as e:  # noqa: BLE001 - fail closed: no buys; exits already attempted above
        log.error(run_id, job, f"{type(e).__name__}: {e}")
        summary["errors"].append(f"{type(e).__name__}: {log.redact(str(e))[:200]}")
        if os.environ.get("AUTOPILOT_DEBUG"):
            traceback.print_exc()
    log.append("runs", {"run_id": run_id, "job": job, "status": "done", "dry_run": dry_run,
                        "buys": len(summary.get("buys", [])), "errors": summary["errors"][:3]})
    return summary


def find_and_buy(ctx, run_id: str, job: str, today: str, dry_run: bool) -> dict:
    P = config.pilot()
    uni = config.universe()
    syms = list(uni)
    items, health = sources.fetch_all(syms, hours=P["risk"]["max_news_age_hours"] + 6)
    log.append("source_health", {"run_id": run_id, **health})
    store.add(items)
    judged = {i for r in log.read_jsonl("judged") for i in r["item_ids"]}
    fresh = [it for it in items if it["id"] not in judged]
    held = set(ctx.exposure)
    tstate = trust.current(config.sources(), log.read_jsonl("trust_outcomes"))
    by_sym: dict[str, list] = {}
    for it in fresh:
        for s in it["symbols"]:
            if s in uni:
                by_sym.setdefault(s, []).append({**it, "trust": tstate.get(it["source"], {}).get("weight", 0.5)})
    blocked = set(ctx.conditions.get("symbol_blocklist") or [])
    ranked = sorted((s for s in by_sym if s not in blocked), key=lambda s: -len(by_sym[s]))[:P["llm"]["max_symbols_per_call"]]
    if not ranked:
        return {"note": "no fresh news on the universe", "buys": []}
    trades_px = broker.latest_trades(ranked)
    quotes = broker.latest_quotes(ranked)
    vol, prev = _avg_volume_and_prev(ranked)
    sections = []
    for s in ranked:
        px = float((trades_px.get(s) or {}).get("p") or 0)
        pc = prev.get(s) or px
        sections.append({"symbol": s, "name": uni[s]["name"], "sector": uni[s]["sector"], "held": s in held,
                         "price": px, "chg_pct": (px / pc - 1) * 100 if pc else 0.0,
                         "items": sorted(by_sym[s], key=lambda x: x["published_at"] or "", reverse=True)[:6]})
    j = judge.judge(run_id, job, ctx.conditions, sections)       # raises -> fail closed (no buys)
    log.append("judged", {"run_id": run_id, "item_ids": [it["id"] for sec in sections for it in sec["items"]],
                          "injection_suspected_ids": j.injection_suspected_ids})
    for d in j.decisions:
        log.append("decisions", {"run_id": run_id, **d.model_dump()})
    sec_by = {s["symbol"]: s for s in sections}
    buys = sorted([d for d in j.decisions if d.decision == "BUY"], key=lambda d: -d.confidence)
    out, nrej = [], 0
    for d in buys:
        sec = sec_by[d.symbol]
        used = [it for it in sec["items"] if it["id"] in d.item_ids] or []
        if not used:
            log.append("rejections", {"run_id": run_id, "symbol": d.symbol, "side": "buy", "codes": ["NO_CITED_ITEM"]})
            nrej += 1
            continue
        names = uni[d.symbol]["names"]
        lead, status, content_ok = None, 0, False
        for cand in sorted(used, key=lambda it: -it["trust"]):      # first cited item whose link opens and matches
            st, page = verify.check_url(cand["url"])
            cm = verify.mentions(page, d.symbol, names) or verify.mentions(cand["title"] + " " + cand["text"], d.symbol, names)
            if lead is None or (st == 200 and cm):
                lead, status, content_ok = cand, st, cm
            if st == 200 and cm:
                break
        quote_ok = verify.quote_in(d.quote, [it["title"] + " " + it["text"] for it in used] + [it["text"] for it in used] + [it["title"] for it in used])
        q = quotes.get(d.symbol) or {}
        bid, ask = float(q.get("bp") or 0), float(q.get("ap") or 0)
        px = sec["price"]
        spread = (ask - bid) / ((ask + bid) / 2) * 100 if bid > 0 and ask > 0 and ask >= bid else 99.0
        try:
            asset = broker.asset(d.symbol)
        except RuntimeError:
            asset = {}
        try:
            age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(lead["published_at"].replace("Z", "+00:00"))).total_seconds() / 3600
        except Exception:  # noqa: BLE001
            age_h = 999
        sources_used = {it["source"] for it in used}
        req = gate.BuyRequest(
            symbol=d.symbol, in_universe=d.symbol in uni, sector=uni[d.symbol]["sector"], asset=asset,
            is_etf=False, price=px, avg_volume=vol.get(d.symbol, 0), spread_pct=spread,
            event_id=f"{d.symbol}:{lead['id']}", event_in_run=True, url=lead["url"], url_status=status,
            content_match=content_ok, quote_verbatim=quote_ok, news_age_h=age_h, is_unpriced_filing=False,
            move_since_pub_pct=_move_since(d.symbol, lead["published_at"], px),
            confidence=d.confidence * lead["trust"] / max(lead["trust"], 0.5) if lead["trust"] < 0.5 else d.confidence,
            trust_weight=lead["trust"], second_source=len(sources_used) > 1,
            reason=f"{d.event_type}: {d.reason}")
        res = gate.check_buy(req, ctx)
        if res.approved is None:
            nrej += 1
            log.append("rejections", {"run_id": run_id, "symbol": d.symbol, "side": "buy", "codes": res.codes,
                                      "confidence": d.confidence, "url": lead["url"], "reason": d.reason})
            continue
        row = orders.submit(res.approved, dry_run=dry_run)
        log.append("trade_evidence", {"run_id": run_id, "client_order_id": res.approved.client_order_id, "symbol": d.symbol,
                                      "event_type": d.event_type, "confidence": d.confidence, "quote": d.quote,
                                      "reason": d.reason, "url": lead["url"], "title": lead["title"], "source": lead["source"],
                                      "sources": sorted(sources_used), "trust_at_decision": lead["trust"],
                                      "published_at": lead["published_at"], "item_ids": d.item_ids,
                                      "size_pct_nav": round(res.approved.qty * px / ctx.nav * 100, 2)})
        ctx.pending_buy_notional += res.approved.qty * px
        ctx.exposure[d.symbol] = ctx.exposure.get(d.symbol, 0) + res.approved.qty * px
        ctx.entries_today += 1
        ctx.open_positions += 1
        ctx.event_counts[req.event_id] = ctx.event_counts.get(req.event_id, 0) + 1
        ctx.sector_counts[req.sector] = ctx.sector_counts.get(req.sector, 0) + 1
        out.append({"symbol": d.symbol, "qty": res.approved.qty, "status": row.get("status")})
    return {"buys": out, "rejections": nrej, "judged_symbols": len(sections),
            "buy_opinions": len(buys)}


def exit_job(dry_run: bool = False) -> dict:
    job = "exit"
    run_id = clock.run_id(job)
    today = clock.today_et()
    if not dry_run and run_done(run_id):
        return {"run_id": run_id, "skipped": "already done"}
    log.append("runs", {"run_id": run_id, "job": job, "status": "started", "dry_run": dry_run})
    res = {"run_id": run_id, "errors": []}
    try:
        broker.assert_paper_account()
        acct = account_state()
        open_ = bool(broker.clock().get("is_open"))
        ctx = base_ctx(run_id, acct, open_, today, dry_run)
        res["sells"] = mandatory_exits(ctx, today, job, dry_run) if (open_ or dry_run) else []
        res["reconcile"] = reconcile()
    except broker.NotPaperAccount:
        raise
    except Exception as e:  # noqa: BLE001
        log.error(run_id, job, f"{type(e).__name__}: {e}")
        res["errors"].append(type(e).__name__)
    log.append("runs", {"run_id": run_id, "job": job, "status": "done", "dry_run": dry_run, "errors": res["errors"]})
    return res


def reconcile() -> dict:
    """Open positions only: every Alpaca position must trace to one of our buy orders."""
    poss = broker.positions()
    ours = {o["symbol"] for o in our_buys()}
    unknown = [p["symbol"] for p in poss if p["symbol"] not in ours]
    if unknown:
        log.error("reconcile", "reconcile", f"positions without our buy record: {unknown}")
    return {"positions": len(poss), "unknown": unknown}
