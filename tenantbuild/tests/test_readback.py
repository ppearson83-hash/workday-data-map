"""TB-015: writes that failed their read-back, joined from fetched runs and the write ledger. Fictional fixtures only."""
import json, os, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from tb import readback as R   # noqa: E402


def run(store, run_id, lines, items):
    d = store / run_id; d.mkdir(parents=True)
    (d / "ledger.jsonl").write_text("".join(json.dumps(l) + "\n" for l in lines))
    (d / "report.json").write_text(json.dumps({"steps": [{"step": "locations", "items": items}]}))


def two_failures(store):
    run(store, "101", [
        {"event": "sending", "operation": "Human_Resources.Put_Location", "key": "TB_LON", "hash": "a" * 64, "recorded_at": "2026-12-01T09:00:00Z"},
        {"event": "verify_failed", "operation": "Human_Resources.Put_Location", "key": "TB_LON", "mismatched": ["name"],
         "hash": "b" * 64, "recorded_at": "2026-12-01T09:00:01Z"},
        {"event": "verified", "operation": "Human_Resources.Put_Location", "key": "TB_SYD", "hash": "c" * 64, "recorded_at": "2026-12-01T09:00:02Z"},
    ], [{"key": "TB_LON", "readback_mismatch": {"name": {"from": "Old name", "to": "TB London"}}}, {"key": "TB_SYD", "verified": True}])
    run(store, "102", [
        {"event": "verify_failed", "operation": "Human_Resources.Submit_Job_Profile", "key": "TB_SWE", "mismatched": ["title"],
         "hash": "d" * 64, "recorded_at": "2026-12-08T10:00:00Z"},
    ], [{"key": "TB_SWE", "readback_mismatch": {"title": {"from": None, "to": "TB Engineer"}}}])


def test_two_failed_writes_show_exactly_two_entries_with_values(tmp_path):
    two_failures(tmp_path)
    e = R.from_runs(str(tmp_path))
    assert [(x["run"], x["key"]) for x in e] == [("101", "TB_LON"), ("102", "TB_SWE")]
    assert e[0]["fields"] == [{"field": "name", "written": "TB London", "read_back": "Old name"}]
    assert "business process" in e[1]["why"]
    md = R.markdown(e)
    assert md.count("\n## ") == 2 and '"TB London"' in md and '"Old name"' in md and "2 writes did not read back" in md


def test_an_empty_store_says_there_are_none(tmp_path):
    assert R.from_runs(str(tmp_path)) == []
    assert "None. Every Tenant Build write in this period read back as written." in R.markdown([])


def test_since_keeps_the_review_week(tmp_path):
    two_failures(tmp_path)
    assert [x["key"] for x in R.from_runs(str(tmp_path), since="2026-12-07")] == ["TB_SWE"]


def test_the_write_ledger_marks_recorded_missing_and_unfetched(tmp_path):
    two_failures(tmp_path)
    recs = [
        {"event_type": "tenant_write.verify_failed", "idempotency_key": f"tb:101:1:{'b' * 16}", "operation": "Human_Resources.Put_Location",
         "subject_refs": ["Location TB_LON"], "outcome": "mismatched: name", "recorded_at": "2026-12-01T09:00:01Z"},
        {"event_type": "tenant_write.verify_failed", "idempotency_key": f"tb:999:2:{'e' * 16}", "operation": "Human_Resources.Put_Location",
         "subject_refs": ["Location TB_AUS"], "outcome": "mismatched: name,timezone", "recorded_at": "2026-12-03T09:00:00Z"},
        {"event_type": "tenant_write.sent", "idempotency_key": f"tb:101:1:{'a' * 16}", "subject_refs": ["Location TB_LON"]},
    ]
    e = R.join_ledger(R.from_runs(str(tmp_path)), recs)
    by = {x["key"]: x for x in e}
    assert by["TB_LON"]["in_write_ledger"] is True and by["TB_SWE"]["in_write_ledger"] is False
    assert by["TB_AUS"]["values_known"] is False and [f["field"] for f in by["TB_AUS"]["fields"]] == ["name", "timezone"]
    md = R.markdown(e)
    assert "missing from the write ledger" in md and "run not fetched" in md and "(not known)" in md


def test_cli_prints_counts_only(tmp_path, capsys):
    two_failures(tmp_path / "runs")
    out = tmp_path / "out"
    assert R.main(["readback", str(tmp_path / "runs"), "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert json.loads(printed) == {"failed_readbacks": 2, "missing_from_write_ledger": 0}
    assert "TB_LON" not in printed and "London" not in printed
    assert json.load(open(out / "readback_failures.json"))["count"] == 2
    assert R.main(["readback"]) == 2 and R.main(["readback", str(tmp_path), "--since"]) == 2


def test_a_key_reused_by_another_object_gets_its_own_step_and_values(tmp_path):
    d = tmp_path / "201"; d.mkdir()
    (d / "ledger.jsonl").write_text(json.dumps({"event": "verify_failed", "operation": "Human_Resources.Submit_Job_Profile", "key": "FIN",
                                                "mismatched": ["title"], "hash": "f" * 64, "recorded_at": "2026-12-08T10:00:00Z"}) + "\n" + "null\n")
    (d / "report.json").write_text(json.dumps({"steps": [
        {"step": "job_families", "items": [{"key": "FIN", "readback_mismatch": {"summary": {"from": "a", "to": "b"}}}]},
        {"step": "job_profiles", "items": [{"key": "FIN", "readback_mismatch": {"title": {"from": "Old", "to": "Finance Lead"}}}]}]}))
    [e] = R.from_runs(str(tmp_path))
    assert e["step"] == "job_profiles" and e["fields"] == [{"field": "title", "written": "Finance Lead", "read_back": "Old"}]
    assert e["values_known"] is True


def test_bad_since_and_bad_ledger_exports_are_refused(tmp_path, capsys):
    two_failures(tmp_path / "runs")
    for bad in ("2026-W49-1", "2026-13-01", "yesterday"):
        assert R.main(["readback", str(tmp_path / "runs"), "--since", bad]) == 2
    led = tmp_path / "l.json"
    led.write_text(json.dumps({"format": "event_log", "rows": []}))
    assert R.main(["readback", str(tmp_path / "runs"), "--ledger", str(led), "--out", str(tmp_path / "o")]) == 2
    led.write_text(json.dumps({"content": [{"type": "text", "text": json.dumps({"returned": 1, "records": [
        {"event_type": "tenant_write.verify_failed", "idempotency_key": f"tb:101:1:{'b' * 16}", "subject_refs": ["Location TB_LON"]}]})}]}))
    assert R.main(["readback", str(tmp_path / "runs"), "--ledger", str(led), "--out", str(tmp_path / "o")]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1]) == {"failed_readbacks": 2, "missing_from_write_ledger": 1}


def test_an_earlier_attempt_is_named_and_pipes_stay_in_their_cell(tmp_path):
    two_failures(tmp_path)
    recs = [{"event_type": "tenant_write.verify_failed", "idempotency_key": f"tb:101:1:{'9' * 16}", "operation": "Human_Resources.Put_Location",
             "subject_refs": ["Location TB_X"], "outcome": "mismatched: name", "recorded_at": "2026-12-01T08:00:00Z"}]
    e = R.join_ledger(R.from_runs(str(tmp_path)), recs, since="2026-11-30")
    assert "from attempt 1" in next(x for x in e if x["key"] == "TB_X")["note"]
    e[0]["fields"] = [{"field": "name", "written": "a|b", "read_back": "c"}]
    assert '"a\\|b"' in R.markdown(e[:1])
