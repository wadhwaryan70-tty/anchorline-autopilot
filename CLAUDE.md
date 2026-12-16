# CLAUDE.md: Anchorline Autopilot

Source of truth: the client brief (assignment) and the build prompt. The brief wins on conflict.

## Hard rules and their tests
| Rule | Test |
|---|---|
| Paper only, `paper=True` hard-coded, account number pinned | tests/test_safety.py::test_no_paper_false_anywhere_in_src, ::test_non_paper_account_exits |
| Orders only via the gate's ApprovedOrder | tests/test_gate.py::test_orders_reject_anything_not_from_gate |
| One pass and one fail test per gate check | tests/test_gate.py::test_each_check_fails |
| Buy needs URL 200, content match, verbatim quote | gate codes URL_NOT_200, URL_CONTENT_MISMATCH, QUOTE_NOT_VERBATIM |
| Sender check (From + mx.google.com DKIM/DMARC) | tests/test_safety.py::test_spoofed_sender_changes_nothing |
| Fail closed: no buys, exits still go | tests/test_jobs.py::test_llm_down_no_buys_exits_still_go |
| One run per slot | tests/test_jobs.py::test_same_run_id_twice_submits_nothing, ::test_alpaca_prefix_marks_run_used |
| Flat by Fri 18 Dec, no Friday entries | tests/test_jobs.py::test_friday_flatten_golden, ::test_no_entries_on_friday |
| Number guard | tests/test_safety.py::test_number_guard |
| Reason + URL on every order | tests/test_gate.py::test_order_row_has_reason_and_url |
| No secrets or sender address in repo or site | tests/test_safety.py::test_repo_and_site_have_no_secrets_or_sender, scripts/secret_scan.py |
| Email only to REPORT_TO | tests/test_safety.py::test_email_refuses_without_report_to |
| Cron weekdays MON-FRI | tests/test_safety.py::test_cron_uses_mon_fri |
| 10% drawdown liquidates + HALT | tests/test_jobs.py::test_drawdown_liquidates_and_halts |

## Halt switch
Create `data/HALT` to stop all orders. Only the owner deletes it.

## Process
- Secrets only in `.env` (mode 600, git-ignored) and GitHub Actions secrets. Never print them.
- Commits use the GitHub noreply address. Run tests and `scripts/secret_scan.py` before every push.
- Outward-facing steps (push, secrets, deploy, email, schedule) need the owner's yes each time.
- Config split: `config/pilot.yaml` (all pilot numbers), `config/limits.yaml` (email ceilings). Do not change either without the owner.

## Layout
`src/autopilot/{news,risk}/`, `trigger.py`, `worker/`, `.github/workflows/autopilot.yml`, `prompts/`, `tests/`, `docs/`, `config/`, `data/` (JSONL logs), `site/` (built dashboard).
