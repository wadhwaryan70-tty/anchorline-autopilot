# Assessment map

| Contract line | Evidence |
|---|---|
| 1 Paper only, runs alone | `src/autopilot/broker.py` (`paper=True`, pinned account); tests `test_no_paper_false_anywhere_in_src`, `test_non_paper_account_exits`; `.github/workflows/autopilot.yml` schedule; `worker/` |
| 2 Grow the $100k inside rules | `src/autopilot/risk/gate.py`; dashboard `/anand/` |
| 3 One news event per position, link opens | gate checks `url_verified`, `content_match`, `quote_verbatim`; `data/trade_evidence.jsonl`; daily `linkcheck` job (`data/linkcheck.jsonl`) |
| 4 Sold within 3 trading days, flat Fri | `jobs.mandatory_exits`; tests `test_friday_flatten_golden`, `test_no_entries_on_friday` |
| 5 <=10% per stock, cash, no margin/short | gate `per_symbol_cap`, `cash`, `check_exit.no_short`; tests in `tests/test_gate.py` |
| 6 Trade count vs evidence | pace panel `/karthik/`; `docs/DESIGN.md` D6, D9 |
| 7 Written reason per trade | `data/orders.jsonl` (reason + url on every row); `/karthik/` every-trade table |
| 8 Own sources, trust learning | `config/sources.yaml`; `src/autopilot/trust.py`; `data/trust_outcomes.jsonl`; `/karthik/` registry |
| 9 Karthik's emails | `src/autopilot/inbox.py`; tests `test_spoofed_sender_changes_nothing`, `test_verified_loosen_is_clamped_and_pause_applies` |
| 10 19:00 IST report | `src/autopilot/report.py`; cron `30 13 * * MON-FRI` |
| 11 Three dashboard views | `/karthik/`, `/family/F01/`..`/family/F14/`, `/anand/` |
| 12 Public repo + URL | https://github.com/wadhwaryan70-tty/anchorline-autopilot , https://wadhwaryan70-tty.github.io/anchorline-autopilot/ |

Alpaca order ids are recorded in `data/orders.jsonl` (`alpaca_order_id`) and `data/fills.jsonl`.
