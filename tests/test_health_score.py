import importlib.util, os

spec = importlib.util.spec_from_file_location(
    "health_score", os.path.join(os.path.dirname(__file__), "..", "backlog", "health", "score.py"))
hs = importlib.util.module_from_spec(spec); spec.loader.exec_module(hs)

CAT = [
    {"id": "C1", "pillar": "config", "severity": 5},
    {"id": "C2", "pillar": "config", "severity": 2},
    {"id": "D1", "pillar": "data", "severity": 4},
    {"id": "D2", "pillar": "data", "severity": 1},
    {"id": "I1", "pillar": "integration", "severity": 3},
]


def snap(run, **st):
    return {"run_id": run, "extracted_at": run, "results": {k: {"status": v} for k, v in st.items()}}


ALL_GREEN = snap("r0", C1="green", C2="green", D1="green", D2="green", I1="green")


def test_perfect_tenant_scores_850():
    r = hs.score(CAT, ALL_GREEN)
    assert r["score"] == 850 and r["band"] == "Exceptional" and r["reason_codes"] == []


def test_all_red_scores_300_floor():
    r = hs.score(CAT, snap("r", C1="red", C2="red", D1="red", D2="red", I1="red"))
    assert r["uncapped"] == 300 and r["score"] == 300 and r["band"] == "Poor"


def test_severity5_red_caps_score():
    r = hs.score(CAT, snap("r", C1="red", C2="green", D1="green", D2="green", I1="green"))
    assert r["cap"] == 669 and r["capped_by"] == ["C1"] and r["score"] <= 669


def test_thin_file_not_scored():
    r = hs.score(CAT, snap("r", D2="green"))
    assert r["score"] is None and r["band"].startswith("Not scored")


def test_errors_lower_coverage_not_score():
    r = hs.score(CAT, snap("r", C1="green", C2="green", D1="green", D2="error", I1="green"))
    assert r["score"] == 850 and r["coverage"] < 1


def test_repeat_finding_weighs_more():
    s = lambda i: snap(f"r{i}", C1="green", C2="green", D1="red", D2="green", I1="green")
    first = hs.score(CAT, s(0))
    third = hs.score(CAT, s(2), [s(0), s(1)])
    assert third["score"] < first["score"]


def test_explain_sums_to_delta_and_names_the_fix():
    before = snap("r1", C1="green", C2="red", D1="amber", D2="green", I1="red")
    after = snap("r2", C1="green", C2="red", D1="green", D2="green", I1="green")
    e = hs.explain(CAT, before, after)
    assert e["delta"] > 0
    assert {m["check"] for m in e["moves"]} >= {"D1", "I1"}
    # per-check points explain the uncapped movement to within rounding
    assert abs(sum(m["points"] for m in e["moves"]) - e["uncapped_delta"]) <= 2


def test_reason_codes_order_by_points_lost():
    r = hs.score(CAT, snap("r", C1="green", C2="red", D1="red", D2="red", I1="green"))
    assert r["reason_codes"][0] == "D1"


def test_catalogue_is_well_formed_and_scores():
    import glob, json
    root = os.path.join(os.path.dirname(__file__), "..", "backlog", "health")
    cat = json.load(open(os.path.join(root, "checks.json")))
    checks = cat["checks"]
    ids = [c["id"] for c in checks]
    assert len(ids) == len(set(ids))
    assert all(c["pillar"] in hs.PILLAR_WEIGHTS and int(c["severity"]) in hs.SEVERITY_WEIGHT for c in checks)
    assert sum(int(c["severity"]) == 5 for c in checks) <= 0.15 * len(checks)
    # every persona check is merged into the catalogue or explicitly dropped
    persona = {c["id"] for p in glob.glob(os.path.join(root, "checks", "*.json")) for c in json.load(open(p))}
    covered = {s for c in checks for s in c["source_checks"]} | {d["id"] for d in cat.get("dropped", [])}
    assert persona <= covered
    # every check says why it matters, in six non-empty fields, with an impact area from the fixed list
    why = ("why_it_matters", "business_risk", "affected", "next_step", "source", "impact_area")
    areas = {"Compliance", "Financial accuracy", "Payroll accuracy", "Security", "Data quality",
             "Operational resilience", "Employee experience"}
    for c in checks:
        for k in why:
            assert isinstance(c.get(k), str) and c[k].strip(), f"{c['id']} has no {k}"
        assert c["impact_area"] in areas, f"{c['id']} impact_area {c['impact_area']!r}"
    green = {"results": {i: {"status": "green"} for i in ids}}
    assert hs.score(checks, green)["score"] == 850


def test_contributions_add_up_when_a_pillar_drops_out():
    s = snap("r", C1="green", C2="red", D1="amber", D2="green", I1="error")
    r = hs.score(CAT, s)
    assert abs(sum(r["contributions"].values()) - (r["uncapped"] - 850)) <= 1


def test_coverage_ignores_pillars_with_no_checks():
    data_only = [c for c in CAT if c["pillar"] == "data"]
    r = hs.score(data_only, snap("r", D1="green", D2="green"))
    assert r["coverage"] == 1 and r["score"] == 850


def test_unknown_pillar_rejected():
    import pytest
    with pytest.raises(ValueError):
        hs.score([{"id": "X", "pillar": "Data", "severity": 3}], snap("r", X="green"))


def test_explain_unscored_side_and_cap_lift():
    e = hs.explain(CAT, snap("a", C1="error"), ALL_GREEN)
    assert e["delta"] is None and e["uncapped_delta"] is None
    e = hs.explain(CAT, snap("b", C1="red", C2="green", D1="green", D2="green", I1="green"), ALL_GREEN)
    assert any("C1 no longer red" in n for n in e["notes"])


def test_bad_severity_and_status_rejected():
    import pytest
    with pytest.raises(ValueError):
        hs.score([{"id": "X", "pillar": "data", "severity": 3.7}], snap("r", X="green"))
    with pytest.raises(ValueError):
        hs.score(CAT, snap("r", C1="GREEN"))
