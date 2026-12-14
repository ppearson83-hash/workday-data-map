// CI-002: scheduled workflows, started by the Cloudflare Worker's cron instead of GitHub's `schedule` event.
// GitHub has never fired a `schedule` run in this repository (0 schedule-event runs since it was created; Platform
// thread, 2026-12-03), and we do not pay for GitHub. The Worker (free plan) runs every 15 minutes (wrangler.jsonc
// triggers.crons) and calls workflow_dispatch for each workflow whose time fell in the last 15 minutes.
//
// Token: GH_DISPATCH_TOKEN, a Worker secret holding a fine-grained GitHub token with Actions: read and write on this
// one repository and nothing else. Without it the cron logs one line and does nothing. The workflows still keep their
// `schedule:` lines, so if GitHub's scheduler starts working both may run on the same day; each job is idempotent.
// A dispatched run shows event "workflow_dispatch", not "schedule": a job gated on the schedule event needs an
// input (see `inputs` below) or it will not run.

export const REPO = 'ppearson83-hash/workday-data-map';
export const TICK_MINUTES = 15;

// Same times as each workflow's `cron:` line (UTC). dow: 0 = Sunday ... 6 = Saturday, or omitted for daily.
// hourly: true fires at `minute` past every hour (its cron line is 'minute * * * *').
export const JOBS = [
  { workflow: 'leave-accrue.yml', hour: 4, minute: 23 },
  { workflow: 'tenant-daily.yml', hour: 5, minute: 17 },
  { workflow: 'tenant-daily.yml', hourly: true, minute: 47, inputs: { frequency: 'hourly' } }, // TH-031: events sources only
  { workflow: 'evals.yml', hour: 0, minute: 23, inputs: { daily: 'true' } }, // AI-043/AI-044: free-model job, just after the allowance resets (00:00 UTC)
  { workflow: 'e2e.yml', hour: 6, minute: 17 },
  { workflow: 'integration-run.yml', hour: 6, minute: 41, dow: 1 },
  { workflow: 'actions-usage.yml', hour: 7, minute: 23, dow: 1 },
  { workflow: 'kb-drift.yml', hour: 3, minute: 47, dow: 3 },           // AI-015: weekly PSA KB check against Workday's operation directory
  { workflow: 'exit-drill.yml', hour: 4, minute: 53, dow: 2 },         // SEC-015: weekly export and restore on plain Postgres
  { workflow: 'retention-propose.yml', hour: 5, minute: 41, dow: 1 }, // SEC-011: weekly retention proposals for a privacy officer
];

// Jobs whose time is in (tick - TICK_MINUTES, tick], so each fires once a day when every tick arrives.
export function dueJobs(tick, jobs = JOBS) {
  const t = new Date(tick);
  const end = t.getUTCHours() * 60 + t.getUTCMinutes();
  return jobs.filter((j) => {
    if (j.hourly) {
      const at = end - ((((end - j.minute) % 60) + 60) % 60); // the latest :minute at or before this tick
      return at > end - TICK_MINUTES;
    }
    if (j.dow !== undefined && j.dow !== t.getUTCDay()) return false;
    const at = j.hour * 60 + j.minute;
    return at <= end && at > end - TICK_MINUTES;
  });
}

export async function dispatchDue(env, tick, fetchImpl = fetch, jobs = JOBS) {
  const due = dueJobs(tick, jobs);
  if (!due.length) return [];
  if (!env.GH_DISPATCH_TOKEN) {
    console.log(JSON.stringify({ cron: 'skipped', reason: 'GH_DISPATCH_TOKEN not set', due: due.map((j) => j.workflow) }));
    return [];
  }
  const out = [];
  for (const j of due) {
    // One failure (network error, expired token) must not stop the other jobs due in this tick.
    try {
      const res = await fetchImpl(`https://api.github.com/repos/${REPO}/actions/workflows/${j.workflow}/dispatches`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${env.GH_DISPATCH_TOKEN}`,
          Accept: 'application/vnd.github+json',
          'X-GitHub-Api-Version': '2022-11-28',
          'User-Agent': 'workday-data-map-cron',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ ref: 'main', ...(j.inputs ? { inputs: j.inputs } : {}) }),
      });
      out.push({ workflow: j.workflow, status: res.status });
    } catch (e) {
      out.push({ workflow: j.workflow, error: String(e && e.message) });
    }
  }
  const failed = out.some((r) => r.status !== 204);
  (failed ? console.error : console.log)(JSON.stringify({ cron: failed ? 'dispatch_failed' : 'dispatched', runs: out })); // names and status only, never the token
  return out;
}
