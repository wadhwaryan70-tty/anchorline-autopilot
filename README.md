# Anchorline Autopilot

A news-driven US equity pilot for Anchorline Capital (a fictional family office). It trades an **Alpaca paper account**
($100,000 of simulated money) on its own each US trading day, 14 to 18 Dec 2026.

> **Learning exercise. Not investment advice. Paper trading only. No real money is connected.**

## How it works
- **News in:** Alpaca News API (Benzinga wire, symbols from metadata) and Yahoo Finance RSS per ticker. See `config/sources.yaml`.
- **Judge:** Gemini returns BUY / SKIP / EXIT per symbol, with a reason of at most 40 words, cited item ids and a verbatim quote. It has no tools and no broker access.
- **Code decides everything else:** sizing (4% of NAV target, 8% max, 10% hard cap), exits (planned exit after 1 trading day, -4% stop, +6% take-profit, 3-day legal limit, everything flat at the Fri 18 Dec exit run), the risk gate (`src/autopilot/risk/gate.py`), orders, reconciliation and every number in reports.
- **Risk gate:** the only producer of `ApprovedOrder`, the only type `orders.submit` accepts. Every rejection has reason codes.
- **Learning:** each source carries a Beta(α, β) trust score. Closed trades that beat a cost hurdle and SPY raise it; losses lower it (weight 0.2 to 1.0).
- **Email:** a pre-open report every weekday at 19:00 IST to the investment head only. Condition changes are accepted only from the allowed sender with DKIM/DMARC pass, clamped to `config/limits.yaml`.
- **Dashboard:** static HTML, no JavaScript, on GitHub Pages: `/karthik/`, `/family/F01/` to `/family/F14/`, `/anand/`.
- **Schedule:** a Cloudflare Worker cron (primary) and a GitHub schedule (backup) call one workflow; run ids make duplicate triggers no-ops.

## Run locally
```
uv sync
uv run pytest -q
uv run python -m autopilot status
uv run python -m autopilot open --dry-run
```
`data/HALT` stops all orders; only the owner removes it.
