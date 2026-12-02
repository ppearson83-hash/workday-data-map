import copy, importlib.util, json, os

import pytest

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
    cfg = hs.load_config()
    assert all(c["pillar"] in cfg["pillar_weights"] and str(c["severity"]) in cfg["severity_weights"] for c in checks)
    assert cat["scoring_version"] == cfg["scoring_version"]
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
    r = hs.score(cat, green)
    assert len(ids) == 140 and (r["score"], r["band"], r["coverage"]) == (850, "Exceptional", 1.0)
    assert r["catalogue_version"] == cat["catalogue_version"] and r["scoring_version"] == cfg["scoring_version"]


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


# ---- TH-001: shared fixtures (the JS twin scores the same file in mcp/test/score.test.js) ----------------------

ROOT = os.path.join(os.path.dirname(__file__), "..")
CASES_PATH = os.path.join(ROOT, "tests", "fixtures", "health", "score_cases.json")
FUNCTIONS = {"score": hs.score, "explain": hs.explain, "run_record": hs.run_record, "restate": hs.restate,
             "explain_runs": hs.explain_runs}


def _merge(base, patch):
    out = copy.deepcopy(base)
    for k, v in patch.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


def _resolver(refs):
    def resolve(x):
        if isinstance(x, str) and x.startswith("@"):
            return copy.deepcopy(refs[x[1:]])
        if isinstance(x, list):
            return [resolve(v) for v in x]
        if isinstance(x, dict):
            if "$call" in x:
                return FUNCTIONS[x["$call"]["fn"]](*resolve(x["$call"]["args"]))
            if "$config" in x:
                return _merge(hs.load_config(), x["$config"])
            if "$all" in x:
                snap = {k: v for k, v in x.items() if not k.startswith("$")}
                snap["results"] = {c["id"]: {"status": x["$all"]} for c in resolve(x["$of"])["checks"]}
                for cid, v in x.get("$set", {}).items():
                    if v is None:
                        snap["results"].pop(cid, None)
                    else:
                        snap["results"][cid] = {"status": v} if isinstance(v, str) else v
                return snap
            return {k: resolve(v) for k, v in x.items()}
        return x
    return resolve


def _fixture():
    doc = json.load(open(CASES_PATH, encoding="utf-8"))
    refs = dict(doc["refs"], real=json.load(open(os.path.join(ROOT, "backlog", "health", "checks.json"), encoding="utf-8")))
    return doc, _resolver(refs)


def _run_case(case, resolve):
    try:
        out = FUNCTIONS[case["fn"]](*resolve(case["args"]))
    except ValueError as e:
        return {"error": type(e).__name__}
    out = json.loads(json.dumps(out))
    return {k: out[k] for k in case["only"]} if "only" in case else out


DOC, RESOLVE = _fixture()
BY_NAME = {c["name"]: c for c in DOC["cases"]}


def test_fixture_expectations_are_current():
    """UPDATE_HEALTH_FIXTURES=1 rewrites `expect` from score.py; review the diff before committing it."""
    if os.environ.get("UPDATE_HEALTH_FIXTURES"):
        for c in DOC["cases"]:
            c["expect"] = _run_case(c, RESOLVE)
        with open(CASES_PATH, "w", encoding="utf-8") as f:
            json.dump(DOC, f, indent=1, ensure_ascii=False); f.write("\n")
    assert len(BY_NAME) == len(DOC["cases"]) and all("expect" in c for c in DOC["cases"])


@pytest.mark.parametrize("name", list(BY_NAME))
def test_shared_fixture_case(name):
    case = BY_NAME[name]
    assert _run_case(case, RESOLVE) == case["expect"]


def _expect(prefix):
    (case,) = [c for c in DOC["cases"] if c["name"].startswith(prefix)]
    return case["expect"]


def test_ac1_all_87_green_is_850_exceptional_at_full_coverage():
    e = _expect("real: all 87 green")
    assert (e["score"], e["band"], e["coverage"], e["cap"], e["not_tested"]) == (850, "Exceptional", 1.0, None, [])


def test_ac2_severity5_red_caps_at_669_and_three_at_579():
    one, three = _expect("real: one open severity-5 red"), _expect("real: three open severity-5 reds")
    assert (one["score"], one["cap"], one["capped_by"], one["band"]) == (669, 669, ["HC-C-001"], "Fair")
    assert (three["score"], three["cap"], len(three["capped_by"]), three["band"]) == (579, 579, 3, "Poor")
    assert one["uncapped"] > 669 and three["uncapped"] > 579  # the cap, not the average, sets the score


def test_ac3_restating_under_a_changed_catalogue_writes_a_new_row_and_keeps_the_original():
    r = RESOLVE
    original = hs.run_record(r("@small"), r({"$all": "green", "$of": "@small", "$set": {"C1": "red"}, "run_id": "r1"}), r("@p1"))
    assert original["catalogue_version"] == "t1" and original["scoring_version"] == hs.load_config()["scoring_version"]
    assert original["score"]["catalogue_version"] == "t1" and original["restated"] is False
    before = copy.deepcopy(original)
    new = hs.restate(original, r("@small_v2"), restated_at="2026-12-02T10:00:00Z")
    assert original == before                                    # untouched
    assert new is not original and new["restated"] is True and new["catalogue_version"] == "t2"
    assert new["restates"]["catalogue_version"] == "t1" and new["results"] == original["results"]
    assert new["results"] is not original["results"]
    assert [x["check"] for x in new["score"]["not_tested"]] == ["D3"]  # the new check shows as not tested, not as a fall


def test_ac4_thin_run_is_not_scored_and_never_a_number():
    e = _expect("real: under 60%")
    assert e["band"] == "Not scored" and 0 < e["coverage"] < 0.6
    assert e["score"] is None and e["uncapped"] is None and all(p["score"] is None for p in e["pillars"].values())


def test_ac5_config_file_drives_the_score(tmp_path):
    snap_ = RESOLVE({"$all": "green", "$of": "@small", "$set": {"D1": "amber", "C2": "amber"}})
    base = hs.score(RESOLVE("@small"), snap_)
    cfg = copy.deepcopy(hs.load_config())
    assert set(cfg) >= {"scoring_version", "pillar_weights", "severity_weights", "caps", "status_credit"}
    cfg["scoring_version"], cfg["status_credit"]["amber"] = "2.0-test", 0.25
    path = tmp_path / "scoring.json"
    path.write_text(json.dumps(cfg))
    changed = hs.score(RESOLVE("@small"), snap_, config=hs.load_config(str(path)))  # another file, same code
    assert changed["score"] < base["score"] and changed["scoring_version"] == "2.0-test"
    assert _expect("config: amber credit 0.25")["score"] == changed["score"]
    assert _expect("config: caps changed")["score"] == 500
    with pytest.raises(ValueError):
        hs.score(RESOLVE("@small"), snap_, config=dict(cfg, min_coverage=7))


def test_ac6_untested_severity5_check_caps_and_is_listed_with_its_reason():
    for prefix, status, reason in (("real: all that ran is green but one severity-5 check is skipped", "skipped", "skipped: no consent or no data source"),
                                   ("real: the same with the severity-5 check errored", "error", "error: the query failed (ToolError)"),
                                   ("real: the same with no result at all", "skipped", "no result in this run")):
        e = _expect(prefix)
        assert e["score"] <= 669 and e["cap"] == 669 and e["not_tested_cap_by"] == ["HC-D-014"] and e["capped_by"] == []
        assert e["pillars"]["data"]["health"] == 1.0  # every check that ran is green
        assert e["not_tested"] == [{"check": "HC-D-014", "pillar": "data", "severity": 5, "status": status, "reason": reason, "caps": True}]
    assert _expect("real: all 87 green")["score"] == 850  # the same fixture with the check green
    low = _expect("real: a skipped severity-4 check")
    assert low["score"] == 850 and low["cap"] is None and low["not_tested"][0]["caps"] is False


def test_ac7_framework_table_not_run_line_and_disclaimer():
    e = _expect("real: mixed run")
    table = {row["framework"]: row for row in e["frameworks"]}
    sox = table["SOX 404"]
    assert sox["checks"] == sox["tested"] + sox["not_tested"] and sox["tested"] == sox["passed"] + sox["amber"] + sox["failed"]
    assert sox["failed"] >= 1 and sox["not_tested"] >= 1 and {"SOC 1", "SOC 2", "GDPR", "Other"} <= set(table)
    checks = {c["id"]: c for c in json.load(open(os.path.join(ROOT, "backlog", "health", "checks.json")))["checks"]}
    assert sox["checks"] == sum(any(f.startswith("SOX 404") for f in c["frameworks"]) for c in checks.values())
    line = e["not_run"]["line"]
    assert line.startswith("People and payroll checks not run: ")
    named = [i for g in e["not_run"]["groups"] for i in g["checks"]]
    assert named and all(i in line and checks[i]["domain"] in ("hr_compliance", "payroll") for i in named)
    assert e["disclaimer"] == hs.DISCLAIMER == "This score is a diagnostic of the checks that ran. It is not an audit opinion."
    assert _expect("real: all 87 green")["not_run"]["line"] == "People and payroll checks not run: none."


def test_ac8_records_store_the_parameter_set_and_explain_refuses_until_restated():
    r = RESOLVE
    cat = r("@small")
    old = hs.run_record(cat, r({"$all": "green", "$of": "@small", "$set": {"C1": "red"}, "run_id": "r1"}), r("@p1"))
    assert old["parameter_set"] == {"materiality": {"overall": 50000, "per_company": {"DE01": 7500.5, "UK01": 10000}},
                                    "currency": "GBP", "set_by": "finance.controller", "set_at": "2026-11-30T09:00:00Z"}
    new = hs.run_record(cat, r({"$all": "green", "$of": "@small", "run_id": "r2"}), r("@p2"))
    with pytest.raises(hs.NotComparable):
        hs.explain_runs(cat, old, new)
    before = copy.deepcopy(old)
    restated = hs.restate(old, cat, r("@p2"), restated_at="2026-12-02")
    assert old == before and restated["restated"] is True and restated["parameter_set"]["materiality"]["overall"] == 25000
    assert restated["restates"]["parameter_set"] == old["parameter_set"]
    assert hs.explain_runs(cat, restated, new)["delta"] > 0
    for bad in (None, {}, dict(r("@p1"), currency="gbp"), dict(r("@p1"), set_by=" "), dict(r("@p1"), set_at="yesterday"),
                dict(r("@p1"), materiality={"overall": True}), dict(r("@p1"), materiality={"overall": 1, "per_company": {"UK01": "x"}})):
        with pytest.raises(ValueError):
            hs.run_record(cat, r({"$all": "green", "$of": "@small"}), bad)


def test_parameter_set_limits_per_company_size():
    base = {"materiality": {"overall": 1}, "currency": "GBP", "set_by": "controller", "set_at": "2026-12-01"}
    ok = copy.deepcopy(base); ok["materiality"]["per_company"] = {f"C{i}": 1 for i in range(hs.PER_COMPANY_MAX)}
    assert len(hs.check_parameter_set(ok)["materiality"]["per_company"]) == hs.PER_COMPANY_MAX
    many = copy.deepcopy(base); many["materiality"]["per_company"] = {f"C{i}": 1 for i in range(hs.PER_COMPANY_MAX + 1)}
    with pytest.raises(ValueError):
        hs.check_parameter_set(many)
    long_key = copy.deepcopy(base); long_key["materiality"]["per_company"] = {"x" * (hs.COMPANY_KEY_MAX + 1): 1}
    with pytest.raises(ValueError):
        hs.check_parameter_set(long_key)
