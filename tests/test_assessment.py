import json, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assessment"))
import engine, synthetic  # noqa: E402

PACK = json.loads((ROOT / "assessment/packs/people.json").read_text())


def _run(rows=None, salt="test-salt"):
    rows = rows if rows is not None else synthetic.build()[0]
    return {r["id"]: r for r in engine.run_pack(PACK, rows, "2026-12-01", salt)["results"]}


def _row(i, **k):
    base = dict(id=f"X{i}", manager=None, org="O", mlevel=8, profile="P", family="F", is_manager=0, grade="G1",
                grade_profile="GP", compa_ratio=1.0, penetration=0.5, base_pay=50000, fte=1, gender="M",
                hire_date="2019-01-01", location="L", rating=3)
    base.update(k)
    return base


def test_pack_is_well_formed():
    ids = [c["id"] for c in PACK["checks"]]
    assert len(ids) == len(set(ids))
    for c in PACK["checks"]:
        assert c["output_level"] in engine.LEVELS
        assert c["basis"]["type"] in ("benchmark", "regulation", "framework", "practice", "heuristic") and c["basis"]["source"]
        assert c["green_max"] <= c["amber_max"]
        assert len(c.get("why_it_matters", "")) > 40 and len(c.get("fix_hint", "")) > 20  # every finding says why and what to do
        assert ("builtin" in c) != ("metric_sql" in c)
        if "builtin" in c:
            assert c["builtin"] in engine.BUILTINS


def test_seeded_findings_are_detected():
    rows, expected = synthetic.build()
    res = _run(rows)
    wrong = {k: (res[k]["status"], v, res[k]["metric"]) for k, v in expected.items() if res[k]["status"] != v}
    assert not wrong, wrong


def test_category_gap_names_the_seeded_category():
    d = _run()["ASM-PE-02"]["detail"]
    hit = [x for x in d if x["at_or_over_trigger"]]
    assert [x["category"] for x in hit] == ["G4 / G4-Specialist"]
    assert abs(hit[0]["median_gap"] - 0.12) < 0.005


def test_layers_and_spans():
    rows = engine.derive(engine.normalise(synthetic.build()[0]))
    assert max(r["layer"] for r in rows) == 4
    assert sum(r["span"] == 1 for r in rows) == 3


def test_every_check_runs_and_is_deterministic():
    a, b = _run(), _run()
    assert a == b
    assert all(r["status"] in ("green", "amber", "red", "not_assessable") for r in a.values())


def test_no_ids_or_pay_above_restricted():
    raw_ids = {r["id"] for r in synthetic.build()[0]}
    for r in _run().values():
        blob = json.dumps(r)
        if r["output_level"] != "restricted":
            assert "evidence" not in r
            assert not any(i in blob for i in raw_ids)
            assert "base_pay" not in blob and "pay_fte" not in blob
        else:
            assert not any(i in blob for i in raw_ids)  # hashed only


def test_small_groups_are_suppressed():
    res = _run()["ASM-ORG-06"]  # detail by location; Dublin has 1 person
    assert all(d["n"] >= engine.MIN_COHORT for d in res["detail"])
    assert res["suppressed_groups"] >= 1


def test_too_few_people_is_not_assessable():
    rows = synthetic.build()[0][:12]
    res = _run(rows)
    assert res["ASM-PE-03"]["status"] == "not_assessable"
    assert res["ASM-PE-01"]["status"] in ("not_assessable", "green", "amber", "red")


def test_bad_output_level_is_refused():
    db = engine.load(engine.derive(engine.normalise(synthetic.build()[0])))
    chk = dict(PACK["checks"][0], output_level="public")
    try:
        engine.run_check(db, chk, "2026-12-01")
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_adjusted_gap_needs_five_of_each_gender():
    rows = [_row(i) for i in range(29)] + [_row(99, gender="F", base_pay=43210)]
    assert _run(rows)["ASM-PE-03"]["status"] == "not_assessable"


def test_category_gap_needs_five_of_each_gender():
    rows = [_row(i) for i in range(3)] + [_row(10, gender="F", base_pay=40000), _row(11, gender="F", base_pay=44000)]
    res = _run(rows)["ASM-PE-02"]
    assert res["detail"] == [] and res["suppressed_groups"] == 1 and res["status"] == "not_assessable"


def test_detail_without_group_size_or_with_pay_is_refused():
    db = engine.load(engine.derive(engine.normalise(synthetic.build()[0])))
    for sql in ("SELECT id, base_pay FROM worker", "SELECT org, COUNT(*) AS c FROM worker GROUP BY org"):
        chk = dict(PACK["checks"][0], detail_sql=sql)
        try:
            engine.run_check(db, chk, "2026-12-01")
        except ValueError:
            continue
        raise AssertionError(sql)


def test_new_hire_premium_ignores_blank_profiles_and_future_hires():
    rows = [_row(i, profile=None, grade_profile=None, base_pay=30000, hire_date="2015-01-01") for i in range(3)]
    rows += [_row(9, profile=None, grade_profile=None, base_pay=90000, hire_date="2026-06-01")]
    rows += [_row(20 + i, profile="Q", base_pay=30000, hire_date="2015-01-01") for i in range(3)]
    rows += [_row(29, profile="Q", base_pay=90000, hire_date="2027-06-01")]
    assert _run(rows)["ASM-RW-04"]["metric"] == 0


def test_deep_chain_and_cycle():
    rows = [_row(0)] + [_row(i, manager=f"X{i - 1}") for i in range(1, 1500)]
    assert max(r["layer"] for r in engine.derive(engine.normalise(rows))) == 1500
    cyc = engine.derive(engine.normalise([_row(1, manager="X2"), _row(2, manager="X1")]))
    assert sorted(r["layer"] for r in cyc) == [1, 2]


def test_gender_words_are_normalised():
    rows = engine.normalise([_row(1, gender="Female"), _row(2, gender="male")])
    assert [r["gender"] for r in rows] == ["F", "M"]


def test_evidence_hash_is_keyed():
    a = _run(salt="one")["ASM-ORG-02"]["evidence"]
    b = _run(salt="two")["ASM-ORG-02"]["evidence"]
    assert a and a != b


def _check(sql, level="aggregate"):
    db = engine.load(engine.derive(engine.normalise(synthetic.build()[0])))
    chk = dict(PACK["checks"][0], detail_sql=sql, output_level=level)
    return engine.run_check(db, chk, "2026-12-01")


def test_obvious_leak_shapes_are_refused_at_every_level():
    for level in engine.LEVELS:
        for sql in ("SELECT id AS measure, pay_fte*1 AS value FROM worker",
                    "SELECT id, base_pay FROM worker",
                    "SELECT org, GROUP_CONCAT(id) AS members, COUNT(*) AS n FROM worker GROUP BY org",
                    "SELECT org, MAX(base_pay) AS top, COUNT(*) AS n FROM worker GROUP BY org"):
            try:
                _check(sql, level)
            except ValueError:
                continue
            raise AssertionError((level, sql))


def test_secondary_suppression_hides_a_lone_suppressed_person():
    rows = synthetic.build()[0]  # grade G6 holds only the CEO
    res = _check("SELECT grade, COUNT(*) AS n, SUM(penetration > 1) AS above_max FROM worker GROUP BY grade")
    shown = {d["grade"] for d in res["detail"]}
    assert "G6" not in shown and res["suppressed_groups"] >= 2
    hidden = len(rows) - sum(d["n"] for d in res["detail"])
    assert hidden >= engine.MIN_COHORT


def test_gap_direction_is_reported():
    r = _run()["ASM-PE-01"]
    assert r["signed_metric"] is not None and abs(r["signed_metric"]) == r["metric"]


def test_reports_lead_with_insights_and_leak_nothing():
    import report, report_html
    rows = synthetic.build()[0]
    res = engine.run_pack(PACK, rows, "2026-12-01", "s")
    md, page = report.render(res), report_html.render(res)
    assert md.index("## Key insights") < md.index("## Scorecard")
    assert "Why it matters" in page and "What to do" in page and "<svg" in page
    for r in res["results"]:
        if r["status"] in ("red", "amber"):
            assert r["why_it_matters"] in md
    ids = {r["id"] for r in rows}
    assert not any(i in md or i in page for i in ids)
