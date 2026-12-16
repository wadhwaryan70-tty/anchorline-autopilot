"""Single list of cron expressions (UTC, December = EST). Cloudflare numbers weekdays from Sunday=1, so use MON-FRI names."""
CRONS = {   # Cloudflare Worker (primary)
    "report": "30 13 * * MON-FRI",
    "inbox_pre_report": "15 13 * * MON-FRI",
    "open": "40 14 * * MON-FRI",
    "am": "0 16 * * MON-FRI",
    "midday": "0 17 * * MON-FRI",
    "pm": "30 18 * * MON-FRI",
    "late": "45 19 * * MON-FRI",
    "exit": "30 20 * * MON-FRI",
    "mark": "30 21 * * MON-FRI",
    "inbox": "5 * * * *",
}
GITHUB_CRONS = {   # GitHub schedule backup, 10 minutes later (harmless: run_id idempotency)
    "report": "40 13 * * MON-FRI",
    "open": "50 14 * * MON-FRI",
    "am": "10 16 * * MON-FRI",
    "midday": "10 17 * * MON-FRI",
    "pm": "40 18 * * MON-FRI",
    "late": "55 19 * * MON-FRI",
    "exit": "40 20 * * MON-FRI",
    "mark": "40 21 * * MON-FRI",
    "inbox": "35 * * * *",
    "linkcheck": "50 12 * * MON-FRI",
}


def job_for(cron: str) -> str:
    for d in (CRONS, GITHUB_CRONS):
        for k, v in d.items():
            if v == cron:
                return "inbox" if k.startswith("inbox") else k
    return "none"
