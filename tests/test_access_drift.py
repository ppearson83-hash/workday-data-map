"""TH-027: who-can-see drift from the daily snapshots, and who_can_see as of a day. Synthetic data only."""
import json, subprocess, sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "timeline"))
import access_drift  # noqa: E402
import tl_synthetic as synthetic  # noqa: E402


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    s = tmp_path_factory.mktemp("tl")
    synthetic.build(s, days=7)  # days 0..6 from 2026-11-26; the planted policy change lands on day 3 (2026-11-29)
    return s


def test_planted_policy_change_shows_as_gained_and_lost_access(store):
    r = access_drift.drift(store)
    assert r["schema"] == "access-drift/1" and len(r["pairs"]) == 6 and all(p["status"] == "ok" for p in r["pairs"])
    changed = [(p["to"][:8], d, c) for p in r["pairs"] for d, c in p["domains"].items()]
    assert len(changed) == 1
    day, domain, c = changed[0]
    assert (day, domain) == ("20261129", "Example Domain 2")
    assert c["view_gained"] == ["Example Group 3"] and c["view_lost"] == ["Example Group 0"]
    assert "modify_gained" not in c and "modify_lost" not in c
    assert c["reach"] == {"view_gained": 16, "view_lost": 10}  # membership counts that day (group 3 grows by one a day)
    assert json.loads((store / "daily/access_drift.json").read_text()) == r


def test_who_can_see_answers_from_the_snapshot_of_that_day(store):
    before = access_drift.who_can_see(store, "Example Domain 2", "2026-11-28")
    after = access_drift.who_can_see(store, "Example Domain 2", "2026-11-29")
    assert before["snapshot"].startswith("20261128") and after["snapshot"].startswith("20261129")
    assert before["view"] == ["Example Group 0", "Example Group 1", "Example Group 10", "Example Group 2"]
    assert after["view"] == ["Example Group 1", "Example Group 10", "Example Group 2", "Example Group 3"]
    assert after["modify"] == ["Example Group 10"]
    assert access_drift.who_can_see(store, "Example Domain 2", "2026-12-31")["snapshot"].startswith("20261202")
    with pytest.raises(LookupError):
        access_drift.who_can_see(store, "Example Domain 2", "2026-11-01")
    with pytest.raises(KeyError):
        access_drift.who_can_see(store, "No Such Domain", "2026-11-29")


def test_a_failed_policy_source_is_not_compared_and_the_next_day_compares_with_the_last_good_one(tmp_path):
    synthetic.build(tmp_path, days=5)
    snaps = sorted((tmp_path / "daily/snapshots").iterdir())
    m = json.loads((snaps[3] / "manifest.json").read_text())  # day 3 carries the planted change: fail it
    for it in m["items"]:
        if it["name"] == "domain_security_policies":
            it["status"], it["file"] = "error", None
    (snaps[3] / "manifest.json").write_text(json.dumps(m))
    r = access_drift.drift(tmp_path)
    assert [p["status"] for p in r["pairs"]] == ["ok", "ok", "not_compared", "ok"]
    last = r["pairs"][-1]
    assert last["from"] == snaps[2].name and list(last["domains"]) == ["Example Domain 2"]  # change still seen, a day late
    assert access_drift.who_can_see(tmp_path, "Example Domain 2", "2026-11-29")["snapshot"] == snaps[2].name


def test_the_timeline_page_shows_the_drift(store):
    access_drift.drift(store)
    subprocess.run(["node", str(ROOT / "timeline/render.mjs"), str(store)], check=True, capture_output=True)
    html = (store / "daily/timeline.html").read_text()
    assert "Who-can-see drift" in html and "Example Group 3" in html and "Example Group 0" in html
