"""TH-004: a connector extract scores through the health packs with no network, and finds exactly what was planted."""
import json, os, sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "health"))
import areas  # noqa: E402
import extract  # noqa: E402
import synthetic_pull  # noqa: E402

AT = "2026-12-01T06:00:00Z"


@pytest.fixture(scope="module", autouse=True)
def _restore_sockets():
    """`score` switches off the network for its process (capture._no_network); give it back for later test files."""
    import socket
    saved = {k: getattr(socket, k) for k in ("socket", "create_connection", "getaddrinfo")}
    yield
    for k, v in saved.items():
        setattr(socket, k, v)


def _score(tmp_path, tag, mutate=None):
    out = tmp_path / tag
    synthetic_pull.write(str(out))
    if mutate:
        mutate(out)
    store = out / "store"
    assert extract.main(["score", str(out / "extract"), str(out / "reads.json"), str(store),
                         "--captured-at", AT, "--as-of", synthetic_pull.AS_OF, "--run-id", "syn"]) == 0
    return store, json.load(open(store / "snapshots" / "syn.json"))["snapshot"]["results"]


@pytest.fixture(scope="module")
def scored(tmp_path_factory):
    return _score(tmp_path_factory.mktemp("pull"), "a")


def test_every_catalogue_check_has_a_status(scored):
    ids = {c["id"] for c in areas.load_catalogue()["checks"]}
    res = scored[1]
    assert set(res) == ids
    assert all(r["status"] in {"green", "amber", "red", "skipped", "error"} for r in res.values())


def test_planted_findings_are_found_and_nothing_else(scored):
    res = scored[1]
    ran = {k: r for k, r in res.items() if r["status"] not in ("skipped", "error")}
    assert set(synthetic_pull.PLANTED) <= set(ran)
    assert {k: r["failing"] for k, r in ran.items() if r["failing"]} == synthetic_pull.PLANTED
    assert not [k for k, r in res.items() if r["status"] == "error"]


def test_area_findings_are_written(scored):
    store = scored[0]
    doc = json.load(open(store / "findings" / "syn" / "areas.json"))
    found = {f["id"] for a in doc["areas"] for f in a["findings"]}
    assert found == set(synthetic_pull.PLANTED)


def test_query_hash_is_stable(tmp_path, scored):
    again = _score(tmp_path, "b")[1]
    hashes = {k: r["query_hash"] for k, r in again.items() if "query_hash" in r}  # every pack check has one
    assert set(synthetic_pull.PLANTED) <= set(hashes)
    assert hashes == {k: r["query_hash"] for k, r in scored[1].items() if "query_hash" in r}
    assert {k: (r["status"], r.get("failing")) for k, r in again.items()} == \
        {k: (r["status"], r.get("failing")) for k, r in scored[1].items()}


def test_unreadable_value_is_an_error_never_red(tmp_path):
    def spoil(out):
        p = out / "extract" / extract.extract_name("wql:allTerminatedEmployees")
        rows = [json.loads(x) for x in open(p)]
        rows[0]["hasWorkdayAccount"] = "yes"
        p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    res = _score(tmp_path, "c", spoil)[1]
    assert res["HC-C-001"]["status"] == "error"


def test_missing_read_is_skipped_never_red(tmp_path):
    res = _score(tmp_path, "d", lambda out: os.remove(out / "extract" / extract.extract_name("wql:allWorkdayAccounts")))[1]
    for i in ("HC-C-002", "HC-C-024", "HC-I-006"):
        assert res[i]["status"] == "skipped"


def test_left_out_reads_say_why(tmp_path):
    out = tmp_path / "e"
    doc = synthetic_pull.write(str(out))
    doc["reads"].append({"source": "wql:allWorkers", "covers": [], "query": "SELECT * FROM allWorkers"})
    res = extract.to_store(str(out / "extract"), doc, str(out / "store"), AT)
    why = {x["source"]: x["reason"] for x in res["left_out"]}
    assert sorted(res["imported"]) == ["allactiveemployees", "allterminatedemployees", "allworkdayaccounts", "datasubjectrequests", "openbusinessprocesssteps", "opendelegations", "workercertifications"]
    assert "WQL" in why["report:Integration_Messages"] and "skipped" in why["op:Human_Resources.get_workers"]
    assert "plain SELECT" in why["wql:allWorkers"]


def test_extract_name_matches_the_connector():
    sys.path.insert(0, os.path.join(ROOT, "assessment", "connector"))
    import pathlib
    import connector
    for src in ("wql:allActiveEmployees", "wql:" + "x" * 120, "report:Owner/Some Report"):
        assert connector._obj_dir(pathlib.Path("w"), src).name + ".jsonl" == extract.extract_name(src)


def test_import_refuses_a_git_checkout(tmp_path):
    out = tmp_path / "f"
    doc = synthetic_pull.write(str(out))
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    with pytest.raises(ValueError):
        extract.to_store(str(out / "extract"), doc, str(tmp_path / "repo" / "store"), AT)
    with pytest.raises(ValueError):
        extract.to_store(str(out / "extract"), doc, os.path.join(ROOT, "tmp-store"), AT)
    assert not os.path.exists(os.path.join(ROOT, "tmp-store"))


def test_defaults_follow_the_pull_not_a_fixed_date(tmp_path):
    out = tmp_path / "g"
    synthetic_pull.write(str(out))
    args = [str(out / "extract"), str(out / "reads.json"), str(out / "store"), "--captured-at", "2027-03-02T08:00:00Z"]
    assert extract.main(["score", *args]) == 0
    snap = json.load(open(out / "store" / "snapshots" / "pull-20270302T080000Z.json"))["snapshot"]
    assert snap["as_of"] == "2027-03-02"
    with pytest.raises(SystemExit):  # a second score of the same moment never overwrites the first
        extract.main(["score", *args])


def test_query_hash_covers_the_join_rule():
    import snapshot
    chk = {"id": "X", "population": {"tool": "t", "args": {"query": "a"}}, "failing": {"tool": "t", "args": {"query": "b"}},
           "join": {"query": {"tool": "t", "args": {"query": "c"}}, "on": "id", "how": "anti"}}
    base = snapshot.pack_query_hash(chk, "2026-12-01")
    assert snapshot.pack_query_hash(dict(chk, join=dict(chk["join"], how="inner")), "2026-12-01") != base
    assert snapshot.pack_query_hash(dict(chk, max_rows=5), "2026-12-01") != base
    assert snapshot.pack_query_hash(dict(chk, title="renamed", notes="n"), "2026-12-01") == base
