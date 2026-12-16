# Design notes: Anchorline Autopilot

Learning exercise on an Alpaca **paper** account. Not investment advice.

## Situation on build day (Wed 16 Dec 2026)
Build started 21:20 IST on Wed 16 Dec. Mon 14 and Tue 15 sessions were lost before the system existed.
Remaining: part of Wed, Thu 17 (entries), Fri 18 (exits only). **The 20-completed-trade target is not reachable honestly**;
pace information never lowers the evidence bar (contract 6).

## Decisions
- **D1 Dashboard host:** GitHub Pages (brief) instead of Vercel (operator message). No extra account; opens signed out.
- **D2 Judge model:** `gemini-3.5-flash`, fallback `gemini-3.5-flash-lite`. The 2.5 models are listed but return 404 "no longer available to new users" (checked 16 Dec). `thinkingLevel: low` cut latency from ~170 s to ~37 s.
- **D3 News source:** Alpaca News API (mixed aggregator in Dec 2026, symbols from metadata). Filtered to a publisher allowlist whose links returned HTTP 200 from both a laptop and GitHub's runners (see `config/sources.yaml`). businesswire, globenewswire, marketscreener, finanzen.*, stockhouse and newswire.ca return 403 to automated checks and are excluded rather than worked around.
- **D4 Volume threshold on IEX data:** free data is IEX-only (~2-3% of consolidated volume), so the liquidity floor is 25k IEX shares/day (~1M consolidated). Spread ceiling 3% for the same reason.
- **D5 Holding plan:** exit at the first exit run on trading day 1 (legal limit 3); stop -4%, take-profit +6%; everything flat at the Fri 18 Dec exit run; no entries Friday.
- **D6 Coverage ladder (pace behind, logged):** universe 80 -> 190 tradable large caps; judge 40 symbols per call; judging slots 2 -> 5 (09:40, 11:00, 12:00, 13:30, 14:45 ET). Thresholds unchanged.
- **D7 Yahoo Finance RSS:** returns 200 but yielded 0 usable items on 16 Dec; kept in code, disabled.
- **D8 Bot mailbox:** the operator chose their own school mailbox (needs approval: risk). Mitigation: the code only searches `UNSEEN FROM <allowed sender>`, never reads or marks other mail, and logs ignored mail by hash only.
- **D9 All-SKIP fallback:** defined but OFF. If the judge returns no BUY, the system does not trade; the owner decides any change.
- **D10 Protective stops:** enforced in each run (5 trading runs + exit run) rather than broker-side, because whole-share market orders plus bracket legs complicate idempotent exits.

## Rejected options
- Header spoofing to get past publisher bot protection: rejected; a link that only opens for some clients is not a reliable citation.
- Lowering `min_confidence` or prompt tuning to raise trade count: rejected (owner decision only).

## Pre-mortem: ten ways to score zero or lose trades
| Risk | Mitigation | Status |
|---|---|---|
| Dead news link | URL 200 + content match checked right before each buy; daily link-check job | done |
| Bad key / live account | `paper=True` hard-coded; account number pinned; exits before any call | done |
| Missed cron | GitHub schedule + Cloudflare Worker (pending owner account) + run_id idempotency | partial |
| Provider outage | 4 attempts (5/20/60 s), fallback model, fail closed | done |
| All-SKIP model | logged per run; documented fallback off; coverage ladder | done |
| Secret leak | `.env` 600 + git-ignored; secret scan before every publish (CI step) | done |
| Stale dashboard | rebuilt after every job; STALE banner > 26 h | done |
| Bounced email | REPORT_TO only; send errors logged to report | pending mailbox |
| Window-rule breach | Friday flatten golden tests; no Friday entries; 3-day limit | done |
| Mailbox confusion | only UNSEEN FROM allowed sender; DKIM/DMARC check | done (code) |

## Change log during the window
- 16 Dec 22:27 IST: first live `open` run (0 BUY opinions).
- 16 Dec 22:32 IST: coverage widened (D6). `midday` run: 1 BUY opinion (NUE dividend), rejected by gate (age, spread, link).
- 16 Dec 22:36 IST: link-check job added; newswire.ca removed from allowlist (403 from runners).
