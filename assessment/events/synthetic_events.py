#!/usr/bin/env python3
"""Synthetic event and transaction history for the synthetic tenant (ASM-011).

build(workers, as_of) returns (extra, expected): extra maps each engine.EXTRA table to rows, expected maps each
check in packs/events.json to the status it must report. Every finding is planted on purpose:
- BP-02: four steps (managers on Hire and Change Job, the HR partner on Hire, the finance partner on expenses) wait
  more than a week in 3 of 5 instances, and a third of those waits had the approver on leave with no delegate;
- BP-06: one "Change Job" in four is sent back;
- FIN-03: close takes 5 to 6 days (amber against the APQC median of about 6 and top quartile of 4.8);
- FIN-15: one manual journal in 120 is posted into a closed period (others land during close, which is normal);
- PSA-01: about 60% billable utilisation overall, about 40% in one practice (red against SPI's 66% average);
- PSA-03: billable hours left unbilled for more than 30 days on one project.
No real names or ids: workers come from synthetic.build().
"""
import datetime

D = datetime.date


def _d(x):
    return x.isoformat()


SLOW = {("Change Job", "manager"), ("Hire", "manager"), ("Hire", "hr_partner"), ("Expense Report", "finance_partner")}


def bp_history(as_of):
    end = D.fromisoformat(as_of)
    steps = {"Hire": [("Manager approval", "manager"), ("HR partner review", "hr_partner"), ("Employee onboarding tasks", "employee")],
             "Change Job": [("Manager approval", "manager"), ("HR partner review", "hr_partner"), ("Compensation review", "finance_partner")],
             "Request Time Off": [("Manager approval", "manager")],
             "Expense Report": [("Manager approval", "manager"), ("Finance partner audit", "finance_partner")]}
    rows = []
    for proc, path in steps.items():
        for i in range(40):
            t = end - datetime.timedelta(days=150 - 3 * i)
            reworked = proc == "Change Job" and i % 4 == 0
            for order, (step, who) in enumerate(path, 1):
                slow = (proc, who) in SLOW and i % 5 < 3  # 24 of 40 waits over a week on each slow step
                days = 9 + (i % 4) if slow else 1 + (i % 3)
                absent = 1 if slow and i % 3 == 0 else 0
                done = t + datetime.timedelta(days=days)
                open_ = done > end
                outcome = "open" if open_ else ("sent_back" if reworked and order == 2 else "approved")
                pool = {"manager": 8, "hr_partner": 6, "finance_partner": 5}.get(who)
                approver = f"{who}-{i % pool}" if pool else f"{who}-{proc[:3]}-{i}"  # pseudonymous keys, not worker ids
                rows.append({"process": proc, "instance": f"{proc[:3].upper()}-{i:03d}", "step": step, "step_order": order,
                             "waiting_on": who, "approver": approver, "absent_no_delegate": absent, "started": _d(t),
                             "completed": "" if open_ else _d(done), "outcome": outcome})
                t = done
    return rows


def close_history(as_of):
    end = D.fromisoformat(as_of)
    closes = []
    y, m = end.year, end.month
    for k in range(12, 0, -1):
        mm = (m - 1 - k) % 12 + 1
        yy = y + (m - 1 - k) // 12
        last = (D(yy + (mm == 12), mm % 12 + 1, 1) - datetime.timedelta(days=1))
        days = 5 + (k % 2)  # 5 or 6 days: amber
        closes.append({"period": f"{yy}-{mm:02d}", "period_end": _d(last), "closed": _d(last + datetime.timedelta(days=days))})
    return closes


def journals(closes):
    rows, n = [], 0
    for c in closes:
        end, closed = D.fromisoformat(c["period_end"]), D.fromisoformat(c["closed"])
        for i in range(10):
            n += 1
            late = (n % 40 in (3, 17, 31))  # 3 in 40 manual journals: 7.5%
            posted = end + datetime.timedelta(days=2) if late else end - datetime.timedelta(days=i % 5)
            rows.append({"journal": f"MJ-{n:04d}", "period": c["period"], "posted": _d(posted), "source": "manual"})
            rows.append({"journal": f"SJ-{n:04d}", "period": c["period"], "posted": _d(end), "source": "system"})
    rows[-2]["posted"] = _d(D.fromisoformat(closes[-1]["closed"]) + datetime.timedelta(days=3))  # into a closed period
    return rows


def time_blocks(workers, as_of):
    end = D.fromisoformat(as_of)
    consultants = [w for w in workers if w["org"] in ("Dept1", "Dept2", "Dept3") and not w.get("is_manager")]
    rows = []
    for w in consultants:
        low = w["org"] == "Dept1"
        for d in range(0, 84):
            day = end - datetime.timedelta(days=d)
            if day.weekday() >= 5:
                continue
            billable = 1 if (d % 10) < (4 if low else 7) else 0  # Dept1 about 40%, the others about 70%
            project = "PRJ-A" if w["org"] == "Dept2" else "PRJ-B" if w["org"] == "Dept3" else "PRJ-C"
            billed = 0 if (billable and project == "PRJ-A" and d > 30 and d % 4 == 0) else billable
            rows.append({"worker": w["id"], "project": project if billable else "INTERNAL", "work_date": _d(day),
                         "hours": 8, "billable": billable, "billed": billed})
    return rows


def build(workers, as_of="2026-12-01"):
    closes = close_history(as_of)
    extra = {"bp_step": bp_history(as_of), "period_close": closes, "journal": journals(closes),
             "time_block": time_blocks(workers, as_of)}
    expected = {"ASM-EV-BP-02": "red", "ASM-EV-BP-06": "amber", "ASM-EV-FIN-03": "amber", "ASM-EV-FIN-15": "amber",
                "ASM-EV-PSA-01": "red", "ASM-EV-PSA-03": "red"}
    return extra, expected
