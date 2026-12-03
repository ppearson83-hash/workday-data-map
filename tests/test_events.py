"""ASM-011: the event and transaction layer (business process history, close, journals, time blocks)."""
import copy, csv, json, pathlib, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assessment"))
sys.path.insert(0, str(ROOT / "assessment" / "events"))
import engine, synthetic  # noqa: E402
import synthetic_events  # noqa: E402

PACK = json.loads((ROOT / "assessment/packs/events.json").read_text())
AS_OF = "2026-12-01"


def _run(extra=None, rows=None):
    rows = rows or synthetic.build()[0]
    extra = extra if extra is not None else synthetic_events.build(rows, AS_OF)[0]
    return {r["id"]: r for r in engine.run_pack(PACK, rows, AS_OF, "s", extra=extra)["results"]}


def test_planted_cycle_time_and_leakage_findings_are_detected():
    rows = synthetic.build()[0]
    extra, expected = synthetic_events.build(rows, AS_OF)
    res = _run(extra, rows)
    assert {k: res[k]["status"] for k in expected} == expected
    assert sum(r["metric"] is not None for r in res.values()) >= 4  # at least four cycle-time or leakage checks run


def test_the_extract_records_who_each_step_waited_on():
    extra, _ = synthetic_events.build(synthetic.build()[0], AS_OF)
    assert set(engine.EXTRA["bp_step"]) >= {"waiting_on", "absent_no_delegate"}
    owners = {r["waiting_on"] for r in extra["bp_step"]}
    assert {"manager", "hr_partner", "finance_partner", "employee"} <= owners
    bp02 = _run(extra)["ASM-EV-BP-02"]
    by_owner = {}
    for d in bp02["detail"]:
        by_owner[d["waiting_on"]] = by_owner.get(d["waiting_on"], 0) + d["over_a_week"]
    assert by_owner["manager"] > 0 and by_owner["hr_partner"] > 0 and by_owner["employee"] == 0
    assert sum(d["days_absent_no_delegate"] for d in bp02["detail"]) > 0  # waits on an absent approver are split out


def test_open_steps_age_to_the_run_date():
    rows = synthetic.build()[0]
    step = {"process": "Hire", "instance": "H-1", "step": "Manager approval", "step_order": 1, "waiting_on": "manager",
            "approver": "m-1", "absent_no_delegate": 0, "started": "2026-11-01", "completed": "", "outcome": "open"}
    extra = {"bp_step": [dict(step, instance=f"H-{i}") for i in range(6)]}
    assert _run(extra, rows)["ASM-EV-BP-02"]["metric"] == 1.0  # open for 30 days at the run date


def test_no_output_row_names_a_worker_and_small_groups_are_suppressed():
    rows = synthetic.build()[0]
    extra, _ = synthetic_events.build(rows, AS_OF)
    one = next(w for w in rows if w["org"] == "Dept4" and not w.get("is_manager"))
    extra["time_block"] += [{"worker": one["id"], "project": "PRJ-SOLO", "work_date": "2026-11-02", "hours": 8,
                             "billable": 1, "billed": 0}]
    res = _run(extra, rows)
    ids = {w["id"] for w in rows}
    text = json.dumps(res)
    assert not any(i in text for i in ids)
    assert "PRJ-SOLO" not in json.dumps(res["ASM-EV-PSA-03"]["detail"])  # a one-person project is suppressed
    assert all(d.get("n", 99) >= engine.MIN_COHORT for r in res.values() for d in r["detail"])


def test_event_tables_are_validated():
    rows = synthetic.build()[0]
    with pytest.raises(ValueError, match="unknown event table"):
        engine.run_pack(PACK, rows, AS_OF, "s", extra={"payroll": []})
    with pytest.raises(ValueError, match="unexpected columns"):
        engine.run_pack(PACK, rows, AS_OF, "s", extra={"journal": [{"journal": "J", "period": "P", "posted": "2026-01-01",
                                                                     "source": "manual", "amount": 5}]})
    with pytest.raises(ValueError, match="waiting_on"):
        engine.run_pack(PACK, rows, AS_OF, "s", extra={"bp_step": [{"process": "X", "waiting_on": "boss"}]})


def test_without_event_tables_the_checks_are_not_assessable_and_people_packs_still_run():
    res = _run(extra={})
    assert all(r["status"] == "not_assessable" for r in res.values())
    people = json.loads((ROOT / "assessment/packs/people.json").read_text())
    assert engine.run_pack(people, synthetic.build()[0], AS_OF, "s")["results"]


def test_fixing_the_close_moves_fin03_to_green():
    rows = synthetic.build()[0]
    extra, _ = synthetic_events.build(rows, AS_OF)
    import datetime
    for c in extra["period_close"]:
        c["closed"] = (datetime.date.fromisoformat(c["period_end"]) + datetime.timedelta(days=4)).isoformat()
    assert _run(extra, rows)["ASM-EV-FIN-03"]["status"] == "green"


def test_every_event_check_names_its_catalogue_row_and_history_need():
    cat = {r["check_id"]: r for r in csv.DictReader(open(ROOT / "kb/library/assessment/checks.csv", encoding="utf-8"))}
    for c in PACK["checks"]:
        assert c["catalogue_ref"] in cat, c["id"]
        assert len(c["why_it_matters"]) > 40 and len(c["fix_hint"]) > 20


# ---------- review fixes ----------

def test_a_step_one_person_handles_is_never_shown_on_its_own():
    rows = synthetic.build()[0]
    extra, _ = synthetic_events.build(rows, AS_OF)
    for r in extra["bp_step"]:
        if r["waiting_on"] == "hr_partner":
            r["approver"] = "hr_partner-only"  # one HR partner handles every HR step
    bp02 = _run(extra, rows)["ASM-EV-BP-02"]
    assert not any(d["waiting_on"] == "hr_partner" for d in bp02["detail"])
    assert all(d["n"] >= engine.MIN_COHORT for d in bp02["detail"])


def test_text_values_from_a_csv_give_the_same_results():
    rows = synthetic.build()[0]
    extra, expected = synthetic_events.build(rows, AS_OF)
    as_text = {t: [{k: str(v) for k, v in r.items()} for r in rs] for t, rs in extra.items()}
    a, b = _run(extra, rows), _run(as_text, rows)
    assert {k: b[k]["metric"] for k in expected} == {k: a[k]["metric"] for k in expected}


def test_timestamps_read_as_dates():
    rows = synthetic.build()[0]
    extra, _ = synthetic_events.build(rows, AS_OF)
    base = _run(extra, rows)["ASM-EV-FIN-15"]["metric"]
    for j in extra["journal"]:
        j["posted"] = j["posted"] + "T09:00:00"
    assert _run(extra, rows)["ASM-EV-FIN-15"]["metric"] == base


def test_bad_flags_duplicate_periods_and_orphan_journals_are_refused():
    rows = synthetic.build()[0]
    extra, _ = synthetic_events.build(rows, AS_OF)
    bad = copy.deepcopy(extra)
    bad["time_block"][0]["billable"] = "yes"
    with pytest.raises(ValueError, match="0 or 1"):
        _run(bad, rows)
    dup = copy.deepcopy(extra)
    dup["period_close"].append(dict(dup["period_close"][0]))
    with pytest.raises(ValueError, match="once"):
        _run(dup, rows)
    orphan = copy.deepcopy(extra)
    orphan["journal"].append({"journal": "MJ-X", "period": "1999-01", "posted": "1999-02-01", "source": "manual"})
    with pytest.raises(ValueError, match="period_close"):
        _run(orphan, rows)
    leak = copy.deepcopy(extra)
    leak["bp_step"][0]["approver"] = rows[3]["id"]
    with pytest.raises(ValueError, match="pseudonymous"):
        _run(leak, rows)


def test_leakage_is_measured_against_hours_old_enough_to_bill():
    rows = synthetic.build()[0]
    tb = [{"worker": w["id"], "project": "P", "work_date": d, "hours": 8, "billable": 1, "billed": b}
          for w in rows[:6] for d, b in (("2026-09-01", 0), ("2026-09-02", 1), ("2026-11-28", 0))]
    assert _run({"time_block": tb}, rows)["ASM-EV-PSA-03"]["metric"] == 0.5  # recent unbilled hours are not leakage yet


def test_journals_during_close_are_context_not_findings():
    rows = synthetic.build()[0]
    extra, _ = synthetic_events.build(rows, AS_OF)
    r = _run(extra, rows)["ASM-EV-FIN-15"]
    by = {d["measure"]: d["value"] for d in r["detail"]}
    assert by["manual journals into a period already closed"] == 1
    assert by["manual journals posted during close (after period end, before close)"] > 1


# ---------------------------------------------------------------- ASM-027: four Finance/PSA checks and business days

LIB = json.loads((ROOT / "assessment/benchmarks/library.json").read_text())


@pytest.mark.parametrize("cid, status", [("ASM-EV-FIN-04", "red"), ("ASM-EV-FIN-05", "amber"),
                                         ("ASM-EV-PSA-02", "red"), ("ASM-EV-PSA-04", "amber")])
def test_each_new_check_finds_its_planted_finding_and_has_a_library_basis(cid, status):
    rows = synthetic.build()[0]
    extra, expected = synthetic_events.build(rows, AS_OF)
    assert expected[cid] == status
    chk = next(c for c in PACK["checks"] if c["id"] == cid)
    entry = next(e for e in LIB["entries"] if e["id"] == chk["basis_ref"])
    assert cid in entry["checks"] and entry["citation"] and chk["who_can_fix"] and chk["why_it_matters"]
    assert _run(extra, rows)[cid]["status"] == status
    clean = {**extra,
             "journal": [dict(j, source="system") if j["source"] == "manual" else j for j in extra["journal"]],
             "account_reconciliation": [dict(r, certified=r["due"]) for r in extra["account_reconciliation"]],
             "project_plan": [dict(p, cost=p["revenue"] * 0.5, estimate_at_completion=p["budget_cost"]) for p in extra["project_plan"]]}
    assert _run(clean, rows)[cid]["status"] == "green", "without the planted rows the check is clear"


def test_project_rows_are_suppressed_below_the_minimum_cohort():
    rows = synthetic.build()[0]
    extra, _ = synthetic_events.build(rows, AS_OF)
    res = _run(extra, rows)
    for cid in ("ASM-EV-PSA-02", "ASM-EV-PSA-04"):
        shown = {d["project"] for d in res[cid]["detail"]}
        assert shown and shown <= {"PRJ-A", "PRJ-B", "PRJ-C"}, "a project nobody booked time to is never shown"
        assert all(d["n"] >= engine.MIN_COHORT for d in res[cid]["detail"])


def test_a_holiday_calendar_counts_waits_in_business_days():
    rows = synthetic.build()[0]
    # Friday 2026-12-18 to Tuesday 2026-12-29: 11 calendar days; 5 business days once 25 and 28 December are holidays
    step = {"process": "Hire", "instance": "H", "step": "Manager approval", "step_order": 1, "waiting_on": "manager",
            "approver": "m", "absent_no_delegate": 0, "started": "2026-12-18", "completed": "2026-12-29", "outcome": "approved"}
    steps = [dict(step, instance=f"H-{i}", approver=f"m-{i}") for i in range(6)]
    as_of = "2027-01-15"

    def bp02(extra):
        return {r["id"]: r for r in engine.run_pack(PACK, rows, as_of, "s", extra=extra)["results"]}["ASM-EV-BP-02"]

    cal = bp02({"bp_step": steps})
    assert cal["metric"] == 1.0 and cal["detail"][0]["days_counted"] == "calendar days" and cal["detail"][0]["avg_days"] == 11
    biz = bp02({"bp_step": steps, "holiday": [{"holiday_date": "2026-12-25"}, {"holiday_date": "2026-12-28"}]})
    assert biz["detail"][0]["days_counted"] == "business days" and biz["detail"][0]["avg_days"] == 5
    assert biz["metric"] == 0.0, "five business days is a working week, not more"
    # and on the synthetic history the planted slow steps still show, counted in fewer (business) days
    extra, _ = synthetic_events.build(rows, AS_OF)
    cal_days = sum(d["avg_days"] for d in _run(extra, rows)["ASM-EV-BP-02"]["detail"])
    extra["holiday"] = synthetic_events.holidays(AS_OF)
    biz = _run(extra, rows)["ASM-EV-BP-02"]
    assert biz["status"] == "red" and {d["days_counted"] for d in biz["detail"]} == {"business days"}
    assert sum(d["avg_days"] for d in biz["detail"]) < cal_days


def test_the_check_library_validates_clean():
    import subprocess
    r = subprocess.run([sys.executable, str(ROOT / "assessment/benchmarks/library.py"), "validate"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_runner_reads_the_customers_holiday_file(tmp_path):
    sys.path.insert(0, str(ROOT / "assessment" / "connector"))
    import run_events
    assert run_events.read_holidays(tmp_path) == []
    (tmp_path / "holidays.csv").write_text("date\n2026-12-25\n\n2026-12-28,Boxing Day observed\n")
    assert run_events.read_holidays(tmp_path) == [{"holiday_date": "2026-12-25"}, {"holiday_date": "2026-12-28"}]
    (tmp_path / "holidays.csv").write_text("\ufeff2026-12-25\n2026-12-28\n", encoding="utf-8")
    assert len(run_events.read_holidays(tmp_path)) == 2, "a byte-order mark does not drop the first date"
    for bad in ("2026-13-45\n", "20261225\n", "2026-W53-1\n", "2026-12-25\nChristmas,2026-12-25\n"):
        (tmp_path / "holidays.csv").write_text(bad)
        with pytest.raises(run_events.Refused):
            run_events.read_holidays(tmp_path)


def _projects(rows):
    return {"project_plan": rows}


def test_fin05_counts_never_certified_and_waits_for_the_deadline():
    rows = synthetic.build()[0]
    extra, _ = synthetic_events.build(rows, AS_OF)
    r = _run(extra, rows)["ASM-EV-FIN-05"]
    assert r["metric"] == round(4 / 120, 4) and sum(d["not_certified"] for d in r["detail"]) == 1
    due_today = [{"account": f"BS-{i}", "period": "2026-11", "due": AS_OF, "certified": ""} for i in range(6)]
    assert _run({"account_reconciliation": due_today}, rows)["ASM-EV-FIN-05"]["status"] == "not_assessable"


def test_project_checks_skip_missing_figures_and_count_cost_already_over_budget():
    rows = synthetic.build()[0]
    one = {"project": "P0", "revenue": 100, "cost": 80, "budget_cost": 50, "estimate_at_completion": 60}
    blank = [{"project": f"P{i}", "revenue": 100, "cost": "", "budget_cost": 50, "estimate_at_completion": ""} for i in range(1, 10)]
    res = _run(_projects([one] + blank), rows)
    assert res["ASM-EV-PSA-02"]["metric"] == 1.0 and res["ASM-EV-PSA-04"]["metric"] == 1.0
    spent = dict(one, cost=300, budget_cost=290, estimate_at_completion=285)   # cost to date already above budget
    assert _run(_projects([spent]), rows)["ASM-EV-PSA-04"]["metric"] == 1.0


def test_a_project_one_person_dominates_is_never_shown():
    rows = synthetic.build()[0]
    extra, _ = synthetic_events.build(rows, AS_OF)
    people = [w for w in rows if w["org"] == "Dept4" and not w.get("is_manager")][:5]
    assert len(people) == 5
    extra["time_block"] += [{"worker": w["id"], "project": "PRJ-J", "work_date": "2026-11-02", "hours": 200 if i == 0 else 1,
                             "billable": 1, "billed": 1} for i, w in enumerate(people)]
    shown = {d["project"] for d in _run(extra, rows)["ASM-EV-PSA-02"]["detail"]}
    assert "PRJ-J" not in shown and "PRJ-A" in shown
