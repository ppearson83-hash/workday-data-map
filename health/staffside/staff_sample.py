#!/usr/bin/env python3
"""A made-up tenant for the staff-side pack (TH-022). No tenant data.

build() gives the people extract (assessment/synthetic.py) and the event tables the staff-side rules read: business
process steps for leave, expense and personal data requests (plus hires, which are not staff requests and must be
left out) and three periods of pay results, with planted findings (PLANTED, RULES) the tests expect exactly. Approver
keys are invented pseudonymous keys, never worker ids.
"""
from __future__ import annotations

import datetime
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent.parent / "assessment")]
import synthetic as people  # noqa: E402  (assessment/synthetic.py)

AS_OF = "2026-12-01"
PLANTED = {"HC-D-060": "amber", "HC-D-061": "amber", "HC-D-062": "green", "HC-D-063": "amber", "HC-D-016": "skipped"}
# rule: (status, metric)
RULES = {"ASM-ST-01": ("amber", round(14 / 125, 4)), "ASM-ST-02": ("amber", round(3 / 125, 4)),
         "ASM-ST-03": ("green", round(5 / 125, 4)), "ASM-ST-04": ("amber", round(15 / 390, 4))}  # 390 worker-periods
# per request type: instances, waits in working days (cycled), how many waited over 10 days, redone, sent back
TYPES = {
    "leave": (["Request Time Off"] * 5 + ["Request Leave of Absence"], 60, [1, 2, 3, 2, 4, 1, 6, 8], [14, 20, 25, 12, 40, 45], 1, 2),
    "expenses": (["Expense Report Event"], 40, [3, 5, 7, 9, 4], [12, 15, 18, 22, 26, 33, 11, 13], 0, 0),
    "personal data": (["Change Contact Information", "Change Legal Name", "Change Emergency Contacts"], 25, [1, 2, 1, 3], [], 2, 3),
}


def _day(offset: int) -> str:
    return (datetime.date.fromisoformat(AS_OF) - datetime.timedelta(days=offset)).isoformat()


def _after(day: str, work_days: int) -> str:
    """The date `work_days` weekdays after `day` (no holidays in the sample)."""
    d = datetime.date.fromisoformat(day)
    while work_days:
        d += datetime.timedelta(days=1)
        work_days -= d.weekday() < 5
    return d.isoformat()


def bp_steps() -> list[dict]:
    rows, n = [], 0
    for kind, (procs, count, short, long_, redone, sent_back) in TYPES.items():
        for i in range(count):
            n += 1
            over = i < len(long_)
            days = long_[i] if over else short[i % len(short)]
            start = 150 - (i % 60)
            open_ = over and days >= 40       # the longest still wait today
            outcome = "open" if open_ else "corrected" if i in range(len(long_), len(long_) + redone) else \
                "sent_back" if i in range(len(long_) + redone, len(long_) + redone + sent_back) else "approved"
            base = {"process": procs[i % len(procs)], "instance": f"BPI-{n:04d}", "waiting_on": "manager",
                    "approver": f"ap-{(i % 9) + 1}", "absent_no_delegate": 0}
            rows.append(dict(base, step="Initiate", step_order=1, started=_day(start), completed=_day(start), outcome="approved",
                             waiting_on="employee"))
            done = None if open_ else _after(_day(start), days)
            rows.append(dict(base, step="Approval", step_order=2, started=_day(start), completed=done,
                             outcome="approved" if outcome == "corrected" else outcome))
            if outcome == "corrected":  # HR corrects it after the decision: a later step, not part of the wait
                rows.append(dict(base, step="Correction", step_order=3, waiting_on="hr_partner", started=_after(done, 2),
                                 completed=_after(done, 3), outcome="corrected"))
    for i in range(12):  # hires are not staff requests: long waits that must not count
        rows.append({"process": "Hire", "instance": f"BPI-H{i:03d}", "step": "Approval", "step_order": 1,
                     "waiting_on": "hr_partner", "approver": "ap-hr", "absent_no_delegate": 0, "started": _day(90),
                     "completed": _day(30), "outcome": "approved"})
    return rows


def pay_results(ids: list[str]) -> list[dict]:
    rows = []
    for p, period in enumerate(("2026-09", "2026-10", "2026-11")):
        for i, w in enumerate(ids[:130]):
            key = f"pk-{w[1:]}"  # a keyed hash in a real pull; never the worker id
            rows.append({"period": period, "worker": key, "retro": int(i < 4), "error": int(i == 10 + p)})
            if i == 0:  # a second, corrected result for the same person counts them once
                rows.append({"period": period, "worker": key, "retro": 1, "error": 1})
    return rows


def build():
    """(people rows, extra tables)."""
    rows = people.build()[0]
    return rows, {"bp_step": bp_steps(), "pay_result": pay_results([r["id"] for r in rows])}
