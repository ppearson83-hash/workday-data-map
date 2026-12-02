"""ASM-003: privacy controls for pay equity and special-category checks (engine side).

Minimum cohort per pack, a suppression log without values, special-category fields kept out of evidence rows, logs
and model prompts, and a differencing guard between two runs."""
import copy, json, logging, pathlib, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assessment"))
import engine, synthetic  # noqa: E402

PEOPLE = json.loads((ROOT / "assessment/packs/people.json").read_text())
AS_OF = "2026-12-01"


def _row(i, **k):
    base = dict(id=f"X{i}", manager=None, org="O", mlevel=8, profile="P", family="F", is_manager=0, grade="G1",
                grade_profile="GP", compa_ratio=1.0, penetration=0.5, base_pay=50000, fte=1, gender="M",
                hire_date="2019-01-01", location="L", rating=3)
    base.update(k)
    return base


def _people(sizes, start=0, **k):
    """sizes: {location: head count}; ids are numbered from start."""
    rows, i = [], start
    for loc, n in sizes.items():
        for _ in range(n):
            rows.append(_row(i, location=loc, **k))
            i += 1
    return rows


def _check(rating=3, **k):
    c = {"id": "T-LOC", "pack": "T", "title": "People by location", "output_level": "aggregate",
         "basis": {"type": "heuristic", "source": "test"}, "green_max": 1000, "amber_max": 1000,
         "metric_sql": "SELECT COUNT(*) AS metric, COUNT(*) AS population FROM worker",
         "detail_sql": f"SELECT location, COUNT(*) AS n FROM worker WHERE rating >= {rating} GROUP BY location"}
    c.update(k)
    return c


def _pack(*checks, **k):
    return dict({"pack": "T", "title": "test", "version": "1", "checks": list(checks)}, **k)


def _shown(res, cid="T-LOC"):
    r = next(x for x in res["results"] if x["id"] == cid)
    return {d["location"]: d["n"] for d in r["detail"]}, r


def _walk(v):
    if isinstance(v, dict):
        for k, x in v.items():
            yield k
            yield from _walk(x)
    elif isinstance(v, list):
        for x in v:
            yield from _walk(x)
    else:
        yield v


# ---------- minimum cohort and the suppression log ----------

def test_a_cohort_of_one_is_suppressed_and_logged(caplog):
    rows = _people({"L1": 10, "L2": 8, "L3": 1})
    with caplog.at_level(logging.INFO, logger="assessment.privacy"):
        res = engine.run_pack(_pack(_check()), rows, AS_OF, "salt")
    shown, r = _shown(res)
    assert "L3" not in shown and all(n >= engine.MIN_COHORT for n in shown.values())
    assert "L2" not in shown  # secondary: total minus L1 would give L2 + L3, so L2 goes too
    assert shown == {"L1": 10} and r["suppressed_groups"] == 2
    reasons = [e["reason"] for e in res["suppression_log"] if e["check"] == "T-LOC"]
    assert any("minimum cohort" in x for x in reasons) and any("secondary" in x for x in reasons)
    assert caplog.records and all(rec.name == "assessment.privacy" for rec in caplog.records)
    text = json.dumps(res["suppression_log"]) + caplog.text
    assert "L3" not in text and "L2" not in text and "X18" not in text  # counts and reasons only, never values


def test_no_output_row_describes_a_small_cohort_in_the_people_pack():
    rows, _ = synthetic.build()
    res = engine.run_pack(PEOPLE, rows, AS_OF, "salt")
    for r in res["results"]:
        for d in r["detail"]:
            if "n" in d and d["n"] is not None:
                assert d["n"] >= engine.MIN_COHORT, (r["id"], d)
    assert res["privacy"]["min_cohort"] == engine.MIN_COHORT
    assert all(set(e) <= {"check", "reason", "groups"} for e in res["suppression_log"])


def test_minimum_cohort_is_set_per_pack():
    rows = _people({"L1": 12, "L2": 8, "L3": 6})
    assert _shown(engine.run_pack(_pack(_check()), rows, AS_OF, "s"))[0] == {"L1": 12, "L2": 8, "L3": 6}
    res = engine.run_pack(_pack(_check(), min_cohort=10), rows, AS_OF, "s")
    assert _shown(res)[0] == {"L1": 12}  # L3 (6) and L2 (8) are under 10
    assert res["privacy"]["min_cohort"] == 10
    for bad in (3, 4, 0, "10", 7.5, True):
        with pytest.raises(ValueError, match="min_cohort"):
            engine.run_pack(_pack(_check(), min_cohort=bad), rows, AS_OF, "s")


def test_the_pack_cohort_reaches_the_pay_equity_builtins():
    rows = [_row(i, gender="F" if i % 2 else "M", base_pay=40000 + 1000 * i, grade="G1") for i in range(14)]
    pe = [c for c in PEOPLE["checks"] if c["id"] in ("ASM-PE-01", "ASM-PE-02")]
    loose = {r["id"]: r for r in engine.run_pack(_pack(*pe), rows, AS_OF, "s")["results"]}
    tight = {r["id"]: r for r in engine.run_pack(_pack(*pe, min_cohort=8), rows, AS_OF, "s")["results"]}
    assert loose["ASM-PE-01"]["metric"] is not None and loose["ASM-PE-02"]["detail"]
    assert tight["ASM-PE-01"]["metric"] is None and tight["ASM-PE-02"]["detail"] == []  # 7 women, 7 men < 8
    assert "8 women and 8 men" in tight["ASM-PE-02"]["note"]


def test_a_special_category_check_on_a_tiny_population_is_withheld():
    rows = _people({"L1": 3})
    chk = _check(id="T-G", metric_sql="SELECT SUM(gender = 'F') AS metric, COUNT(*) AS population FROM worker",
                 detail_sql=None)
    r = engine.run_pack(_pack(chk), rows, AS_OF, "s")["results"][0]
    assert r["metric"] is None and r["status"] == "not_assessable"


# ---------- special-category fields ----------

def test_evidence_may_not_read_a_special_category_field():
    rows = _people({"L1": 10})
    sneaky = _check(output_level="restricted", detail_sql=None,
                    evidence_sql="SELECT id, gender AS g FROM worker WHERE rating > 2")
    with pytest.raises(ValueError, match="special-category"):
        engine.run_pack(_pack(sneaky), rows, AS_OF, "s")


def test_evidence_rows_may_not_carry_a_special_category_column():
    db = engine.load(engine.derive(engine.normalise(_people({"L1": 10}))))
    db.execute("CREATE VIEW v AS SELECT id, location AS ethnicity FROM worker")
    chk = _check(output_level="restricted", detail_sql=None, evidence_sql="SELECT * FROM v")
    with pytest.raises(ValueError, match="special-category"):
        engine.run_check(db, chk, AS_OF, "s")


def test_grouping_an_aggregate_by_gender_is_allowed():
    rows = _people({"L1": 6}, gender="F") + _people({"L1": 6}, start=6, gender="M")
    chk = _check(detail_sql="SELECT gender, COUNT(*) AS n FROM worker GROUP BY gender")
    r = engine.run_pack(_pack(chk), rows, AS_OF, "s")["results"][0]
    assert sorted(d["n"] for d in r["detail"]) == [6, 6]


def test_what_a_model_is_shown_has_no_special_category_data_evidence_or_hashes(caplog):
    rows, _ = synthetic.build()
    with caplog.at_level(logging.INFO, logger="assessment.privacy"):
        res = engine.run_pack(PEOPLE, rows, AS_OF, "salt")
    shown = engine.for_prompt(res)
    keys = {v for v in _walk(shown) if isinstance(v, str)}
    assert not (engine.SPECIAL_CATEGORY & set(k for r in shown["results"] for d in r["detail"] for k in d))
    assert not any(k in r for r in shown["results"] for k in engine.PROMPT_DROP | engine.SPECIAL_CATEGORY)
    assert "privacy" not in shown
    ids = {r["id"] for r in rows}
    assert not (ids & keys)
    hashes = {h for r in res["results"] for h in r.get("evidence", [])}
    assert hashes and not (hashes & keys)
    assert not (ids & set(caplog.text.split()))  # the privacy log names checks and reasons only


# ---------- differencing between two runs ----------

def test_a_threshold_change_is_refused_against_the_earlier_run():
    rows = _people({"L1": 10, "L2": 8, "L3": 6})
    rows[-1]["rating"] = 3  # one L3 person rated 3, the rest 4
    for r in rows[:-1]:
        r["rating"] = 4
    first = engine.run_pack(_pack(_check(rating=3)), rows, AS_OF, "s")
    assert _shown(first)[0] == {"L1": 10, "L2": 8, "L3": 6}
    alone = engine.run_pack(_pack(_check(rating=4)), rows, AS_OF, "s")
    assert _shown(alone)[0]["L3"] == 5  # without the guard: 6 - 5 names the one person rated 3
    second = engine.run_pack(_pack(_check(rating=4)), rows, AS_OF, "s", prior=first)
    shown, r = _shown(second)
    assert shown == {} and r["metric"] is None and "definition changed" in r["note"]
    assert second["privacy"]["compared_with"] == AS_OF


def test_a_date_change_suppresses_the_cell_that_moved_and_withholds_the_figure():
    rows = _people({"L1": 10, "L2": 8, "L3": 6}, rating=4)
    first = engine.run_pack(_pack(_check(rating=4)), rows, "2026-11-01", "s")
    later = copy.deepcopy(rows)
    later[-1]["rating"] = 3  # one L3 person's rating dropped by the second date; the population is the same
    shown, r = _shown(engine.run_pack(_pack(_check(rating=4)), later, "2026-12-01", "s", prior=first))
    assert "L3" not in shown and shown == {"L1": 10, "L2": 8}
    assert r["metric"] is None and "withheld" in r["note"]


def test_a_group_hidden_in_the_earlier_run_stays_hidden():
    first = engine.run_pack(_pack(_check()), _people({"A": 10, "B": 8, "C": 3, "D": 6}), "2026-11-01", "s")
    assert _shown(first)[0] == {"A": 10, "B": 8}  # C small, D hidden with it
    later = _people({"A": 15, "B": 9, "C": 3, "D": 6})  # B moves by 1; without the record D would be released
    shown, _ = _shown(engine.run_pack(_pack(_check()), later, "2026-12-01", "s", prior=first))
    assert "D" not in shown and "C" not in shown


def test_groups_keyed_by_a_number_are_compared_one_by_one():
    chk = _check(detail_sql="SELECT mlevel AS level, COUNT(*) AS n FROM worker GROUP BY mlevel")
    rows = _people({"L": 10}, mlevel=5) + _people({"L": 8}, start=10, mlevel=6) + _people({"L": 7}, start=20, mlevel=7)
    first = engine.run_pack(_pack(chk), rows, AS_OF, "s")
    assert len(first["privacy"]["checks"]["T-LOC"]["cells"]) == 3
    later = copy.deepcopy(rows)
    later[0]["mlevel"] = 6  # one person moves from level 5 to level 6
    r = engine.run_pack(_pack(chk), later, AS_OF, "s", prior=first)["results"][0]
    assert sorted(d["level"] for d in r["detail"]) == [7]


def test_a_withheld_run_keeps_the_last_release_as_the_baseline():
    rows = _people({"L1": 10, "L2": 8, "L3": 6})
    first = engine.run_pack(_pack(_check()), rows, "2026-10-01", "s")
    second = engine.run_pack(_pack(_check()), rows + _people({"L3": 1}, start=100), "2026-11-01", "s", prior=first)
    assert _shown(second)[1]["metric"] is None
    assert second["privacy"]["checks"]["T-LOC"] == first["privacy"]["checks"]["T-LOC"]
    third_rows = _people({"L1": 15, "L2": 9, "L3": 6})  # +6 against run 2, but L2 moved by 1 against run 1
    shown, _ = _shown(engine.run_pack(_pack(_check()), third_rows, "2026-12-01", "s", prior=second))
    assert "L2" not in shown


def test_category_gaps_recount_without_a_guarded_category():
    pe = [c for c in PEOPLE["checks"] if c["id"] == "ASM-PE-02"]
    def grade(g, n, start, gap):
        return [_row(start + i, grade=g, gender="F" if i % 2 else "M",
                     base_pay=50000 * ((1 - gap) if i % 2 else 1)) for i in range(n)]
    rows = grade("G1", 12, 0, 0.2) + grade("G2", 12, 100, 0.0)
    first = engine.run_pack(_pack(*pe), rows, AS_OF, "s")
    assert first["results"][0]["metric"] == 1
    later = grade("G1", 13, 0, 0.2) + grade("G2", 12, 100, 0.0)  # G1 moved by one person
    r = engine.run_pack(_pack(*pe), later, AS_OF, "s", prior=first)["results"][0]
    assert [d["category"] for d in r["detail"]] == ["G2 / GP"] and r["metric"] == 0 and r["population"] == 1


def test_group_rows_labelled_by_a_special_category_field_are_not_sent_to_a_model():
    rows = _people({"L1": 6}, gender="F") + _people({"L1": 6}, start=6, gender="M")
    chk = _check(detail_sql="SELECT gender AS grp, COUNT(*) AS n FROM worker GROUP BY gender")
    res = engine.run_pack(_pack(chk), rows, AS_OF, "s")
    assert res["results"][0]["detail"]
    shown = engine.for_prompt(res)["results"][0]
    assert shown["detail"] == [] and "special-category" in shown["note"]


def test_a_date_change_that_adds_one_person_withholds_the_check():
    rows = _people({"L1": 10, "L2": 8, "L3": 6})
    first = engine.run_pack(_pack(_check()), rows, "2026-11-01", "s")
    later = rows + [_row(99, location="L3", hire_date="2026-11-15")]
    second = engine.run_pack(_pack(_check()), later, "2026-12-01", "s", prior=first)
    _, r = _shown(second)
    assert r["metric"] is None and r["detail"] == [] and "subtracted" in r["note"]
    third = engine.run_pack(_pack(_check()), later + _people({"L1": 4}, start=200), "2026-12-01", "s", prior=first)
    assert _shown(third)[1]["metric"] is None  # L3 moved by 1, so the figure that counts it is withheld
    bigger = _people({"L1": 15, "L2": 8, "L3": 6})
    assert _shown(engine.run_pack(_pack(_check()), bigger, "2026-12-01", "s", prior=first))[1]["metric"] == 29


def test_a_swap_between_cells_suppresses_both_cells():
    rows = _people({"L1": 10, "L2": 8, "L3": 6})
    first = engine.run_pack(_pack(_check()), rows, AS_OF, "s")
    moved = copy.deepcopy(rows)
    moved[10]["location"] = "L3"  # one person moves from L2 to L3; the population is unchanged
    shown, _ = _shown(engine.run_pack(_pack(_check()), moved, AS_OF, "s", prior=first))
    assert shown == {"L1": 10}


def test_a_changed_pay_equity_threshold_is_withheld_against_the_earlier_run():
    rows, _ = synthetic.build()
    pe = [c for c in PEOPLE["checks"] if c["id"] == "ASM-PE-02"]
    first = engine.run_pack(_pack(*pe), rows, AS_OF, "s")
    assert first["results"][0]["detail"]
    changed = copy.deepcopy(pe)
    changed[0]["params"]["trigger"] = changed[0]["params"]["trigger"] / 2
    r = engine.run_pack(_pack(*changed), rows, AS_OF, "s", prior=first)["results"][0]
    assert r["metric"] is None and "definition changed" in r["note"]
    same = engine.run_pack(_pack(*pe), rows, AS_OF, "s", prior=first)["results"][0]
    assert same["metric"] == first["results"][0]["metric"]  # an unchanged rerun is released


def test_the_privacy_record_holds_only_released_sizes():
    res = engine.run_pack(_pack(_check()), _people({"L1": 10, "L2": 8, "L3": 1}), AS_OF, "s")
    cells = res["privacy"]["checks"]["T-LOC"]["cells"]
    assert list(cells.values()) == [10] and "L3" not in json.dumps(cells)


def test_prior_must_be_the_same_pack():
    rows = _people({"L1": 10})
    first = engine.run_pack(_pack(_check()), rows, AS_OF, "s")
    with pytest.raises(ValueError, match="same pack"):
        engine.run_pack(dict(_pack(_check()), pack="OTHER"), rows, AS_OF, "s", prior=first)
    with pytest.raises(ValueError, match="same pack"):
        engine.run_pack(_pack(_check()), rows, AS_OF, "s", prior={"pack": "T"})
