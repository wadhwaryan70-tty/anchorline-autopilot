"""One pass and one fail case per gate check; gate-only orders."""
import dataclasses, pytest
from autopilot.risk import gate
from autopilot import orders

LIM = {"min_price": 5, "min_avg_volume": 25000, "max_spread_pct": 3, "max_news_age_hours": 18, "max_chase_pct": 6,
       "max_positions_per_event": 2, "day_loss_stop_pct": 3, "window_loss_stop_pct": 5, "low_trust_threshold": 0.4,
       "max_position_pct": 8, "hard_cap_pct": 10}
COND = {"paused": False, "min_confidence": 0.6, "max_open_positions": 12, "max_new_entries_per_day": 8,
        "max_position_pct": 8, "target_position_pct": 4, "cash_reserve_pct": 10, "symbol_blocklist": [], "sector_blocklist": []}


def ctx(**kw):
    base = dict(is_paper=True, halt=False, market_open=True, run_id="2026-12-16-open", run_id_used=False, nav=100000, cash=100000,
                conditions=dict(COND), limits=dict(LIM))
    base.update(kw)
    return gate.GateContext(**base)


def req(**kw):
    base = dict(symbol="AAPL", in_universe=True, sector="Technology", asset={"class": "us_equity", "tradable": True, "status": "active"},
                is_etf=False, price=200.0, avg_volume=100000, spread_pct=0.5, event_id="AAPL:abc", event_in_run=True,
                url="https://example.com/a", url_status=200, content_match=True, quote_verbatim=True, news_age_h=2,
                is_unpriced_filing=False, move_since_pub_pct=1.0, confidence=0.8, trust_weight=0.8, second_source=False,
                reason="earnings: beat")
    base.update(kw)
    return gate.BuyRequest(**base)


def test_pass_baseline():
    r = gate.check_buy(req(), ctx())
    assert r.approved and r.codes == []
    assert r.approved.qty * 200 <= 100000 * 0.08


FAILS = [
    ("NOT_PAPER", {}, {"is_paper": False}),
    ("HALTED", {}, {"halt": True}),
    ("MARKET_CLOSED", {}, {"market_open": False}),
    ("RUN_ID_USED", {}, {"run_id_used": True}),
    ("NOT_IN_UNIVERSE", {"in_universe": False}, {}),
    ("NOT_COMMON_STOCK", {"is_etf": True}, {}),
    ("NOT_TRADABLE", {"asset": {"class": "us_equity", "tradable": False, "status": "active"}}, {}),
    ("PRICE_TOO_LOW", {"price": 3.0}, {}),
    ("VOLUME_TOO_LOW", {"avg_volume": 10}, {}),
    ("SPREAD_TOO_WIDE", {"spread_pct": 5}, {}),
    ("NO_EVENT", {"event_in_run": False}, {}),
    ("URL_NOT_200", {"url_status": 404}, {}),
    ("URL_CONTENT_MISMATCH", {"content_match": False}, {}),
    ("QUOTE_NOT_VERBATIM", {"quote_verbatim": False}, {}),
    ("NEWS_TOO_OLD", {"news_age_h": 30}, {}),
    ("ALREADY_MOVED", {"move_since_pub_pct": 7}, {}),
    ("PAUSED", {}, {"conditions": {**COND, "paused": True}}),
    ("NO_ENTRIES_TODAY", {}, {"no_entry_today": True}),
    ("SYMBOL_BLOCKED", {}, {"conditions": {**COND, "symbol_blocklist": ["AAPL"]}}),
    ("SECTOR_BLOCKED", {}, {"conditions": {**COND, "sector_blocklist": ["technology"]}}),
    ("LOW_CONFIDENCE", {"confidence": 0.5}, {}),
    ("LOW_TRUST_SINGLE_SOURCE", {"trust_weight": 0.3}, {}),
    ("TOO_MANY_POSITIONS", {}, {"open_positions": 12}),
    ("DAILY_ENTRY_LIMIT", {}, {"entries_today": 8}),
    ("SYMBOL_CAP", {}, {"exposure": {"AAPL": 8000}}),
    ("CASH_RESERVE", {}, {"cash": 12000}),
    ("EVENT_CONCENTRATION", {}, {"event_counts": {"AAPL:abc": 2}}),
    ("SECTOR_CONCENTRATION", {}, {"sector_counts": {"Technology": 2}}),
    ("DUPLICATE_RECENT", {}, {"recent_symbols": {"AAPL"}}),
    ("DAY_LOSS_BREAKER", {}, {"day_pnl_pct": -3.5}),
    ("WINDOW_LOSS_BREAKER", {}, {"window_pnl_pct": -5.5}),
]


@pytest.mark.parametrize("code,rkw,ckw", FAILS, ids=[f[0] for f in FAILS])
def test_each_check_fails(code, rkw, ckw):
    r = gate.check_buy(req(**rkw), ctx(**ckw))
    assert r.approved is None and code in r.codes


def test_cap_never_above_10pct_even_with_huge_confidence():
    r = gate.check_buy(req(confidence=1.0, trust_weight=1.0, price=10.0), ctx(conditions={**COND, "max_position_pct": 50, "target_position_pct": 50}))
    assert r.approved.qty * 10.0 <= 100000 * 0.08


def test_concurrent_buys_cannot_both_pass_cash():
    c = ctx(cash=14000)
    a = gate.check_buy(req(), c)
    assert a.approved
    c.pending_buy_notional += a.approved.qty * 200
    b = gate.check_buy(req(symbol="MSFT", event_id="MSFT:x"), c)
    assert b.approved is None and "CASH_RESERVE" in b.codes


def test_exit_no_short_and_paper():
    assert gate.check_exit("AAPL", 10, 11, "x", "u", ctx()).approved is None
    assert gate.check_exit("AAPL", 10, 10, "x", "u", ctx(is_paper=False)).approved is None
    assert gate.check_exit("AAPL", 10, 10, "x", "u", ctx()).approved.side == "sell"


def test_orders_reject_anything_not_from_gate():
    with pytest.raises(TypeError):
        gate.ApprovedOrder("AAPL", "buy", 1, "c", "r", "u", "run", 1.0)
    with pytest.raises(TypeError):
        orders.submit({"symbol": "AAPL", "side": "buy", "qty": 1})
    ok = gate.check_buy(req(), ctx()).approved
    fake = dataclasses.replace  # replace() re-runs __post_init__ without the token -> must raise
    with pytest.raises(TypeError):
        fake(ok, _token=None)


def test_order_row_has_reason_and_url(isolated_data):
    from autopilot import log
    ok = gate.check_buy(req(), ctx()).approved
    orders.submit(ok, dry_run=True)
    row = log.read_jsonl("orders")[-1]
    assert row["reason"] and row["url"].startswith("http") and row["client_order_id"] == "ap-2026-12-16-open-AAPL-buy"
