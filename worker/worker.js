// Cloudflare Worker (primary trigger). ONE cron ("*/5 * * * MON-FRI", free plan allows 5 triggers per account).
// Each tick picks the job for this UTC clock time (SLOTS mirrors trigger.py SLOTS) and dispatches the GitHub workflow.
// Duplicate fires are harmless: every job is idempotent on run_id.
const SLOTS = {
  "12:50": "linkcheck",
  "13:15": "inbox", "13:30": "report", "14:40": "open", "16:00": "am", "17:00": "midday",
  "18:30": "pm", "19:45": "late", "20:30": "exit", "21:30": "mark",
};
export default {
  async scheduled(event, env, ctx) {
    const d = new Date(event.scheduledTime);
    const hh = String(d.getUTCHours()).padStart(2, "0"), mm = String(d.getUTCMinutes()).padStart(2, "0");
    const job = SLOTS[`${hh}:${mm}`] || (mm === "05" ? "inbox" : null);
    if (!job) return;
    const r = await fetch(`https://api.github.com/repos/${env.GH_REPO}/actions/workflows/autopilot.yml/dispatches`, {
      method: "POST",
      headers: { Authorization: `Bearer ${env.GH_TOKEN}`, Accept: "application/vnd.github+json", "User-Agent": "anchorline-autopilot-worker" },
      body: JSON.stringify({ ref: "main", inputs: { job } }),
    });
    console.log(`tick=${hh}:${mm}Z job=${job} status=${r.status}`);
  },
};
