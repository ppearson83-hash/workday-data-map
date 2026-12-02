#!/usr/bin/env python3
"""Pay transparency readiness for reporting year 2026 (ASM-018).

Runs on the customer's own export, on their machine: no connector, no upload. It says which pay transparency checks
(PE-01 to PE-05, with PE-03 and JA-01 first) can be computed from the export, counts the workers who block each one,
and freezes the dataset with a content hash so the 2026 figures can be reproduced in 2027.

usage: readiness.py workers.csv OUT_DIR [--profiles profiles.csv] [--requisitions reqs.csv] [--run-date YYYY-MM-DD]

Writes to OUT_DIR:
  readiness.json         counts only, safe to share with an adviser
  frozen_workers.csv     the canonical dataset (no names), sorted by id
  manifest.json          content hash, run date, reporting year, rule versions
  hr_only_blockers.csv   worker ids (and names, if the export has them) with what is missing: for HR only, never shared
"""
import argparse, csv, datetime, hashlib, io, json, pathlib, sys

HERE = pathlib.Path(__file__).resolve().parent
CAPTURE = json.loads((HERE / "capture_list.json").read_text())
ALIASES = {"profile": "job_profile", "family": "job_family", "base_pay_usd": "base_pay", "employee_id": "id",
           "worker_id": "id", "compensation_grade": "grade", "management_level": "mlevel", "bik": "benefits_in_kind"}
NAME_COLS = ("name", "worker_name", "legal_name", "full_name")


def read_table(path):
    text = pathlib.Path(path).read_text(encoding="utf-8-sig")
    delim = "\t" if text.split("\n", 1)[0].count("\t") > text.split("\n", 1)[0].count(",") else ","
    rows = list(csv.DictReader(io.StringIO(text), delimiter=delim))
    return [{ALIASES.get(k.strip().lower(), k.strip().lower()): (v or "").strip() for k, v in r.items() if k} for r in rows]


def rule_version():
    h = hashlib.sha256()
    for f in ("readiness.py", "capture_list.json"):
        h.update((HERE / f).read_bytes())
    return f"{CAPTURE['version']}+{h.hexdigest()[:12]}"


def canonical(workers):
    """Frozen dataset: capture-list fields only (no names), rows sorted by id, values as exported. Idempotent."""
    cols = [f for f in CAPTURE["fields"] if any(f in w for w in workers)]
    buf = io.StringIO()
    w = csv.DictWriter(buf, cols, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in sorted(workers, key=lambda r: r.get("id", "")):
        w.writerow({c: r.get(c, "") for c in cols})
    return buf.getvalue(), cols


def assess(workers, profiles=None, requisitions=None):
    present = {f for f in CAPTURE["fields"] if any(f in w for w in workers)}
    blockers = {}  # worker id -> set of missing fields

    def missing(field):
        if field not in present:
            return None  # not in the export at all
        ids = [w.get("id") for w in workers if w.get(field, "") == ""]
        for i in ids:
            blockers.setdefault(i, set()).add(field)
        return len(ids)

    results = []
    for chk in sorted(CAPTURE["checks"], key=lambda c: c["order"]):
        r = {k: chk[k] for k in ("id", "title", "article", "why_it_matters", "fix_hint")}
        r["needs"], r["pay_components"] = chk["needs"], chk["pay_components"]
        if "requisition_fields" in chk:
            r["requisition_fields"] = chk["requisition_fields"]
        if chk["id"] == "PE-04":
            if requisitions is None:
                r.update(status="not_in_export", blocking={}, note="No requisitions export was given, so postings cannot be checked.")
            else:
                need = chk["requisition_fields"]
                absent = [f for f in need if not any(f in q for q in requisitions)]
                no_range = sum(1 for q in requisitions if not q.get("range_min") or not q.get("range_max"))
                r.update(status="blocked" if absent or no_range else "computable",
                         blocking={"requisitions without a pay range": no_range},
                         not_in_export=absent, population=len(requisitions))
            results.append(r)
            continue
        if chk.get("per") == "profile":
            src = profiles if profiles is not None else workers
            by = {}
            for p in src:
                if p.get("job_profile"):
                    by.setdefault(p["job_profile"], p)
            incomplete = {k: [f for f in ("job_family", "grade", "mlevel") if not v.get(f)] for k, v in by.items()}
            incomplete = {k: v for k, v in incomplete.items() if v}
            counts = {f"profiles missing {f.replace('_', ' ')}": sum(f in v for v in incomplete.values())
                      for f in ("job_family", "grade", "mlevel")}
            r.update(status="blocked" if incomplete else "computable", blocking=counts, population=len(by),
                     source="profiles export" if profiles is not None else "profiles as held by workers in the export",
                     incomplete_profiles=sorted(incomplete))  # profile names are job data, not personal data
            results.append(r)
            continue
        fields = list(dict.fromkeys(chk["needs"] + chk["pay_components"]))
        counts, absent = {}, []
        for f in fields:
            m = missing(f)
            if m is None:
                absent.append(f)
            elif m:
                counts[f"workers missing {CAPTURE['fields'][f]['label'].lower()}"] = m
        blocked_workers = len({w.get("id") for w in workers if any(w.get(f, "") == "" for f in fields if f in present)})
        r.update(status="blocked" if absent or blocked_workers else "computable", blocking=counts,
                 not_in_export=absent, workers_blocking=blocked_workers, population=len(workers))
        results.append(r)
    cat = next(r for r in results if r["id"] == "PE-03")
    categories_ok = cat["status"] == "computable"
    summary = ("Worker categories can be formed from this export (grade x job family proxy)." if categories_ok else
               "Worker categories cannot yet be formed: " +
               ("; ".join(f"{v} {k}" for k, v in cat["blocking"].items()) or "fields missing from the export: " + ", ".join(cat["not_in_export"])) +
               ". Category gaps (PE-02) and a joint pay assessment cannot be produced until this is fixed.")
    fields = [{"field": f, "label": spec["label"], "source": spec.get("workday", ""),
               "in_export": f in present,
               "missing": sum(1 for w in workers if w.get(f, "") == "") if f in present else None}
              for f, spec in CAPTURE["fields"].items() if f not in ("id",)]
    cats = {}
    if categories_ok:
        for w in workers:
            g = {"f": "F", "female": "F", "m": "M", "male": "M"}.get(w.get("gender", "").lower())
            c = cats.setdefault((w["grade"], w["job_family"]), {"F": 0, "M": 0, "n": 0})
            c["n"] += 1
            if g:
                c[g] += 1
    reportable = sum(1 for c in cats.values() if c["F"] >= 5 and c["M"] >= 5)
    return {"reporting_year": CAPTURE["reporting_year"], "capture_list_version": CAPTURE["version"],
            "fields": fields, "categories": len(cats), "categories_reportable": reportable,
            "workers": len(workers), "categories_can_be_formed": categories_ok, "categories_summary": summary,
            "computable": [r["id"] for r in results if r["status"] == "computable"],
            "results": results}, blockers


def run(workers_path, out_dir, profiles_path=None, reqs_path=None, run_date=None):
    workers = read_table(workers_path)
    if not workers or "id" not in workers[0]:
        raise SystemExit("the workers export needs an id column")
    profiles = read_table(profiles_path) if profiles_path else None
    reqs = read_table(reqs_path) if reqs_path else None
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    frozen, cols = canonical(workers)
    (out / "frozen_workers.csv").write_text(frozen)
    report, blockers = assess(read_table(out / "frozen_workers.csv"), profiles, reqs)  # assess what was frozen
    (out / "readiness.json").write_text(json.dumps(report, indent=1) + "\n")
    names = {w["id"]: next((w[c] for c in NAME_COLS if w.get(c)), "") for w in workers}
    with open(out / "hr_only_blockers.csv", "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["id", "name", "missing"])
        for i in sorted(blockers):
            wr.writerow([i, names.get(i, ""), "; ".join(sorted(blockers[i]))])
    manifest = {"file": "frozen_workers.csv", "content_sha256": hashlib.sha256(frozen.encode()).hexdigest(),
                "rows": len(workers), "columns": cols, "reporting_year": CAPTURE["reporting_year"],
                "run_date": run_date or datetime.date.today().isoformat(), "rule_version": rule_version(),
                "result_sha256": hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    return report, manifest


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("workers"), ap.add_argument("out_dir")
    ap.add_argument("--profiles"), ap.add_argument("--requisitions"), ap.add_argument("--run-date")
    a = ap.parse_args()
    rep, man = run(a.workers, a.out_dir, a.profiles, a.requisitions, a.run_date)
    print(rep["categories_summary"])
    for r in rep["results"]:
        print(f"{r['id']:6} {r['status']:14} {r['title']}")
    print(f"frozen: {man['content_sha256']}")
