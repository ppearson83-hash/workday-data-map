#!/usr/bin/env python3
"""Regulation packs with effective dates (ASM-009): EU pay transparency (Directive 2023/970) and UK gender pay gap.

Runs on the dataset frozen by ASM-018 (`paytransparency/readiness.py` writes frozen_workers.csv), on the customer's
machine. Pick the country and the reporting year: the country picks the regulation, the year and the employer's size
pick which rules are in force. Each rule cites its article and the date it takes effect.

usage: regpack.py frozen_workers.csv OUT_DIR --country DE --year 2026 [--workers N] [--as-of YYYY-MM-DD]

Gap figures are produced only once the category and job profile checks (PE-03, JA-01 in readiness.py) pass; the
report says so when they do not. Every figure follows the ASM-003 suppression rule: a group needs at least the pack's
minimum cohort of women and of men, small categories are suppressed with secondary suppression after them, and every
suppression is logged without values.

Writes to OUT_DIR:
  regulation_report.json   aggregates only: gaps, shares, counts; safe to share with an adviser
  art7_category_averages.csv  (EU) average pay by gender per category, for the HR system to serve to a worker who
                           asks (Art. 7); stays with the customer
"""
import argparse, csv, datetime, hashlib, json, logging, pathlib, statistics, sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "paytransparency"))
sys.path.insert(0, str(HERE.parent))
import readiness  # noqa: E402
import engine  # noqa: E402

PACKS = json.loads((HERE / "packs.json").read_text())
GATES = ("PE-03", "JA-01")
PRIVACY_LOG = logging.getLogger("assessment.privacy")


def rule_version():
    h = hashlib.sha256()
    for f in ("regpack.py", "packs.json"):
        h.update((HERE / f).read_bytes())
    return f"{PACKS['version']}+{h.hexdigest()[:12]}"


def regulations_for(country):
    """The regulations that apply in a country (ISO 3166 alpha-2). GB is England, Scotland and Wales; the UK gender pay
    gap rules do not extend to Northern Ireland."""
    c = country.upper()
    return [r for r in PACKS["regulations"] if c in r["countries"]]


def band_for(reg, workers):
    return next((b for b in reg["reporting_bands"]
                 if workers >= b["min_workers"] and workers <= b.get("max_workers", workers)), None)


def due(band, year):
    """The date the report on `year` is due, or None when the band does not report on that year."""
    if year < band["first_reporting_year"] or (year - band["first_reporting_year"]) % band["every_years"]:
        return None
    d = datetime.date.fromisoformat(band["first_due"])
    return d.replace(year=d.year + year - band["first_reporting_year"]).isoformat()


def applicable(reg, year, workers, as_of):
    """Each rule with why it does or does not apply: in force on as_of, the employer's size band, the reporting year."""
    band = band_for(reg, workers)
    out = []
    for rule in reg["rules"]:
        r = {k: rule[k] for k in ("id", "article", "title", "effective_from", "duty", "measure", "why")}
        if as_of < rule["effective_from"]:
            r.update(applies=False, reason=f"not in force until {rule['effective_from']}")
        elif rule.get("all_sizes"):
            r.update(applies=True, reason=f"applies to every employer from {rule['effective_from']}")
        elif band is None:
            low = min(b["min_workers"] for b in reg["reporting_bands"])
            r.update(applies=False, reason=f"reporting starts at {low} workers; this employer has {workers}")
        elif due(band, year) is None:
            first = band["first_reporting_year"]
            r.update(applies=False, reason=(f"employers of this size first report on {first}" if year < first else
                                            f"employers of this size report every {band['every_years']} years "
                                            f"from {first}; {year} is not one of them") + f" ({band['article']})")
        else:
            r.update(applies=True, reason=f"report on {year} due by {due(band, year)} ({band['article']})")
        out.append(r)
    return out


def _f(v):
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def people(workers, reg):
    """Rows for the measures: gender as F or M (others are counted, not compared), pay per FTE by basis."""
    var = reg["variable_components"]
    rows, other = [], {"other recorded": 0, "not recorded": 0}
    for w in workers:
        raw = w.get("gender", "").strip().lower()
        g = readiness.GENDER.get(raw)
        fte, base = _f(w.get("fte")), _f(w.get("base_pay"))
        if not g:
            other["other recorded" if raw in readiness.OTHER_GENDER else "not recorded"] += 1
            continue
        if not fte or base is None:
            continue
        comp = {c: _f(w.get(c)) or 0.0 for c in ("bonus", "allowances", "benefits_in_kind")}
        variable = sum(comp[c] for c in var)
        ordinary = base + (comp["allowances"] if "allowances" not in var else 0.0)  # benefits in kind are not ordinary pay
        rows.append({"gender": g, "category": f"{w.get('grade', '')} / {w.get('job_family', '')}",
                     "base": base / fte, "variable": variable / fte if reg.get("variable_per_fte", True) else variable,
                     "total": (base + sum(comp.values())) / fte, "ordinary": ordinary / fte})
    return rows, other


class Log(list):
    def add(self, rule, reason, groups=None):
        e = {"rule": rule, "reason": reason}
        if groups is not None:
            e["groups"] = groups
        self.append(e)
        PRIVACY_LOG.info("suppressed %s: %s%s", rule, reason, f" ({groups} groups)" if groups is not None else "")


def _gap(f, m, how):
    fn = statistics.mean if how == "mean" else statistics.median
    return round(1 - fn(f) / fn(m), 4) if f and m and fn(m) else None


def measure(rule, rows, k, log, threshold=None):
    """One rule's figure. Returns a dict with value(s) or withheld=True and a note."""
    m, pay = rule["measure"], rule.get("pay")
    F = [r for r in rows if r["gender"] == "F"]
    M = [r for r in rows if r["gender"] == "M"]
    if m in ("mean_gap", "median_gap"):
        key = "variable" if pay == "variable" else pay
        f = [r[key] for r in F if r[key] > 0] if pay == "variable" else [r[key] for r in F]
        mm = [r[key] for r in M if r[key] > 0] if pay == "variable" else [r[key] for r in M]
        if len(f) < k or len(mm) < k:
            log.add(rule["id"], f"fewer than {k} women or {k} men" + (" receiving it" if pay == "variable" else ""))
            return {"withheld": True, "note": f"fewer than {k} women or {k} men" + (" receive this pay" if pay == "variable" else "")}
        return {"value": _gap(f, mm, m.split("_")[0]), "women": len(f), "men": len(mm),
                **({"basis": "workers who received it"} if pay == "variable" else {})}
    if m == "share_receiving":
        if len(F) < k or len(M) < k:
            log.add(rule["id"], f"fewer than {k} women or {k} men")
            return {"withheld": True, "note": f"fewer than {k} women or {k} men"}
        out = {"women": round(sum(r["variable"] > 0 for r in F) / len(F), 4),
               "men": round(sum(r["variable"] > 0 for r in M) / len(M), 4)}
        few = [g for g, grp in (("women", F), ("men", M)) if 0 < sum(r["variable"] > 0 for r in grp) < k]
        if few:  # the law asks for the share anyway; say that it points at few people
            out["note"] = (f"fewer than {k} {' and '.join(few)} received it, so the share points at individuals: "
                           "publish it only where the law requires it")
        return out
    if m == "quartiles":
        srt = sorted(rows, key=lambda r: r[pay])
        q = len(srt) / 4
        bands = [srt[round(i * q): round((i + 1) * q)] for i in range(4)]
        if any(len(b) < k for b in bands):
            log.add(rule["id"], f"a quartile band holds fewer than {k} people")
            return {"withheld": True, "note": f"a quartile band would hold fewer than {k} people"}
        return {"bands": [{"band": n, "n": len(b), "women": round(sum(r["gender"] == "F" for r in b) / len(b), 4)}
                          for n, b in zip(("lower", "lower middle", "upper middle", "upper"), bands)]}
    if m in ("category_gaps", "joint_assessment_trigger", "category_averages"):
        cats = categories(rows, k, log, rule["id"])
        if m == "category_gaps":
            return {"categories": [{x: c[x] for x in ("category", "n", "women", "men", "base_gap", "variable_gap")}
                                   for c in cats["shown"]], "suppressed": cats["suppressed"]}
        if m == "joint_assessment_trigger":
            if not cats["shown"]:
                return {"withheld": True, "suppressed": cats["suppressed"],
                        "note": f"no category has {k} women and {k} men, so none can be assessed here"}
            over = [c["category"] for c in cats["shown"] if c["total_gap"] is not None and abs(c["total_gap"]) >= threshold]
            return {"categories_at_or_over": len(over), "categories_assessed": len(cats["shown"]),
                    "threshold": threshold, "suppressed": cats["suppressed"], "flagged": over}
        return {"categories": len(cats["shown"]), "suppressed": cats["suppressed"], "_rows": cats["shown"]}
    raise ValueError(f"unknown measure {m}")


def categories(rows, k, log, rid):
    groups = {}
    for r in rows:
        groups.setdefault(r["category"], []).append(r)
    stats = []
    for name, g in sorted(groups.items()):
        F = [r for r in g if r["gender"] == "F"]
        M = [r for r in g if r["gender"] == "M"]
        stats.append({"category": name, "n": len(g), "women": len(F), "men": len(M), "_F": F, "_M": M})
    small = [c for c in stats if min(c["women"], c["men"]) < k]
    rest = sorted((c for c in stats if c not in small), key=lambda c: c["n"])
    if small:
        log.add(rid, f"category with fewer than {k} women or {k} men", len(small))
    before = len(small)
    while small and (sum(c["women"] for c in small) < k or sum(c["men"] for c in small) < k) and rest:
        small.append(rest.pop(0))  # secondary: the hidden categories together must not isolate a woman or a man
    if len(small) > before:
        log.add(rid, "secondary suppression (the hidden categories held too few women or men together)", len(small) - before)
    shown, blanked = [], 0
    for c in stats:
        if c in small:
            continue
        F, M = c.pop("_F"), c.pop("_M")
        fv = [r["variable"] for r in F if r["variable"] > 0]
        mv = [r["variable"] for r in M if r["variable"] > 0]
        c.update(base_gap=_gap([r["base"] for r in F], [r["base"] for r in M], "mean"),
                 total_gap=_gap([r["total"] for r in F], [r["total"] for r in M], "mean"),
                 variable_gap=_gap(fv, mv, "mean") if len(fv) >= k and len(mv) >= k else None,
                 avg_base_women=round(statistics.mean(r["base"] for r in F)), avg_base_men=round(statistics.mean(r["base"] for r in M)),
                 avg_variable_women=round(statistics.mean(r["variable"] for r in F)),
                 avg_variable_men=round(statistics.mean(r["variable"] for r in M)))
        if len(fv) < k or len(mv) < k:  # an average over few recipients gives their pay away
            c.update(avg_variable_women=None, avg_variable_men=None)
            blanked += 1
        shown.append(c)
    if blanked:
        log.add(rid, f"variable pay average left blank: fewer than {k} women or {k} men received it", blanked)
    return {"shown": shown, "suppressed": len(small)}


def run_regulation(reg, workers, year, n_workers, as_of, gate):
    k = max(reg.get("min_cohort", engine.MIN_COHORT), engine.MIN_COHORT)
    log = Log()
    rules = applicable(reg, year, n_workers, as_of)
    rows, other = people(workers, reg)
    art7 = None
    for r in rules:
        if not r["applies"]:
            continue
        if not gate["ok"]:
            r.update(withheld=True, note=gate["note"])
            continue
        spec = next(x for x in reg["rules"] if x["id"] == r["id"])
        out = measure(spec, rows, k, log, spec.get("threshold"))
        if "_rows" in out:
            art7 = out.pop("_rows")
        r.update(out)
    return {"regulation": reg["id"], "title": reg["title"], "instrument": reg["instrument"],
            "in_force_from": reg["in_force_from"], "in_force_basis": reg["in_force_basis"],
            "pay_basis": reg["pay_basis"], "min_cohort": k, "workers_compared": len(rows),
            "workers_not_compared": {k2: (v if v == 0 or v >= k else f"fewer than {k}") for k2, v in other.items()},
            "rules": rules, "suppression_log": log}, art7


def gate_status(workers):
    rep, _ = readiness.assess(workers)
    st = {r["id"]: r["status"] for r in rep["results"]}
    failed = [g for g in GATES if st.get(g) != "computable"]
    if failed:
        return {"ok": False, "failed": failed,
                "note": "No gap figures: " + " and ".join(failed) + " do not pass yet. " + rep["categories_summary"] +
                        " Fix the job profiles and categories first (see the readiness report), then rerun."}
    return {"ok": True, "failed": [], "note": None}


def run(frozen_path, out_dir, country, year, n_workers=None, as_of=None):
    workers = readiness.read_table(frozen_path)
    if not workers or "id" not in workers[0]:
        raise SystemExit("the dataset needs an id column: use frozen_workers.csv from readiness.py")
    regs = regulations_for(country)
    scope = "all rows"
    if "country" in workers[0]:
        workers = [w for w in workers if w.get("country", "").upper() == country.upper()]
        scope = f"rows with country {country.upper()}"
    as_of = as_of or datetime.date.today().isoformat()
    n = n_workers if n_workers is not None else len(workers)
    gate = gate_status(workers) if workers else {"ok": False, "failed": list(GATES), "note": "No workers in this country."}
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    report = {"country": country.upper(), "reporting_year": year, "as_of": as_of, "employer_workers": n,
              "dataset_scope": scope, "dataset_sha256": hashlib.sha256(pathlib.Path(frozen_path).read_bytes()).hexdigest(),
              "rule_version": rule_version(), "gate": gate, "regulations": [],
              "note": None if regs else f"No regulation pack covers {country.upper()} yet."}
    (out / "art7_category_averages.csv").unlink(missing_ok=True)  # never leave an earlier run's file behind
    for reg in regs:
        res, art7 = run_regulation(reg, workers, year, n, as_of, gate)
        report["regulations"].append(res)
        if art7 is not None:
            cols = ["category", "n", "women", "men", "avg_base_women", "avg_base_men", "avg_variable_women", "avg_variable_men"]
            with open(out / "art7_category_averages.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, cols, extrasaction="ignore", lineterminator="\n")
                w.writeheader()
                w.writerows(art7)
    (out / "regulation_report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("frozen"), ap.add_argument("out_dir")
    ap.add_argument("--country", required=True), ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--workers", type=int, help="employer head count in the country, if the dataset is a subset")
    ap.add_argument("--as-of", help="date the rules are read at (default today)")
    a = ap.parse_args()
    rep = run(a.frozen, a.out_dir, a.country, a.year, a.workers, a.as_of)
    print(json.dumps({"country": rep["country"], "regulations": [r["regulation"] for r in rep["regulations"]],
                      "gate": rep["gate"]["ok"]}))
