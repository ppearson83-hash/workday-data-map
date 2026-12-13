"""Assemble a usage capture (one JSON) from the private store: capture-workflow bulk runs and daily timeline snapshots.

    python -m usage.collect <bulk run dir or snapshot dir> [...] --out <private capture.json> [--headcount N]

    python -m usage.collect <bulk run dirs> --snapshots <store>/daily/snapshots --out <private capture.json>   (USE-006)

Each bulk run has a manifest.json naming its items; an item's source alias comes from the manifest (`source`) or from
the FROM clause of its query. Parts of one item are merged on workdayID. workdayUsageMetrics items get the metricDate of
their filter on every row. Later directories win for the same alias, except event sources, which are unioned on workdayID.
Tenant data: the output must be outside this repository (SEC-003).
"""
from __future__ import annotations

import argparse
import gzip
import sys
import json
import re
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "timeline"))  # tl.blob reads delta snapshots (TH-031)

ROOT = Path(__file__).resolve().parent.parent
EVENTS = {"businessProcessTransactions", "allIntegrationEvents", "allSystemAccountSignons", "WQLRaaSUsage_Daily",
          "countOfAllAgentSessionsByDay", "workdayUsageMetrics", "PCCActivityMonthlyTotalAPICount", "indexedReportRunHistory"}
# Rolling sources re-report the same period in every snapshot: the latest snapshot wins per natural key.
NATURAL_KEYS = {"PCCActivityMonthlyTotalAPICount": ("yearMonth",),
                "WQLRaaSUsage_Daily": ("date", "source", "mode", "status", "environment"),
                "countOfAllAgentSessionsByDay": ("agent", "agentSessionStartDate")}
# Event sources whose rows carry no workdayID: fields every read of them returns (bulk reads have no sessionID).
EVENT_KEYS = {"allSystemAccountSignons": ("sign_OnTime", "systemAccount1", "authenticationType", "requestOriginator", "failedSignOn"),
              "indexedReportRunHistory": ("reportName", "requestedBy", "startDateAndTime", "completedDateAndTime", "executionType")}


def event_key(alias: str, r: dict) -> str:
    if r.get("workdayID"):
        return f"id:{r['workdayID']}|{r.get('metricDate') or ''}"
    fields = EVENT_KEYS.get(alias)
    if fields and any(r.get(k) for k in fields):
        return "nk:" + json.dumps([r.get(k) for k in fields], sort_keys=True, default=str)
    return "row:" + json.dumps(r, sort_keys=True, default=str)


def keyed(alias: str, rs: list[dict]) -> list[tuple[str, dict]]:
    """Key each row; rows with the same key in one read are separate events (two sign-ons in the same second), so each
    gets its occurrence number and the n-th one in one read matches the n-th one in another."""
    seen: dict[str, int] = {}
    out = []
    for r in rs:
        k = event_key(alias, r)
        seen[k] = seen.get(k, 0) + 1
        out.append((k if k.startswith("id:") else f"{k}#{seen[k]}", r))
    return out


def stamp(d: Path) -> str:
    man = json.loads((d / "manifest.json").read_text())
    return man.get("captured_at") or max((i.get("captured_at") or "" for i in man.get("items", [])), default="")


def prev_month_end(ts: str) -> str | None:
    import datetime as dt
    try:
        return (dt.date.fromisoformat(ts[:10]).replace(day=1) - dt.timedelta(days=1)).isoformat()
    except (TypeError, ValueError):
        return None


# daily snapshot names (timeline/requests/daily.json) -> source alias
SNAPSHOT_NAMES = {"functional_areas": "allFunctionalAreas", "all_business_process_types": "allBusinessProcessTypes",
                  "bp_events": "businessProcessTransactions", "integration_events": "allIntegrationEvents", "sign_ons": "allSystemAccountSignons",
                  "api_activity_monthly": "PCCActivityMonthlyTotalAPICount", "api_activity_top10_names": "APIActivityReport_Top10APINames",
                  "api_activity_top10_requests": "APIActivityReportTop10APIRequests", "usage_metrics": "workdayUsageMetrics",
                  "adoption_items_history": "allAdoptionItemsHistorical", "adoption_items": "allAdoptionItems", "wql_raas_usage": "WQLRaaSUsage_Daily",
                  "agent_sessions_by_day": "countOfAllAgentSessionsByDay", "agent_definitions": "allAgentDefinitions",
                  "agent_registrations": "allAgentRegistrations", "all_active_employees": "allActiveEmployees"}


WANTED = set(SNAPSHOT_NAMES.values()) | EVENTS | {"allAppUsageMetricsForDataSource", "tenantSetup", "indexedReportRunHistory"}


def _alias(item: dict) -> str | None:
    if item.get("source"):
        return item["source"]
    for p in item.get("parts") or []:
        m = re.search(r"\bFROM\s+(\w+)", p.get("query") or "")
        if m:
            return m.group(1)
    m = re.search(r"\bFROM\s+(\w+)", item.get("query") or "")
    return m.group(1) if m else SNAPSHOT_NAMES.get(item.get("name"))


def read_dir(d: Path) -> dict[str, list[dict]]:
    man = json.loads((d / "manifest.json").read_text())
    out: dict[str, dict] = {}
    for it in man.get("items", []):
        if it.get("status") != "ok":
            continue
        alias = SNAPSHOT_NAMES.get(it["name"]) if "file" in it else _alias(it)
        if alias not in WANTED:  # skip big sources this module does not read (journal lines, workers)
            continue
        files = [p["file"] for p in it.get("parts", [])] or ([it["file"]] if it.get("file") else [])
        metric_date = None
        m = re.search(r'metricDate\s*=\s*"([^"]+)"', (it.get("parts") or [{}])[0].get("query") or "")
        if m:
            metric_date = m.group(1)
        elif it.get("name") == "usage_metrics" and "file" in it:
            # daily snapshots read usage metrics for the previous month end (timeline/requests/daily.json) and do not echo it
            metric_date = it.get("metricDate") or prev_month_end(man.get("captured_at") or "")
        merged = out.setdefault(alias, {})
        for f in files:
            if not (d / f).exists() and it.get("delta"):  # a timeline snapshot stored as a delta (TH-031)
                import tl
                lines = [x for x in tl.blob(d, it).split(b"\n") if x]
            else:
                lines = gzip.open(d / f)
            for n, line in enumerate(lines):
                r = json.loads(line)
                if metric_date:
                    r["metricDate"] = metric_date
                key = (r.get("workdayID") or f"{f}:{n}") + (metric_date or "")
                merged.setdefault(key, {}).update(r)
    return {a: list(v.values()) for a, v in out.items()}


def collect(dirs: list[Path]) -> dict:
    cap: dict = {"synthetic": False}
    stamps = []
    # Oldest capture first, so later values win by capture time, not by argument order.
    for d in sorted(dirs, key=stamp):
        stamps.append(stamp(d))
        for alias, rs in read_dir(d).items():
            if alias in NATURAL_KEYS:
                key = lambda r: json.dumps([r.get(k) for k in NATURAL_KEYS[alias]], sort_keys=True)
                merged = {key(r): r for r in (cap.get(alias) or {}).get("rows", [])}
                merged.update({key(r): r for r in rs})
                cap[alias] = {"rows": list(merged.values())}
            elif alias in EVENTS:
                # Union on the event's key. Snapshots overlap by design (26-hour windows), and a bulk capture may hold the
                # same event with more fields: keep every field seen, and later values win (an event's status moves on).
                merged = dict(keyed(alias, (cap.get(alias) or {}).get("rows", [])))
                for k, r in keyed(alias, rs):
                    merged[k] = {**merged[k], **r} if k in merged else r
                cap[alias] = {"rows": list(merged.values())}
            else:
                cap[alias] = {"rows": rs}
    cap["captured_at"] = max(stamps) if stamps else None
    return cap


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("dirs", nargs="*", type=Path)
    ap.add_argument("--snapshots", type=Path, help="the daily snapshot folder (<store>/daily/snapshots): every snapshot in it is read; all folders merge oldest capture first")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--headcount", type=int)
    a = ap.parse_args(argv)
    out = a.out.resolve()
    if out.is_relative_to(ROOT):
        raise SystemExit("refusing to write a tenant capture inside the repository (SEC-003)")
    dirs = list(a.dirs)
    if a.snapshots:
        dirs += [p for p in a.snapshots.iterdir() if (p / "manifest.json").exists() and not p.name.endswith(".part")]
    if not dirs:
        raise SystemExit("nothing to read: give bulk run or snapshot folders, or --snapshots")
    cap = collect(dirs)
    if a.headcount:
        cap["headcount"] = a.headcount
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(cap))
    print(json.dumps({"out": str(out), "sources": sorted(k for k in cap if isinstance(cap[k], dict))}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
