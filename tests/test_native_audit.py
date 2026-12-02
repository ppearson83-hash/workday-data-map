"""NativeAudit rule type (TH-002): Workday's delivered exception audits imported as findings.

Committed fixtures are synthetic (tests/fixtures/native_audits). The two tests at the end read the private capture
under /mnt/project-files only when it is there, and are skipped otherwise: tenant data is never committed (SEC-003).
"""
import collections, copy, csv, glob, hashlib, importlib.util, json, os, pathlib, re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
import sys  # noqa: E402
sys.path.insert(0, str(ROOT / "assessment"))
from controls import native_audit as na  # noqa: E402

PACK = json.loads((ROOT / "assessment/controls/native_audits.json").read_text())
FIX = ROOT / "tests/fixtures/native_audits"
CAT = na.catalogue()
IDS = ["HC-C-025", "HC-C-026", "HC-C-027", "HC-C-028", "HC-C-029", "HC-C-030", "HC-D-013", "HC-D-037", "HC-I-019", "HC-I-020"]
PRIVATE = pathlib.Path(os.environ.get("PRIVATE_PROJECT_FILES", "/mnt/project-files"))


def run(**kw):
    kw.setdefault("export_dir", FIX)
    return {r["id"]: r for r in na.run_pack(PACK, **kw)["results"]}


def entry(cid):
    return next(e for e in PACK["checks"] if e["id"] == cid)


def test_pack_covers_the_ten_native_audit_checks_with_config_only():
    assert [e["id"] for e in PACK["checks"]] == IDS and sorted(CAT) == sorted(IDS)
    for e in PACK["checks"]:
        assert set(e) <= {"id", "reports", "columns", "notes"}  # no thresholds and no logic in the pack
        for r in e["reports"]:
            assert r["name"] and re.fullmatch(r"[a-z_]+", r["file"]) and r["fetch"]
            assert r["fetch"].startswith("live") == ("live" in r)
            assert r.get("live", {"tool": "tenant_wql_query"})["tool"] in na.READ_TOOLS


def test_thresholds_come_from_the_catalogue():
    assert {i: na.threshold(CAT[i])["warning_max"] for i in IDS} == {
        "HC-C-025": 5, "HC-C-026": 3, "HC-C-027": 10, "HC-C-028": 20, "HC-C-029": 20, "HC-C-030": 10,
        "HC-D-013": 5, "HC-D-037": 10, "HC-I-019": 5, "HC-I-020": 3}
    odd = copy.deepcopy(CAT["HC-C-025"])
    odd["threshold"]["green"] = "fewer than 5 rows"
    with pytest.raises(ValueError):
        na.threshold(odd)


def test_security_audit_gives_one_finding_per_row_with_id_severity_and_problem_hash():
    r = run()["HC-C-025"]
    assert r["status"] == "red" and r["counts"] == {"Critical": 1, "Warning": 6, "Information": 3} and r["metric"] == 7
    assert len(r["findings"]) == 10 and r["reports"][0]["rows"] == 10
    first = r["findings"][0]
    assert first["object_id"] == "0" * 31 + "1" and first["severity"] == "Critical"  # a Workday ID is kept
    assert re.fullmatch(r"[0-9a-f]{16}", first["problem_hash"]) and first["source_row"] == "security_exception_audit.csv:2"
    assert all(re.fullmatch(r"hmac:[0-9a-f]{16}", f["object_id"]) for f in r["findings"][1:])  # other ids are hashed
    assert len({f["problem_hash"] for f in r["findings"]}) == 10


def test_workdays_solution_is_the_first_fix_line():
    r = run()["HC-C-025"]
    assert r["fix"][0] == "Activate pending security policy changes."  # the Critical row's solution leads
    assert r["fix"][-1] == CAT["HC-C-025"]["fix_hint"] and len(r["fix"]) == 4  # each solution once, then the hint
    assert r["findings"][1]["fix"] == ["Remove the inactive group from the policy.", CAT["HC-C-025"]["fix_hint"]]


def test_five_delivered_audits_run_through_the_one_rule():
    r = run()
    got = {i: (r[i]["status"], r[i]["counts"]["Critical"], r[i]["counts"]["Warning"], r[i]["counts"]["Information"])
           for i in ("HC-C-025", "HC-C-027", "HC-I-019", "HC-D-013", "HC-D-037")}
    assert got == {"HC-C-025": ("red", 1, 6, 3), "HC-C-027": ("green", 0, 2, 1), "HC-I-019": ("amber", 0, 6, 1),
                   "HC-D-013": ("green", 0, 1, 1), "HC-D-037": ("red", 1, 1, 0)}
    assert r["HC-I-019"]["findings"][0]["object_id"] == f"{1:032x}"  # run_report instance {descriptor, id}: the id
    assert all(x["rule_type"] == "NativeAudit" for x in r.values())


def test_warning_threshold_is_the_boundary(tmp_path):
    rows = [{"Object ID": f"S-{i}", "Severity": "Warning", "Problem": f"p{i}", "Solution": "s"} for i in range(6)]
    at = na.run_check(entry("HC-C-025"), CAT["HC-C-025"], PACK, rows={"security_exception_audit": rows[:5]})
    over = na.run_check(entry("HC-C-025"), CAT["HC-C-025"], PACK, rows={"security_exception_audit": rows})
    none = na.run_check(entry("HC-C-025"), CAT["HC-C-025"], PACK, rows={"security_exception_audit": []})
    assert (at["status"], over["status"], none["status"]) == ("green", "amber", "green")


def test_rows_that_are_not_exceptions_are_skipped_and_default_severity_applies():
    r = run()["HC-C-026"]
    assert r["counts"] == {"Critical": 0, "Warning": 1, "Information": 0} and r["status"] == "green"  # the met row is not a finding
    e, c = entry("HC-C-029"), CAT["HC-C-029"]
    rows = {x["file"]: [] for x in e["reports"]}
    rows["hierarchies_with_duplicates"] = [{"Organization": "Sample Hierarchy"}]  # no severity column: Warning by config
    assert na.run_check(e, c, PACK, rows=rows)["counts"]["Warning"] == 1


def test_hashes_are_keyed_by_a_per_run_salt_and_cannot_be_rebuilt_from_the_raw_value():
    a, b, c = run()["HC-D-037"], run()["HC-D-037"], run(salt="s1")["HC-D-037"]
    plain = lambda v: hashlib.sha256(v.encode()).hexdigest()[:16]
    fa, fb, fc = a["findings"][0], b["findings"][0], c["findings"][0]
    assert fa["object_id"] not in ("sha256:" + plain("SYN-PAY-001"), "hmac:" + plain("SYN-PAY-001"))
    assert fa["problem_hash"] != plain("Synthetic problem: net pay is negative.")
    assert fa["object_id"] != fb["object_id"] and fa["problem_hash"] != fb["problem_hash"]  # a new salt each run
    assert fc == run(salt="s1")["HC-D-037"]["findings"][0]  # the same salt gives the same hashes
    assert a["counts"] == b["counts"] == c["counts"] and a["status"] == c["status"] == "red"  # counts never depend on it
    one = na.run_pack(PACK, export_dir=FIX)["results"]  # one salt per run: the same text hashes alike across checks
    assert len({f["solution_hash"] for r in one for f in r["findings"] if r["id"] == "HC-C-025"}) == 3


def test_a_capped_live_answer_is_error_not_a_pass():
    capped = lambda tool, args: {"total": 500, "rows": [{"workdayID": f"{1:032x}"}], "next_cursor": None}
    r = run(export_dir=None, call=capped)["HC-I-020"]
    assert r["status"] == "error" and "read 1 of 500 rows" in r["reason"] and r["counts"] is None
    na.stored(r)
    whole = lambda tool, args: {"total": 1, "rows": [{"workdayID": f"{1:032x}"}], "next_cursor": None}
    assert run(export_dir=None, call=whole)["HC-I-020"]["status"] == "green"


def test_severity_sent_as_a_reference_is_mapped():
    rows = [{"Object": {"descriptor": "Sample Group", "id": f"{9:032x}"}, "Severity": {"descriptor": s, "id": f"{i:032x}"},
             "Problem": "p", "Solution": {"descriptor": "Do the thing.", "id": f"{7:032x}"}}
            for i, s in enumerate(["Critical", "Warning", "Information"], 1)]
    r = na.run_check(entry("HC-C-025"), CAT["HC-C-025"], PACK, rows={"security_exception_audit": rows})
    assert r["status"] == "red" and r["counts"] == {"Critical": 1, "Warning": 1, "Information": 1}
    assert r["fix"][0] == "Do the thing." and r["findings"][0]["object_id"] == f"{9:032x}"
    listed = [{"Object ID": "S-1", "Severity": [{"descriptor": "Warning"}], "Problem": "p"}]
    assert na.run_check(entry("HC-C-025"), CAT["HC-C-025"], PACK, rows={"security_exception_audit": listed})["counts"]["Warning"] == 1


# --- Criterion 3: stored evidence -------------------------------------------------------------------------------

def _planted():
    """Every cell of a fixture column whose header says name, bank or amount, plus all problem/solution/object text."""
    cells, text = set(), set()
    for f in FIX.glob("*.csv"):
        for row in csv.DictReader(open(f, newline="")):
            for k, v in row.items():
                if re.search(r"name|bank|amount", k, re.I):
                    cells.add(v)
                elif k not in ("Severity", "Object ID", "Classification", "Status"):
                    text.add(v)
    return cells, text


def test_stored_evidence_holds_report_names_counts_ids_and_hashes_only():
    cells, text = _planted()
    assert len(cells) == 10
    for r in run().values():
        rec = na.stored(r)
        blob = json.dumps(rec)
        assert set(rec) <= na.STORED_KEYS
        for f in rec["findings"]:
            assert set(f) == na.STORED_FINDING_KEYS
        for v in cells | text:
            assert v not in blob, (r["id"], v)
        assert not re.search(r"\d+\.\d{2}\b", blob)  # no amount
        assert not re.search(r"(?i)planted|sample (group|journal|pay|process|interface)", blob)
    rec = na.stored(run()["HC-D-037"])
    assert rec["counts"] == {"Critical": 1, "Warning": 1, "Information": 0}
    assert rec["reports"] == [{"report": "Payroll Audit Exceptions", "source": "export", "status": "read", "rows": 2,
                               "counts": rec["counts"]}]


@pytest.mark.parametrize("field,where", [("worker_name", "finding"), ("bank_account_number", "finding"),
                                         ("amount", "finding"), ("problem", "finding"), ("fix", "record"),
                                         ("preparer_name", "report")])
def test_writing_a_name_bank_or_amount_column_fails(field, where):
    rec = na.stored(run()["HC-D-013"])
    target = {"finding": rec["findings"][0], "report": rec["reports"][0], "record": rec}[where]
    target[field] = "x"
    with pytest.raises(ValueError, match=field):
        na.check_stored(rec)


@pytest.mark.parametrize("where,field,value", [
    ("record", "reason", "Planted Person-One"),
    ("record", "reason", "Security Exception Audit: Planted Person-One"),
    ("record", "reason", "Planted Person-One: no severity column"),
    ("record", "reason", "Journal Entry Exception Audit: no severity column; Planted Person-One"),
    ("record", "detail", "Planted Person-One"), ("record", "status", "Planted Person-One"),
    ("report", "reason", "tenant_wql_query failed: Planted Person-One"), ("report", "report", "Planted Person-One"),
    ("report", "source", "Planted Person-One"), ("report", "rows", "Planted Person-One"),
    ("finding", "report", "Planted Person-One"), ("finding", "source_row", "Planted Person-One.csv:2"),
    ("finding", "source_row", "journal_entry_exception_audit.csv:2 Planted"), ("finding", "severity", "Planted"),
    ("finding", "problem_hash", "Planted Person-One"), ("finding", "object_id", "sha256:Planted Person-On"),
])
def test_a_name_written_under_an_allowed_key_fails(where, field, value):
    rec = na.stored(run()["HC-D-013"])
    {"finding": rec["findings"][0], "report": rec["reports"][0], "record": rec}[where][field] = value
    with pytest.raises(ValueError):
        na.check_stored(rec)


def test_every_reason_the_rule_can_give_is_storable(tmp_path):
    (tmp_path / "security_exception_audit.csv").write_text("Policy,Problem\nA,b\n")
    (tmp_path / "integration_exception_audit.json").write_text("{not json")
    (tmp_path / "business_process_exception_audit.json").write_text('{"rows": 3}')
    (tmp_path / "journal_entry_exception_audit.csv").write_text("Object ID,Severity,Problem\nS-1,Severe,x\n")
    (tmp_path / "tenant_payroll_audit_exceptions.csv").write_text("")
    def boom(tool, args):
        raise RuntimeError("x")
    for kw in ({"export_dir": tmp_path}, {"export_dir": None, "call": boom}, {"export_dir": None}):
        for r in run(**kw).values():
            assert r["status"] == "error" and na.stored(r)["reason"] == r["reason"]


def test_an_object_id_that_is_not_a_wid_or_hash_cannot_be_stored():
    rec = na.stored(run()["HC-D-013"])
    rec["findings"][0]["object_id"] = "Planted Person-One"
    with pytest.raises(ValueError):
        na.check_stored(rec)


def test_command_line_prints_stored_records_only(capsys, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["native_audit.py", str(ROOT / "assessment/controls/native_audits.json"), str(FIX)])
    import runpy
    runpy.run_path(str(ROOT / "assessment/controls/native_audit.py"), run_name="__main__")
    out = json.loads(capsys.readouterr().out)
    assert len(out["results"]) == 10
    for rec in out["results"]:
        na.check_stored(rec)


# --- Criterion 4: read only, and unreadable is error --------------------------------------------------------------

def test_a_report_that_cannot_be_read_is_error_with_the_reason_not_red(tmp_path):
    r = run(export_dir=tmp_path)
    for x in r.values():
        assert x["status"] == "error" and x["detail"] == "ReportUnreadable" and "no export file" in x["reason"]
        assert x["counts"] is None and x["metric"] is None and x["findings"] == []
    (tmp_path / "security_exception_audit.csv").write_text("Policy,Problem\nA,b\n")  # no severity column
    (tmp_path / "integration_exception_audit.json").write_text("{not json")
    (tmp_path / "journal_entry_exception_audit.csv").write_text("Object ID,Severity,Problem\nS-1,Severe,x\n")
    (tmp_path / "payroll_audit_exceptions.csv").write_text("")
    r = run(export_dir=tmp_path)
    assert r["HC-C-025"]["status"] == "error" and "no severity column" in r["HC-C-025"]["reason"]
    assert r["HC-I-019"]["status"] == "error" and "JSONDecodeError" in r["HC-I-019"]["reason"]
    assert r["HC-D-013"]["status"] == "error" and "not Critical, Warning or Information" in r["HC-D-013"]["reason"]
    assert r["HC-D-037"]["status"] == "error" and "empty" in r["HC-D-037"]["reason"]
    assert na.stored(r["HC-C-025"])["reason"] == r["HC-C-025"]["reason"]


def test_a_missing_report_of_several_is_error_unless_a_critical_row_was_read():
    e, c = entry("HC-C-028"), CAT["HC-C-028"]
    warn = {"calculated_field_exception_audit": [{"Object ID": "S-1", "Severity": "Warning", "Problem": "p"}]}
    crit = {"calculated_field_exception_audit": [{"Object ID": "S-1", "Severity": "Critical", "Problem": "p"}]}
    a, b = na.run_check(e, c, PACK, rows=warn), na.run_check(e, c, PACK, rows=crit)
    assert a["status"] == "error" and a["counts"]["Warning"] == 1 and "Condition Rule Exception Audit" in a["reason"]
    assert b["status"] == "red" and b["detail"] == "ReportUnreadable"  # red stands, and the gap is still named


def test_live_path_only_calls_read_tools_and_never_writes(tmp_path):
    before = sorted(p.name for p in FIX.iterdir())
    calls = []

    def call(tool, args):
        calls.append((tool, dict(args)))
        if "cursor" not in args:
            return {"total": 3, "rows": [{"workdayID": f"{1:032x}"}, {"workdayID": f"{2:032x}"}], "next_cursor": "c1"}
        return {"total": 3, "rows": [{"workdayID": f"{3:032x}"}], "next_cursor": None}

    r = run(export_dir=None, call=call)
    assert {t for t, _ in calls} == {"tenant_wql_query"} and len(calls) == 4  # two reports, two pages each
    assert all(a["query"].lstrip().upper().startswith("SELECT ") for _, a in calls)
    assert r["HC-I-020"]["status"] == "amber" and r["HC-I-020"]["counts"]["Warning"] == 6
    assert r["HC-I-020"]["reports"][0]["source"] == "tenant_wql_query"
    assert r["HC-C-025"]["status"] == "error" and "needs an export" in r["HC-C-025"]["reason"]  # no live path
    assert sorted(p.name for p in FIX.iterdir()) == before and list(tmp_path.iterdir()) == []

    bad = copy.deepcopy(PACK)
    bad["checks"][-1]["reports"][0]["live"]["tool"] = "tenant_soap_put"
    calls.clear()
    r = na.run_check(bad["checks"][-1], CAT["HC-I-020"], bad, call=lambda t, a: calls.append(t) or {"total": 0, "rows": []})
    assert r["status"] == "error" and "not a read tool" in r["reason"] and "tenant_soap_put" not in calls


def test_a_failing_read_call_is_error_and_keeps_the_message_out():
    def call(tool, args):
        raise RuntimeError("Planted Person-One could not be read")
    r = run(export_dir=None, call=call)["HC-I-020"]
    assert r["status"] == "error" and "RuntimeError" in r["reason"] and "Planted" not in json.dumps(r)


def test_run_report_rows_run_through_a_custom_report_entry():
    """A customer's web-service copy of an audit: only a config entry with a tenant_run_report call."""
    pack = copy.deepcopy(PACK)
    e = next(x for x in pack["checks"] if x["id"] == "HC-I-019")
    e["reports"][0]["live"] = {"tool": "tenant_run_report", "args": {"owner": "example-owner", "report": "Example_Audit_RaaS"}}
    rows = json.loads((FIX / "integration_exception_audit.json").read_text())["rows"]
    seen = []
    r = na.run_check(e, CAT["HC-I-019"], pack, call=lambda t, a: seen.append((t, a["report"])) or {"total": len(rows), "rows": rows})
    assert seen == [("tenant_run_report", "Example_Audit_RaaS")] and r["status"] == "amber" and r["counts"]["Warning"] == 6


def test_module_has_no_write_path():
    src = (ROOT / "assessment/controls/native_audit.py").read_text()
    assert not re.search(r"open\([^)]*['\"][wax]|write_text|write_bytes|\.put\(|\.post\(|urllib|requests|socket|subprocess", src)
    assert na.READ_TOOLS == {"tenant_run_report", "tenant_wql_query"}


# --- Status adapter for the health score ---------------------------------------------------------------------------

def test_health_score_takes_the_statuses_and_counts_error_as_not_tested():
    spec = importlib.util.spec_from_file_location("health_score", ROOT / "backlog/health/score.py")
    hs = importlib.util.module_from_spec(spec); spec.loader.exec_module(hs)
    results = na.health_results(na.run_pack(PACK, export_dir=FIX))
    assert results["HC-C-025"] == {"status": "red"} and results["HC-C-028"] == {"status": "error", "detail": "ReportUnreadable"}
    assert set(x["status"] for x in results.values()) <= {"green", "amber", "red", "error"}
    checks = json.loads((ROOT / "backlog/health/checks.json").read_text())["checks"]
    snap = {"run_id": "r1", "extracted_at": "2026-12-02", "results": {c["id"]: {"status": "green"} for c in checks}}
    snap["results"].update(results)
    s = hs.score(checks, snap)
    not_tested = {x["check"] for x in s["not_tested"]}
    assert {"HC-C-028", "HC-C-029", "HC-C-030", "HC-I-020"} <= not_tested and "HC-C-025" not in not_tested


# --- Private capture (skipped when it is not on this machine) -------------------------------------------------------

def _private_security_export():
    hits = sorted(glob.glob(str(PRIVATE / "tenant-captures/*/native_audits/security_exception_audit.*")))
    return hits[-1] if hits else None


def test_private_security_exception_audit_capture_matches_its_proof_run(tmp_path):
    export, notes = _private_security_export(), PRIVATE / "assessment/tenant-native-audits.md"
    if not export or not notes.exists():
        pytest.skip("no stored Security Exception Audit export under tenant-captures/<date>/native_audits/")
    m = re.search(r"(\d+) domain-policy exceptions \((\d+) Information, (\d+) Warning, (\d+) Critical\)", notes.read_text())
    total, info, warn, crit = map(int, m.groups())
    r = na.run_check(entry("HC-C-025"), CAT["HC-C-025"], PACK, export_dir=pathlib.Path(export).parent)
    # The proof-run note counts the domain-policy tab only; the export holds both tabs. Check the capture's
    # domain-policy tab against the note, then the importer's counts against every row of the export.
    flat = pathlib.Path(export).with_suffix(".csv")
    if flat.exists():
        raw = list(csv.DictReader(open(flat, encoding="utf-8")))
    else:  # the JSON form: {"tabs": [{"tab", "rows": [...]}, ...]}
        raw = [dict(row, tab=t["tab"]) for t in json.loads(pathlib.Path(export).read_text())["tabs"] for row in t["rows"]]
    sev = lambda x: x["Severity"]["descriptor"] if isinstance(x["Severity"], dict) else x["Severity"]
    domain = [x for x in raw if x.get("tab", "Domain Security Policy Exceptions") == "Domain Security Policy Exceptions"]
    assert {k: sum(sev(x) == k for x in domain) for k in ("Critical", "Warning", "Information")} == \
        {"Critical": crit, "Warning": warn, "Information": info} and len(domain) == total
    assert r["counts"] == {k: sum(sev(x) == k for x in raw) for k in ("Critical", "Warning", "Information")}
    assert len(r["findings"]) == len(raw)
    assert r["status"] == "red" if r["counts"]["Critical"] else r["status"] in ("amber", "green")
    assert all(f["object_id"] and f["problem_hash"] and f["severity"] for f in r["findings"])
    na.check_stored(na.stored(r))


def test_private_run_report_capture_runs_through_the_rule():
    """The one stored run_report answer (integration messages, the stand-in for the Integration Exception Audit)."""
    idx = sorted(glob.glob(str(PRIVATE / "tenant-captures/*/call_index.json")))
    if not idx:
        pytest.skip("no private capture on this machine")
    calls = [c for c in json.loads(pathlib.Path(idx[-1]).read_text()) if c["tool"] == "tenant_run_report"]
    if not calls:
        pytest.skip("no run_report call in the capture")
    cap = json.loads((pathlib.Path(idx[-1]).parent / "calls" / (calls[0]["key"] + ".json")).read_text())
    sev = lambda v: (v[0] if isinstance(v, list) and v else v)
    raw = [(lambda v: v.get("descriptor") if isinstance(v, dict) else v)(sev(r.get("Severity"))) for r in cap["rows"]]
    assert all(isinstance(v, str) for v in raw), "a severity in the capture is not text or a reference with a descriptor"
    want = collections.Counter(PACK["severity_map"].get(v.strip().lower()) for v in raw)
    r = na.run_check(entry("HC-I-019"), CAT["HC-I-019"], PACK, rows={"integration_exception_audit": cap["rows"]})
    if None in want:  # a severity the audits do not use (the messages report has Error): unreadable, never dropped
        assert r["status"] == "error" and "not Critical, Warning or Information" in r["reason"]
        return
    assert r["counts"] == {s: want.get(s, 0) for s in na.SEVERITIES} and len(r["findings"]) == len(cap["rows"])
    rec = na.stored(r)
    blob = json.dumps(rec)
    for row in cap["rows"]:
        for k, v in row.items():
            assert k == "Severity" or str(v) not in blob, k  # the field name only: values stay out of test output
