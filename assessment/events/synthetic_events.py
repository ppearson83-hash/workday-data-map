#!/usr/bin/env python3
"""Synthetic event and transaction history for the synthetic tenant (ASM-011).

build(workers, as_of) returns (extra, expected): extra maps each engine.EXTRA table to rows, expected maps each
check in packs/events.json to the status it must report. Every finding is planted on purpose:
- BP-02: four steps (managers on Hire and Change Job, the HR partner on Hire, the finance partner on expenses) wait
  more than a week in 3 of 5 instances, and a third of those waits had the approver on leave with no delegate;
- BP-06: one "Change Job" in four is sent back;
- FIN-03: close takes 5 to 6 days (amber against the APQC median of about 6 and top quartile of 4.8);
- FIN-04: 10 manual journals against 40 system ones each period, so 20% of the ledger is typed by hand (red above 15%);
- FIN-05: 20 account reconciliations a period; 3 of the 120 due were certified late and 1 never (amber: any, up to 5%);
- FIN-15: one manual journal in 120 is posted into a closed period (others land during close, which is normal);
- PSA-01: about 60% billable utilisation overall, about 40% in one practice (red against SPI's 66% average);
- PSA-02: 3 of 10 projects run below a 35% margin, the leaking project among them (red above 25%);
- PSA-03: billable hours left unbilled for more than 30 days on one project;
- PSA-04: 1 of 10 projects forecasts a cost above its budget (amber: more than 5%, up to 10%).
holidays(as_of) gives a holiday calendar for the same months; pass it as the holiday table to count waits in business
days (ASM-027).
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
            for k in range(4):  # four system journals for each manual one: 20% manual
                rows.append({"journal": f"SJ-{n:04d}-{k}", "period": c["period"], "posted": _d(end), "source": "system"})
    last_manual = max(i for i, r in enumerate(rows) if r["source"] == "manual")
    rows[last_manual]["posted"] = _d(D.fromisoformat(closes[-1]["closed"]) + datetime.timedelta(days=3))  # into a closed period
    return rows


def reconciliations(closes, as_of):
    """20 balance sheet accounts reconciled each period, due 10 days after period end. Of those due by the run date,
    3 were certified late and 1 not at all."""
    end = D.fromisoformat(as_of)
    rows, late, missing = [], 0, 0
    for c in closes[-7:]:
        due = D.fromisoformat(c["period_end"]) + datetime.timedelta(days=10)
        for a in range(20):
            certified = due - datetime.timedelta(days=1 + a % 4)
            if due <= end and late < 3 and a == 5 + late:
                certified, late = due + datetime.timedelta(days=4), late + 1
            elif due <= end and missing < 1 and a == 15 and late == 3:
                certified, missing = None, 1
            if certified and certified > end:
                certified = None   # not yet certified, and not yet due either
            rows.append({"account": f"BS-{1000 + a * 10}", "period": c["period"], "due": _d(due),
                         "certified": _d(certified) if certified else ""})
    return rows


PROJECTS = [  # project, revenue, cost, budget cost, estimate at completion: PRJ-A, PRJ-D and PRJ-F under 35%; PRJ-E over (cost to date already above budget)
    ("PRJ-A", 400000, 270000, 290000, 285000), ("PRJ-B", 500000, 280000, 300000, 290000),
    ("PRJ-C", 300000, 165000, 180000, 170000), ("PRJ-D", 250000, 190000, 200000, 195000),
    ("PRJ-E", 350000, 210000, 200000, 190000), ("PRJ-F", 150000, 110000, 120000, 115000),
    ("PRJ-G", 600000, 330000, 350000, 340000), ("PRJ-H", 200000, 110000, 120000, 112000),
    ("PRJ-I", 450000, 250000, 260000, 255000), ("PRJ-J", 320000, 180000, 190000, 185000)]


def project_plans():
    return [{"project": p, "revenue": r, "cost": c, "budget_cost": b, "estimate_at_completion": e} for p, r, c, b, e in PROJECTS]


def holidays(as_of):
    """Public holidays in the year before the run date (fixed dates, invented for the sample)."""
    end = D.fromisoformat(as_of)
    days = []
    for y in (end.year - 1, end.year):
        days += [D(y, 1, 1), D(y, 5, 1), D(y, 8, 26), D(y, 12, 25), D(y, 12, 26)]
    return [{"holiday_date": _d(d)} for d in days if d <= end]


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
             "time_block": time_blocks(workers, as_of), "account_reconciliation": reconciliations(closes, as_of),
             "project_plan": project_plans()}
    expected = {"ASM-EV-BP-02": "red", "ASM-EV-BP-06": "amber", "ASM-EV-FIN-03": "amber", "ASM-EV-FIN-04": "red",
                "ASM-EV-FIN-05": "amber", "ASM-EV-FIN-15": "amber", "ASM-EV-PSA-01": "red", "ASM-EV-PSA-02": "red",
                "ASM-EV-PSA-03": "red", "ASM-EV-PSA-04": "amber"}
    return extra, expected
