#!/usr/bin/env python3
"""NativeAudit rule type: import Workday's delivered exception audits as findings (TH-002).

One rule for every delivered audit. A pack entry (assessment/controls/native_audits.json) names the health check, the
delivered reports behind it and, where a report can be fetched, the read call. A report may name the ASM-006 setup
object its rows are about (`setup_object`, an id of kb/library/assessment/setup_objects.csv); each finding carries it. Each report row becomes one finding
(object id, severity, hash of the problem text) with Workday's solution text as its first fix line. The status comes
from the threshold of the same check in backlog/health/checks.json ("0 Critical and at most N Warning rows").

Rows come from one of two read paths, never a write:
- an export folder: <report file>.csv or .json per report (a `tenant_` prefix on the file name is ignored);
- a `call(tool, args) -> {"total", "rows", "next_cursor"}` function, as health/runner.py uses, for the reports that
  have a `live` read call. Only the tools in READ_TOOLS are ever called.

A report that cannot be read gives status `error` with the reason, never red and never green.

usage: native_audit.py controls/native_audits.json <export_dir> [checks.json] > results.json
Stdlib only.
"""
import csv, hashlib, hmac, json, pathlib, re, secrets, sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHECKS = ROOT / "backlog/health/checks.json"
READ_TOOLS = {"tenant_run_report", "tenant_wql_query"}  # read-only tools; anything else is refused before it is called
SEVERITIES = ("Critical", "Warning", "Information")
MAX_ROWS = 5000
WID = re.compile(r"^[0-9a-f]{32}$")
# The only keys a stored record may hold (see stored()). Everything else in a result is for display in the session.
STORED_KEYS = {"id", "rule_type", "status", "reason", "detail", "metric", "threshold", "counts", "reports", "findings"}
STORED_REPORT_KEYS = {"report", "source", "status", "reason", "rows", "counts", "setup_object"}
STORED_FINDING_KEYS = {"report", "object_id", "severity", "problem_hash", "solution_hash", "source_row", "setup_object"}
SETUP_OBJECTS = ROOT / "kb/library/assessment/setup_objects.csv"
FORBIDDEN_KEY = re.compile(r"name|bank|iban|account_number|amount|salary|pay_?rate|tax|descriptor|problem$|solution$|text", re.I)


class Unreadable(Exception):
    """A report's rows could not be read, or cannot be trusted (no severity, unknown severity value)."""


def _h(text, salt):
    """Keyed hash (as assessment/engine.py): without the run's salt, hashing every likely id or name recovers nothing."""
    return hmac.new(salt.encode(), " ".join(str(text).split()).encode(), hashlib.sha256).hexdigest()[:16]


def _plain(v):
    """A report field as text: a reference {descriptor, id} (or a list of them) counts by its descriptor."""
    if isinstance(v, list):
        v = v[0] if v else None
    if isinstance(v, dict):
        v = v.get("descriptor") or v.get("id")
    return v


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


def _object_id(row, columns, salt):
    """A Workday ID is kept as it is. Anything else (a reference id, a display name) is stored only as a keyed hash."""
    for v in (_pick(row, columns["object_id"]), _pick(row, columns["object"])):
        if isinstance(v, list):
            v = v[0] if v else None
        if isinstance(v, dict):
            v = v.get("id") or v.get("descriptor")
        if v not in (None, ""):
            v = str(v).strip()
            return v if WID.match(v) else "hmac:" + _h(v, salt)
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
    out, total, args = [], None, dict(live["args"], limit=200)
    try:
        while True:
            page = call(live["tool"], args)
            total = page.get("total") if total is None else total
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
    if isinstance(total, int) and not isinstance(total, bool) and total > len(out):
        raise Unreadable(f"read {len(out)} of {total} rows")  # a capped answer is not the whole report
    return [(r.get("untrusted_record", r) if isinstance(r, dict) else r, f"{live['tool']}#{i + 1}") for i, r in enumerate(out)]


def _findings(report, rows, columns, severity_map, salt):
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
        raw = _plain(_pick(row, columns["severity"]))
        sev = smap.get(str(raw).strip().lower()) if raw is not None else default
        if sev not in SEVERITIES:
            unmapped += 1
            continue
        problem, solution = _plain(_pick(row, columns["problem"])), _plain(_pick(row, columns["solution"]))
        out.append({"report": report["name"], "object_id": _object_id(row, columns, salt), "severity": sev,
                    "problem_hash": _h(problem, salt) if problem is not None else None,
                    "solution_hash": _h(solution, salt) if solution is not None else None,
                    "source_row": src, "setup_object": report.get("setup_object"),
                    "fix": [str(solution).strip()] if solution is not None else []})
    if unmapped:
        raise Unreadable(f"{unmapped} rows have a severity that is not Critical, Warning or Information")
    return out


def _count(findings):
    return {s: sum(1 for f in findings if f["severity"] == s) for s in SEVERITIES}


def run_check(entry, check, pack, export_dir=None, call=None, rows=None, salt=None):
    """Run one pack entry. `rows` ({report file: [row, ...]}) feeds rows directly, e.g. the answer of a run_report call.

    `salt` keys the hashes. By default each run gets a new random one, so hashes cannot be reversed or matched
    across runs; pass the same private salt to two runs to compare their findings."""
    salt = salt or secrets.token_hex(16)
    limit = threshold(check)
    res = {"id": entry["id"], "rule_type": "NativeAudit", "title": check["title"], "threshold": limit,
           "status": "error", "metric": None, "counts": None, "reports": [], "findings": [], "fix": []}
    columns = {k: entry.get("columns", {}).get(k, v) for k, v in pack["columns"].items()}
    failed = []
    for report in entry["reports"]:
        rep = {"report": report["name"], "source": None, "status": "read", "rows": 0}
        if report.get("setup_object"):
            rep["setup_object"] = report["setup_object"]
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
            found = _findings(report, got, columns, pack["severity_map"], salt)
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


def run_pack(pack, export_dir=None, call=None, rows=None, checks=None, salt=None):
    cat, salt = catalogue(checks), salt or secrets.token_hex(16)  # one salt for the whole run
    return {"pack": pack["pack"], "results": [run_check(e, cat[e["id"]], pack, export_dir, call, (rows or {}).get(e["id"]), salt)
                                              for e in pack["checks"]]}


def stored(result, report_names=None):
    """The record that may be kept: report names, row counts by severity, object ids and hashes. No report text.

    Built key by key from an allow list and checked again by check_stored, so a new field cannot leak by accident."""
    rec = {k: result[k] for k in ("id", "rule_type", "status", "metric", "threshold", "counts") if k in result}
    for k in ("reason", "detail"):
        if result.get(k):
            rec[k] = result[k]
    rec["reports"] = [{k: r[k] for k in STORED_REPORT_KEYS if k in r} for r in result["reports"]]
    rec["findings"] = [{k: f[k] for k in STORED_FINDING_KEYS} for f in result["findings"]]
    check_stored(rec, report_names)
    return rec


_FILE = r"(?:tenant_)?[a-z_]+\.(?:csv|json)"
SOURCE_ROW = re.compile(rf"{_FILE}[:#]\d+|[a-z_]+#\d+")
# Every message read_export, read_live, _findings and run_check can raise. Free text never gets into a reason.
MESSAGE = re.compile("|".join([
    r"no export file [a-z_]+\.csv or \.json", rf"{_FILE} is empty", rf"{_FILE} has no list of rows", rf"{_FILE}: [A-Za-z]+",
    r"no live read path for this report: it needs an export", r"[a-z_]+ is not a read tool", r"more than \d+ rows",
    r"read \d+ of \d+ rows", r"(?:tenant_run_report|tenant_wql_query) failed: [A-Za-z_]+", r"no severity column",
    r"\d+ rows have a severity that is not Critical, Warning or Information", r"no rows, export folder or read call given"]))
_names = None
_setup = None


def setup_ids():
    """The setup object ids of the ASM-006 setup layer (kb/library/assessment/setup_objects.csv)."""
    global _setup
    if _setup is None:
        with open(SETUP_OBJECTS, newline="", encoding="utf-8") as fh:
            _setup = {r["setup_id"] for r in csv.DictReader(fh)}
    return _setup


def _report_names():
    global _names
    if _names is None:
        pack = json.loads((ROOT / "assessment/controls/native_audits.json").read_text())
        _names = {r["name"] for e in pack["checks"] for r in e["reports"]}
    return _names


def check_stored(rec, report_names=None):
    """Raise if a stored record holds anything but the allowed keys and value shapes.

    Keys come from the allow lists. Values are checked too: report names must be the pack's (report_names, by default
    those of controls/native_audits.json), a reason must be made of the known messages, a source row must be file:line,
    and an object id must be a Workday ID or a keyed hash. So a name cannot ride in under an allowed key."""
    names = set(report_names) if report_names is not None else _report_names()

    def bad(what):
        raise ValueError(f"stored evidence has a {what} that is not an allowed value")

    def keys(d, allowed, where):
        extra = sorted(k for k in d if k not in allowed or FORBIDDEN_KEY.search(k))
        if extra:
            raise ValueError(f"stored evidence may not hold {where} field(s): {', '.join(extra)}")

    def counts(c, what):
        if c is not None and not (isinstance(c, dict) and set(c) == set(SEVERITIES) and all(type(v) is int for v in c.values())):
            bad(what)

    keys(rec, STORED_KEYS, "record")
    if rec.get("status") not in ("green", "amber", "red", "error") or rec.get("detail", "ReportUnreadable") != "ReportUnreadable":
        bad("status or detail")
    counts(rec.get("counts"), "counts")
    if "reason" in rec:
        for part in str(rec["reason"]).split("; "):
            name, _, msg = part.partition(": ")
            if name not in names or not MESSAGE.fullmatch(msg):
                bad("reason")
    for r in rec.get("reports", []):
        keys(r, STORED_REPORT_KEYS, "report")
        if r.get("report") not in names:
            bad("report name")
        if r.get("source") not in (None, "rows", "export") and r.get("source") not in READ_TOOLS:
            bad("source")
        if r.get("status") not in ("read", "error") or type(r.get("rows")) is not int:
            bad("report status or row count")
        if "reason" in r and not MESSAGE.fullmatch(str(r["reason"])):
            bad("report reason")
        counts(r.get("counts"), "report counts")
        if r.get("setup_object") is not None and not (isinstance(r["setup_object"], str) and r["setup_object"] in setup_ids()):
            bad("setup object")
    for f in rec.get("findings", []):
        keys(f, STORED_FINDING_KEYS, "finding")
        if f.get("report") not in names:
            bad("report name")
        if f.get("severity") not in SEVERITIES:
            bad("severity")
        if not SOURCE_ROW.fullmatch(str(f.get("source_row"))):
            bad("source row")
        if f.get("setup_object") is not None and not (isinstance(f["setup_object"], str) and f["setup_object"] in setup_ids()):
            bad("setup object")
        oid = f.get("object_id")
        if oid is not None and not (isinstance(oid, str) and (WID.match(oid) or re.fullmatch(r"hmac:[0-9a-f]{16}", oid))):
            raise ValueError("stored object id must be a Workday ID or a hash")
        for k in ("problem_hash", "solution_hash"):
            if f.get(k) is not None and not re.fullmatch(r"[0-9a-f]{16}", str(f[k])):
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
