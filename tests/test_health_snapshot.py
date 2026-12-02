"""TH-003: the scored snapshot of a capture store, offline. Bulk reads answer plain pack queries; delivered audits
come through the NativeAudit importer; every other check is skipped with a reason; nothing of a row gets out.

The store is built from tests/fixtures/health/snapshot_store.json and tests/fixtures/native_audits (both synthetic).
The last test reads the private capture under /mnt/project-files only when it is there (SEC-003)."""
import glob, gzip, hashlib, json, os, pathlib, shutil, subprocess, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "health"))
import capture  # noqa: E402
import snapshot  # noqa: E402

FX = json.loads((ROOT / "tests/fixtures/health/snapshot_store.json").read_text())
AS_OF = "2026-12-01"
PRIVATE = pathlib.Path(os.environ.get("PRIVATE_PROJECT_FILES", "/mnt/project-files"))
NEW = ["HC-D-014", "HC-D-018", "HC-D-020", "HC-D-024", "HC-D-030", "HC-I-018"]
META = ["run_id", "extracted_at", "as_of", "scoring_version", "catalogue_version", "parameter_set", "packs"]  # /health's


def write_bulk(store, bulk=None, run="1001"):
    """The layout capture/bulk.py writes: parts as gzipped JSON lines and a manifest with their hashes."""
    d = pathlib.Path(store) / "bulk" / run
    d.mkdir(parents=True, exist_ok=True)
    items = []
    for name, spec in (bulk or FX["bulk"]).items():
        parts = []
        for n, fields in enumerate(spec["parts"]):
            rows = [{k: r[k] for k in ["workdayID", *fields] if k in r} for r in spec["rows"]]
            blob = "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows).encode()
            with open(d / f"{name}.{n}.jsonl.gz", "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as f:
                f.write(blob)
            parts.append({"file": f"{name}.{n}.jsonl.gz", "query": f"SELECT workdayID, {', '.join(fields)} FROM {spec['source']}",
                          "total": len(rows), "row_count": len(rows), "sha256": hashlib.sha256(blob).hexdigest()})
        items.append({"name": name, "captured_at": "2026-12-02T07:00:00Z", "kind": "wql_all_fields", "status": "ok", "parts": parts})
    (d / "manifest.json").write_text(json.dumps({"calls": 0, "read_only": "token + GET only", "items": items}))
    return d


def make_store(tmp_path, audits=True):
    store = tmp_path / "store"
    write_bulk(store)
    (store / "capture_list.json").write_text(json.dumps({"checks": FX["capture_list"]}))
    if audits:
        (store / "native_audits").mkdir()
        for f in ("security_exception_audit.csv", "integration_exception_audit.json", "journal_entry_exception_audit.csv"):
            shutil.copy(ROOT / "tests/fixtures/native_audits" / f, store / "native_audits" / f)
    return str(store)


def test_bulk_read_answers_a_plain_select_and_puts_parts_together_by_id(tmp_path):
    call = capture.bulk_call(make_store(tmp_path))
    a = call("tenant_wql_query", {"query": "SELECT workdayID, hireDate, payGroup FROM allActiveEmployees", "limit": 1})
    assert a["total"] == 4 and len(a["rows"]) == 4 and a["next_cursor"] is None  # the whole row set, whatever the limit
    assert a["rows"][0] == {"workdayID": "emp-1", "hireDate": "2020-03-01", "payGroup": {"descriptor": "Zed Person pay group", "id": "pg-1"}}
    assert a["source"] == {"file": "bulk/1001/all_active_employees", "captured_at": "2026-12-02T07:00:00Z", "rows": 4}
    # the text after FROM has to be the bulk read's own, white space aside: same source, same filter, same WHERE
    assert call("tenant_wql_query", {"query": 'SELECT workdayID FROM allIntegrationEvents  WHERE sentOn>="2026-09-02"'})["total"] == 3
    for miss in ('SELECT workdayID FROM allIntegrationEvents WHERE sentOn >= "2026-11-01"', "SELECT workdayID FROM allIntegrationEvents",
                 "SELECT workdayID, nope FROM allActiveEmployees", "SELECT workdayID FROM allActiveEmployees WHERE payGroup is empty",
                 "SELECT COUNT(workdayID) FROM allActiveEmployees", "SELECT workdayID FROM settlementRuns"):
        assert call("tenant_wql_query", {"query": miss}) is None, miss
    assert call("tenant_run_report", {"query": "SELECT workdayID FROM allActiveEmployees"}) is None
    assert call("tenant_wql_query", {"query": "SELECT workdayID FROM allActiveEmployees", "cursor": "c2"}) is None


def test_a_bulk_part_that_cannot_be_trusted_is_an_error_never_a_result(tmp_path):
    store = make_store(tmp_path)
    part = pathlib.Path(store) / "bulk/1001/all_active_employees.2.jsonl.gz"
    with gzip.open(part, "wb") as f:  # rows changed after the manifest was written
        f.write(b'{"workdayID": "emp-1", "payGroup": null}\n')
    with pytest.raises(capture.BulkUnusable):
        capture.bulk_call(store)("tenant_wql_query", {"query": "SELECT workdayID, payGroup FROM allActiveEmployees"})
    res, _ = snapshot.run_packs(store, AS_OF)
    assert res["HC-D-030"]["status"] == "error" and res["HC-D-030"]["detail"] == "BulkUnusable"
    assert res["HC-D-014"]["status"] == "amber"  # the other parts are still good
    # parts that do not hold the same rows, or have no unique id, are not put together
    two = {"source": "allWorkdayAccounts", "parts": [["isImplementer"], ["isIntegrationUser"]], "rows": [{"workdayID": "a", "isImplementer": True, "isIntegrationUser": False}] * 2}
    write_bulk(tmp_path / "dup", {"all_workday_accounts": two})
    with pytest.raises(capture.BulkUnusable):
        capture.bulk_call(str(tmp_path / "dup"))("tenant_wql_query", {"query": "SELECT workdayID, isImplementer, isIntegrationUser FROM allWorkdayAccounts"})


def test_a_recorded_call_wins_over_the_bulk_read_and_a_later_run_wins_over_an_earlier_one(tmp_path):
    store = make_store(tmp_path)
    args = {"query": "SELECT workdayID, payGroup FROM allActiveEmployees", "limit": 200}
    used = []
    assert capture.store_call(store, used=used)("tenant_wql_query", args)["total"] == 4 and used[0]["file"].startswith("bulk/")
    capture.put(store, "tenant_wql_query", args, {"total": 1, "returned": 1, "next_cursor": None, "rows": [{"untrusted_record": {"workdayID": "x"}}]},
                captured_at="2026-12-01T00:00:00Z")
    used = []
    assert capture.store_call(store, used=used)("tenant_wql_query", args)["total"] == 1 and used[0]["file"].startswith("calls/")
    with pytest.raises(capture.NotRecorded):
        capture.store_call(store, bulk=False)("tenant_wql_query", dict(args, limit=1))
    later = dict(FX["bulk"]["all_workday_accounts"], rows=FX["bulk"]["all_workday_accounts"]["rows"][:1])
    write_bulk(store, {"all_workday_accounts": later, "settlement_runs": FX["bulk"]["settlement_runs"]}, run="1002")
    src = capture.bulk_sources(store)
    assert src["all_workday_accounts"]["run"] == "1002" and src["all_active_employees"]["run"] == "1001"
    assert "settlement_runs" not in src  # ok in the manifest but no part: every field needed a prompt, nothing to read


def test_snapshot_gives_every_check_one_result_and_scores_the_whole_catalogue(tmp_path):
    store = make_store(tmp_path)
    doc = snapshot.build(store, AS_OF)
    snap, res = doc["snapshot"], doc["snapshot"]["results"]
    ids = [c["id"] for c in capture.catalogue()]
    assert list(res) == ids and len(ids) == 87
    assert list(snap)[:7] == META and snap["mode"] == "offline" and snap["run_id"] == "offline-" + AS_OF
    assert {i: res[i]["status"] for i in NEW} == FX["expected"]
    assert all(s["file"].startswith("bulk/1001/") for i in NEW for s in res[i]["sources"]) and snap["extracted_at"] == "2026-12-02T07:00:00Z"
    # a pack check with no recording is an error, a check nothing can run is skipped with the reason: never a guess
    assert res["HC-I-001"]["status"] == "error" and res["HC-I-001"]["detail"] == "NotRecorded"
    assert res["HC-C-010"] == {"status": "skipped", "detail": "needs consent: needs a custom report created in the tenant"}
    assert res["HC-C-005"]["detail"] == "raw data captured (all_workday_accounts) but no pack query evaluates it yet"
    assert res["HC-D-025"]["detail"].startswith("raw read of settlement_runs holds no rows")
    assert res["HC-C-003"] == {"status": "skipped", "detail": snapshot.NO_QUERY}
    s, sr = doc["score"], doc["score_runnable"]
    assert s["band"] == "Not scored" and s["score"] is None and 0 < s["coverage"] < 0.6
    assert "HC-C-003" in s["not_tested_cap_by"] and {x["check"] for x in s["not_tested"]} == {i for i in ids if res[i]["status"] in ("error", "skipped")}
    ran = [i for i in ids if "pack" in res[i]]
    assert sr["catalogue_reach"] == {"runnable": len(ran), "total": 87, "top_severity_not_runnable": [i for i in s["not_tested_cap_by"] if i not in ran]}
    assert doc["moved"] is None and doc["trend"] == [{"run_id": snap["run_id"], "extracted_at": snap["extracted_at"], "score": None, "uncapped": None,
                                                      "cap": s["cap"], "coverage": s["coverage"], "band": "Not scored",
                                                      "pillars": {"config": None, "data": None, "integration": None}, "restated": False}]
    assert snapshot.build(store, AS_OF) == doc  # same store, same snapshot


def test_delivered_audits_in_the_store_are_scored_and_win_over_a_stand_in_query(tmp_path):
    store = make_store(tmp_path)
    res = snapshot.build(store, AS_OF)["snapshot"]["results"]
    sec = res["HC-C-025"]
    assert sec["status"] == "red" and sec["rule_type"] == "NativeAudit" and sec["pack"] == "native_audits"
    assert sec["counts"] == {"Critical": 1, "Warning": 6, "Information": 3} and len(sec["findings"]) == 10
    assert sec["sources"] == [{"file": "native_audits/security_exception_audit.csv", "captured_at": None, "rows": 10}]
    # HC-I-019 has a pack stand-in (not recorded here, so an error) and the audit itself: the audit is the result
    assert res["HC-I-019"]["rule_type"] == "NativeAudit" and res["HC-I-019"]["alternate"] == {"pack": "integration", "status": "error", "detail": "NotRecorded"}
    assert res["HC-C-026"]["status"] == "skipped" and "rule_type" not in res["HC-C-026"]  # no export of it in the store
    assert os.path.exists(os.path.join(store, "native_audit_salt"))
    no_audits = snapshot.build(make_store(tmp_path / "b", audits=False), AS_OF)["snapshot"]
    assert no_audits["results"]["HC-C-025"]["status"] == "skipped" and [p["pack"] for p in no_audits["packs"]] == [p["pack"] for p in capture.packs()]


def test_score_command_writes_private_files_offline_and_no_row_text_gets_out(tmp_path):
    store = make_store(tmp_path)
    run = lambda *extra: subprocess.run([sys.executable, str(ROOT / "health/capture.py"), "score", store, "--as-of", AS_OF, "--no-network", *extra],
                                        capture_output=True, text=True)
    r = run()
    assert r.returncode == 0, r.stderr
    paths = json.loads(r.stdout)
    assert paths == {"json": os.path.join(store, "snapshots", f"offline-{AS_OF}.json"), "md": os.path.join(store, "snapshots", f"offline-{AS_OF}.md")}
    first = {k: open(p).read() for k, p in paths.items()}
    assert run().returncode == 0 and {k: open(p).read() for k, p in paths.items()} == first  # deterministic
    doc = json.loads(first["json"])
    assert list(doc) == ["moved", "score", "score_runnable", "snapshot", "trend"] and len(doc["snapshot"]["results"]) == 87
    for text in first.values():  # descriptors, problem and solution text of the synthetic rows never reach the output
        for planted in ("Zed Person", "Synthetic problem", "Sample Group", "Activate pending", "untrusted", "descriptor"):
            assert planted not in text, planted
    for r_ in doc["snapshot"]["results"].values():
        assert set(r_) <= snapshot.RESULT_KEYS
    md = first["md"]
    assert "Not scored" in md and "Private: tenant data" in md and "HC-C-003" in md and "not an audit opinion" in md
    # a snapshot is tenant data: it cannot be written into the repository, and the run id cannot leave the folder
    bad = run("--out-dir", str(ROOT / "health" / "snapshots"))
    assert bad.returncode != 0 and "private store" in bad.stderr and not (ROOT / "health" / "snapshots").exists()
    assert run("--run-id", "../x").returncode != 0
    assert run("--run-id", "0001", "--out-dir", str(tmp_path / "out")).returncode == 0 and (tmp_path / "out" / "0001.md").exists()


def test_snapshots_are_outside_the_publish_allow_list_and_ignored_by_git():
    pub = json.dumps(json.load(open(ROOT / "pipeline" / "publish.json")))
    assert "snapshots" not in pub and "health/snapshot.py" not in pub and "tenant-captures" not in pub
    assert "tenant-captures/" in (ROOT / ".gitignore").read_text()


def test_new_pack_checks_read_no_pay_amount_name_or_identifier():
    for pk in capture.packs():
        for chk in pk["checks"]:
            if chk["id"] in NEW:
                text = json.dumps([chk["population"], chk.get("join")])
                assert not any(w in text for w in ("Amount", "Name", "name", "dateOfBirth", "nationalI", "bank", "Bank")), chk["id"]
                assert capture.parse_select(chk["population"]["args"]["query"].replace("{{as_of-90d}}", "2026-09-02")), chk["id"]


# --- Private capture (skipped when it is not on this machine) -------------------------------------------------------

def test_private_store_gives_a_full_snapshot_with_no_row_text():
    stores = sorted(p for p in glob.glob(str(PRIVATE / "tenant-captures/*/")) if os.path.isdir(os.path.join(p, "calls")))
    if not stores:
        pytest.skip("no private capture store on this machine")
    doc = snapshot.build(stores[-1].rstrip("/"), os.path.basename(stores[-1].rstrip("/")))
    res = doc["snapshot"]["results"]
    assert len(res) == 87 and all(set(r) <= snapshot.RESULT_KEYS for r in res.values())
    assert all(r["status"] != "skipped" or r["detail"] for r in res.values())
    assert doc["score"]["band"] == "Not scored" or isinstance(doc["score"]["score"], int)
    text = json.dumps(doc) + snapshot.markdown(doc)
    assert "descriptor" not in text and "untrusted" not in text
