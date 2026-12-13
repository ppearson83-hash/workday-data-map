"""TH-015: health runs tagged by Workday release, release-only checks, failed runs and the release diff.
Synthetic daily snapshots and a stand-in scorer only."""
import gzip, json, os, subprocess, sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "timeline"))
sys.path.insert(0, str(ROOT / "health"))
import health_trend  # noqa: E402
import release  # noqa: E402

ONLY = release.release_only()
OTHER = "HC-C-001"


def snap(store, stamp, version, failed=0, env=None):
    d = store / "daily" / "snapshots" / stamp
    d.mkdir(parents=True)
    rows = [{"workdayID": f"g{i}", "currentOMSVersion": {"descriptor": version, "id": "inv-v"}} for i in range(3)]
    with gzip.open(d / "all_security_groups.jsonl.gz", "wt") as f:
        f.write("".join(json.dumps(r) + "\n" for r in rows))
    items = [{"name": "all_security_groups", "domain": "security", "mode": "full", "status": "ok", "file": "all_security_groups.jsonl.gz", "rows": 3}]
    items += [{"name": f"x{i}", "domain": "security", "mode": "full", "status": "error"} for i in range(failed)]
    m = {"captured_at": stamp, "items": items}
    if env:
        m["environment"] = env
    (d / "manifest.json").write_text(json.dumps(m))


def fake_build(statuses):
    """A scorer that returns the planned statuses for each run (all checks green unless planned)."""
    cat = json.loads((ROOT / "backlog/health/checks.json").read_text())

    def build(hs, as_of, run_id, salt):
        plan = statuses[run_id]
        if plan == "raise":
            raise RuntimeError("boom")
        res = {c["id"]: {"status": plan.get(c["id"], "green"), "pack": "p"} for c in cat["checks"]}
        sys.path.insert(0, str(ROOT / "backlog" / "health"))
        import score as scoring
        snapdoc = {"run_id": run_id, "extracted_at": as_of, "as_of": as_of, "scoring_version": "2.0",
                   "catalogue_version": cat["catalogue_version"], "results": res}
        sc = scoring.score(cat, snapdoc)
        return {"snapshot": snapdoc, "score": sc, "score_runnable": dict(sc, catalogue_reach={})}
    return build


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(health_trend, "adapt", lambda snap_dir, hs, *a, **k: 1)
    return tmp_path


def test_release_runs_are_tagged_and_release_only_checks_carry_between_releases(store):
    snap(store, "20261201T0500_r1", "2026.48")
    snap(store, "20261202T0500_r2", "2026.48")
    snap(store, "20261203T0500_r3", "2026.49")
    snap(store, "20261204T0500_r4", "2026.49", env="preview")
    plan = {"20261201T0500_r1": {ONLY[0]: "red"},
            "20261202T0500_r2": {ONLY[0]: "green", OTHER: "red"},   # a daily run must not see the release-only check
            "20261203T0500_r3": {ONLY[0]: "green", OTHER: "red"},
            "20261204T0500_r4": {ONLY[0]: "amber", OTHER: "red"}}
    pts = health_trend.score_all(str(store), build=fake_build(plan))
    assert [p["release"] for p in pts] == ["production:2026.48", None, "production:2026.49", "preview:2026.49"]
    assert [p["status"][ONLY[0]] for p in pts] == ["red", "red", "green", "amber"]  # carried on r2, fresh on release runs
    d = health_trend.release_diffs(pts)
    assert [x["release"] for x in d] == ["production:2026.49", "preview:2026.49"]
    assert d[0]["from"] == "20261202T0500_r2" and d[0]["to"] == "20261203T0500_r3"
    assert d[0]["changed"] == [{"id": ONLY[0], "from": "red", "to": "green"}]
    assert d[0]["from_version"] == "2026.48"


def test_a_failed_run_keeps_the_previous_score_and_is_recorded_as_an_error(store):
    snap(store, "20261201T0500_r1", "2026.48")
    snap(store, "20261202T0500_r2", "2026.48", failed=3)      # 3 of 4 sources failed
    snap(store, "20261203T0500_r3", "2026.48")
    snap(store, "20261204T0500_r4", "2026.48")
    plan = {"20261201T0500_r1": {}, "20261202T0500_r2": {OTHER: "red"}, "20261203T0500_r3": "raise", "20261204T0500_r4": {}}
    pts = health_trend.score_all(str(store), build=fake_build(plan))
    assert [p["run_status"] for p in pts] == ["ok", "error", "error", "ok"]
    assert pts[1]["score"] == pts[2]["score"] == pts[0]["score"] and pts[1]["carried_from"] == "20261201T0500_r1"
    assert "3 of 4 sources failed" in pts[1]["error"] and "RuntimeError" in pts[2]["error"]
    assert pts[3]["release"] is None  # same version after the failures: not a release
    assert health_trend.moves(pts, str(store / "daily")) == []


def test_release_only_checks_are_the_catalogue_ones():
    assert ONLY == ["HC-C-023", "HC-C-030", "HC-I-017"]


def test_service_version_reads_the_configuration_rows(tmp_path):
    snap(tmp_path, "S", "2026.50")
    assert release.service_version(tmp_path / "daily/snapshots/S") == "2026.50"
    assert release.environment(tmp_path / "daily/snapshots/S") == "production"


def test_release_section_on_the_page():
    ht = {"points": [{"snapshot": "20261203T0500_r", "release": "production:2026.49", "run_status": "ok", "score": 600, "band": "Fair"},
                     {"snapshot": "20261204T0500_r", "release": None, "run_status": "error", "error": "2 of 3 sources failed", "carried_from": "20261203T0500_r", "score": 600}],
          "moves": [], "releases": [{"release": "production:2026.49", "from": "20261202T0500_r", "to": "20261203T0500_r", "changed": [{"id": "HC-C-023", "from": "red", "to": "green"}]}]}
    out = subprocess.run(["node", "--input-type=module", "-e", f"import {{healthBody}} from './timeline/render.mjs';console.log(healthBody({json.dumps(ht)}))"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert "What changed at each Workday release" in out and "production:2026.49" in out and "previous score kept" in out
