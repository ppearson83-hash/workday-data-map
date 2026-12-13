"""TH-023: due-in-30-days warnings on the synthetic connector pull. Invented data only."""
import copy, json, pathlib, re, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "health"))
sys.path.insert(0, str(ROOT / "backlog" / "health"))
import capture  # noqa: E402
import due_soon  # noqa: E402
import evidence  # noqa: E402
import extract  # noqa: E402
import runner  # noqa: E402
import synthetic_pull  # noqa: E402
import score as scoring  # noqa: E402

SALT = "inv-salt-for-tests-only-0123456789abcdef"
RAW = re.compile(r"\b(?:emp|cert|step|dlg|mgr)-[a-z0-9]{1,3}\b")


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("due")
    reads = synthetic_pull.write(str(tmp / "pull"))
    store = tmp / "store"
    extract.to_store(str(tmp / "pull" / "extract"), reads, str(store), "2026-12-01T06:00:00Z")
    (store / "tenant_settings.json").write_text(json.dumps({"settings": synthetic_pull.DUE_SETTINGS}))
    return str(store), due_soon.run(str(store), synthetic_pull.AS_OF, "syn", salt=SALT)


def test_every_planted_item_due_within_30_days_is_listed_and_no_finding_is(run):
    store, doc = run
    w = evidence.EvidenceWriter(store, SALT)
    for cid, want in synthetic_pull.DUE_PLANTED.items():
        r = doc["warnings"][cid]
        assert r["status"] == "ok" and r["due"] == sum(want.values()) and r["managers"] == len(want), cid
        got = {}
        for lst in r["restricted_lists"]:
            body = evidence.read_person_list(store, "syn", f"{cid}.due.{lst['manager_key']}", "restricted")
            got[lst["manager_key"]] = len(body["ids"])
        assert got == {w.hash_key(m, "manager")[2:18]: n for m, n in want.items()}, cid


def test_a_managers_list_holds_only_their_own_items(run):
    store, doc = run
    w = evidence.EvidenceWriter(store, SALT)
    lists = {l["manager_key"]: l for l in doc["warnings"]["HC-D-022"]["restricted_lists"]}
    a = evidence.read_person_list(store, "syn", f"HC-D-022.due.{w.hash_key('mgr-a', 'manager')[2:18]}", "restricted")["ids"]
    b = evidence.read_person_list(store, "syn", f"HC-D-022.due.{w.hash_key('mgr-b', 'manager')[2:18]}", "restricted")["ids"]
    assert a == [w.hash_key("emp-012", "worker")[2:]] and b == [w.hash_key("emp-013", "worker")[2:]]
    assert len(lists) == 2


def test_the_summary_holds_counts_only(run):
    store, doc = run
    assert not RAW.search(json.dumps(doc))
    path = due_soon.write(doc, store)
    assert not RAW.search(pathlib.Path(path).read_text())


def test_each_warning_names_a_process_or_task_that_exists_in_the_map():
    import pyarrow.parquet as pq
    procs = set(pq.read_table(ROOT / "data/processes.parquet", columns=["bp_id"]).column("bp_id").to_pylist())
    ops = set(pq.read_table(ROOT / "data/apis.parquet", columns=["name"]).column("name").to_pylist())
    for cid, spec in due_soon.CHECKS.items():
        assert spec["closes"], cid
        for ref in spec["closes"]:
            kind, name = ref.split(":", 1)
            assert (kind == "process" and name in procs) or (kind == "op" and name in ops), (cid, ref)


def test_warnings_never_change_the_score(run):
    store, _ = run
    cat = json.loads((ROOT / "backlog/health/checks.json").read_text())
    snap = {"run_id": "syn", "results": {c["id"]: {"status": "green" if i % 3 else "red"} for i, c in enumerate(cat["checks"])}}
    before = scoring.score(cat, copy.deepcopy(snap))
    due_soon.run(store, synthetic_pull.AS_OF, "syn2", salt=SALT)
    assert scoring.score(cat, copy.deepcopy(snap)) == before


def test_without_settings_the_tenant_named_checks_are_skipped(run, tmp_path):
    store, _ = run
    call = capture.bulk_call(store)
    r = due_soon.run_check(due_soon.CHECKS["HC-D-023"], call, synthetic_pull.AS_OF, {})
    assert r == {"status": "skipped", "detail": "needs tenant setting cert_source"}
    r = due_soon.run_check(due_soon.CHECKS["HC-D-022"], call, synthetic_pull.AS_OF, {})
    assert r["status"] == "skipped"  # manager_field is a setting too


def test_due_dates():
    spec = due_soon.CHECKS["HC-C-009"]
    s = {"start": "b", "end": "e", "limit_days": 30}
    assert due_soon.due_date({"b": "2026-12-01", "e": None}, s).isoformat() == "2026-12-31"
    assert due_soon.due_date({"b": "2026-12-01", "e": "2026-12-20"}, s) is None
    assert due_soon.due_date({"b": "2026-12-01", "e": "2027-02-01"}, s).isoformat() == "2026-12-31"
    assert due_soon.due_date({"x": "2026-12-09", "y": "2026-12-05"}, {"due": ["x", "y"]}).isoformat() == "2026-12-05"
    assert spec["limit_days"] == 30
