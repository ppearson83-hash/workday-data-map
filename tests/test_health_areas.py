"""Area agents (TH-033): the area split covers the catalogue exactly once, and each agent's findings are right."""
import json, os, sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "health"))
import areas  # noqa: E402


def _snap(run_id, at, results):
    return {"snapshot": {"run_id": run_id, "extracted_at": at, "as_of": at[:10], "results": results}}


@pytest.fixture(scope="module")
def cat():
    return areas.load_catalogue()


@pytest.fixture(scope="module")
def split():
    return areas.load_areas()


def test_every_check_in_exactly_one_area(split, cat):
    assert areas.check_areas(split, cat) == []


def test_check_areas_finds_problems(cat):
    bad = {"areas": [{"area": "a", "proposal_prefix": "P-A", "checks": ["HC-C-001", "HC-X-999"]},
                     {"area": "a", "proposal_prefix": "P-A", "checks": ["HC-C-001"]}]}
    problems = " | ".join(areas.check_areas(bad, cat))
    assert "not unique" in problems and "HC-X-999" in problems and "both" in problems and "HC-C-002 is in no area" in problems


def test_twelve_areas_with_prefixes(split):
    assert len(split["areas"]) == 12
    assert all(a["proposal_prefix"].startswith("P-") and a["title"] and a["scope"] for a in split["areas"])


def test_area_findings_order_score_and_gap(split, cat):
    sec = next(a for a in split["areas"] if a["area"] == "security_access")
    res = {i: {"status": "green"} for i in sec["checks"]}
    res["HC-C-016"] = {"status": "amber", "metric": 3, "population": 40, "failing": 3}
    res["HC-C-002"] = {"status": "red", "metric": 9, "population": 100, "failing": 9}
    res["HC-C-003"] = {"status": "skipped", "detail": "no pack query yet"}
    f = areas.area_findings(sec, cat, _snap("r1", "2026-12-01T00:00:00Z", res))
    assert [x["id"] for x in f["findings"]] == ["HC-C-002", "HC-C-016"]  # red before amber
    assert f["findings"][0]["failing"] == 9 and f["findings"][0].get("next_step")
    assert f["capped_by"] == ["HC-C-002"] and f["score"] <= 669
    assert [g["id"] for g in f["coverage_gap"]] == ["HC-C-003"]
    assert f["not_tested"][0]["reason"] == "no pack query yet"
    assert f["changes"] is None


def test_changes_between_snapshots(split, cat):
    integ = next(a for a in split["areas"] if a["area"] == "integrations")
    a, b, c, d = integ["checks"][:4]
    prev = _snap("r1", "2026-12-01T00:00:00Z", {a: {"status": "red"}, b: {"status": "green"}, c: {"status": "amber"}})
    cur = _snap("r2", "2026-12-02T00:00:00Z", {a: {"status": "green"}, b: {"status": "red"}, d: {"status": "red"}})
    ch = areas.area_findings(integ, cat, cur, prev)["changes"]
    assert ch["fixed"] == [a] and set(ch["new_red"]) == {b, d} and ch["newly_tested"] == [d]
    assert ch["no_longer_tested"] == [c]


def test_empty_area_is_not_scored(split, cat):
    psa = next(a for a in split["areas"] if a["area"] == "psa")
    f = areas.area_findings(dict(psa, checks=[]), cat, _snap("r1", "2026-12-01T00:00:00Z", {}))
    assert f["score"] is None and f["band"] == "Not scored" and f["coverage"] == 0.0


def test_run_store_writes_each_snapshot_once(tmp_path, cat):
    store = tmp_path / "store"
    (store / "snapshots").mkdir(parents=True)
    ids = [c["id"] for c in cat["checks"]]
    for n, at in (("0001", "2026-12-01T00:00:00Z"), ("0002", "2026-12-02T00:00:00Z")):
        json.dump(_snap(n, at, {i: {"status": "green"} for i in ids}), open(store / "snapshots" / f"{n}.json", "w"))
    assert areas.run_store(str(store)) == ["0001", "0002"]
    assert areas.run_store(str(store)) == []
    doc = json.load(open(store / "findings" / "0002" / "areas.json"))
    assert len(doc["summary"]) == 12 and doc["areas"][0]["changes"] is not None
    assert (store / "findings" / "0002" / "security_access.json").exists()
    assert "Area findings" in (store / "findings" / "0002" / "areas.md").read_text()


def test_write_refuses_a_git_checkout(tmp_path):
    (tmp_path / ".git").mkdir()
    with pytest.raises(ValueError):
        areas.write({"areas": [], "summary": [], "run_id": "x"}, str(tmp_path / "out"))


def test_a_rescored_snapshot_gets_fresh_findings(tmp_path, cat):
    store = tmp_path / "store"
    (store / "snapshots").mkdir(parents=True)
    ids = [c["id"] for c in cat["checks"]]
    snap = store / "snapshots" / "offline-2026-12-01.json"
    json.dump(_snap("offline-2026-12-01", "2026-12-01T00:00:00Z", {i: {"status": "green"} for i in ids}), open(snap, "w"))
    assert areas.run_store(str(store)) == ["offline-2026-12-01"]
    json.dump(_snap("offline-2026-12-01", "2026-12-01T00:00:00Z", {i: {"status": "red"} for i in ids}), open(snap, "w"))
    done = store / "findings" / "offline-2026-12-01" / "areas.json"
    os.utime(done, (1, 1))  # findings older than the rewritten snapshot
    assert areas.run_store(str(store)) == ["offline-2026-12-01"]
    assert json.load(open(done))["summary"][0]["red"] > 0


def test_write_refuses_a_link_into_this_repository(tmp_path):
    link = tmp_path / "link"
    link.symlink_to(areas.ROOT)
    with pytest.raises(ValueError):
        areas.write({"areas": [], "summary": [], "run_id": "x"}, str(link / "findings"))
