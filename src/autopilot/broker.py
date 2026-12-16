"""Paper-only Alpaca access. TradingClient is always constructed with paper=True (hard-coded).

GETs go through httpx with Connection: close and explicit timeouts, retried; order POSTs are never retried.
"""
from __future__ import annotations
import hmac, os, sys, time
import httpx

PAPER_TRADING_URL = "https://paper-api.alpaca.markets"
DATA_URL = "https://data.alpaca.markets"


class NotPaperAccount(SystemExit):
    pass


def _keys() -> tuple[str, str]:
    k, s = os.environ.get("ALPACA_API_KEY_ID", ""), os.environ.get("ALPACA_API_SECRET_KEY", "")
    if not k or not s:
        raise NotPaperAccount("Alpaca paper keys missing")
    return k, s


def _headers() -> dict:
    k, s = _keys()
    return {"APCA-API-KEY-ID": k, "APCA-API-SECRET-KEY": s, "Connection": "close"}


def get(url: str, params: dict | None = None, tries: int = 3) -> dict | list:
    """Idempotent GET with retries. Never used for orders."""
    last = None
    for i in range(tries):
        try:
            r = httpx.get(url, params=params, headers=_headers(), timeout=httpx.Timeout(20.0, connect=10.0))
            if r.status_code == 429 or r.status_code >= 500:
                raise httpx.HTTPStatusError(f"{r.status_code}", request=r.request, response=r)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError,) as e:
            last = e
            time.sleep([2, 5, 10][i])
    raise RuntimeError(f"GET failed after {tries} tries: {url.split('?')[0]}: {type(last).__name__}")


def trading_client():
    from alpaca.trading.client import TradingClient
    k, s = _keys()
    return TradingClient(k, s, paper=True)


def account() -> dict:
    return get(f"{PAPER_TRADING_URL}/v2/account")


def assert_paper_account() -> dict:
    """Exit before anything else if the keys are not the pinned paper account."""
    acct = account()
    pinned = os.environ.get("ALPACA_ACCOUNT_NUMBER", "")
    number = str(acct.get("account_number", ""))
    ok = bool(pinned) and hmac.compare_digest(number, pinned) and number.startswith("PA")
    if not ok:
        raise NotPaperAccount("Account is not the pinned paper account")
    return acct


def clock() -> dict:
    return get(f"{PAPER_TRADING_URL}/v2/clock")


def positions() -> list[dict]:
    return get(f"{PAPER_TRADING_URL}/v2/positions")


def orders(status: str = "all", after: str | None = None, limit: int = 500) -> list[dict]:
    p = {"status": status, "limit": limit, "direction": "asc", "nested": "false"}
    if after:
        p["after"] = after
    return get(f"{PAPER_TRADING_URL}/v2/orders", p)


def order_by_client_id(cid: str) -> dict | None:
    try:
        return get(f"{PAPER_TRADING_URL}/v2/orders:by_client_order_id", {"client_order_id": cid}, tries=2)
    except RuntimeError:
        return None


def asset(symbol: str) -> dict:
    return get(f"{PAPER_TRADING_URL}/v2/assets/{symbol}")


def latest_quotes(symbols: list[str]) -> dict:
    if not symbols:
        return {}
    return get(f"{DATA_URL}/v2/stocks/quotes/latest", {"symbols": ",".join(symbols), "feed": "iex"}).get("quotes", {})


def latest_trades(symbols: list[str]) -> dict:
    if not symbols:
        return {}
    return get(f"{DATA_URL}/v2/stocks/trades/latest", {"symbols": ",".join(symbols), "feed": "iex"}).get("trades", {})


def daily_bars(symbols: list[str], start: str) -> dict:
    if not symbols:
        return {}
    out: dict = {}
    params = {"symbols": ",".join(symbols), "timeframe": "1Day", "start": start, "feed": "iex", "limit": 10000, "adjustment": "raw"}
    while True:
        d = get(f"{DATA_URL}/v2/stocks/bars", params)
        for s, bars in (d.get("bars") or {}).items():
            out.setdefault(s, []).extend(bars)
        if not d.get("next_page_token"):
            return out
        params["page_token"] = d["next_page_token"]


def bars_since(symbols: list[str], start_iso: str, timeframe: str = "15Min") -> dict:
    if not symbols:
        return {}
    out: dict = {}
    params = {"symbols": ",".join(symbols), "timeframe": timeframe, "start": start_iso, "feed": "iex", "limit": 10000}
    while True:
        d = get(f"{DATA_URL}/v2/stocks/bars", params)
        for s, bars in (d.get("bars") or {}).items():
            out.setdefault(s, []).extend(bars)
        if not d.get("next_page_token"):
            return out
        params["page_token"] = d["next_page_token"]


def news(symbols: list[str], start_iso: str, limit: int = 50) -> list[dict]:
    out, params = [], {"symbols": ",".join(symbols), "start": start_iso, "limit": limit, "include_content": "false", "sort": "desc"}
    for _ in range(10):
        d = get(f"{DATA_URL}/v1beta1/news", params)
        out.extend(d.get("news", []))
        if not d.get("next_page_token"):
            break
        params["page_token"] = d["next_page_token"]
    return out
