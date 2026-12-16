// Cloudflare Worker cron (primary trigger). Dispatches the GitHub workflow with the job for this cron.
// Cron expressions mirror trigger.py CRONS (Cloudflare: use MON-FRI names, never 1-5).
const JOBS = {
  "30 13 * * MON-FRI": "report",
  "15 13 * * MON-FRI": "inbox",
  "40 14 * * MON-FRI": "open",
  "0 16 * * MON-FRI": "am",
  "0 17 * * MON-FRI": "midday",
  "30 18 * * MON-FRI": "pm",
  "45 19 * * MON-FRI": "late",
  "30 20 * * MON-FRI": "exit",
  "30 21 * * MON-FRI": "mark",
  "5 * * * *": "inbox",
};
export default {
  async scheduled(event, env, ctx) {
    const job = JOBS[event.cron];
    if (!job) return;
    const r = await fetch(`https://api.github.com/repos/${env.GH_REPO}/actions/workflows/autopilot.yml/dispatches`, {
      method: "POST",
      headers: { Authorization: `Bearer ${env.GH_TOKEN}`, Accept: "application/vnd.github+json", "User-Agent": "anchorline-autopilot-worker" },
      body: JSON.stringify({ ref: "main", inputs: { job } }),
    });
    console.log(`cron=${event.cron} job=${job} status=${r.status}`);
  },
};
