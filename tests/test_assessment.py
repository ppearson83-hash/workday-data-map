import json, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assessment"))
import engine, synthetic  # noqa: E402

PACK = json.loads((ROOT / "assessment/packs/people.json").read_text())


def _run(rows=None):
    rows = rows if rows is not None else synthetic.build()[0]
    return {r["id"]: r for r in engine.run_pack(PACK, rows, "2026-12-01")["results"]}


def test_pack_is_well_formed():
    ids = [c["id"] for c in PACK["checks"]]
    assert len(ids) == len(set(ids))
    for c in PACK["checks"]:
        assert c["output_level"] in engine.LEVELS
        assert c["basis"]["type"] in ("benchmark", "regulation", "heuristic") and c["basis"]["source"]
        assert c["green_max"] <= c["amber_max"]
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
