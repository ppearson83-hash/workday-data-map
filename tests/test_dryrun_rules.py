"""HR-019: the dry run's people-side rules carry the catalogue's check ids and the assessment's thresholds.

The Postgres side (the hook, the warnings, the reason on submit) is blueprint/core/tests/test_people_rules_dry_run.py.
"""
import copy, csv, json, sqlite3, sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "assessment" / "dryrun"), str(ROOT / "assessment")]
import build_rules_sql as b  # noqa: E402
import engine  # noqa: E402

DOC = json.loads(b.RULES.read_text(encoding="utf-8"))
CHECKS = b.assessment_checks()
CAT = b.catalogue()
MIGRATION = (ROOT / "blueprint" / "core" / "migrations" / "0045_people_rules_dry_run.sql").read_text(encoding="utf-8")


def test_the_committed_policy_file_is_current():
    assert b.main(["--check"]) == 0


def test_every_rule_is_a_catalogue_check_and_runs_in_the_hook():
    ids = {r["check_id"] for r in csv.DictReader(open(ROOT / "kb" / "library" / "assessment" / "checks.csv", encoding="utf-8"))}
    for r in DOC["rules"]:
        assert r["check_ref"] in ids, r["rule_id"]
        assert f"'{r['rule_id']}'" in MIGRATION, f"{r['rule_id']} is in rules.json but the SQL never evaluates it"
    # The HR-019 backlog item names these seven checks; each has at least one rule.
    assert {"ORG-01", "ORG-03", "ORG-05", "RW-03", "RW-04", "JA-01", "DQ-01"} <= {r["check_ref"] for r in DOC["rules"]}


def test_thresholds_equal_the_assessment_config_and_the_library():
    import library
    lib = library.load()
    for r in b.resolve(DOC):
        for name, src in next(x for x in DOC["rules"] if x["rule_id"] == r["rule_id"])["params"].items():
            if src["from"] != "assessment":
                continue
            chk, shared = CHECKS[r["assessment_check"]]
            want = library.thresholds(chk, shared)[src["key"]]
            want = want[src["index"]] if "index" in src else want
            assert r["params"][name] == want
            entry = lib["by_id"][chk["basis_ref"]]["thresholds"][src["key"]]
            assert r["params"][name] == (entry[src["index"]] if "index" in src else entry), r["rule_id"]


def test_a_rule_that_drifts_from_its_sources_is_refused():
    bad = copy.deepcopy(DOC)
    bad["rules"][0]["check_ref"] = "ORG-99"
    with pytest.raises(ValueError, match="not in the check catalogue"):
        b.resolve(bad)
    bad = copy.deepcopy(DOC)
    rule = next(r for r in bad["rules"] if r["rule_id"] == "HR019-ORG05-VACANCY-LOAD")
    rule["params"]["max_vacancy_share"]["text"] = "25%"
    with pytest.raises(ValueError, match="does not say"):
        b.resolve(bad)
    bad = copy.deepcopy(DOC)
    rule = next(r for r in bad["rules"] if r["rule_id"] == "HR019-ORG01-WIDE-SPAN")
    rule["assessment_check"] = "ASM-RW-01"
    with pytest.raises(ValueError, match="catalogue check RW-03"):
        b.resolve(bad)
    bad = copy.deepcopy(DOC)
    rule = next(r for r in bad["rules"] if r["rule_id"] == "HR019-ORG05-VACANCY-LOAD")
    rule["params"]["max_vacancy_share"]["value"] = 0.25          # the text still says 15%
    with pytest.raises(ValueError, match="says 0.15"):
        b.resolve(bad)
    bad = copy.deepcopy(DOC)
    bad["rules"][0]["title"] = "pay $people$ drift"
    with pytest.raises(ValueError, match="quote tag"):
        b.render(b.resolve(bad))
    bad = copy.deepcopy(DOC)
    bad["rules"][0]["why_it_matters"] = " "
    with pytest.raises(ValueError, match="no why_it_matters"):
        b.resolve(bad)


def test_one_threshold_change_moves_the_dry_run_and_the_assessment_together():
    # recent_years on ASM-RW-04 (pack and library) is the RW-04 rule's threshold in both places.
    checks = copy.deepcopy(CHECKS)
    checks["ASM-RW-04"][0]["params"]["recent_years"] = 10
    moved = {r["rule_id"]: r for r in b.resolve(DOC, checks=checks)}
    assert moved["HR019-RW04-ABOVE-INCUMBENTS"]["params"]["recent_years"] == 10
    assert "recent_years': 10" not in b.render(b.resolve(DOC))       # the committed file has the current value

    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE worker (id, profile, grade_profile, hire_date, pay_fte)")
    db.executemany("INSERT INTO worker VALUES (?, ?, ?, ?, ?)", [
        ("a", "ENG", "G2", "2019-01-01", 40000), ("b", "ENG", "G2", "2020-01-01", 42000),
        ("c", "ENG", "G2", "2021-06-01", 44000), ("n", "ENG", "G2", "2026-01-01", 50000)])
    two = engine.new_hire_premium(db, {"as_of": "2026-12-01", "recent_years": 2})
    ten = engine.new_hire_premium(db, {"as_of": "2026-12-01", "recent_years": 10})
    assert two["metric"] == 1 and ten["metric"] == 0      # nobody is "longer-serving" over a ten-year window


def test_the_hook_is_the_rules_only_and_leaves_hr_owned_code_alone():
    # HR-019 keeps to the dry-run and rule side: it wraps HR-002's functions and replaces none of their bodies.
    assert "create or replace" not in MIGRATION.lower()
    assert "rename to hr_event_plan_base" in MIGRATION and "rename to hr_event_submit" in MIGRATION
    assert "create trigger" not in MIGRATION.lower()
