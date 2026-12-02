#!/usr/bin/env python3
"""Rebuild sample/ from a synthetic workforce (no real data): python3 assessment/regulation/build_sample.py"""
import csv, pathlib, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import regpack, reg_report  # noqa: E402


def synthetic():
    rows, i = [], 0
    for grade, fam, gap, n in (("G2", "Operations", 0.03, 14), ("G3", "Finance", 0.08, 12),
                               ("G4", "Engineering", 0.12, 16), ("G5", "Legal", 0.06, 3)):
        for j in range(n):
            base = 42000 + 2500 * j + int(grade[1]) * 9000
            for g, pay, bonus, allow in (("F", round(base * (1 - gap)), 1500 if j % 2 else 0, 600),
                                         ("M", base, 3000 if j % 3 else 0, 900)):
                rows.append({"id": f"S{i:04}", "gender": g, "job_profile": f"{fam} {grade}", "job_family": fam, "grade": grade,
                             "mlevel": "Individual", "location": "Site", "fte": "1", "hire_date": "2022-01-01",
                             "base_pay": str(pay), "bonus": str(bonus), "allowances": str(allow), "benefits_in_kind": "0"})
                i += 1
    return rows


if __name__ == "__main__":
    out = HERE / "sample"
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        p = pathlib.Path(tmp) / "frozen_workers.csv"
        rows = synthetic()
        with open(p, "w", newline="") as f:
            w = csv.DictWriter(f, list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        for country, name in (("DE", "report"), ("GB", "report_gb")):
            rep = regpack.run(p, pathlib.Path(tmp) / country, country, 2026, n_workers=320, as_of="2027-03-01")
            rep["dataset_sha256"] = "synthetic"
            (out / f"{name}.md").write_text(reg_report.render_md(rep))
            (out / f"{name}.html").write_text(reg_report.render_html(rep))
