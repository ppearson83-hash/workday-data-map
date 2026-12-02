#!/usr/bin/env python3
"""What-if scenarios: a target span, a pay range, a pay equity remediation budget (ASM-015).

Leaders need to choose between fixes. Each scenario changes one input, recomputes the findings it affects through the
engine (so every privacy rule applies), and says what the change would mean at organisation level.

usage:
  scenario.py extract.tsv span TARGET [--annotations FILE] [--as-of DATE]
  scenario.py extract.tsv range LOW HIGH
  scenario.py extract.tsv remediation TARGET_GAP

Output is organisation level only. It never lists the people or roles a target span would touch, and no figure is
given as posts or people to remove: a span scenario says how many teams sit below the target and how far, not who.
Every group follows the minimum cohort; a cost is shown only where at least that many people share it.
"""
import argparse, copy, json, pathlib, statistics, sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import engine  # noqa: E402

PEOPLE = json.loads((HERE.parent / "packs" / "people.json").read_text())
BASE = {c["id"]: c for c in PEOPLE["checks"]}


def _db(rows, as_of, annotations=None):
    rows = engine.derive(engine.normalise(rows))
    anns = engine.load_annotations(annotations, rows, as_of)
    db = engine.load(rows)
    db.execute("CREATE TABLE annotated (team, kind)")
    db.executemany("INSERT INTO annotated VALUES (?, ?)", [(t, a["kind"]) for t, a in anns.items()])
    return db, rows, anns


def _check(cid, **change):
    c = copy.deepcopy(BASE[cid])
    c.update(change)
    for k in ("evidence_sql", "beside_sql", "attribute_fields"):
        c.pop(k, None)  # a scenario is organisation level: no per-person evidence
    c["output_level"] = "organisation"
    return c


def _run(db, chk, as_of, log, k):
    return engine.run_check(db, chk, as_of, "scenario", None, k, None, log)


def _complement(rows, count_key, cost_key, total, k, log, check):
    """Costs held back for small groups (or groups the engine suppressed whole) must not be recoverable as the total
    minus the shown rows: hide the smallest shown costs until the people behind every hidden cost number at least k.
    Returns False when even that is not enough, so the total must be held back too."""
    held = (total or 0) - sum(r[count_key] or 0 for r in rows if r.get(cost_key) is not None)
    shown = sorted((r for r in rows if r.get(cost_key) is not None and r[count_key]), key=lambda r: r[count_key])
    extra = 0
    while 0 < held < k and shown:
        r = shown.pop(0)
        r[cost_key] = None
        held += r[count_key]
        extra += 1
    if extra:
        log.append({"check": check, "reason": "secondary suppression: a cost hidden so the held-back costs cannot be worked out", "groups": extra})
    return not (0 < held < k)


def _finding(r):
    return {k: r.get(k) for k in ("id", "title", "status", "metric", "population", "note", "suppressed_groups") if r.get(k) is not None}


# ---------- span ----------

def span(rows, target, as_of="2026-12-01", annotations=None, min_cohort=engine.MIN_COHORT):
    """Teams below a target span, on line span and project span together, with annotated teams kept as they are."""
    if not isinstance(target, int) or target < 2:
        raise ValueError("the target span is a whole number of at least 2")
    db, _, anns = _db(rows, as_of, annotations)
    log = []
    below = (f"span > 0 AND span < {target} AND COALESCE(project_span, 0) < {target} AND COALESCE(combined_span, 0) < {target} "
             "AND id NOT IN (SELECT team FROM annotated)")
    base = _run(db, _check("ASM-ORG-01"), as_of, log, min_cohort)
    scen = _run(db, _check("ASM-ORG-01", id="SCN-SPAN", title=f"Teams below a span of {target}",
                           metric_sql=f"SELECT 1.0 * SUM({below}) / NULLIF(SUM(span > 0), 0) AS metric, SUM(span > 0) AS population FROM worker",
                           detail_sql=(f"SELECT layer, COUNT(*) AS n, SUM(span < {target}) AS below_on_line_span, "
                                       f"SUM(span < {target} AND (COALESCE(project_span, 0) >= {target} OR COALESCE(combined_span, 0) >= {target})) AS lifted_by_project_span, "
                                       f"SUM(span < {target} AND id IN (SELECT team FROM annotated)) AS annotated_kept, "
                                       f"SUM({below}) AS below_target, ROUND(AVG(span), 1) AS avg_line_span, "
                                       f"ROUND(SUM(CASE WHEN {below} THEN {target} - span ELSE 0 END), 0) AS reports_short_of_target "
                                       "FROM worker WHERE span > 0 GROUP BY layer ORDER BY layer")),
                as_of, log, min_cohort)
    has_project = db.execute("SELECT COUNT(project_span) FROM worker").fetchone()[0] > 0
    return {"scenario": "span", "target_span": target, "as_of": as_of,
            "baseline": _finding(base), "scenario_finding": _finding(scen), "by_layer": scen["detail"],
            "annotated_teams": len(anns), "project_span_in_extract": has_project,
            "note": None if has_project else engine.NO_PROJECT_SPAN, "suppression_log": log}


# ---------- pay range ----------

def pay_range(rows, low, high, as_of="2026-12-01", min_cohort=engine.MIN_COHORT):
    """Recompute the range finding (RW-01) for a new compa-ratio range, and the cost of lifting everyone to its floor."""
    if not 0 < low < 1 < high:
        raise ValueError("the range is a compa-ratio floor below 1 and a ceiling above 1, e.g. 0.85 1.15")
    db, _, _ = _db(rows, as_of)
    log = []
    base = _run(db, _check("ASM-RW-01"), as_of, log, min_cohort)
    cost = f"CASE WHEN compa_ratio < {low} THEN ({low} - compa_ratio) * base_pay / compa_ratio ELSE 0 END"
    scen = _run(db, _check("ASM-RW-01", id="SCN-RANGE", title=f"Pay outside a {low:.2f}-{high:.2f} compa-ratio range",
                           metric_sql=f"SELECT 1.0 * SUM(compa_ratio < {low} OR compa_ratio > {high}) / COUNT(*) AS metric, COUNT(*) AS population FROM worker WHERE compa_ratio IS NOT NULL",
                           detail_sql=(f"SELECT grade, COUNT(*) AS n, SUM(compa_ratio < {low}) AS below_floor, SUM(compa_ratio > {high}) AS above_ceiling, "
                                       f"CASE WHEN SUM(compa_ratio < {low}) = 0 THEN 0 WHEN SUM(compa_ratio < {low}) >= {min_cohort} THEN ROUND(SUM({cost}), -2) END AS cost_to_floor "
                                       "FROM worker WHERE compa_ratio > 0 AND base_pay > 0 GROUP BY grade ORDER BY grade")),
                as_of, log, min_cohort)
    n_below, total = db.execute(f"SELECT SUM(compa_ratio < {low}), SUM({cost}) FROM worker WHERE compa_ratio > 0 AND base_pay > 0").fetchone()
    bill = db.execute("SELECT SUM(base_pay) FROM worker WHERE base_pay > 0").fetchone()[0] or 0
    whole = _complement(scen["detail"], "below_floor", "cost_to_floor", n_below, min_cohort, log, "SCN-RANGE")
    budget = ({"cost_to_floor": round(total, -2), "share_of_base_pay_bill": round(total / bill, 4), "people_below_floor": n_below}
              if (n_below or 0) >= min_cohort and whole else
              {"note": f"fewer than {min_cohort} people sit below the new floor, so the cost is not shown"})
    if (n_below or 0) < min_cohort or not whole:
        log.append({"check": "SCN-RANGE", "reason": f"cost to floor held back: fewer than {min_cohort} people below it"})
    return {"scenario": "range", "low": low, "high": high, "as_of": as_of, "baseline": _finding(base),
            "scenario_finding": _finding(scen), "by_grade": scen["detail"], "budget": budget, "suppression_log": log}


# ---------- pay equity remediation ----------

def remediation(rows, target_gap, by=("grade", "family"), as_of="2026-12-01", min_cohort=engine.MIN_COHORT):
    """The budget to bring each category's median gap (women vs men, pay per FTE) to target_gap or less, by raising
    the women below the target line to it. Categories without min_cohort women and men are not assessed."""
    if not 0 <= target_gap < 0.5:
        raise ValueError("the target gap is a share between 0 and 0.5, e.g. 0.02")
    db, rows, _ = _db(rows, as_of)
    log = []
    groups = {}
    for r in db.execute(f"SELECT id, {', '.join(by)}, gender, pay_fte, fte FROM worker WHERE gender IN ('F', 'M') AND pay_fte > 0"):
        groups.setdefault(tuple(str(r[c]) for c in by), {"F": [], "M": []})[r["gender"]].append(dict(r))
    raised, cats, skipped, total, people = {}, [], 0, 0.0, 0
    for key, g in sorted(groups.items()):
        if min(len(g["F"]), len(g["M"])) < min_cohort:
            skipped += 1
            continue
        line = (1 - target_gap) * statistics.median(r["pay_fte"] for r in g["M"])
        if statistics.median(r["pay_fte"] for r in g["F"]) >= line:
            continue
        up = [r for r in g["F"] if r["pay_fte"] < line]
        cost = sum((line - r["pay_fte"]) * (r["fte"] or 1) for r in up)
        for r in up:
            raised[r["id"]] = line
        total += cost
        people += len(up)
        row = {"category": " / ".join(key), "n": len(g["F"]) + len(g["M"]), "women_raised": len(up)}
        if len(up) >= min_cohort:
            row["cost"] = round(cost, -2)
        else:
            log.append({"check": "SCN-REMEDIATION", "reason": f"a category cost held back: fewer than {min_cohort} women raised in it"})
        cats.append(row)
    if skipped:
        log.append({"check": "SCN-REMEDIATION", "reason": f"category with fewer than {min_cohort} women or {min_cohort} men", "groups": skipped})
    bill = db.execute("SELECT SUM(base_pay) FROM worker WHERE base_pay > 0").fetchone()[0] or 0
    whole = _complement(cats, "women_raised", "cost", people, min_cohort, log, "SCN-REMEDIATION")
    for row in cats:  # a handful of women raised in one category is a small group: show the count only from k
        if row["women_raised"] < min_cohort:
            row["women_raised"] = None
    before = engine.headline_gap(db, {"min_cohort": min_cohort})
    db.executemany("UPDATE worker SET pay_fte = ? WHERE id = ?", [(v, k) for k, v in raised.items()])
    after = engine.headline_gap(db, {"min_cohort": min_cohort})
    budget = ({"budget": round(total, -2), "share_of_base_pay_bill": round(total / bill, 4) if bill else None,
               "women_raised": people} if people >= min_cohort and whole else
              {"note": f"fewer than {min_cohort} women would be raised, so the budget is not shown", "women_raised": None})
    return {"scenario": "remediation", "target_gap": target_gap, "category": list(by), "as_of": as_of,
            "headline_median_gap": {"before": before.get("signed_metric"), "after": after.get("signed_metric")},
            "categories_adjusted": len(cats), "categories_not_assessed": skipped, "by_category": cats,
            **budget, "suppression_log": log}


# ---------- rendering ----------

def pct(v):
    return "–" if v is None else f"{v * 100:.1f}%"


def gap(v):
    """A signed median gap in words: positive means women are paid less."""
    if v is None:
        return "not reported (too few people)"
    return f"{pct(v)} (women paid less)" if v > 0 else f"{pct(-v)} in women's favour" if v < 0 else "0.0%"


def money(v):
    return "held back" if v is None else f"{v:,.0f}"


def render_md(s):
    out = []
    if s["scenario"] == "span":
        b, n = s["baseline"], s["scenario_finding"]
        out += [f"# Scenario: a target span of {s['target_span']}", "", "## Key insights", "",
                f"- **{pct(n.get('metric'))} of line managers lead a team below {s['target_span']}** once project span and annotated "
                f"teams are taken into account ({n.get('status')}). Today's narrow-span finding is {pct(b.get('metric'))} ({b.get('status')}).",
                f"- **{s['annotated_teams']} annotated {'team is' if s['annotated_teams'] == 1 else 'teams are'} kept as {'it is' if s['annotated_teams'] == 1 else 'they are'}**: task-based, player-coach and interim teams are "
                "counted apart, never folded into the target.",
                "- **This is a team count, not a list.** It says how many teams sit below the target and how far, so leaders can "
                "choose where to merge teams or widen roles; it never names a team, a manager or a role."]
        if s["note"]:
            out.append(f"- **No project span in this extract.** {s['note']}")
        out += ["", "| Layer | Line managers | Below on line span | Lifted by project span | Annotated, kept | Below target | Average line span |",
                "|---|---|---|---|---|---|---|"]
        out += [f"| {d['layer']} | {d['n']} | {d['below_on_line_span']} | {d['lifted_by_project_span']} | {d['annotated_kept']} | {d['below_target']} | {d['avg_line_span']} |"
                for d in s["by_layer"]]
    elif s["scenario"] == "range":
        b, n, bud = s["baseline"], s["scenario_finding"], s["budget"]
        out += [f"# Scenario: a {s['low']:.2f}-{s['high']:.2f} compa-ratio range", "", "## Key insights", "",
                f"- **{pct(n.get('metric'))} of people would sit outside the new range** ({n.get('status')}), against {pct(b.get('metric'))} "
                f"outside today's 0.80-1.20 ({b.get('status')}).",
                (f"- **Lifting everyone to the new floor costs about {bud['cost_to_floor']:,.0f}** a year in base pay, "
                 f"{pct(bud['share_of_base_pay_bill'])} of the base pay bill." if "cost_to_floor" in bud else f"- **{bud['note']}.**"),
                "", "| Grade | People | Below floor | Above ceiling | Cost to floor |", "|---|---|---|---|---|"]
        out += [f"| {d['grade']} | {d['n']} | {d['below_floor']} | {d['above_ceiling']} | {money(d.get('cost_to_floor'))} |"
                for d in s["by_grade"]]
    else:
        g = s["headline_median_gap"]
        out += [f"# Scenario: a pay equity remediation budget for a {pct(s['target_gap'])} gap", "", "## Key insights", "",
                (f"- **About {s['budget']:,.0f} a year** ({pct(s['share_of_base_pay_bill'])} of the base pay bill) brings every assessed "
                 f"category's median gap to {pct(s['target_gap'])} or less, by raising {s['women_raised']} women to the line."
                 if "budget" in s else f"- **{s['note']}.**"),
                (f"- **The headline median gap moves from {gap(g['before'])} to {gap(g['after'])}.**" if g["before"] != g["after"] else
                 f"- **The headline median gap stays at {gap(g['before'])}.**") + " Category fixes do not close a gap that comes "
                "from who is in which grade: that needs progression, not pay.",
                f"- **{s['categories_not_assessed']} categories could not be assessed** because they hold fewer than 5 women or 5 men; "
                "review them by hand before setting the budget."]
        out += ["", "| Category | People | Women raised | Cost |", "|---|---|---|---|"]
        out += [f"| {d['category']} | {d['n']} | {d['women_raised'] if d['women_raised'] is not None else f'fewer than {engine.MIN_COHORT}'} | {money(d.get('cost'))} |"
                for d in s["by_category"]]
    return "\n".join(out) + "\n"


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("extract")
    ap.add_argument("kind", choices=("span", "range", "remediation"))
    ap.add_argument("values", nargs="+")
    ap.add_argument("--annotations"), ap.add_argument("--as-of", default="2026-12-01")
    ap.add_argument("--format", choices=("md", "json"), default="md")
    a = ap.parse_args(argv)
    rows = engine.read_tsv(a.extract)
    if a.kind == "span":
        anns = json.loads(pathlib.Path(a.annotations).read_text()) if a.annotations else None
        s = span(rows, int(a.values[0]), a.as_of, anns)
    elif a.kind == "range":
        s = pay_range(rows, float(a.values[0]), float(a.values[1]), a.as_of)
    else:
        s = remediation(rows, float(a.values[0]), as_of=a.as_of)
    sys.stdout.write(json.dumps(s, indent=1) + "\n" if a.format == "json" else render_md(s))


if __name__ == "__main__":
    main(sys.argv[1:])
