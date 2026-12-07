"""Tenant writes that failed their read-back check (TB-015). Stdlib only, no tenant access.

A Tenant Build apply reads every record back after writing it. When the record that comes back differs from what was
sent, the run's ledger says verify_failed, and since TB-014 the site's write ledger (SEC-025) holds the same record as
tenant_write.verify_failed. Neither ledger keeps values (only keys, hashes and field names), so this tool joins them with
the run's sealed report, which has what was written and what came back, field by field.

  python3 -m tb.readback <runs store> [--since YYYY-MM-DD] [--ledger <records.json>] [--out <dir>]

  <runs store>  fetched runs (tenantbuild/fetch_run.sh <run id> <store>), one folder per tenant-build run id. Private.
  --since       only failures recorded on or after this day (the weekly review passes the Monday a week back).
  --ledger      optional export of write-ledger records (the live tenant_write_records tool with all_people,
                event_type tenant_write.verify_failed, since and limit 200, in the default receipts format, saved as JSON):
                each failure is marked recorded or not in the SEC-025 ledger, and a ledger failure with no fetched run
                is listed too, so nothing that failed goes unseen because its run was never fetched.

Writes readback_failures.md (the weekly review list) and readback_failures.json. Both hold tenant values: keep them in
the private store, never in the repo or on the public site (SEC-003). Prints the count only, which is all the status
page shows.
"""
import datetime, glob, json, os, re, sys

WHY = {
    "Submit_Job_Profile": "Job profiles go through a business process. A draft that was not completed leaves the old "
                          "profile in place, so hires and positions keep using it.",
    "Add_Update_Organization": "Organisation details drive routing, security and reporting: a wrong value sends approvals "
                               "and access to the wrong place.",
    "Put_Location": "Locations drive time zone, address and tax set-up for everyone placed there.",
    "Put_Job_Family": "Job families group profiles for reporting and compensation.",
    "Put_Job_Family_Group": "Job family groups group families for reporting and compensation.",
}
DEFAULT_WHY = "The tenant does not hold what the load file asked for, so anything built on this record starts from a wrong value."


def _day(ts):
    return str(ts or "")[:10]


def _get(d, k):
    return d.get(k) if isinstance(d, dict) else None


def step_operations():
    """{step id: operation} from the package menu, so a run's report item is matched by operation as well as key."""
    try:
        from .runner import catalogue
        return {s["id"]: s.get("operation") for p in catalogue()["packages"] for s in p["steps"]}
    except Exception:
        return {}


def ledger_records(raw):
    """The records of a tenant_write_records export: the tool's receipts output, its records list, or an MCP envelope.
    The event_log format keeps the key in its payload, so it is refused rather than misread."""
    if isinstance(raw, dict) and isinstance(raw.get("content"), list):
        raw = json.loads(next(c["text"] for c in raw["content"] if c.get("type") == "text"))
    if isinstance(raw, dict) and raw.get("format") == "event_log":
        raise ValueError("export the records in the receipts format (the default), not event_log")
    if isinstance(raw, dict):
        raw = raw.get("records")
    if not isinstance(raw, list) or not all(isinstance(r, dict) for r in raw):
        raise ValueError("the ledger export has no list of records")
    return raw


def from_runs(store, since=None):
    """One entry per verify_failed line in a fetched run, with the values from that run's report."""
    out = []
    for led in sorted(glob.glob(os.path.join(store, "*", "ledger.jsonl"))):
        run = os.path.basename(os.path.dirname(led))
        try:
            report = json.load(open(os.path.join(os.path.dirname(led), "report.json")))
        except (OSError, ValueError):
            report = {}
        # Keys are unique per object type, not per run: match on the step's operation as well as the key, and keep
        # every item (a key planned twice keeps its mismatching item).
        ops = step_operations()
        by_key = {}
        steps = report.get("steps", []) if isinstance(report, dict) else []
        for s in steps if isinstance(steps, list) else []:
            for i in (s.get("items") or []) if isinstance(s, dict) else []:
                if isinstance(i, dict):
                    k = (ops.get(s.get("step")), i.get("key"))
                    if k not in by_key or i.get("readback_mismatch"):
                        by_key[k] = (s.get("step"), i)
        for line in open(led, encoding="utf-8"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if not isinstance(r, dict) or r.get("event") != "verify_failed" or (since and _day(r.get("recorded_at")) < since):
                continue
            step, item = by_key.get((r.get("operation"), r.get("key")), (None, {}))
            mism = item.get("readback_mismatch") if isinstance(item.get("readback_mismatch"), dict) else {}
            fields = [{"field": f, "written": _get(mism.get(f), "to"), "read_back": _get(mism.get(f), "from")}
                      for f in (r.get("mismatched") or sorted(mism))]
            op = str(r.get("operation", ""))
            out.append({"run": run, "attempt": None, "recorded_at": r.get("recorded_at"), "operation": op, "step": step,
                        "key": r.get("key"), "hash": r.get("hash"), "fields": fields,
                        "values_known": all(f["field"] in mism for f in fields) and bool(fields), "why": WHY.get(op.split(".")[-1], DEFAULT_WHY), "in_write_ledger": None})
    return out


def join_ledger(entries, records, since=None):
    """Mark each run failure as recorded (or not) in the SEC-025 ledger, and add ledger failures with no fetched run."""
    failed = [r for r in records if r.get("event_type") == "tenant_write.verify_failed"
              and not (since and _day(r.get("recorded_at")) < since)]
    keys = {}
    for r in failed:
        parts = str(r.get("idempotency_key") or "").split(":")
        if len(parts) == 4 and parts[0] == "tb":
            keys[(parts[1], parts[3])] = (parts[2], r)
    seen = set()
    for e in entries:
        k = (e["run"], str(e.get("hash") or "")[:16])
        e["in_write_ledger"] = k in keys
        seen.add(k)
    fetched = {e["run"] for e in entries}
    for (run, h), (attempt, r) in keys.items():
        if (run, h) in seen:
            continue
        refs = r.get("subject_refs") or []
        op = str(r.get("operation", ""))
        entries.append({"run": run, "attempt": attempt, "recorded_at": r.get("recorded_at"), "operation": op, "step": None,
                        "key": refs[0].split(" ", 1)[-1] if refs else None, "hash": None,
                        "fields": [{"field": f, "written": None, "read_back": None}
                                   for f in str(r.get("outcome") or "").replace("mismatched: ", "").split(",") if f],
                        "values_known": False, "why": WHY.get(op.split(".")[-1], DEFAULT_WHY), "in_write_ledger": True,
                        "note": (f"from attempt {attempt} of a run whose fetched result is a later attempt: its values are not kept"
                                 if run in fetched else "run not fetched: fetch it with tenantbuild/fetch_run.sh to see the values")})
    return entries


def markdown(entries, since=None):
    head = f"# Tenant writes that failed their read-back{f' since {since}' if since else ''}\n\n"
    if not entries:
        return head + "None. Every Tenant Build write in this period read back as written.\n"
    lines = [head + f"{len(entries)} write{'s' if len(entries) != 1 else ''} did not read back as written. "
             "Private: holds tenant values (SEC-003).\n\n"]
    for e in sorted(entries, key=lambda x: str(x.get("recorded_at"))):
        ledger = {True: "in the write ledger", False: "**missing from the write ledger**", None: "write ledger not checked"}[e["in_write_ledger"]]
        lines.append(f"## {e['operation'].split('.')[-1]} {e['key']}\n\n"
                     f"- When: {e['recorded_at']} (run {e['run']}{', step ' + e['step'] if e.get('step') else ''}); {ledger}\n"
                     f"- Why it matters: {e['why']}\n")
        if e.get("note"):
            lines.append(f"- {e['note']}\n")
        lines.append("\n| Field | Written | Read back |\n|---|---|---|\n")
        for f in e["fields"]:
            show = (lambda v: "(not known)" if v is None and not e["values_known"] else json.dumps(v, ensure_ascii=False).replace("|", "\\|"))
            lines.append(f"| {f['field']} | {show(f['written'])} | {show(f['read_back'])} |\n")
        lines.append("\n")
    return "".join(lines)


def main(argv):
    if len(argv) < 2 or argv[1].startswith("--"):
        print(__doc__); return 2
    store, args, rest = argv[1], {}, list(argv[2:])
    while rest:
        flag = rest.pop(0)
        if flag not in ("--since", "--ledger", "--out") or not rest:
            print(__doc__); return 2
        args[flag] = rest.pop(0)
    since = args.get("--since")
    if since is not None:
        try:
            ok = bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", since)) and datetime.date.fromisoformat(since)
        except ValueError:
            ok = False
        if not ok:
            print(__doc__); return 2
    entries = from_runs(store, since)
    if "--ledger" in args:
        raw = json.load(open(args["--ledger"]))
        try:
            recs = ledger_records(raw)
        except (ValueError, StopIteration, KeyError) as e:
            print(f"--ledger: {e}"[:200]); return 2
        entries = join_ledger(entries, recs, since)
        # the tool returns at most 200 records: a full page may have left failures out, which would read as missing
        if isinstance(raw, dict) and raw.get("returned", 0) >= 200 or len(recs) >= 200:
            print("--ledger: the export is a full page (200 records); export a shorter period with since, or some "
                  "recorded failures will show as missing")
    out = args.get("--out", store)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "readback_failures.md"), "w", encoding="utf-8") as fh:
        fh.write(markdown(entries, since))
    with open(os.path.join(out, "readback_failures.json"), "w", encoding="utf-8") as fh:
        json.dump({"since": since, "count": len(entries), "failures": entries}, fh, indent=1, ensure_ascii=False)
    missing = sum(1 for e in entries if e["in_write_ledger"] is False)
    print(json.dumps({"failed_readbacks": len(entries), "missing_from_write_ledger": missing}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
