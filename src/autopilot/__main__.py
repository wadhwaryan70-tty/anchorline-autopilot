"""CLI: python -m autopilot <status|open|midday|exit|mark|report|inbox|site> [--dry-run]"""
from __future__ import annotations
import json, sys
from . import config


def main() -> int:
    config.load_env()
    args = sys.argv[1:]
    if not args:
        print(__doc__); return 2
    job, dry = args[0], "--dry-run" in args
    from . import broker, jobs, ledger, report, inbox, site
    if job == "status":
        broker.assert_paper_account()
        a = jobs.account_state()
        c = broker.clock()
        print(json.dumps({"paper_account": "verified", "nav": a["nav"], "cash": a["cash"], "market_open": c["is_open"],
                          "next_open": c["next_open"], "positions": len(broker.positions()),
                          "conditions": {k: v for k, v in config.conditions().items()}}, indent=2, default=str))
    elif job in ("open", "am", "midday", "pm", "late"):
        print(json.dumps(jobs.trade(job, dry_run=dry), indent=2, default=str))
    elif job == "exit":
        print(json.dumps(jobs.exit_job(dry_run=dry), indent=2, default=str))
    elif job == "mark":
        print(json.dumps(ledger.mark(dry_run=dry), indent=2, default=str))
        site.build()
    elif job == "report":
        r = report.send_report(dry_run=dry)
        print(r.pop("preview", "") or json.dumps(r, indent=2))
    elif job == "inbox":
        print(json.dumps(inbox.run(dry_run=dry), indent=2, default=str))
    elif job == "linkcheck":
        from . import linkcheck
        print(json.dumps(linkcheck.run(), indent=2))
    elif job == "site":
        print(len(site.build()), "pages")
    else:
        print(__doc__); return 2
    if job in ("open", "am", "midday", "pm", "late", "exit"):
        try:   # keep the dashboard fresh after every trading run
            ledger.poll_fills(); ledger.snapshot(f"{job}-snapshot")
        except Exception as e:  # noqa: BLE001
            print("snapshot failed:", type(e).__name__)
    if job != "site":
        try:
            site.build()
        except Exception as e:  # noqa: BLE001
            print("site build failed:", type(e).__name__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
