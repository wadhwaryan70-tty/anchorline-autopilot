"""Deterministic risk gate. The ONLY producer of ApprovedOrder, the only type orders.submit accepts.

Pure functions: all inputs come in through BuyRequest/ExitRequest and GateContext; no I/O here.
Checks run in the documented order; every rejection carries machine-readable reason codes.
"""
from __future__ import annotations
import math
from dataclasses import dataclass, field

_GATE_TOKEN = object()


@dataclass(frozen=True)
class ApprovedOrder:
    symbol: str
    side: str            # "buy" | "sell"
    qty: float
    client_order_id: str
    reason: str
    url: str
    run_id: str
    est_price: float
    event_id: str = ""
    _token: object = field(default=None, repr=False, compare=False)

    def __post_init__(self):
        if self._token is not _GATE_TOKEN:
            raise TypeError("ApprovedOrder can only be created by the risk gate")


@dataclass
class GateContext:
    is_paper: bool
    halt: bool
    market_open: bool
    run_id: str
    run_id_used: bool
    nav: float
    cash: float
    pending_buy_notional: float = 0.0
    exposure: dict = field(default_factory=dict)          # symbol -> market value incl. pending buys
    open_positions: int = 0
    entries_today: int = 0
    event_counts: dict = field(default_factory=dict)       # event_id -> positions already opened today
    sector_counts: dict = field(default_factory=dict)      # sector -> new positions this run
    recent_symbols: set = field(default_factory=set)       # held or exited within 1 trading day
    day_pnl_pct: float = 0.0
    window_pnl_pct: float = 0.0
    no_entry_today: bool = False
    conditions: dict = field(default_factory=dict)
    limits: dict = field(default_factory=dict)             # pilot.yaml risk + sizing merged


@dataclass
class BuyRequest:
    symbol: str
    in_universe: bool
    sector: str
    asset: dict                       # tradable, fractionable, class, status, shortable...
    is_etf: bool
    price: float
    avg_volume: float
    spread_pct: float
    event_id: str
    event_in_run: bool
    url: str
    url_status: int
    content_match: bool
    quote_verbatim: bool
    news_age_h: float
    is_unpriced_filing: bool
    move_since_pub_pct: float         # signed move in the news direction since publication
    confidence: float
    trust_weight: float
    second_source: bool
    reason: str


@dataclass
class GateResult:
    approved: ApprovedOrder | None
    codes: list
    checks: list                      # ordered (check, passed) for the audit log


def cid(run_id: str, symbol: str, side: str) -> str:
    return f"ap-{run_id}-{symbol}-{side}"[:128]


def size_buy(nav: float, price: float, target_pct: float, max_pct: float, existing: float, trust_weight: float, confidence: float) -> int:
    """Whole shares: target % of NAV scaled by trust and confidence, never above max % incl. existing exposure."""
    if price <= 0 or nav <= 0:
        return 0
    scale = max(0.5, min(1.0, trust_weight)) * max(0.75, min(1.0, confidence / 0.8))
    want = nav * target_pct / 100 * scale
    room = nav * max_pct / 100 - existing
    notional = min(want, room)
    return max(0, math.floor(notional / price))


def check_buy(req: BuyRequest, ctx: GateContext) -> GateResult:
    L, C = ctx.limits, ctx.conditions
    checks: list = []
    codes: list = []

    def chk(name: str, ok: bool, code: str):
        checks.append((name, bool(ok)))
        if not ok:
            codes.append(code)
        return ok

    chk("paper_account", ctx.is_paper, "NOT_PAPER")
    chk("halt_absent", not ctx.halt, "HALTED")
    chk("market_open", ctx.market_open, "MARKET_CLOSED")
    chk("run_id_unused", not ctx.run_id_used, "RUN_ID_USED")
    chk("in_universe", req.in_universe, "NOT_IN_UNIVERSE")
    a = req.asset or {}
    chk("long_only_common_stock", a.get("class") == "us_equity" and not req.is_etf, "NOT_COMMON_STOCK")
    chk("tradable", bool(a.get("tradable")) and a.get("status") == "active", "NOT_TRADABLE")
    chk("liquidity_price", req.price >= L["min_price"], "PRICE_TOO_LOW")
    chk("liquidity_volume", req.avg_volume >= L["min_avg_volume"], "VOLUME_TOO_LOW")
    chk("liquidity_spread", 0 <= req.spread_pct <= L["max_spread_pct"], "SPREAD_TOO_WIDE")
    chk("event_in_run", req.event_in_run and bool(req.event_id), "NO_EVENT")
    chk("url_verified", req.url_status == 200 and req.url.startswith("http"), "URL_NOT_200")
    chk("content_match", req.content_match, "URL_CONTENT_MISMATCH")
    chk("quote_verbatim", req.quote_verbatim, "QUOTE_NOT_VERBATIM")
    chk("news_age", req.news_age_h <= L["max_news_age_hours"] or req.is_unpriced_filing, "NEWS_TOO_OLD")
    chk("chase", req.move_since_pub_pct <= L["max_chase_pct"], "ALREADY_MOVED")
    chk("not_paused", not C.get("paused", False), "PAUSED")
    chk("no_entry_day", not ctx.no_entry_today, "NO_ENTRIES_TODAY")
    chk("symbol_blocklist", req.symbol not in set(C.get("symbol_blocklist") or []), "SYMBOL_BLOCKED")
    chk("sector_blocklist", req.sector.lower() not in {s.lower() for s in (C.get("sector_blocklist") or [])}, "SECTOR_BLOCKED")
    chk("min_confidence", req.confidence >= C.get("min_confidence", 0.6), "LOW_CONFIDENCE")
    chk("low_trust_needs_second_source", req.trust_weight >= L["low_trust_threshold"] or req.second_source, "LOW_TRUST_SINGLE_SOURCE")
    chk("max_open_positions", ctx.open_positions < C.get("max_open_positions", 12), "TOO_MANY_POSITIONS")
    chk("max_entries_today", ctx.entries_today < C.get("max_new_entries_per_day", 8), "DAILY_ENTRY_LIMIT")

    existing = ctx.exposure.get(req.symbol, 0.0)
    max_pct = min(C.get("max_position_pct", 8.0), L["max_position_pct"], L["hard_cap_pct"])
    qty = size_buy(ctx.nav, req.price, C.get("target_position_pct", 4.0), max_pct, existing, req.trust_weight, req.confidence)
    notional = qty * req.price
    chk("per_symbol_cap", qty >= 1 and (existing + notional) <= ctx.nav * max_pct / 100 + 1e-6
        and (existing + notional) <= ctx.nav * L["hard_cap_pct"] / 100, "SYMBOL_CAP")
    reserve = ctx.nav * C.get("cash_reserve_pct", 10.0) / 100
    chk("cash", ctx.cash - ctx.pending_buy_notional - notional >= reserve and ctx.cash > 0, "CASH_RESERVE")
    chk("concentration_event", ctx.event_counts.get(req.event_id, 0) < L["max_positions_per_event"], "EVENT_CONCENTRATION")
    chk("concentration_sector", ctx.sector_counts.get(req.sector, 0) < L["max_positions_per_event"], "SECTOR_CONCENTRATION")
    chk("duplicate", req.symbol not in ctx.recent_symbols, "DUPLICATE_RECENT")
    chk("breaker_day", ctx.day_pnl_pct > -L["day_loss_stop_pct"], "DAY_LOSS_BREAKER")
    chk("breaker_window", ctx.window_pnl_pct > -L["window_loss_stop_pct"], "WINDOW_LOSS_BREAKER")

    if codes:
        return GateResult(None, codes, checks)
    order = ApprovedOrder(symbol=req.symbol, side="buy", qty=qty, client_order_id=cid(ctx.run_id, req.symbol, "buy"),
                          reason=req.reason, url=req.url, run_id=ctx.run_id, est_price=req.price,
                          event_id=req.event_id, _token=_GATE_TOKEN)
    return GateResult(order, [], checks)


def check_exit(symbol: str, qty_held: float, qty: float, reason: str, url: str, ctx: GateContext, *, liquidation: bool = False) -> GateResult:
    """Sells: paper, market open, run unused, position held, qty within holding (no shorting).
    HALT blocks exits too, except the drawdown liquidation that creates HALT."""
    checks: list = []
    codes: list = []

    def chk(name, ok, code):
        checks.append((name, bool(ok)))
        if not ok:
            codes.append(code)

    chk("paper_account", ctx.is_paper, "NOT_PAPER")
    chk("halt_absent", liquidation or not ctx.halt, "HALTED")
    chk("market_open", ctx.market_open, "MARKET_CLOSED")
    chk("run_id_unused", not ctx.run_id_used, "RUN_ID_USED")
    chk("held", qty_held > 0, "NOT_HELD")
    chk("no_short", 0 < qty <= qty_held + 1e-9, "WOULD_SHORT")
    if codes:
        return GateResult(None, codes, checks)
    return GateResult(ApprovedOrder(symbol=symbol, side="sell", qty=qty, client_order_id=cid(ctx.run_id, symbol, "sell"),
                                    reason=reason, url=url, run_id=ctx.run_id, est_price=0.0, _token=_GATE_TOKEN), [], checks)
