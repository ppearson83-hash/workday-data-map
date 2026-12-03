"""TH-003: the scored snapshot of a capture store, offline. Bulk reads answer plain pack queries; delivered audits
come through the NativeAudit importer; every other check is skipped with a reason; nothing of a row gets out.

The store is built from tests/fixtures/health/snapshot_store.json and tests/fixtures/native_audits (both synthetic).
The last test reads the private capture under /mnt/project-files only when it is there (SEC-003)."""
import glob, gzip, re, hashlib, json, os, pathlib, shutil, subprocess, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "health"))
sys.path.insert(0, str(ROOT / "capture"))
import capture  # noqa: E402
import snapshot  # noqa: E402
import capture_list  # noqa: E402

FX = json.loads((ROOT / "tests/fixtures/health/snapshot_store.json").read_text())
AS_OF = "2026-12-01"
PRIVATE = pathlib.Path(os.environ.get("PRIVATE_PROJECT_FILES", "/mnt/project-files"))
NEW = ["HC-D-014", "HC-D-018", "HC-D-020", "HC-D-024", "HC-D-030", "HC-I-018"]
META = ["run_id", "extracted_at", "as_of", "scoring_version", "catalogue_version", "parameter_set", "packs"]  # /health's
EMP = "SELECT workdayID FROM allActiveEmployees"


def write_bulk(store, bulk=None, run="1001", captured_at="2026-12-02T07:00:00Z"):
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
        items.append({"name": name, "captured_at": captured_at, "kind": "wql_all_fields", "status": "ok", "parts": parts})
    (d / "manifest.json").write_text(json.dumps({"calls": 0, "read_only": "token + GET only", "items": items}))
    return d


def invent_settings(store):
    """Invented values for every {{tenant:<key>}} the packs use (TH-034): a real store has the tenant's own."""
    keys = {k for pk in capture.packs() for c in pk["checks"] for k in capture.runner.tenant_keys(c)}
    os.makedirs(store, exist_ok=True)
    with open(os.path.join(store, capture.SETTINGS_FILE), "w") as f:
        json.dump({"settings": {k: "inv-" + k.replace("_", "-") for k in sorted(keys)}}, f)


def make_store(tmp_path, audits=True):
    store = tmp_path / "store"
    write_bulk(store)
    invent_settings(str(store))
    (store / "capture_list.json").write_text(json.dumps({"checks": FX["capture_list"]}))
    if audits:
        (store / "native_audits").mkdir()
        for f in ("security_exception_audit.csv", "integration_exception_audit.json", "journal_entry_exception_audit.csv"):
            shutil.copy(ROOT / "tests/fixtures/native_audits" / f, store / "native_audits" / f)
    return str(store)


def ids(ans):
    return [r["workdayID"] for r in ans["rows"]]


def test_bulk_read_answers_a_plain_select_and_puts_parts_together_by_id(tmp_path):
    call = capture.bulk_call(make_store(tmp_path))
    a = call("tenant_wql_query", {"query": "SELECT workdayID, hireDate, payGroup FROM allActiveEmployees"})
    assert a["total"] == 4 and len(a["rows"]) == 4 and a["next_cursor"] is None
    assert a["rows"][0] == {"workdayID": "emp-1", "hireDate": "2020-03-01", "payGroup": {"descriptor": "Zed Person pay group", "id": "pg-1"}}
    assert a["source"] == {"file": "bulk/1001/all_active_employees", "captured_at": "2026-12-02T07:00:00Z", "rows": 4}
    # limit and cursor page the answer as the live tool does; total is always the whole count
    p1 = call("tenant_wql_query", {"query": EMP, "limit": 3})
    assert p1["total"] == 4 and ids(p1) == ["emp-1", "emp-2", "emp-3"] and p1["next_cursor"] == "bulk:3"
    p2 = call("tenant_wql_query", {"query": EMP, "limit": 3, "cursor": p1["next_cursor"]})
    assert ids(p2) == ["emp-4"] and p2["next_cursor"] is None and p2["total"] == 4
    assert call("tenant_wql_query", {"query": EMP, "cursor": "someone-else's"}) is None
    # the text after FROM has to be the bulk read's own: same source, same filter, same WHERE. White space counts
    # for nothing outside quotes and for everything inside them
    assert call("tenant_wql_query", {"query": 'SELECT workdayID FROM allIntegrationEvents  WHERE sentOn>="2026-09-02"'})["total"] == 3
    for miss in ('SELECT workdayID FROM allIntegrationEvents WHERE sentOn >= "2026-11-01"', "SELECT workdayID FROM allIntegrationEvents",
                 'SELECT workdayID FROM allIntegrationEvents WHERE sentOn >= "2026-09-02 "', "SELECT workdayID, nope FROM allActiveEmployees",
                 "SELECT COUNT(workdayID) FROM allActiveEmployees", "SELECT workdayID FROM settlementRuns",
                 "SELECT workdayID FROM allActiveEmployees GROUP BY workdayID", "SELECT workdayID FROM all Active Employees"):
        assert call("tenant_wql_query", {"query": miss}) is None, miss
    assert call("tenant_run_report", {"query": EMP}) is None


def test_bulk_read_evaluates_a_small_where_and_refuses_what_it_cannot_read_for_certain(tmp_path):
    call = capture.bulk_call(make_store(tmp_path))
    q = lambda where, **kw: call("tenant_wql_query", dict({"query": f"{EMP} WHERE {where}"}, **kw))
    assert ids(q("payGroup is empty")) == [] and q("payGroup is not empty")["total"] == 4
    assert ids(q('workAddress_Country = "United States of America" AND hasFormI_9 = false AND hireDate < "2026-11-28"')) == ["emp-2"]
    assert ids(q('workAddress_Country = "United  States of America"')) == []  # white space inside quotes is kept
    assert ids(q("payRangePenetration < 0 OR payRangePenetration > 1")) == ["emp-4"]
    assert ids(q("payRangePenetration >= 0.5 AND payRangePenetration <= 0.9")) == ["emp-1", "emp-3"]
    assert ids(q("hasFormI_9 != true", limit=2)) == ["emp-2", "emp-3"] and q("hasFormI_9 != true", limit=2)["total"] == 3
    assert q("gender is empty OR compensationGrade is empty")["rows"] == []  # only what was selected comes back
    assert ids(call("tenant_wql_query", {"query": "SELECT workdayID FROM allWorkdayAccounts WHERE isIntegrationUser = true"})) == ["acc-isu"]
    # anything beyond the small WHERE, or a field the bulk read does not hold, is not answered at all
    for miss in ("payGroup is empty AND hasFormI_9 = false OR hireDate < \"2026-01-01\"", "payGroup in ('pg-1')", "(payGroup is empty)",
                 "nope is empty", "hireDate < {{as_of}}", "hasFormI_9 = maybe", "payGroup is empty AND"):
        assert q(miss) is None, miss
    # a test whose WQL reading is not certain on these values is an error, never a guess
    for bad in ('gender = "g-a"', 'hireDate < "2026"', "hasFormI_9 > false", "hireDate > 5", 'payRangePenetration = true'):
        with pytest.raises(capture.BulkUnusable):
            q(bad)
    # a bulk read that had its own WHERE answers that WHERE only
    assert call("tenant_wql_query", {"query": 'SELECT workdayID FROM allIntegrationEvents WHERE sentOn >= "2026-09-02" AND ranAsSystemUser is empty'}) is None


def test_a_bulk_part_that_cannot_be_trusted_is_an_error_never_a_result(tmp_path):
    store = make_store(tmp_path)
    part = pathlib.Path(store) / "bulk/1001/all_active_employees.2.jsonl.gz"
    with gzip.open(part, "wb") as f:  # rows changed after the manifest was written
        f.write(b'{"workdayID": "emp-1", "payGroup": null}\n')
    with pytest.raises(capture.BulkUnusable):
        capture.bulk_call(store)("tenant_wql_query", {"query": "SELECT workdayID, payGroup FROM allActiveEmployees"})
    res, _ = snapshot.run_packs(store, AS_OF)
    assert res["HC-D-030"]["status"] == "error" and res["HC-D-030"]["detail"] == "BulkUnusable"
    assert res["HC-D-014"]["status"] == "red"  # the other parts are still good
    # the capture list does not call a check captured when its replay errored
    rows = {c["id"]: c for c in capture_list.build(store, AS_OF)["checks"]}
    assert rows["HC-D-030"]["status"] != "captured" and rows["HC-D-014"]["status"] == "captured"
    assert rows["HC-D-014"]["files"] == ["bulk/1001/all_active_employees", "bulk/1001/all_active_employees"]
    # parts that do not hold the same rows, or have no unique id, are not put together
    two = {"source": "allWorkdayAccounts", "parts": [["isImplementer"], ["isIntegrationUser"]], "rows": [{"workdayID": "a", "isImplementer": True, "isIntegrationUser": False}] * 2}
    write_bulk(tmp_path / "dup", {"all_workday_accounts": two})
    with pytest.raises(capture.BulkUnusable):
        capture.bulk_call(str(tmp_path / "dup"))("tenant_wql_query", {"query": "SELECT workdayID, isImplementer, isIntegrationUser FROM allWorkdayAccounts"})


def test_a_recorded_call_wins_over_the_bulk_read_and_the_newest_read_wins_among_bulk_reads(tmp_path):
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
    acc = "SELECT workdayID FROM allWorkdayAccounts"
    one = dict(FX["bulk"]["all_workday_accounts"], rows=FX["bulk"]["all_workday_accounts"]["rows"][:1])
    # an earlier read in a later-named run folder does not replace the newer one; a newer read in an earlier-named folder does
    write_bulk(store, {"all_workday_accounts": one, "settlement_runs": FX["bulk"]["settlement_runs"]}, run="1002", captured_at="2026-12-01T00:00:00Z")
    assert capture.bulk_sources(store)["all_workday_accounts"]["run"] == "1001"
    assert capture.bulk_call(store)("tenant_wql_query", {"query": acc})["total"] == 2
    write_bulk(store, {"all_workday_accounts": one}, run="0999", captured_at="2026-12-03T00:00:00Z")
    src = capture.bulk_sources(store)
    assert src["all_workday_accounts"]["run"] == "0999" and src["all_active_employees"]["run"] == "1001"
    assert capture.bulk_call(store)("tenant_wql_query", {"query": acc})["total"] == 1
    # two items that read the same source under different names: the newest read answers
    write_bulk(store, {"accounts_again": FX["bulk"]["all_workday_accounts"]}, run="1003", captured_at="2026-12-04T00:00:00Z")
    assert capture.bulk_call(store)("tenant_wql_query", {"query": acc})["source"]["file"] == "bulk/1003/accounts_again"
    assert "settlement_runs" not in src  # ok in the manifest but no part: every field needed a prompt, nothing to read


def test_snapshot_gives_every_check_one_result_and_scores_the_whole_catalogue(tmp_path):
    store = make_store(tmp_path)
    doc = snapshot.build(store, AS_OF)
    snap, res = doc["snapshot"], doc["snapshot"]["results"]
    cat = [c["id"] for c in capture.catalogue()]
    assert list(res) == cat and len(cat) == 144
    assert list(snap)[:7] == META and snap["mode"] == "offline" and snap["run_id"] == "offline-" + AS_OF
    assert {i: res[i]["status"] for i in NEW} == FX["expected"]
    assert all(s["file"].startswith("bulk/1001/") for i in NEW for s in res[i]["sources"]) and snap["extracted_at"] == "2026-12-02T07:00:00Z"
    assert res["HC-D-014"]["sources"] == [{"file": "bulk/1001/all_active_employees", "captured_at": "2026-12-02T07:00:00Z", "rows": 2}]
    # a pack check nothing in the store answers, and a check nothing can run, are skipped with the reason: never a guess
    assert res["HC-I-001"]["status"] == "skipped" and res["HC-I-001"]["detail"] == snapshot.NOT_IN_STORE and res["HC-I-001"]["metric"] is None
    assert res["HC-C-010"] == {"status": "skipped", "detail": "needs consent: needs a custom report created in the tenant"}
    assert res["HC-C-005"]["detail"] == "raw data captured (all_workday_accounts) but no pack query evaluates it yet"
    assert res["HC-D-025"]["detail"].startswith("raw read of settlement_runs holds no rows")
    assert res["HC-D-026"] == {"status": "skipped", "detail": snapshot.NO_QUERY}
    s, sr = doc["score"], doc["score_runnable"]
    assert s["band"] == "Not scored" and s["score"] is None and 0 < s["coverage"] < 0.6
    assert "HC-C-003" in s["not_tested_cap_by"] and {x["check"] for x in s["not_tested"]} == {i for i in cat if res[i]["status"] in ("error", "skipped")}
    ran = [i for i in cat if "pack" in res[i]]
    assert sr["catalogue_reach"] == {"runnable": len(ran), "total": 144, "top_severity_not_runnable": [i for i in s["not_tested_cap_by"] if i not in ran]}
    assert doc["moved"] is None and doc["trend"] == [{"run_id": snap["run_id"], "extracted_at": snap["extracted_at"], "score": None, "uncapped": None,
                                                      "cap": s["cap"], "coverage": s["coverage"], "band": "Not scored",
                                                      "pillars": {"config": None, "data": None, "integration": None}, "restated": False}]
    assert snapshot.build(store, AS_OF) == doc  # same store, same snapshot


def test_integration_launch_check_is_skipped_when_the_store_cannot_answer_its_join(tmp_path):
    store = tmp_path / "s"
    write_bulk(store, {"all_integration_events_90d": FX["bulk"]["all_integration_events_90d"]})  # events, no accounts
    r = snapshot.build(str(store), AS_OF, salt="t")["snapshot"]["results"]["HC-I-018"]
    assert r["status"] == "skipped" and r["detail"] == snapshot.NOT_IN_STORE and r["failing"] is None
    # an account the list of integration system users does not hold counts as failing (anti join), as does none at all
    ev = dict(FX["bulk"]["all_integration_events_90d"], rows=[{"workdayID": "e1", "ranAsSystemUser": {"id": "acc-isu"}},
                                                             {"workdayID": "e2", "ranAsSystemUser": {"id": "acc-gone"}}, {"workdayID": "e3"}])
    write_bulk(store, {"all_integration_events_90d": ev, "all_workday_accounts": FX["bulk"]["all_workday_accounts"]}, run="1002", captured_at="2026-12-03T00:00:00Z")
    r = snapshot.build(str(store), AS_OF, salt="t")["snapshot"]["results"]["HC-I-018"]
    assert (r["status"], r["failing"], r["population"]) == ("red", 2, 3)


def test_delivered_audits_in_the_store_are_scored_and_win_over_a_stand_in_query(tmp_path):
    store = make_store(tmp_path)
    res = snapshot.build(store, AS_OF)["snapshot"]["results"]
    sec = res["HC-C-025"]
    assert sec["status"] == "red" and sec["rule_type"] == "NativeAudit" and sec["pack"] == "native_audits"
    assert sec["counts"] == {"Critical": 1, "Warning": 6, "Information": 3} and len(sec["findings"]) == 10
    assert sec["sources"] == [{"file": "native_audits/security_exception_audit.csv", "captured_at": None, "rows": 10}]
    # HC-I-019 has a pack stand-in (not in this store) and the audit itself: the audit is the result
    assert res["HC-I-019"]["rule_type"] == "NativeAudit" and res["HC-I-019"]["alternate"] == {"pack": "integration", "status": "skipped", "detail": snapshot.NOT_IN_STORE}
    assert res["HC-C-026"]["status"] == "skipped" and "rule_type" not in res["HC-C-026"]  # no export of it in the store
    assert os.path.exists(os.path.join(store, "native_audit_salt"))
    # a caller that may not write to the store gives the key itself
    other = make_store(tmp_path / "b")
    a = snapshot.build(other, AS_OF, salt="k1")["snapshot"]["results"]["HC-C-025"]["findings"]
    assert a == snapshot.build(other, AS_OF, salt="k1")["snapshot"]["results"]["HC-C-025"]["findings"] != sec["findings"]
    assert not os.path.exists(os.path.join(other, "native_audit_salt"))
    no_audits = snapshot.build(make_store(tmp_path / "c", audits=False), AS_OF)["snapshot"]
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
    assert list(doc) == ["moved", "score", "score_runnable", "snapshot", "trend"] and len(doc["snapshot"]["results"]) == 144
    for text in first.values():  # descriptors, problem and solution text of the synthetic rows never reach the output
        for planted in ("Zed Person", "Synthetic problem", "Sample Group", "Activate pending", "untrusted", "descriptor"):
            assert planted not in text, planted
    for r_ in doc["snapshot"]["results"].values():
        assert set(r_) <= snapshot.RESULT_KEYS
    md = first["md"]
    assert "Not scored" in md and "Private: tenant data" in md and "HC-C-003" in md and "not an audit opinion" in md
    assert run("--run-id", "../x").returncode != 0
    assert run("--run-id", "0001", "--out-dir", str(tmp_path / "out")).returncode == 0 and (tmp_path / "out" / "0001.md").exists()


def test_a_snapshot_cannot_be_written_into_this_or_any_other_repository(tmp_path):
    doc = snapshot.build(make_store(tmp_path), AS_OF, salt="t")
    for inside in (ROOT / "health" / "snapshots", ROOT / "snapshots"):
        with pytest.raises(ValueError, match="private store"):
            snapshot.write(doc, str(inside))
        assert not inside.exists()
    other = tmp_path / "other-repo"
    (other / ".git").mkdir(parents=True)  # a second checkout: a folder anywhere under it is one `git add` from a commit
    for inside in (other, other / "notes" / "snapshots"):
        with pytest.raises(ValueError, match="private store"):
            snapshot.write(doc, str(inside))
    assert not (other / "notes").exists()
    worktree = tmp_path / "wt"
    worktree.mkdir(); (worktree / ".git").write_text("gitdir: elsewhere\n")  # a worktree or submodule has a .git file
    with pytest.raises(ValueError, match="private store"):
        snapshot.write(doc, str(worktree / "out"))
    link = tmp_path / "link"
    link.symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError, match="private store"):
        snapshot.write(doc, str(link / "out"))
    assert snapshot.write(doc, str(tmp_path / "plain" / "snapshots"))["md"].endswith(".md")


def test_snapshots_are_outside_the_publish_allow_list_and_ignored_by_git():
    pub = json.dumps(json.load(open(ROOT / "pipeline" / "publish.json")))
    assert "snapshots" not in pub and "health/snapshot.py" not in pub and "tenant-captures" not in pub
    gi = (ROOT / ".gitignore").read_text().split()
    assert "tenant-captures/" in gi and "snapshots/" in gi and "native_audit_salt" in gi
    out = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "health/snapshots/0001.json", "snapshots/0001.md", "a/b/snapshots/x.json",
                          "native_audit_salt", "assessment/snapshots/new_module.py"], capture_output=True, text=True).stdout.split()
    assert out == ["health/snapshots/0001.json", "snapshots/0001.md", "a/b/snapshots/x.json", "native_audit_salt"]  # the source folder stays visible


SENSITIVE = ("gender", "sex", "ssn", "national", "identifier", "birth", "age", "salary", "amount", "basepay", "totalpay", "compensation",
             "payrange", "penetration", "compa", "rate", "bank", "iban", "account_number", "name", "address", "email", "phone",
             "ethnic", "race", "disab", "marital", "religio", "veteran", "citizen", "tax")


def test_new_pack_checks_select_no_personal_or_pay_field():
    """What a check SELECTs travels to the page's server and into a recording. The people checks select the id only;
    their WHERE may name a field to test it, but never a pay amount, an identifier or a name."""
    seen = 0
    for pk in capture.packs():
        for chk in pk["checks"]:
            if chk["id"] not in NEW:
                continue
            seen += 1
            assert "fail_when" not in chk or "join" in chk, chk["id"]  # no row values are read back to be filtered here
            for q in (chk.get("population"), chk.get("failing"), chk.get("join", {}).get("query")):
                if not q:
                    continue
                fields, _, where = capture.parse_select(q["args"]["query"].replace("{{as_of-90d}}", "2026-09-02").replace("{{as_of-3d}}", "2026-11-28"))
                allowed = {"workdayID", "ranAsSystemUser"} if chk["id"] == "HC-I-018" else {"workdayID"}
                assert set(fields) <= allowed, (chk["id"], fields)
                assert not any(w in f.lower() for f in fields for w in SENSITIVE), (chk["id"], fields)
                assert not where or capture.parse_where(where), (chk["id"], where)  # the offline replay can evaluate it
                tested = " ".join(t[0] for t in capture.parse_where(where)[1]).lower() if where else ""
                for w in ("ssn", "national", "identifier", "birth", "salary", "amount", "basepay", "totalpay", "bank", "iban", "name", "email", "phone", "tax"):
                    assert w not in tested, (chk["id"], w)
    assert seen == len(NEW)


# --- Private capture (skipped when it is not on this machine) -------------------------------------------------------

def test_private_store_gives_a_full_snapshot_with_no_row_text():
    stores = sorted(p for p in glob.glob(str(PRIVATE / "tenant-captures/*/")) if os.path.isdir(os.path.join(p, "calls")))
    if not stores:
        pytest.skip("no private capture store on this machine")
    store = stores[-1].rstrip("/")
    before = sorted(os.listdir(store))
    doc = snapshot.build(store, os.path.basename(store), salt="test-only")  # its own key: the test writes nothing to the store
    assert sorted(os.listdir(store)) == before
    res = doc["snapshot"]["results"]
    assert len(res) == 144 and all(set(r) <= snapshot.RESULT_KEYS for r in res.values())
    assert all(r["status"] != "skipped" or r["detail"] for r in res.values())
    assert doc["score"]["band"] == "Not scored" or isinstance(doc["score"]["score"], int)
    text = json.dumps(doc) + snapshot.markdown(doc)
    assert "descriptor" not in text and "untrusted" not in text


def test_a_date_time_is_ordered_against_a_date_only_when_every_time_zone_agrees():
    t = capture._test
    assert t({"f": "2026-11-20T10:00:00Z"}, "f", ">", "2026-11-01") is True
    assert t({"f": "2026-11-20T10:00:00.123+05:00"}, "f", "<", "2026-12-01") is True
    assert t({"f": "2026-10-01T00:00:00Z"}, "f", ">=", "2026-11-01") is False
    for edge in ("2026-11-01T03:00:00Z", "2026-10-31T23:00:00Z", "2026-11-02T08:00:00Z"):
        with pytest.raises(capture.BulkUnusable):
            t({"f": edge}, "f", ">", "2026-11-01")
    with pytest.raises(capture.BulkUnusable):  # not a real date
        t({"f": "2026-13-20T10:00:00Z"}, "f", ">", "2026-11-01")
    with pytest.raises(capture.BulkUnusable):  # no offset: the moment itself is not certain
        t({"f": "2026-11-20T10:00:00"}, "f", ">", "2026-11-01")


def test_area_pack_checks_select_and_test_no_personal_or_pay_field():
    """TH-033 area packs: what a check selects travels to the page's server, so it is ids, flags, dates and instance
    lists only; every WHERE is one the offline replay can evaluate, and none tests a pay amount, identifier or name."""
    seen = 0
    for pk in capture.packs():
        if not pk["pack"].startswith("area_"):
            continue
        for chk in pk["checks"]:
            seen += 1
            for q in (chk.get("population"), chk.get("failing"), chk.get("join", {}).get("query")):
                if not q or q["tool"] != "tenant_wql_query":
                    continue
                text = re.sub(r"\{\{as_of(-\d+d)?\}\}", "2026-11-01", q["args"]["query"])
                fields, _, where = capture.parse_select(text)
                config = {"statusname", "domainname"}  # an event status and a security domain: configuration, not a person
                assert not any(w in f.lower() for f in fields if f.lower() not in config for w in SENSITIVE), (chk["id"], fields)
                assert not where or capture.parse_where(where), (chk["id"], where)
                tested = " ".join(t[0] for t in capture.parse_where(where)[1] if t[0].lower() not in config).lower() if where else ""
                for w in ("ssn", "national", "identifier", "birth", "salary", "amount", "basepay", "totalpay", "bank", "iban", "name", "email", "phone"):
                    assert w not in tested, (chk["id"], w)
    assert seen >= 60
