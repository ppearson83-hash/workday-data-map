"""TH-028, TH-029, TH-031: process map versions, finance drift, hourly sources, deltas and retention.
Synthetic data only."""
import datetime as dt
import gzip
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "timeline"))
import bp_versions  # noqa: E402
import finance_drift  # noqa: E402
import tl  # noqa: E402
import tl_synthetic as synthetic  # noqa: E402

DAILY = json.loads((ROOT / "timeline/requests/daily.json").read_text())


def _snap(store, name, items, frequency="daily"):
    """A reduced snapshot written the way tl.reduce does: sorted json lines, gzip, sha256 of the raw blob."""
    d = store / "daily" / "snapshots" / name
    d.mkdir(parents=True)
    man = []
    for src, (domain, mode, rows) in items.items():
        raw = "".join(json.dumps(r, sort_keys=True) + "\n" for r in sorted(rows, key=tl._key)).encode()
        f = f"{src}.jsonl.gz"
        (d / f).write_bytes(gzip.compress(raw, mtime=0))
        import hashlib
        man.append({"name": src, "domain": domain, "mode": mode, "status": "ok", "file": f, "rows": len(rows),
                    "sha256": hashlib.sha256(raw).hexdigest(), "fields": sorted({k for r in rows for k in r})})
    day = name[:8]
    (d / "manifest.json").write_text(json.dumps({"schema": tl.SCHEMA, "captured_at": f"{day[:4]}-{day[4:6]}-{day[6:8]}T05:30:00Z",
                                                 "frequency": frequency, "items": man}))
    return d


def ref(d, i="x"):
    return {"descriptor": d, "id": i}


def bpdef(steps, groups=("Example HR Partner",)):
    return {"workdayID": "bpd1", "businessProcessDefinition": ref("Hire (Default Definition)", "d1"),
            "businessObject": ref("Worker", "o1"), "businessProcessType": ref("Hire", "t1"),
            "businessProcessSteps": [ref(f"Hire (Default Definition) step {s}", f"st-{s[0]}") for s in steps],
            "initiatingSecurityGroups": [ref(g, g) for g in groups]}


# ------------------------------------------------------------------ TH-028
def test_changed_definition_flags_its_map_with_step_and_group_diff(tmp_path):
    _snap(tmp_path, "20301202T0530_run1", {"business_process_definitions": ("business_process", "full", [bpdef(["a - Initiation", "b - Approval"])])})
    _snap(tmp_path, "20301203T0530_run2", {"business_process_definitions": ("business_process", "full",
          [bpdef(["a - Initiation", "b - Approval", "c - Review"], ("Example HR Partner", "Example Manager"))])})
    tl.diff_store(tmp_path)
    model = {"bps": [{"id": "hire", "name": "Hire", "l1": "h2r", "l2": "h2r.hire", "steps": [{"id": "s1"}, {"id": "s2"}]}]}
    out = bp_versions.build(tmp_path, model)
    assert [s["map"] for s in out["stale_maps"]] == ["hire"] and out["stale_maps"][0]["l5"] == ["s1", "s2"]
    assert out["stale_maps"][0]["since"].startswith("2030-12-03")  # flagged by the run that saw the change
    v = out["versions"][0]
    assert v["definition"] == "Hire (Default Definition)" and v["process"] == "Hire"
    step = next(c for c in v["changes"] if c["kind"] == "step")
    assert step["added"] == ["step c - Review"] and step["old"] == ["step a - Initiation", "step b - Approval"]
    group = next(c for c in v["changes"] if c["kind"] == "group")
    assert group["added"] == ["Example Manager"]
    md = (tmp_path / "daily/process_maps.md").read_text()
    assert "| step | businessProcessSteps |" in md and "step c - Review" in md


def test_unknown_process_is_listed_not_guessed(tmp_path):
    rows = lambda n: [{**bpdef(["a"]), "businessProcessType": ref("Example Unmodelled", "t9"), "dueDate": n}]
    _snap(tmp_path, "20301202T0530_run1", {"business_process_definitions": ("business_process", "full", rows(1))})
    _snap(tmp_path, "20301203T0530_run2", {"business_process_definitions": ("business_process", "full", rows(2))})
    tl.diff_store(tmp_path)
    out = bp_versions.build(tmp_path, {"bps": []})
    assert out["stale_maps"] == [] and out["unmatched"][0]["process"] == "Example Unmodelled"


# ------------------------------------------------------------------ TH-029
def cc(code):
    return {"workdayID": f"cc-{code}", "effectivePrimaryReferenceID": code, "costCenter": ref(f"Example CC {code}", code)}


def test_new_cost_center_shows_unmapped_and_reconciliation_compares_counts(tmp_path):
    _snap(tmp_path, "20301202T0530_run1", {"cost_centers": ("finance_setup", "full", [cc("100"), cc("200")])})
    _snap(tmp_path, "20301203T0530_run2", {"cost_centers": ("finance_setup", "full", [cc("100"), cc("200"), cc("300")])})
    tl.diff_store(tmp_path)
    vmap = {"name": "cost_center", "source": "cost_centers", "values": {"100": "CC-100", "200": "CC-200", "999": "CC-999"}}
    out = finance_drift.build(tmp_path, [vmap], {"2030-12-02": {"cost_centers": 2}, "2030-12-03": {"cost_centers": 2}})
    d = out["value_map_delta"][0]
    assert d["status"] == "red" and d["unmapped"] == [{"id": "300", "new_since": "2030-12-03"}] and d["orphaned"] == ["999"]
    rec = {r["date"]: r for r in out["reconciliation"]}
    assert rec["2030-12-02"]["status"] == "green" and rec["2030-12-03"]["difference"] == 1
    assert out["changes_per_day"]["20301203T0530_run2"]["cost_centers"] == {"added": 1}
    (tmp_path / "vm.json").write_text(json.dumps(vmap))
    assert finance_drift.main([str(tmp_path), "--value-map", str(tmp_path / "vm.json"), "--check"]) == 1


def test_no_counts_file_means_not_compared(tmp_path):
    _snap(tmp_path, "20301202T0530_run1", {"cost_centers": ("finance_setup", "full", [cc("100")])})
    out = finance_drift.build(tmp_path)
    assert {r["status"] for r in out["reconciliation"]} == {"not_compared"}


# ------------------------------------------------------------------ TH-031
def test_hourly_request_holds_only_hourly_sources():
    now = dt.datetime(2030, 12, 3, 13, 47, tzinfo=dt.timezone.utc)
    hourly = tl.prepare(DAILY, now, "hourly")
    names = {it["name"] for it in hourly["items"] + hourly["deferred"]}
    assert names == {it["name"] for it in DAILY["items"] if it.get("frequency") == "hourly"} and "sign_ons" in names
    assert hourly["window"]["since"] == "2030-12-03T11:47:00Z" and hourly["frequency"] == "hourly"
    daily = tl.prepare(DAILY, now)
    assert len(daily["items"]) + len(daily["deferred"]) > len(names) and daily["frequency"] == "daily"
    assert all(it.get("mode") == "events" for it in DAILY["items"] if it.get("frequency") == "hourly")


def test_deltas_rebuild_byte_for_byte_and_feed_every_reader(tmp_path):
    synthetic.build(tmp_path, days=5)
    before = {s.name: {it["name"]: tl.blob(s, it) for it in json.loads((s / "manifest.json").read_text())["items"] if it.get("file")}
              for s in tl.snapshots(tmp_path)}
    size = lambda: sum(f.stat().st_size for f in (tmp_path / "daily/snapshots").rglob("*") if f.is_file())
    start = size()
    c = tl.compact(tmp_path)
    assert c["sources"] > 0 and size() < start
    for s in tl.snapshots(tmp_path):
        tl.verify(s)
        m = json.loads((s / "manifest.json").read_text())
        for it in m["items"]:
            if it.get("file"):
                assert tl.blob(s, it) == before[s.name][it["name"]]
    for f in (tmp_path / "daily/ledger").iterdir():
        f.unlink()
    tl.diff_store(tmp_path)  # the ledger rebuilds from deltas the same way
    assert tl.compact(tmp_path)["sources"] == 0  # idempotent


def test_retention_keeps_dailies_90_days_then_weekly_bases(tmp_path):
    rows = {"cost_centers": ("finance_setup", "full", [cc("100")])}
    start = dt.date(2030, 1, 1)
    for i in range(120):
        d = start + dt.timedelta(days=i)
        _snap(tmp_path, f"{d:%Y%m%d}T0530_run{i}", rows)
    _snap(tmp_path, "20300430T1347_run999", rows, frequency="hourly")
    gone = tl.retain(tmp_path, today=dt.date(2030, 5, 1))
    left = [s.name for s in tl.snapshots(tmp_path)]
    assert "20300430T1347_run999" in left  # hourly kept 14 days
    old = [n for n in left if (dt.date(2030, 5, 1) - dt.datetime.strptime(n[:8], "%Y%m%d").date()).days > 90]
    assert old and len({tl._week(n) for n in old}) == len(old)  # one per ISO week
    assert all(dt.datetime.strptime(n[:8], "%Y%m%d").date().weekday() == 0 or n.startswith("20300101") for n in old)
    assert len(gone) == 120 - len(left) + 1
    gone = tl.retain(tmp_path, today=dt.date(2030, 5, 20))
    assert "20300430T1347_run999" in gone


def test_activity_and_usage_read_delta_snapshots(tmp_path):
    synthetic.build(tmp_path, days=4)
    sys.path.insert(0, str(ROOT))
    from activity import ledger as act
    before = act.capture_from_store(tmp_path)
    tl.compact(tmp_path, min_saving=0.0)
    after = act.capture_from_store(tmp_path)
    assert json.dumps(before, sort_keys=True) == json.dumps(after, sort_keys=True)


# ------------------------------------------------------------------ hourly snapshots beside daily ones (review)
def _with_hourly(tmp_path):
    _snap(tmp_path, "20301202T0530_run1", {"cost_centers": ("finance_setup", "full", [cc("100")])})
    _snap(tmp_path, "20301203T0530_run2", {"cost_centers": ("finance_setup", "full", [cc("100"), cc("300")])})
    _snap(tmp_path, "20301203T1347_run3", {"sign_ons": ("activity", "events", [{"workdayID": "so1"}])}, frequency="hourly")
    tl.diff_store(tmp_path)


def test_finance_drift_uses_the_newest_snapshot_that_read_the_source(tmp_path):
    _with_hourly(tmp_path)
    out = finance_drift.build(tmp_path, [{"name": "cc", "source": "cost_centers", "values": {"100": "A"}}])
    d = out["value_map_delta"][0]
    assert d["status"] == "red" and d["snapshot"] == "20301203T0530_run2" and d["unmapped"][0]["id"] == "300"
    assert {r["snapshot"] for r in out["reconciliation"]} == {"20301202T0530_run1", "20301203T0530_run2"}


def test_first_seen_survives_a_snapshot_removed_by_retention(tmp_path):
    _with_hourly(tmp_path)
    import shutil
    shutil.rmtree(tmp_path / "daily/snapshots/20301202T0530_run1")
    out = finance_drift.build(tmp_path, [{"name": "cc", "source": "cost_centers", "values": {}}])
    assert {u["id"]: u["new_since"] for u in out["value_map_delta"][0]["unmapped"]} == {"100": None, "300": "2030-12-03"}


def test_health_trend_skips_hourly_snapshots(tmp_path, monkeypatch):
    _with_hourly(tmp_path)
    import health_trend
    seen = []
    monkeypatch.setattr(health_trend, "adapt", lambda snap_dir, *a, **k: seen.append(Path(snap_dir).name) or 0)
    monkeypatch.setattr(health_trend, "settings_store", lambda store: None)
    try:
        health_trend.score_all(str(tmp_path))
    except Exception:
        pass  # scoring an empty store is not the point; which snapshots were read is
    assert "20301203T1347_run3" not in seen and seen


def test_retention_never_removes_a_base_still_in_use(tmp_path):
    rows = {"cost_centers": ("finance_setup", "full", [cc(str(i)) for i in range(400)])}
    more = {"cost_centers": ("finance_setup", "full", [cc(str(i)) for i in range(401)])}
    _snap(tmp_path, "20300107T0530_run2", rows)   # Monday: the week's base
    _snap(tmp_path, "20300108T0530_run3", more)
    assert tl.compact(tmp_path)["sources"] == 1
    _snap(tmp_path, "20300106T0530_run1", rows)   # ingested late, earlier in the same ISO week (a Sunday: other week)
    _snap(tmp_path, "20300107T0100_run0", rows)   # ingested late, now the week's first snapshot
    tl.retain(tmp_path, today=dt.date(2030, 6, 1))
    left = {s.name for s in tl.snapshots(tmp_path)}
    assert "20300107T0530_run2" in left
    s = tmp_path / "daily/snapshots/20300108T0530_run3"
    if s.exists():
        tl.verify(s)


def test_compact_tries_each_source_once(tmp_path):
    synthetic.build(tmp_path, days=3)
    tl.compact(tmp_path, min_saving=0.99)  # nothing saves 99%: every source is tried and marked
    marked = [it for s in tl.snapshots(tmp_path)[1:] for it in json.loads((s / "manifest.json").read_text())["items"]
              if it.get("file")]
    assert marked and all(it.get("delta_checked") for it in marked)


def test_page_folds_hourly_pairs_into_the_next_daily_pair():
    import subprocess
    js = ("import {dailyPairs} from './timeline/render.mjs';"
          "const p=[{to:'a',frequency:'daily',counts:{activity:{sign_ons:{event:2}}}},"
          "{to:'h1',frequency:'hourly',counts:{activity:{sign_ons:{event:3}}}},"
          "{to:'b',frequency:'daily',counts:{activity:{sign_ons:{event:1}}}},"
          "{to:'h2',frequency:'hourly',counts:{activity:{sign_ons:{event:4}}}}];"
          "console.log(JSON.stringify(dailyPairs(p).map(x=>[x.to,x.counts.activity.sign_ons.event])))")
    out = subprocess.run(["node", "--input-type=module", "-e", js], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [["a", 2], ["b", 4], ["h2", 4]]


def test_access_drift_and_release_version_ignore_hourly_and_read_deltas(tmp_path):
    import access_drift
    sys.path.insert(0, str(ROOT / "health"))
    import release
    pol = lambda g: {"domain_security_policies": ("security", "full",
                     [{"workdayID": "dp1", "domain": ref("Example Domain"), "viewAccess": [ref(x, x) for x in g],
                       "currentOMSVersion": ref("2030.01", "v")} | {f"pad{i}": i for i in range(50)}])}
    _snap(tmp_path, "20301202T0530_run1", pol(["A"]))
    _snap(tmp_path, "20301203T0530_run2", pol(["A", "B"]))
    _snap(tmp_path, "20301203T1347_run3", {"sign_ons": ("activity", "events", [{"workdayID": "so1"}])}, frequency="hourly")
    tl.compact(tmp_path, min_saving=0.0)
    d = access_drift.drift(tmp_path)
    assert [p["status"] for p in d["pairs"]] == ["ok"]
    assert release.service_version(str(tmp_path / "daily/snapshots/20301203T0530_run2")) == "2030.01"
