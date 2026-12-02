#!/usr/bin/env python3
"""Synthetic tenant with seeded findings (ASM-001).

build(seed) returns (rows, expected). rows follow engine.SCHEMA; expected maps check id -> the status the people pack
must report. Every finding is planted on purpose and counted, so a failing test names the check that broke.
No real names, ids or pay; ids are W0001.. and nothing is drawn from a tenant.
"""
import random

GRADES = {"G1": 40000, "G2": 55000, "G3": 75000, "G4": 100000, "G5": 140000, "G6": 200000}


def _w(i, manager, org, mlevel, profile, grade, compa, gender, hire, loc, rating, is_mgr=0, fte=1.0, gp=None, pen=None,
       project_span=0):
    mid = GRADES[grade]
    return {"id": f"W{i:04d}", "manager": manager, "org": org, "mlevel": mlevel, "profile": profile,
            "family": profile.split()[-1], "is_manager": is_mgr, "grade": grade,
            "grade_profile": gp if gp is not None else f"{grade}-{loc}",
            "compa_ratio": compa, "penetration": pen if pen is not None else round((compa - 0.8) / 0.4, 3),
            "base_pay": round(mid * compa * fte, 2), "fte": fte, "gender": gender, "hire_date": hire,
            "location": loc, "rating": rating, "project_span": project_span}


def build(seed=7):
    rnd = random.Random(seed)
    rows, n = [], 0

    def add(**k):
        nonlocal n
        n += 1
        rows.append(_w(n, **k))
        return f"W{n:04d}"

    ceo = add(manager=None, org="Exec", mlevel=1, profile="Chief Executive", grade="G6", compa=1.0, gender="M",
              hire="2015-01-01", loc="London", rating=3, is_mgr=1)
    # 6 departments, each: head (G5) -> 2 team leads (G4) -> 6 ICs each (G2/G3), balanced gender, fair pay
    heads = []
    for d in range(6):
        org = f"Dept{d + 1}"
        h = add(manager=ceo, org=org, mlevel=3, profile="Head of Operations", grade="G5", compa=1.0,
                gender="F" if d % 2 else "M", hire="2016-03-01", loc="London", rating=3, is_mgr=1)
        heads.append(h)
        for t in range(2):
            lead = add(manager=h, org=org, mlevel=5, profile="Team Lead Operations", grade="G4", compa=1.0,
                       gender="F" if t else "M", hire="2018-06-01", loc="London" if t else "Leeds", rating=3, is_mgr=1)
            for k in range(6):
                add(manager=lead, org=org, mlevel=8, profile="Analyst Operations", grade="G2" if k < 3 else "G3",
                    compa=round(rnd.uniform(0.95, 1.05), 3), gender="F" if k % 2 else "M", hire="2019-01-01",
                    loc="London" if t else "Leeds", rating=3)
    # Seeded: three managers of one (ORG-02 red, also lifts ORG-01 narrow share). The first also manages customer
    # projects with 14 members (ASM-021): line span 1, project span 14, so its findings must show both numbers.
    for j in range(3):
        m = add(manager=heads[j], org=f"Dept{j + 1}", mlevel=5, profile="Team Lead Operations", grade="G4", compa=1.0,
                gender="M", hire="2018-06-01", loc="London", rating=3, is_mgr=1, project_span=14 if j == 0 else 0)
        add(manager=m, org=f"Dept{j + 1}", mlevel=8, profile="Analyst Operations", grade="G3", compa=1.0, gender="F",
            hire="2019-01-01", loc="London", rating=3)
    # Seeded: IC level with a manager title (JA-02), x6 -> red
    for j in range(6):
        add(manager=heads[0], org="Dept1", mlevel=8, profile="Regional Sales Manager", grade="G3", compa=1.0,
            gender="M" if j % 2 else "F", hire="2019-01-01", loc="London", rating=3)
    # Seeded: compa-ratio and range outliers (RW-01, RW-02): 10 people at 1.30 (penetration 1.25)
    for j in range(10):
        add(manager=heads[1], org="Dept2", mlevel=8, profile="Analyst Operations", grade="G2", compa=1.3,
            gender="M" if j % 2 else "F", hire="2017-01-01", loc="Leeds", rating=3)
    # Seeded: new hires paid above incumbents (RW-04): 3 hires in the last year at compa 1.15
    for j in range(3):
        add(manager=heads[2], org="Dept3", mlevel=8, profile="Analyst Operations", grade="G3", compa=1.15,
            gender="M", hire="2026-03-01", loc="London", rating=3)
    # Seeded: one person alone in a location (ORG-06 stays green at 1)
    add(manager=heads[3], org="Dept4", mlevel=8, profile="Analyst Operations", grade="G3", compa=1.0, gender="F",
        hire="2019-01-01", loc="Dublin", rating=3)
    # Seeded: manager flag set with no reports (JA-03) x3 -> red
    for j in range(3):
        add(manager=heads[4], org="Dept5", mlevel=8, profile="Analyst Operations", grade="G3", compa=1.0, gender="F",
            hire="2019-01-01", loc="London", rating=3, is_mgr=1)
    # Seeded: a category gap. In G4 'Specialist' grade profile: 5 women at 0.88, 5 men at 1.0 (12% gap)
    for j in range(10):
        f = j < 5
        add(manager=heads[5], org="Dept6", mlevel=7, profile="Specialist Engineering", grade="G4",
            compa=0.88 if f else 1.0, gender="F" if f else "M", hire="2019-01-01", loc="London", rating=3,
            gp="G4-Specialist")
    # Seeded: missing data (DQ-01): 2 without gender, 2 without rating
    for j in range(4):
        add(manager=heads[4], org="Dept5", mlevel=8, profile="Analyst Operations", grade="G2", compa=1.0,
            gender=None if j < 2 else "M", hire="2019-01-01", loc="London", rating=None if j >= 2 else 3)
    # combined span = line plus project, counted once; the synthetic project members are nobody's direct reports
    spans = {}
    for r in rows:
        if r["manager"]:
            spans[r["manager"]] = spans.get(r["manager"], 0) + 1
    for r in rows:
        r["combined_span"] = spans.get(r["id"], 0) + r["project_span"]
    expected = {
        "ASM-ORG-02": "red",       # 3 managers of one
        "ASM-ORG-03": "green",     # no span over 15
        "ASM-ORG-04": "green",     # 4 layers
        "ASM-ORG-06": "green",     # Dublin alone
        "ASM-JA-02": "red",        # 6 IC-level manager titles
        "ASM-JA-03": "red",        # 3 flagged with no reports
        "ASM-RW-02": "red",        # 10 above range max
        "ASM-RW-04": "red",        # 3 new hires above incumbents
        "ASM-PE-02": "red",        # G4-Specialist category gap 12%
        "ASM-DQ-01": "amber",      # 4 of ~140 missing a field
    }
    return rows, expected


if __name__ == "__main__":
    import csv, sys
    from engine import SCHEMA
    rows, _ = build()
    w = csv.DictWriter(sys.stdout, SCHEMA + ["project_span", "combined_span"], delimiter="\t")
    w.writeheader()
    w.writerows(rows)
