"""Order submission. Accepts ONLY ApprovedOrder from the risk gate. Never retries a POST."""
from __future__ import annotations
from .risk.gate import ApprovedOrder, _GATE_TOKEN
from . import log


def submit(order, *, dry_run: bool = False) -> dict:
    if type(order) is not ApprovedOrder or order._token is not _GATE_TOKEN:
        raise TypeError("orders.submit accepts only an ApprovedOrder from the risk gate")
    if not order.reason or not order.url:
        raise ValueError("every order needs a reason and a URL")
    row = {"run_id": order.run_id, "client_order_id": order.client_order_id, "symbol": order.symbol, "side": order.side,
           "qty": order.qty, "est_price": order.est_price, "reason": order.reason, "url": order.url,
           "event_id": order.event_id, "dry_run": dry_run}
    if dry_run:
        log.append("orders", {**row, "status": "dry_run"})
        return row
    from alpaca.trading.requests import MarketOrderRequest
    from alpaca.trading.enums import OrderSide, TimeInForce
    from .broker import trading_client
    req = MarketOrderRequest(symbol=order.symbol, qty=order.qty,
                             side=OrderSide.BUY if order.side == "buy" else OrderSide.SELL,
                             time_in_force=TimeInForce.DAY, client_order_id=order.client_order_id)
    try:
        o = trading_client().submit_order(req)   # single attempt, no retry
        row.update({"status": str(o.status.value if hasattr(o.status, 'value') else o.status), "alpaca_order_id": str(o.id)})
    except Exception as e:  # noqa: BLE001 - log and move on, never retry
        row.update({"status": "submit_error", "error": log.redact(str(e))[:300]})
    log.append("orders", row)
    return row
