#!/usr/bin/env python3
"""Warn the owner 30 days before a date-driven check becomes a finding, with the task that closes it (TH-023).

    python3 health/due_soon.py run <store> [--as-of D] [--run-id R]

For four checks written as after-the-fact findings, list what will breach in the next WINDOW days:
contract or employment end dates (HC-D-022), expiring certifications (HC-D-023), business process steps about to age
past their limit in an inbox (HC-D-021) and delegations about to run longer than 30 days (HC-C-009).

- An item is due when its date falls on or after the as-of day and within WINDOW days: anything already past is a
  finding the check counts, never a warning, so the two never overlap.
- Each check names the Workday business process or task that closes it (`closes`), and every one of them must be a
  business process in data/processes.parquet or an operation in data/apis.parquet (tests/test_health_due_soon.py).
- Output: per check, how many items are due and how many managers they fall to: counts only. Each manager's own list
  (their reports' records, their own delegations, nobody else's) is written at the restricted level through the
  TH-017 evidence writer, one file per manager named by a salted key, with ids re-keyed by the tenant salt.
  Delivering it to the manager's inbox is left to the target system.
- Warnings never touch a result or the score: they are a separate file, <store>/due_soon/<run>.json.
- Field and source names that are the tenant's own come from tenant_settings.json ({{tenant:<key>}}, TH-034); a
  check whose setting is missing is skipped. Rows are read through the same offline replay as the packs.
Stdlib only. Refused inside a repository (tenant data, SEC-003).
"""
import argparse, datetime as dt, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import capture  # noqa: E402
import runner  # noqa: E402
import snapshot  # noqa: E402

WINDOW = 30
NO_MANAGER = "no manager recorded"
# check id -> source, the date fields that make an item due (the earliest in the window counts), or a start field
# plus a limit in days, the field naming the responsible manager, and what closes it (map references).
CHECKS = {
    "HC-D-022": {"source": "allActiveEmployees", "due": ["contractEndDate", "endEmploymentDate"],
                 "manager": "{{tenant:manager_field}}",
                 "closes": ["process:change_job", "process:termination", "op:human_resources_manage_employee_probation_periods_event"],
                 "todo": "Extend or convert the contract with Change Job, or end it with Termination; record a probation outcome."},
    "HC-D-023": {"source": "{{tenant:cert_source}}", "due": ["{{tenant:cert_expiry_field}}"], "manager": "{{tenant:cert_manager_field}}",
                 "closes": ["op:talent_manage_certifications"],
                 "todo": "Book the renewal and record the new certification before it lapses."},
    "HC-D-021": {"source": "{{tenant:bp_step_source}}", "due": ["{{tenant:bp_step_due_field}}"], "manager": "{{tenant:bp_step_manager_field}}",
                 "closes": ["op:integrations_reassign_business_process_step"],
                 "todo": "Act on the step, or reassign it to someone who can, before it ages past the limit."},
    "HC-C-009": {"source": "{{tenant:delegation_source}}", "start": "{{tenant:delegation_start_field}}", "limit_days": 30,
                 "end": "{{tenant:delegation_end_field}}", "manager": "{{tenant:delegation_manager_field}}",
                 "closes": ["op:integrations_put_business_process_delegation"],
                 "todo": "Give the delegation an end date within 30 days of its start, or end it."},
}


def _date(v):
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def due_date(row, spec):
    """The date an item becomes a finding, or None."""
    if "start" in spec:  # a delegation: a finding once it runs longer than limit_days
        start, end = _date(row.get(spec["start"])), _date(row.get(spec["end"]))
        if start is None:
            return None
        limit = start + dt.timedelta(days=spec["limit_days"])
        return limit if end is None or end > limit else None
    ds = [d for d in (_date(row.get(f)) for f in spec["due"]) if d]
    return min(ds) if ds else None


def _manager(row, field):
    v = row.get(field)
    for x in (v if isinstance(v, list) else [v]):
        if isinstance(x, dict) and x.get("id"):
            return str(x["id"])
        if isinstance(x, str) and x:
            return x
    return None


def _rows(call, source, fields):
    out, args = [], {"query": f"SELECT {', '.join(['workdayID'] + fields)} FROM {source}", "limit": 500}
    while True:
        page = call("tenant_wql_query", args)
        if page is None:
            return None
        out += page["rows"]
        if not page.get("next_cursor"):
            return out
        args = dict(args, cursor=page["next_cursor"])


def run_check(spec, call, as_of, settings):
    """{status, due, managers, by_manager: {manager: [ids]}} (by_manager is restricted and never kept in the summary)."""
    try:
        spec = runner.fill_tenant(spec, settings)
    except KeyError as e:
        return {"status": "skipped", "detail": f"needs tenant setting {e.args[0]}"}
    fields = list(dict.fromkeys(spec.get("due", []) + [spec[k] for k in ("start", "end") if k in spec] + [spec["manager"]]))
    try:
        rows = _rows(call, spec["source"], fields)
        if rows is None:  # no manager field in the store: still count, under one group
            rows = _rows(call, spec["source"], [f for f in fields if f != spec["manager"]])
    except capture.BulkUnusable:
        return {"status": "error", "detail": "BulkUnusable"}
    if rows is None:
        return {"status": "skipped", "detail": "not in the store"}
    day0 = dt.date.fromisoformat(as_of)
    last = day0 + dt.timedelta(days=WINDOW)
    by = {}
    for r in rows:
        d = due_date(r, spec)
        if d is not None and day0 <= d <= last and r.get("workdayID"):
            by.setdefault(_manager(r, spec["manager"]) or NO_MANAGER, []).append(r["workdayID"])
    return {"status": "ok", "due": sum(len(v) for v in by.values()), "managers": len(by), "by_manager": by}


def run(store, as_of, run_id, salt=None, call=None):
    """The warnings for one store. Returns counts only; each manager's list goes to the restricted level."""
    import evidence
    call = call or capture.bulk_call(store)
    settings = capture.tenant_settings(store)
    w, out = None, {}
    for cid, spec in CHECKS.items():
        r = run_check(spec, call, as_of, settings)
        by = r.pop("by_manager", {})
        if by:
            w = w or evidence.EvidenceWriter(store, salt)
            lists = []
            for mgr, ids in sorted(by.items()):
                tag = w.hash_key(mgr, "manager")[2:18]  # the manager is named in the restricted folder by a salted key only
                stub = w.person_list(run_id, f"{cid}.due.{tag}", [w.hash_key(x, "worker")[2:] for x in ids], as_of)
                lists.append({"manager_key": tag, **stub})
            r["restricted_lists"] = lists
        r.update(window_days=WINDOW, closes=spec["closes"], todo=spec["todo"])
        out[cid] = r
    return {"run_id": run_id, "as_of": as_of, "warnings": out, "note": "Warnings never change the score."}


def write(doc, store):
    out = os.path.join(os.path.abspath(store), "due_soon")
    if snapshot.in_a_repository(out) or os.path.realpath(out).startswith(os.path.realpath(capture.ROOT) + os.sep):
        raise ValueError("warnings are tenant data: write them to the private store")
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, doc["run_id"] + ".json")
    with open(path, "w") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description="Due-in-30-days warnings (TH-023)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run"); p.add_argument("store"); p.add_argument("--as-of", default=capture.DEFAULT_AS_OF); p.add_argument("--run-id")
    a = ap.parse_args(argv)
    capture._no_network()
    doc = run(a.store, a.as_of, a.run_id or f"due-{a.as_of}")
    print(write(doc, a.store))
    return 0


if __name__ == "__main__":
    sys.exit(main())
