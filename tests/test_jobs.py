"""Fail-closed, idempotency and Friday flatten with mocked broker."""
import pytest
from autopilot import broker, jobs, log, config


class FakeBroker:
    def __init__(self, positions=None, is_open=True, equity=100000):
        self.pos = positions or []
        self.is_open = is_open
        self.equity = equity

    def install(self, mp):
        mp.setattr(broker, "assert_paper_account", lambda: {"account_number": "PA1"})
        mp.setattr(broker, "account", lambda: {"equity": str(self.equity), "cash": str(self.equity), "last_equity": "100000"})
        mp.setattr(broker, "clock", lambda: {"is_open": self.is_open})
        mp.setattr(broker, "positions", lambda: self.pos)
        mp.setattr(broker, "orders", lambda *a, **k: [])


def pos(sym, plpc=0.0):
    return {"symbol": sym, "qty": "10", "market_value": "2000", "unrealized_plpc": str(plpc), "current_price": "200"}


def seed_buy(sym, day):
    log.append("orders", {"run_id": f"{day}-open", "client_order_id": f"ap-{day}-open-{sym}-buy", "symbol": sym, "side": "buy",
                          "qty": 10, "reason": "r", "url": "https://x", "status": "accepted", "dry_run": False})


def test_llm_down_no_buys_exits_still_go(monkeypatch):
    fb = FakeBroker([pos("AAPL", -0.06)]); fb.install(monkeypatch)
    seed_buy("AAPL", "2026-12-16")
    monkeypatch.setattr(jobs.clock, "today_et", lambda now=None: "2026-12-17")
    monkeypatch.setattr(jobs, "find_and_buy", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("LLM down")))
    sent = []
    monkeypatch.setattr(jobs.orders, "submit", lambda o, dry_run=False: sent.append(o) or {"status": "accepted"})
    r = jobs.trade("open")
    assert r["errors"] and [o.side for o in sent] == ["sell"]


def test_same_run_id_twice_submits_nothing(monkeypatch):
    fb = FakeBroker([pos("AAPL", -0.06)]); fb.install(monkeypatch)
    seed_buy("AAPL", "2026-12-16")
    monkeypatch.setattr(jobs, "find_and_buy", lambda *a, **k: {"buys": []})
    sent = []
    monkeypatch.setattr(jobs.orders, "submit", lambda o, dry_run=False: sent.append(o) or {"status": "accepted"})
    jobs.trade("open"); n = len(sent)
    r = jobs.trade("open")
    assert r.get("skipped") and len(sent) == n


def test_alpaca_prefix_marks_run_used(monkeypatch):
    monkeypatch.setattr(broker, "orders", lambda *a, **k: [{"client_order_id": "ap-2026-12-17-open-AAPL-buy"}])
    assert jobs.alpaca_has_orders("2026-12-17-open")


@pytest.mark.parametrize("entry_day", ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"])
def test_friday_flatten_golden(monkeypatch, entry_day):
    fb = FakeBroker([pos("MSFT", 0.01)]); fb.install(monkeypatch)
    seed_buy("MSFT", entry_day)
    monkeypatch.setattr(jobs.clock, "today_et", lambda now=None: "2026-12-18")
    monkeypatch.setattr(jobs.clock, "run_id", lambda job, now=None: f"2026-12-18-{job}")
    sent = []
    monkeypatch.setattr(jobs.orders, "submit", lambda o, dry_run=False: sent.append(o) or {"status": "accepted"})
    monkeypatch.setattr(jobs, "reconcile", lambda: {})
    jobs.exit_job()
    assert [(o.symbol, o.side) for o in sent] == [("MSFT", "sell")]


def test_no_entries_on_friday(monkeypatch):
    fb = FakeBroker([]); fb.install(monkeypatch)
    monkeypatch.setattr(jobs.clock, "today_et", lambda now=None: "2026-12-18")
    called = []
    monkeypatch.setattr(jobs, "find_and_buy", lambda *a, **k: called.append(1) or {"buys": []})
    jobs.trade("midday")
    assert not called


def test_drawdown_liquidates_and_halts(monkeypatch):
    fb = FakeBroker([pos("AAPL", -0.2)], equity=89000); fb.install(monkeypatch)
    seed_buy("AAPL", "2026-12-16")
    sent = []
    monkeypatch.setattr(jobs.orders, "submit", lambda o, dry_run=False: sent.append(o) or {"status": "accepted"})
    jobs.trade("open")
    assert sent and sent[0].side == "sell" and (config.DATA / "HALT").exists()
