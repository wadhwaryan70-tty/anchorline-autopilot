"""Single list of cron expressions (UTC, December = EST). Cloudflare numbers weekdays from Sunday=1, so use MON-FRI names."""
CRONS = {"tick": "*/5 * * * MON-FRI"}   # Cloudflare Worker (primary): one trigger, free plan allows 5 per account
SLOTS = {   # UTC HH:MM -> job; mirrored in worker/worker.js (tested)
    "12:50": "linkcheck", "13:15": "inbox", "13:30": "report", "14:40": "open", "16:00": "am", "17:00": "midday",
    "18:30": "pm", "19:45": "late", "20:30": "exit", "21:30": "mark",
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
