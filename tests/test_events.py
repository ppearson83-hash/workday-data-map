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
