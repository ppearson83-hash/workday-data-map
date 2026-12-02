#!/usr/bin/env python3
"""Report this month's GitHub Actions use for the repository against the budget (AI-031, FIN-025 T5).

Usage: GITHUB_TOKEN=... GITHUB_REPOSITORY=owner/repo python3 .github/scripts/actions_usage.py [--budget MINUTES]

Counts workflow runs created since the first of the month (UTC) and adds up their wall-clock run time
(run_started_at to updated_at), per workflow. This is an estimate: it counts time a run waited in a queue, and
it undercounts runs whose jobs ran in parallel. Summing job times would need one API call per run. Writes a Markdown table to $GITHUB_STEP_SUMMARY when set, and prints a ::warning when the
total passes the budget. Needs only the read access of the workflow's GITHUB_TOKEN (actions: read).
"""
import argparse, datetime as dt, json, os, sys, urllib.request
from collections import defaultdict

API = os.environ.get("GITHUB_API_URL", "https://api.github.com")


def get(path, token):
    req = urllib.request.Request(f"{API}{path}", headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "actions-usage-report"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def parse(ts):
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00")) if ts else None


def runs_since(repo, since, token):
    """One query per day: the runs API returns at most 1,000 runs for one query."""
    day, today = since.date(), dt.datetime.now(dt.timezone.utc).date()
    while day <= today:
        page = 1
        while True:
            data = get(f"/repos/{repo}/actions/runs?per_page=100&page={page}&created={day:%Y-%m-%d}", token)
            runs = data.get("workflow_runs", [])
            yield from runs
            if len(runs) < 100 or page >= 10:
                if page >= 10 and len(runs) == 100:
                    print(f"::warning::{day}: more than 1,000 runs; the count for that day is a floor")
                break
            page += 1
        day += dt.timedelta(days=1)


def summarise(runs):
    by = defaultdict(lambda: {"runs": 0, "minutes": 0.0, "cancelled": 0, "skipped": 0})
    for r in runs:
        w = by[r.get("name") or r.get("path", "?")]
        w["runs"] += 1
        if r.get("conclusion") == "cancelled":
            w["cancelled"] += 1
        if r.get("conclusion") == "skipped":
            w["skipped"] += 1
        start, end = parse(r.get("run_started_at")), parse(r.get("updated_at"))
        if start and end and end > start and r.get("status") == "completed":
            w["minutes"] += (end - start).total_seconds() / 60
    return dict(by)


def render(by, budget, month):
    total_runs = sum(w["runs"] for w in by.values())
    total_min = sum(w["minutes"] for w in by.values())
    lines = [f"## Actions use, {month:%B %Y} (to date)", "",
             f"**about {total_min:,.0f} wall-clock minutes** in {total_runs} runs; budget {budget:,} minutes "
             f"({100 * total_min / max(budget, 1):.0f}%).", "",
             "| Workflow | Runs | Cancelled (superseded) | Wall-clock minutes |", "|---|---:|---:|---:|"]
    for name, w in sorted(by.items(), key=lambda kv: -kv[1]["minutes"]):
        lines.append(f"| {name} | {w['runs']} | {w['cancelled']} | {w['minutes']:,.0f} |")
    lines += ["", "Wall-clock time is an estimate of runner minutes: it includes queue time and counts parallel jobs once. "
              "Budget and what it is for: .github/CI_GATE.md, section 'Speed and the Actions budget'."]
    return "\n".join(lines) + "\n", total_min


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--budget", type=int, default=int(os.environ.get("ACTIONS_BUDGET_MINUTES", "2000")))
    a = ap.parse_args()
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        sys.exit("set GITHUB_TOKEN and GITHUB_REPOSITORY")
    now = dt.datetime.now(dt.timezone.utc)
    month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    md, total = render(summarise(runs_since(repo, month, token)), a.budget, month)
    print(md)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md)
    if total > a.budget:
        print(f"::warning::Actions use this month ({total:,.0f} min) is over the {a.budget:,} minute budget. See .github/CI_GATE.md.")


if __name__ == "__main__":
    main()
