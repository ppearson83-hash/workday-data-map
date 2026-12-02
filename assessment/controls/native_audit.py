#!/usr/bin/env python3
"""NativeAudit rule type: import Workday's delivered exception audits as findings (TH-002).

One rule for every delivered audit. A pack entry (assessment/packs/native_audits.json) names the health check, the
delivered reports behind it and, where a report can be fetched, the read call. Each report row becomes one finding
(object id, severity, hash of the problem text) with Workday's solution text as its first fix line. The status comes
from the threshold of the same check in backlog/health/checks.json ("0 Critical and at most N Warning rows").

Rows come from one of two read paths, never a write:
- an export folder: <report file>.csv or .json per report (a `tenant_` prefix on the file name is ignored);
- a `call(tool, args) -> {"total", "rows", "next_cursor"}` function, as health/runner.py uses, for the reports that
  have a `live` read call. Only the tools in READ_TOOLS are ever called.

A report that cannot be read gives status `error` with the reason, never red and never green.

usage: native_audit.py packs/native_audits.json <export_dir> [checks.json] > results.json
Stdlib only.
"""
import csv, hashlib, json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHECKS = ROOT / "backlog/health/checks.json"
READ_TOOLS = {"tenant_run_report", "tenant_wql_query"}  # read-only tools; anything else is refused before it is called
SEVERITIES = ("Critical", "Warning", "Information")
MAX_ROWS = 5000
WID = re.compile(r"^[0-9a-f]{32}$")
# The only keys a stored record may hold (see stored()). Everything else in a result is for display in the session.
STORED_KEYS = {"id", "rule_type", "status", "reason", "detail", "metric", "threshold", "counts", "reports", "findings"}
STORED_REPORT_KEYS = {"report", "source", "status", "reason", "rows", "counts", "unmapped"}
STORED_FINDING_KEYS = {"report", "object_id", "severity", "problem_hash", "solution_hash", "source_row"}
FORBIDDEN_KEY = re.compile(r"name|bank|iban|account_number|amount|salary|pay_?rate|tax|descriptor|problem$|solution$|text", re.I)


class Unreadable(Exception):
    """A report's rows could not be read, or cannot be trusted (no severity, unknown severity value)."""


def _h(text):
    return hashlib.sha256(" ".join(str(text).split()).encode()).hexdigest()[:16]


def threshold(check):
    """{"critical_max": 0, "warning_max": N} from a catalogue check's threshold text. Fails if the text has another shape."""
    t = check["threshold"]
    g = re.fullmatch(r"0 Critical and at most (\d+) Warning rows", t["green"])
    a = re.fullmatch(r"0 Critical and more than (\d+) Warning rows", t["amber"])
    if not (g and a and g.group(1) == a.group(1) and t["red"] == "1 or more Critical rows"):
        raise ValueError(f"{check['id']}: threshold text is not the NativeAudit shape: {t}")
    return {"critical_max": 0, "warning_max": int(g.group(1))}


def catalogue(path=None):
    """The NativeAudit checks of the health catalogue, by id."""
    checks = json.loads(pathlib.Path(path or CHECKS).read_text())["checks"]
    return {c["id"]: c for c in checks if c["query"]["type"] == "NativeAudit"}


def _norm(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _pick(row, names):
    """First non-empty value among the column aliases (case, spaces and underscores ignored)."""
    cols = {_norm(k): k for k in row}
    for n in names:
        k = cols.get(_norm(n))
        if k is not None and row[k] not in (None, "", []):
            return row[k]
    return None


def _has(rows, names):
    want = {_norm(n) for n in names}
    return any(_norm(k) in want for r in rows for k in r)


def _object_id(row, columns):
    """A Workday ID is kept as it is. Anything else (a reference id, a display name) is stored only as a hash."""
    for v in (_pick(row, columns["object_id"]), _pick(row, columns["object"])):
        if isinstance(v, list):
            v = v[0] if v else None
        if isinstance(v, dict):
            v = v.get("id") or v.get("descriptor")
        if v not in (None, ""):
            v = str(v).strip()
            return v if WID.match(v) else "sha256:" + _h(v)
    return None


def read_export(export_dir, report):
    """Rows of one report from an export folder, each with its source row ("file:line" or "file#index")."""
    d = pathlib.Path(export_dir)
    for f in sorted(d.glob("*")) if d.is_dir() else []:
        if report["file"] not in (f.stem, f.stem.removeprefix("tenant_")) or f.suffix not in (".csv", ".json"):
            continue
        try:
            if f.suffix == ".csv":
                with open(f, newline="", encoding="utf-8-sig") as fh:
                    reader = csv.DictReader(fh)
                    rows, cols = list(reader), reader.fieldnames
                if not cols:
                    raise Unreadable(f"{f.name} is empty")
                return [(r, f"{f.name}:{i + 2}") for i, r in enumerate(rows)]
            data = json.loads(f.read_text())
            rows = data.get("rows") if isinstance(data, dict) else data
            if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
                raise Unreadable(f"{f.name} has no list of rows")
            return [(r, f"{f.name}#{i + 1}") for i, r in enumerate(rows)]
        except (OSError, UnicodeDecodeError, csv.Error, json.JSONDecodeError) as e:
            raise Unreadable(f"{f.name}: {type(e).__name__}") from e
    raise Unreadable(f"no export file {report['file']}.csv or .json")


def read_live(call, report):
    """Rows of one report through a read tool. Pages until done; refuses any tool that is not a read tool."""
    live = report.get("live")
    if not live:
        raise Unreadable("no live read path for this report: it needs an export")
    if live["tool"] not in READ_TOOLS:
        raise Unreadable(f"{live['tool']} is not a read tool")
    out, args = [], dict(live["args"], limit=200)
    try:
        while True:
            page = call(live["tool"], args)
            out += page["rows"]
            if not page.get("next_cursor"):
                break
            if len(out) >= MAX_ROWS:
                raise Unreadable(f"more than {MAX_ROWS} rows")
            args = dict(live["args"], limit=200, cursor=page["next_cursor"])
    except Unreadable:
        raise
    except Exception as e:  # the reason is the error class: a message could carry tenant text
        raise Unreadable(f"{live['tool']} failed: {type(e).__name__}") from e
    return [(r.get("untrusted_record", r) if isinstance(r, dict) else r, f"{live['tool']}#{i + 1}") for i, r in enumerate(out)]


def _findings(report, rows, columns, severity_map):
    """One finding per row. `fix` (Workday's solution text) is for display only and is never stored."""
    plain = [r for r, _ in rows]
    default = report.get("default_severity")
    if plain and not default and not _has(plain, columns["severity"]):
        raise Unreadable("no severity column")
    skip = report.get("skip_when")
    smap = dict(severity_map, **{k.lower(): v for k, v in report.get("severity_map", {}).items()})
    out, unmapped = [], 0
    for row, src in rows:
        if skip and str(_pick(row, [skip["column"]]) or "").strip().lower() in {v.lower() for v in skip["values"]}:
            continue
        raw = _pick(row, columns["severity"])
        sev = smap.get(str(raw).strip().lower()) if raw is not None else default
        if sev not in SEVERITIES:
            unmapped += 1
            continue
        problem, solution = _pick(row, columns["problem"]), _pick(row, columns["solution"])
        out.append({"report": report["name"], "object_id": _object_id(row, columns), "severity": sev,
                    "problem_hash": _h(problem) if problem is not None else None,
                    "solution_hash": _h(solution) if solution is not None else None,
                    "source_row": src, "fix": [str(solution).strip()] if solution is not None else []})
    if unmapped:
        raise Unreadable(f"{unmapped} rows have a severity that is not Critical, Warning or Information")
    return out


def _count(findings):
    return {s: sum(1 for f in findings if f["severity"] == s) for s in SEVERITIES}


def run_check(entry, check, pack, export_dir=None, call=None, rows=None):
    """Run one pack entry. `rows` ({report file: [row, ...]}) feeds rows directly, e.g. the answer of a run_report call."""
    limit = threshold(check)
    res = {"id": entry["id"], "rule_type": "NativeAudit", "title": check["title"], "threshold": limit,
           "status": "error", "metric": None, "counts": None, "reports": [], "findings": [], "fix": []}
    columns = {k: entry.get("columns", {}).get(k, v) for k, v in pack["columns"].items()}
    failed = []
    for report in entry["reports"]:
        rep = {"report": report["name"], "source": None, "status": "read", "rows": 0}
        try:
            if rows is not None and report["file"] in rows:
                rep["source"], got = "rows", [(r, f"{report['file']}#{i + 1}") for i, r in enumerate(rows[report["file"]])]
            elif export_dir is not None:
                try:
                    rep["source"], got = "export", read_export(export_dir, report)
                except Unreadable:
                    if call is None or not report.get("live"):
                        raise
                    rep["source"], got = report["live"]["tool"], read_live(call, report)
            elif call is not None:
                rep["source"], got = (report.get("live") or {}).get("tool"), read_live(call, report)
            else:
                raise Unreadable("no rows, export folder or read call given")
            found = _findings(report, got, columns, pack["severity_map"])
            rep.update(rows=len(got), counts=_count(found))
            res["findings"] += found
        except Unreadable as e:
            rep.update(status="error", reason=str(e))
            failed.append(f"{report['name']}: {e}")
        res["reports"].append(rep)
    counts = _count(res["findings"])
    if len(failed) < len(entry["reports"]):
        res["counts"], res["metric"] = counts, counts["Critical"] + counts["Warning"]
    if counts["Critical"] > limit["critical_max"]:
        res["status"] = "red"  # a Critical row is red whatever the unread reports hold
    elif failed:
        res["status"] = "error"
    else:
        res["status"] = "amber" if counts["Warning"] > limit["warning_max"] else "green"
    if failed:
        res["reason"], res["detail"] = "; ".join(failed), "ReportUnreadable"
    # Fix lines: Workday's own solution text first (worst severity first, each text once), then the catalogue hint
    seen = []
    for f in sorted(res["findings"], key=lambda f: SEVERITIES.index(f["severity"])):
        for line in f["fix"]:
            if line not in seen:
                seen.append(line)
        f["fix"] = f["fix"] + [check["fix_hint"]]
    res["fix"] = seen + [check["fix_hint"]]
    return res


def run_pack(pack, export_dir=None, call=None, rows=None, checks=None):
    cat = catalogue(checks)
    return {"pack": pack["pack"], "results": [run_check(e, cat[e["id"]], pack, export_dir, call, (rows or {}).get(e["id"]))
                                              for e in pack["checks"]]}


def stored(result):
    """The record that may be kept: report names, row counts by severity, object ids and hashes. No report text.

    Built key by key from an allow list and checked again by check_stored, so a new field cannot leak by accident."""
    rec = {k: result[k] for k in ("id", "rule_type", "status", "metric", "threshold", "counts") if k in result}
    for k in ("reason", "detail"):
        if result.get(k):
            rec[k] = result[k]
    rec["reports"] = [{k: r[k] for k in STORED_REPORT_KEYS if k in r} for r in result["reports"]]
    rec["findings"] = [{k: f[k] for k in STORED_FINDING_KEYS} for f in result["findings"]]
    check_stored(rec)
    return rec


def check_stored(rec):
    """Raise if a stored record holds anything but the allowed keys, or an object id that is not a WID or a hash."""
    def keys(d, allowed, where):
        extra = sorted(k for k in d if k not in allowed or FORBIDDEN_KEY.search(k))
        if extra:
            raise ValueError(f"stored evidence may not hold {where} field(s): {', '.join(extra)}")
    keys(rec, STORED_KEYS, "record")
    for r in rec.get("reports", []):
        keys(r, STORED_REPORT_KEYS, "report")
    for f in rec.get("findings", []):
        keys(f, STORED_FINDING_KEYS, "finding")
        oid = f.get("object_id")
        if oid is not None and not (WID.match(oid) or re.fullmatch(r"sha256:[0-9a-f]{16}", oid)):
            raise ValueError("stored object id must be a Workday ID or a hash")
        for k in ("problem_hash", "solution_hash"):
            if f.get(k) is not None and not re.fullmatch(r"[0-9a-f]{16}", f[k]):
                raise ValueError(f"{k} must be a hash")
    return rec


def health_results(results):
    """Status adapter for the health score (backlog/health/score.py): {check id: {status, detail?}}.

    An unreadable report is `error` with detail ReportUnreadable, which the score counts as not tested, never as red."""
    out = {}
    for r in results["results"] if isinstance(results, dict) else results:
        out[r["id"]] = {"status": r["status"], **({"detail": r["detail"]} if r.get("detail") else {})}
    return out


if __name__ == "__main__":
    res = run_pack(json.load(open(sys.argv[1])), export_dir=sys.argv[2], checks=sys.argv[3] if len(sys.argv) > 3 else None)
    json.dump({"pack": res["pack"], "results": [stored(r) for r in res["results"]]}, sys.stdout, indent=1)
