"""ASM-012: rerun diffs between snapshots and between Workday releases."""
import copy, json, pathlib, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assessment" / "rerun"))
sys.path.insert(0, str(ROOT / "assessment"))
import rerun  # noqa: E402
import engine, synthetic  # noqa: E402

PACK = json.loads((ROOT / "assessment/packs/people.json").read_text())


def _row(i, **k):
    base = dict(id=f"X{i}", manager=None, org="O", mlevel=8, profile="P", family="F", is_manager=0, grade="G1",
                grade_profile="GP", compa_ratio=1.0, penetration=0.5, base_pay=50000, fte=1, gender="M",
                hire_date="2019-01-01", location="L", rating=3)
    base.update(k)
    return base


def _pack(*checks):
    return {"pack": "T", "title": "t", "version": "1", "checks": list(checks)}


def _count(cid, where, green=0, amber=0):
    return {"id": cid, "pack": "T", "title": cid, "output_level": "aggregate", "basis": {"type": "heuristic", "source": "t"},
            "green_max": green, "amber_max": amber, "why_it_matters": "why", "fix_hint": "fix",
            "metric_sql": f"SELECT SUM({where}) AS metric, COUNT(*) AS population FROM worker",
            "detail_sql": "SELECT location, COUNT(*) AS n FROM worker GROUP BY location"}


def _people(n_low, n=30):
    """n workers in two locations; the first n_low have compa_ratio 0.7."""
    return [_row(i, location="A" if i % 2 else "B", compa_ratio=0.7 if i < n_low else 1.0) for i in range(n)]


def test_two_snapshots_give_new_resolved_and_unchanged_findings():
    pack = _pack(_count("LOW", "compa_ratio < 0.8"), _count("HIGH", "compa_ratio > 1.2"), _count("ALL", "fte = 1", 100, 100))
    last = engine.run_pack(pack, _people(0), "2026-06-01", "s")
    rows = _people(6) + [_row(100 + i, location="A" if i % 2 else "B", compa_ratio=1.5) for i in range(10)]
    new = engine.run_pack(pack, rows, "2026-12-01", "s", prior=last)
    d = rerun.diff_findings(last, new)
    st = {r["id"]: r["state"] for r in d["findings"]}
    assert st["ALL"] == "unchanged"
    assert st["LOW"] == "new" and st["HIGH"] == "new"
    back = engine.run_pack(pack, _people(0, 40), "2027-06-01", "s", prior=new)
    st2 = {r["id"]: r["state"] for r in rerun.diff_findings(new, back)["findings"]}
    assert st2 == {"LOW": "resolved", "HIGH": "resolved", "ALL": "unchanged"}
    assert set(d["counts"]) >= {"new", "resolved", "unchanged", "withheld"}


def test_the_synthetic_tenant_reruns_and_a_fix_resolves_its_finding():
    rows, _ = synthetic.build()
    last = engine.run_pack(PACK, rows, "2026-06-01", "s")
    fixed = copy.deepcopy(rows)
    for r in fixed:
        r["grade_profile"] = r.get("grade_profile") or "GP-fixed"
        r["grade"] = r.get("grade") or "G-fixed"
    new = engine.run_pack(PACK, fixed, "2026-12-01", "s", prior=last)
    d = rerun.diff_findings(last, new)
    assert d["counts"]["unchanged"] > 5
    assert sum(d["counts"].values()) == len(PACK["checks"])
    md = rerun.findings_md(d)
    assert md.index("## Key insights") < md.index("## Findings")


def test_a_diff_needs_the_new_run_guarded_against_the_last():
    pack = _pack(_count("LOW", "compa_ratio < 0.8"))
    last = engine.run_pack(pack, _people(0), "2026-06-01", "s")
    unguarded = engine.run_pack(pack, _people(6), "2026-12-01", "s")
    with pytest.raises(ValueError, match="prior"):
        rerun.diff_findings(last, unguarded)
    other = engine.run_pack(pack, _people(0, 40), "2026-06-01", "s")  # same date, different run
    with pytest.raises(ValueError, match="prior"):
        rerun.diff_findings(other, engine.run_pack(pack, _people(6), "2026-12-01", "s", prior=last))
    mid = engine.run_pack(pack, _people(0, 40), "2026-09-01", "s", prior=last)
    late = engine.run_pack(pack, _people(0, 50), "2026-12-01", "s", prior=last)
    with pytest.raises(ValueError, match="prior"):  # a run released in between must be the one compared with
        rerun.diff_findings(mid, late)


def test_the_diff_never_reveals_a_suppressed_change():
    """One person joins location A: the guard withholds the figure, and the diff reports it withheld, not changed."""
    pack = _pack(_count("ALL", "fte = 1", 100, 100))
    last = engine.run_pack(pack, _people(0), "2026-06-01", "s")
    new = engine.run_pack(pack, _people(0) + [_row(999, location="A")], "2026-12-01", "s", prior=last)
    r = rerun.diff_findings(last, new)["findings"][0]
    assert r["state"] == "withheld" and "metric_change" not in r and "groups" not in r
    bigger = engine.run_pack(pack, _people(0) + [_row(900 + i, location="A") for i in range(6)], "2026-12-01", "s", prior=last)
    r = rerun.diff_findings(last, bigger)["findings"][0]
    assert r["metric_change"] == 6
    assert r["groups"]["changed"] == [{"location": "A", "change": {"n": 6}}]  # a move of the cohort size or more


def test_a_catalog_change_is_reported_against_the_checks_it_affects(tmp_path):
    old = {"release": "2026R1", "column_refs": ["worker.compa_ratio", "worker.gender", "supervisory_organization.worker_count",
                                                "supervisory_organization.supervisory_manager"],
           "op_ids": ["Human_Resources.get_organizations", "Staffing.Get_Role_Assignments_For_Role_Assigners"]}
    new = {"release": "2026R2", "column_refs": ["worker.compa_ratio", "worker.gender", "supervisory_organization.supervisory_manager",
                                                "supervisory_organization.span_band"],
           "op_ids": ["Human_Resources.get_organizations"]}
    d = rerun.catalog_diff(old, new)
    assert d["columns"]["removed"] == ["supervisory_organization.worker_count"] and d["columns"]["added"] == 1
    assert d["operations"]["removed"] == ["Staffing.Get_Role_Assignments_For_Role_Assigners"]
    org01 = next(a for a in d["checks_affected"] if a["check"] == "ORG-01")
    assert org01["impact"] == "breaks" and "supervisory_organization.worker_count" in org01["columns_removed"]
    assert "Staffing.Get_Role_Assignments_For_Role_Assigners" in org01["operations_removed"]
    assert "supervisory_organization.span_band" in org01["new_columns_on_its_tables"]
    assert d["checks_affected"][0]["impact"] == "breaks"  # broken checks first
    assert "checks lose a column" in rerun.catalog_md(d)


def test_the_catalog_snapshot_reads_the_published_map():
    snap = rerun.catalog_snapshot("now")
    assert len(snap["column_refs"]) > 10000 and len(snap["op_ids"]) > 100
    assert rerun.catalog_diff(snap, snap)["checks_affected"] == []


def test_the_cli_runs_with_prior_and_diffs(tmp_path):
    pack = _pack(_count("LOW", "compa_ratio < 0.8"))
    (tmp_path / "pack.json").write_text(json.dumps(pack))
    for name, rows in (("a.tsv", _people(0)), ("b.tsv", _people(0))):
        with open(tmp_path / name, "w") as f:
            f.write("\t".join(engine.SCHEMA) + "\n")
            for r in rows:
                f.write("\t".join("" if r[k] is None else str(r[k]) for k in engine.SCHEMA) + "\n")
    rerun.main(["run", str(tmp_path / "pack.json"), str(tmp_path / "a.tsv"), "2026-06-01", str(tmp_path / "a.json")])
    rerun.main(["run", str(tmp_path / "pack.json"), str(tmp_path / "b.tsv"), "2026-12-01", str(tmp_path / "b.json"),
                "--prior", str(tmp_path / "a.json")])
    d = rerun.diff_findings(json.loads((tmp_path / "a.json").read_text()), json.loads((tmp_path / "b.json").read_text()))
    assert d["counts"]["unchanged"] == 1


def test_operations_match_across_the_map_and_catalogue_spellings():
    snap = rerun.catalog_snapshot("now")
    cut = dict(snap, release="next", op_ids=[o for o in snap["op_ids"] if o != "human_resources.get_organizations"])
    assert len(cut["op_ids"]) == len(snap["op_ids"]) - 1
    d = rerun.catalog_diff(snap, cut)
    broken = {a["check"] for a in d["checks_affected"] if a["impact"] == "breaks"}
    assert {"ORG-01", "ORG-02"} <= broken
    assert rerun.canonical_op("Human Resources", "human_resources_get_organizations") == \
        rerun.canonical_op("Human_Resources", "get_organizations")


def test_a_figure_recounted_after_the_guard_is_not_compared():
    pe = [c for c in PACK["checks"] if c["id"] == "ASM-PE-02"]
    def grade(g, n, start, gap):
        return [_row(start + i, grade=g, gender="F" if i % 2 else "M",
                     base_pay=50000 * ((1 - gap) if i % 2 else 1)) for i in range(n)]
    pack = {"pack": "T", "title": "t", "version": "1", "checks": pe}
    last = engine.run_pack(pack, grade("G1", 12, 0, 0.2) + grade("G2", 12, 100, 0.0), "2026-06-01", "s")
    new = engine.run_pack(pack, grade("G1", 13, 0, 0.2) + grade("G2", 12, 100, 0.0), "2026-12-01", "s", prior=last)
    r = rerun.diff_findings(last, new)["findings"][0]
    assert r["state"] == "withheld" and "metric_change" not in r and "subtracted" in r["note"]


def test_special_category_group_labels_stay_out_of_the_diff():
    chk = dict(_count("G", "fte = 1", 100, 100), detail_sql="SELECT gender AS grp, COUNT(*) AS n FROM worker GROUP BY gender")
    rows = [_row(i, gender="F" if i % 2 else "M") for i in range(20)]
    last = engine.run_pack(_pack(chk), rows, "2026-06-01", "s")
    new = engine.run_pack(_pack(chk), rows + [_row(100 + i, gender="F") for i in range(6)], "2026-12-01", "s", prior=last)
    r = rerun.diff_findings(last, new)["findings"][0]
    assert r["groups"]["changed"] == 1 and "F" not in json.dumps(r["groups"])
