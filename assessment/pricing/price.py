"""Price each finding as a yearly range and give it a stay, fix or leave verdict (ASM-022).

    python3 assessment/pricing/price.py results.json extract.tsv > pricing.md
    python3 assessment/pricing/price.py results.json extract.tsv --format json > pricing.json
    python3 assessment/pricing/price.py results.json extract.tsv --format html > pricing.html

results.json is the engine's output for the same extract (assessment/engine.py). For every red or amber finding
from the people-side packs the pricer gives:

- verdict: fix in Workday by configuration (fix_config), fix only with partner or specialist work (fix_partner),
  or cannot be fixed without leaving Workday (leave). A leave verdict needs verdict_evidence in library.json;
  without it the verdict falls back to fix_config and says so.
- a yearly money estimate as a low and high figure, with the rule, the formula and its inputs, or 'not priced'
  with the reason. Inputs are group sums and counts only, each over at least MIN_COHORT people, so no figure is
  one person's pay. No estimate is expressed as posts or people to remove.
- whether the estimate counts in the roll-up total. Estimates resting on a heuristic (the pricing rule's or the
  finding's benchmark), or on a benchmark that does not fit the organisation's size, are shown but left out of
  the total, and the roll-up says how much was left out.

Rules and their parameters live in library.json (versioned). Rerunning on the same extract, results and library
version gives the same figures: nothing here is random, and figures are rounded the same way every time."""
import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import engine  # noqa: E402

LIBRARY = HERE / "library.json"
PEOPLE_PACKS = ("org_design", "job_architecture", "reward", "pay_equity", "data_quality")
MIN_COHORT = engine.MIN_COHORT
VERDICTS = ("fix_config", "fix_partner", "leave")
KINDS = ("staying", "fixing")   # staying: money spent every year while nothing changes; fixing: the yearly cost of the fix


class NotPriced(Exception):
    """The formula cannot give a figure for this finding (too few people, no data); the message says why."""


def money(x):
    """Round a yearly figure the same way every time: to the nearest 10 below 1,000, else to the nearest 100."""
    x = float(x)
    return int(round(x, -1 if abs(x) < 1000 else -2))


def _cohort(n, what):
    if n < MIN_COHORT:
        raise NotPriced(f"fewer than {MIN_COHORT} people {what}, so a sum would come close to one person's pay")


# ---------- formulas: each returns pay cost (before on-costs) and its inputs; group sums and counts only ----------

def manager_time_share(db, p, r):
    # When the finding on the narrower group is shown too, this one prices only the managers outside it, so the two
    # published sums never overlap (their difference would isolate a few managers' pay) and nobody is priced twice.
    lo = max([p.get("span_min", 1)] + [v for k, v in p.get("span_min_if_shown", {}).items() if k in r.get("_shown", ())])
    row = db.execute("SELECT COUNT(*) n, SUM(base_pay) pay FROM worker WHERE span BETWEEN ? AND ?", (lo, p["span_max"])).fetchone()
    _cohort(row["n"], "in that group of managers")
    return {"low": row["pay"] * p["low"], "high": row["pay"] * p["high"], "kind": "staying",
            "formula": f"base pay of the managers with {lo} to {p['span_max']} reports ({row['n']}) x {p['low']:.0%} to {p['high']:.0%}",
            "inputs": {"managers": row["n"], "their_base_pay_total": money(row["pay"]),
                       "time_share_low": p["low"], "time_share_high": p["high"]}}


def management_cost_above_threshold(db, p, r):
    m, g, a = float(r["metric"]), float(r["green_max"]), float(r["amber_max"])
    row = db.execute("SELECT COUNT(*) n, SUM(base_pay) pay FROM worker WHERE base_pay > 0").fetchone()
    _cohort(row["n"], "in the organisation")
    return {"low": max(0.0, m - a) * row["pay"], "high": max(0.0, m - g) * row["pay"], "kind": "staying",
            "formula": "total base pay x (manager share of pay - amber threshold) to (manager share - green threshold)",
            "inputs": {"total_base_pay": money(row["pay"]), "manager_share": m, "green_max": g, "amber_max": a}}


def compa_lift(db, p, r):
    lo = p["floor"]
    row = db.execute("SELECT COUNT(*) n, SUM(? * base_pay / compa_ratio - base_pay) cost FROM worker "
                     "WHERE compa_ratio > 0 AND compa_ratio < ?", (lo, lo)).fetchone()
    if not row["n"]:
        raise NotPriced(f"nobody is below a compa-ratio of {lo:.2f}; pay above a compa-ratio of 1.20 is priced on "
                        "ASM-RW-02 where it is also above the range maximum")
    _cohort(row["n"], f"below a compa-ratio of {lo:.2f}")
    return {"low": row["cost"], "high": row["cost"], "kind": "fixing", "formula": f"sum over compa-ratios below {lo:.2f} of ({lo:.2f} x pay / compa-ratio - pay)",
            "inputs": {"people_to_lift": row["n"], "lift_pay_total": money(row["cost"])}}


def range_shortfall(db, p, r):
    # Range solved per worker: compa = 1 - h + 2h * penetration, so h = (1 - compa) / (1 - 2 * penetration);
    # min = midpoint * (1 - h), max = midpoint * (1 + h), midpoint = pay / compa.
    rows = db.execute("SELECT base_pay, compa_ratio c, penetration p FROM worker WHERE base_pay > 0 AND compa_ratio > 0 "
                      "AND penetration IS NOT NULL AND (penetration < 0 OR penetration > 1)").fetchall()
    b_n = b_cost = a_n = a_cost = 0
    for x in rows:
        h = (1 - x["c"]) / (1 - 2 * x["p"])
        mid = x["base_pay"] / x["c"]
        if x["p"] < 0:
            b_n, b_cost = b_n + 1, b_cost + max(0.0, mid * (1 - h) - x["base_pay"])
        else:
            a_n, a_cost = a_n + 1, a_cost + max(0.0, x["base_pay"] - mid * (1 + h))
    return _two_parts({"n": b_n, "cost": b_cost}, {"n": a_n, "cost": a_cost},
                      "lift pay below the range minimum to the minimum", "pay above the range maximum")


def _two_parts(below, above, below_label, above_label):
    """A remediation cost (lift) plus a yearly cost of staying (pay above the band); each part needs a cohort."""
    parts, inputs, skipped = [], {}, []
    for key, row, label, kind in (("lift", below, below_label, "fixing"), ("above", above, above_label, "staying")):
        n, cost = row["n"] or 0, row["cost"] or 0.0
        if n == 0:
            continue
        if n < MIN_COHORT:
            skipped.append(f"{label}: fewer than {MIN_COHORT} people, not priced")
            continue
        parts.append({"kind": kind, "low": cost, "high": cost})
        inputs[f"{key}_people"], inputs[f"{key}_pay_total"] = n, money(cost)
    if not parts:
        raise NotPriced("; ".join(skipped) or "nobody is outside the band")
    total = sum(x["low"] for x in parts)
    out = {"low": total, "high": total, "parts": parts, "formula": f"{below_label}, plus {above_label} (yearly)", "inputs": inputs}
    if skipped:
        out["note"] = "; ".join(skipped)
    return out


def lift_to_new_hire_median(db, p, r):
    as_of = r["_as_of"]
    cut = f"{int(as_of[:4]) - p['recent_years']}{as_of[4:]}"
    groups = defaultdict(list)
    for x in db.execute("SELECT profile, grade_profile, hire_date, pay_fte, fte FROM worker WHERE pay_fte > 0 "
                        "AND profile IS NOT NULL AND grade_profile IS NOT NULL AND hire_date <= ?", (as_of,)):
        groups[(x["profile"], x["grade_profile"])].append(dict(x))
    n = full = skipped = 0
    for g in groups.values():
        old = [x for x in g if x["hire_date"] and x["hire_date"] < cut]
        new = [x["pay_fte"] for x in g if x["hire_date"] and x["hire_date"] >= cut]
        if len(old) < 2 or not new or not any(v > statistics.median(x["pay_fte"] for x in old) for v in new):
            continue
        if len(new) < MIN_COHORT:
            skipped += 1   # the target would be a median over fewer than MIN_COHORT hires, near one person's pay
            continue
        target = statistics.median(new)
        for x in old:
            if x["pay_fte"] < target:
                n, full = n + 1, full + (target - x["pay_fte"]) * (x["fte"] or 1)
    if not n and skipped:
        raise NotPriced(f"every group with a new-hire premium has fewer than {MIN_COHORT} recent hires, so their median "
                        "would come close to one person's pay")
    _cohort(n, "to lift")
    out = {"low": full / 2, "high": full, "kind": "fixing",
           "formula": "longer-serving peers below the recent hires' median: half (low) or all (high) of the gap, per FTE x FTE",
           "inputs": {"peers_to_lift": n, "full_gap_pay_total": money(full)}}
    if skipped:
        out["note"] = f"{skipped} group(s) with fewer than {MIN_COHORT} recent hires are not priced"
    return out


def close_category_gaps(db, p, r):
    flagged = {d["category"] for d in r.get("detail") or [] if d.get("at_or_over_trigger")}
    if not flagged:
        raise NotPriced("no category at or over the trigger is shown (categories below the cohort size are suppressed)")
    by = p["category"]
    groups = defaultdict(lambda: {"F": [], "M": []})
    for x in db.execute(f"SELECT {', '.join(by)}, gender, pay_fte, fte FROM worker WHERE gender IN ('F','M') AND pay_fte > 0"):
        key = " / ".join(str(x[c]) for c in by)
        if key in flagged:
            groups[key][x["gender"]].append((x["pay_fte"], x["fte"] or 1))
    low = high = 0.0
    n = 0
    lo_t = p.get("low_target", 0.96)
    for g in groups.values():
        mf, mm = statistics.median(v for v, _ in g["F"]), statistics.median(v for v, _ in g["M"])
        (lower, ml), mo = ((g["F"], mf), mm) if mf < mm else ((g["M"], mm), mf)
        pay = sum(v * fte for v, fte in lower)
        n += len(lower)
        high += pay * max(0.0, mo / ml - 1)
        low += pay * max(0.0, lo_t * mo / ml - 1)
    _cohort(n, "in the lower-paid groups")
    return {"low": low, "high": high, "kind": "fixing",
            "formula": (f"in each flagged category, raise the lower-paid gender's pay in proportion until its median reaches "
                        f"{lo_t:.0%} (low, under the 5% trigger) or 100% (high) of the other gender's median"),
            "inputs": {"categories": len(groups), "lower_paid_people": n}}


def adjusted_gap_cost(db, p, r):
    g = r.get("signed_metric")
    if g is None:
        raise NotPriced(r.get("note") or "the regression could not run")
    sex = "F" if g > 0 else "M"
    row = db.execute("SELECT COUNT(*) n, SUM(base_pay) pay FROM worker WHERE gender = ? AND base_pay > 0", (sex,)).fetchone()
    _cohort(row["n"], "of the lower-paid gender")
    factor = g / (1 - g) if g > 0 else -g
    return {"low": row["pay"] * factor, "high": row["pay"] * factor, "kind": "fixing",
            "formula": "base pay of the lower-paid gender x the uplift that closes the unexplained gap",
            "inputs": {"unexplained_gap": g, "lower_paid_people": row["n"], "their_base_pay_total": money(row["pay"])}}


FORMULAS = {f.__name__: f for f in (manager_time_share, management_cost_above_threshold, compa_lift, range_shortfall,
                                    lift_to_new_hire_median, close_category_gaps, adjusted_gap_cost)}


# ---------- pricing ----------

def verdict(entry, lib):
    v = entry.get("verdict", "fix_config")
    if v not in VERDICTS:
        raise ValueError(f"unknown verdict {v!r}")
    ev = [x for x in entry.get("verdict_evidence", []) if isinstance(x, str) and len(x.strip()) >= 20]
    if v == "leave" and not ev:
        return "fix_config", ("A leave verdict was proposed without evidence that Workday cannot do this, "
                              "so it defaults to fix in Workday.")
    return v, entry.get("verdict_note", "")


def price_finding(db, r, entry, lib):
    v, vnote = verdict(entry, lib)
    out = {"finding": r["id"], "title": r["title"], "pack": r["pack"], "status": r["status"],
           "verdict": v, "verdict_label": lib["verdicts"][v], "verdict_note": vnote,
           "verdict_evidence": entry.get("verdict_evidence", []) if v == "leave" else [],
           "module": entry.get("module", ""), "priced": False}
    if not entry.get("formula"):
        out["not_priced"] = entry["not_priced"]
        return out
    try:
        f = FORMULAS[entry["formula"]](db, entry.get("params", {}), r)
    except NotPriced as e:
        msg = str(e)
        out["not_priced"] = msg[:1].upper() + msg[1:] + ("" if msg.endswith(".") else ".")
        return out
    oc = lib["employer_oncost"]
    parts = f.get("parts") or [{"kind": f["kind"], "low": f["low"], "high": f["high"]}]
    by = {k: (money(sum(x["low"] for x in parts if x["kind"] == k) * (1 + oc["low"])),
              money(sum(x["high"] for x in parts if x["kind"] == k) * (1 + oc["high"]))) for k in KINDS}
    out.update(priced=True, rule=entry["rule"], formula=f["formula"], inputs=f["inputs"], basis=entry["basis"],
               low=by["staying"][0] + by["fixing"][0], high=by["staying"][1] + by["fixing"][1],
               staying_low=by["staying"][0], staying_high=by["staying"][1],
               fixing_low=by["fixing"][0], fixing_high=by["fixing"][1],
               oncost=f"high end includes employer on-costs of {oc['high']:.0%} ({oc['basis']})")
    if f.get("note"):
        out["note"] = f["note"]
    bm = r.get("benchmark") or {}
    why = []
    if entry["basis"] == "heuristic":
        why.append("the pricing rule is a heuristic")
    if bm.get("type") == "heuristic":
        why.append("the finding's threshold is a heuristic")
    if entry.get("context_only"):
        why.append(entry["context_only"])
    if bm.get("size_fit") == "outside":
        why.append(f"the finding's benchmark does not fit this organisation's size ({bm.get('population', '')})")
    out["in_total"] = not why
    if why:
        out["excluded_because"] = "; ".join(why)
    return out


def build(results, rows, lib=None, currency="GBP"):
    lib = lib or json.load(open(LIBRARY, encoding="utf-8"))
    if not results.get("as_of"):
        raise ValueError("results.json has no as_of")
    if results.get("population") is not None and results["population"] != len(rows):
        raise ValueError(f"results.json covers {results['population']} people but the extract has {len(rows)}: "
                         "price the extract the results were run on")
    db = engine.load(engine.derive(engine.normalise(rows)))
    shown = [r for r in results["results"] if r.get("pack") in PEOPLE_PACKS and r.get("status") in ("red", "amber")]
    ids = {r["id"] for r in shown}
    findings = []
    for r in shown:
        entry = lib["entries"].get(r["id"])
        if entry is None:
            raise KeyError(f"{r['id']}: no pricing entry in library.json")
        findings.append(price_finding(db, dict(r, _as_of=results["as_of"], _shown=ids), entry, lib))
    # A finding that prices the same money as another one in the total is shown but left out, so nothing counts twice.
    by_id = {f["finding"]: f for f in findings}
    for f in findings:
        for other in lib["entries"][f["finding"]].get("overlaps", []):
            o = by_id.get(other)
            if f["priced"] and f["in_total"] and o and o["priced"] and o["in_total"]:
                f["in_total"] = False
                f["excluded_because"] = f"it prices the same money as {other}, which is in the total"
    inc = [f for f in findings if f["priced"] and f["in_total"]]
    exc = [f for f in findings if f["priced"] and not f["in_total"]]
    leave = [f for f in inc if f["verdict"] == "leave"]
    s = lambda fs, k: sum(f[k] for f in fs)  # noqa: E731
    roll = {"staying_low": s(inc, "staying_low"), "staying_high": s(inc, "staying_high"),
            "fixing_low": s(inc, "fixing_low"), "fixing_high": s(inc, "fixing_high"),
            "excluded_low": s(exc, "low"), "excluded_high": s(exc, "high"),
            "excluded_findings": len(exc), "not_priced": sum(not f["priced"] for f in findings),
            "leave_recovers_low": s(leave, "staying_low"), "leave_recovers_high": s(leave, "staying_high"),
            **{v: sum(f["verdict"] == v for f in findings) for v in VERDICTS}}
    return {"as_of": results.get("as_of"), "currency": currency, "library_version": lib["version"],
            "results_library_version": results.get("library_version"), "population": results.get("population"),
            "pay_definition": lib["pay_definition"], "oncost": lib["employer_oncost"], "findings": findings, "rollup": roll}


# ---------- output ----------

def fmt(x, cur):
    sym = {"GBP": "£", "EUR": "€", "USD": "$"}.get(cur, cur + " ")
    return f"{sym}{x:,.0f}"


def rng(f, cur):
    return fmt(f["low"], cur) if f["low"] == f["high"] else f"{fmt(f['low'], cur)} to {fmt(f['high'], cur)}"


def headline(doc):
    r, c = doc["rollup"], doc["currency"]
    rg = lambda a, b: fmt(a, c) if a == b else f"{fmt(a, c)} to {fmt(b, c)}"  # noqa: E731
    lines = [f"Staying as you are costs about {rg(r['staying_low'], r['staying_high'])} a year on the findings priced "
             "with a fitting basis: money spent every year while nothing changes, such as pay above the agreed ranges.",
             (f"Fixing the gaps the organisation is exposed on would cost about {rg(r['fixing_low'], r['fixing_high'])} a "
              "year in pay lifts. That is the price of acting, not a loss, and it is shown apart so the two are never added up as a saving."
              if r["fixing_high"] else "None of the priced fixes in the total needs a pay lift.")]
    if r["leave"]:
        lines.append(f"{r['leave']} finding(s) cannot be fixed without leaving Workday; leaving would stop "
                     f"{rg(r['leave_recovers_low'], r['leave_recovers_high'])} of the yearly cost of staying.")
    else:
        lines.append("None of these findings needs you to leave Workday: every one can be fixed in place, so leaving "
                     "would stop none of the cost of staying that fixing in Workday would not.")
    if r["excluded_findings"]:
        lines.append(f"A further {rg(r['excluded_low'], r['excluded_high'])} on {r['excluded_findings']} finding(s) is "
                     "shown but left out of those totals (a heuristic, an ill-fitting benchmark, context only, or money "
                     "another finding already counts).")
    return lines


def markdown(doc):
    c, r = doc["currency"], doc["rollup"]
    out = [f"# What the findings cost ({len(doc['findings'])} findings, as of {doc['as_of']})", "",
           *headline(doc), "",
           f"Pricing library {doc['library_version']}, benchmark library {doc['results_library_version']}. "
           f"{doc['pay_definition']} All figures are yearly, in {c}; the high end includes employer "
           f"on-costs of {doc['oncost']['high']:.0%}. No figure is a count of posts or people to remove.", "",
           "| Finding | Status | Verdict | Yearly cost | In the total |", "|---|---|---|---|---|"]
    for f in doc["findings"]:
        cost = rng(f, c) if f["priced"] else "not priced"
        inc = ("yes" if f["in_total"] else "no: " + f["excluded_because"]) if f["priced"] else ""
        out.append(f"| {f['finding']} {f['title']} | {f['status']} | {f['verdict_label']} | {cost} | {inc} |")
    out += ["", f"Not priced: {r['not_priced']}. Verdicts: {r['fix_config']} fix by configuration, "
            f"{r['fix_partner']} fix with partner work, {r['leave']} leave.", ""]
    for f in doc["findings"]:
        out += [f"## {f['finding']}: {f['title']}", "", f"**Verdict.** {f['verdict_label']}. {f['verdict_note']}"]
        if f["verdict_evidence"]:
            out.append("Evidence that Workday cannot do it: " + "; ".join(f["verdict_evidence"]))
        if f["module"]:
            out.append(f"Fixed in the free system by: {f['module']}.")
        if f["priced"]:
            split = ", ".join(f"{k} {fmt(f[k + '_low'], c)} to {fmt(f[k + '_high'], c)}" for k in KINDS if f[k + "_high"])
            out += ["", f"**Yearly cost.** {rng(f, c)} ({split}; {f['basis']} basis). {f['rule']}",
                    f"- Formula: {f['formula']}; {f['oncost']}",
                    "- Inputs: " + ", ".join(f"{k} = {v}" for k, v in f["inputs"].items())]
            if f.get("note"):
                out.append(f"- Note: {f['note']}")
            if not f["in_total"]:
                out.append(f"- Left out of the total: {f['excluded_because']}.")
        else:
            out += ["", f"**Not priced.** {f['not_priced']}"]
        out.append("")
    return "\n".join(out)


VERDICT_COLOR = {"fix_config": "var(--good)", "fix_partner": "var(--warning)", "leave": "var(--critical)"}


def range_chart(doc, w=640):
    """One horizontal bar per priced finding from its low to its high figure; left-out findings are hatched."""
    import html as h
    ps = [f for f in doc["findings"] if f["priced"]]
    if not ps:
        return ""
    top = max(f["high"] for f in ps) * 1.1 or 1
    lw, rh = 170, 30
    hgt = rh * len(ps) + 24
    o = [f'<svg viewBox="0 0 {w} {hgt}" width="100%" role="img" aria-label="Yearly cost range per finding">',
         '<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
         '<rect width="3" height="6" fill="var(--na)"/></pattern></defs>']
    span = w - lw - 90
    for i, f in enumerate(ps):
        y = 8 + i * rh
        x0, x1 = lw + span * f["low"] / top, lw + span * f["high"] / top
        fill = VERDICT_COLOR[f["verdict"]] if f["in_total"] else "url(#hatch)"
        tip = f"{f['finding']}: {rng(f, doc['currency'])}" + ("" if f["in_total"] else " (left out of the total)")
        o.append(f'<text x="{lw - 8}" y="{y + 15}" text-anchor="end">{h.escape(f["finding"])}</text>')
        o.append(f'<rect class="hit" x="{x0:.1f}" y="{y + 4}" width="{max(3.0, x1 - x0):.1f}" height="16" rx="4" '
                 f'fill="{fill}" data-tip="{h.escape(tip)}"/>')
        o.append(f'<text class="val" x="{max(x1, x0 + 3) + 6:.1f}" y="{y + 16}">{h.escape(fmt(f["high"], doc["currency"]))}</text>')
    return "".join(o) + "</svg>"


def html_page(doc):
    import html as h
    from report_html import CSS, JS, dot
    e, c, r = h.escape, doc["currency"], doc["rollup"]
    n_pr = sum(f["priced"] for f in doc["findings"])
    o = ['<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
         f'<title>Finding costs</title><style>{CSS}.verdict{{font-weight:600}}.kv{{font-size:13px;color:var(--ink-2);overflow-wrap:anywhere}}</style></head><body><main>',
         f'<h1>What the findings cost</h1><p class="sub">As of {e(str(doc["as_of"]))} · yearly, in {e(c)} · pricing library {e(doc["library_version"])}</p>',
         '<div class="tiles">',
         f'<div class="tile"><div class="n">{e(fmt(r["staying_low"], c))}–{e(fmt(r["staying_high"], c))}</div><div class="l">Staying as you are costs a year</div></div>',
         f'<div class="tile"><div class="n">{e(fmt(r["fixing_low"], c))}–{e(fmt(r["fixing_high"], c))}</div><div class="l">Fixing the gaps costs a year in pay lifts</div></div>',
         f'<div class="tile"><div class="n">{e(fmt(r["excluded_high"], c))}</div><div class="l">Left out (heuristic or ill-fitting basis), up to</div></div>',
         f'<div class="tile"><div class="n">{e(fmt(r["leave_recovers_high"], c))}</div><div class="l">Only leaving would stop, up to · {r["not_priced"]} not priced</div></div></div>',
         '<div class="panel">' + "".join(f'<p>{e(x)}</p>' for x in headline(doc)) +
         f'<p class="muted">{e(doc["pay_definition"])} The high end of each range includes employer on-costs of '
         f'{doc["oncost"]["high"]:.0%}. No figure is a count of posts or people to remove.</p></div>',
         f'<h2>Yearly cost range per finding ({n_pr} priced)</h2><div class="panel">{range_chart(doc)}'
         '<div class="legend"><span><i class="sw" style="background:var(--good)"></i>Fix by configuration</span>'
         '<span><i class="sw" style="background:var(--warning)"></i>Fix with partner work</span>'
         '<span><i class="sw" style="background:var(--critical)"></i>Leave</span>'
         '<span><i class="sw" style="background:var(--na)"></i>Left out of the total</span></div></div>',
         '<h2>Each finding</h2><div class="cards">']
    for f in doc["findings"]:
        o.append(f'<article class="card" id="{e(f["finding"])}"><header><div><h3>{e(f["title"])}</h3>'
                 f'<p class="sub">{e(f["finding"])} · {e(f["pack"].replace("_", " "))}</p></div>'
                 f'<span class="pill">{dot(f["status"])}{e(f["status"].title())}</span></header>'
                 f'<div class="why"><div><b>Verdict</b><span class="verdict">{e(f["verdict_label"])}</span>. {e(f["verdict_note"])}'
                 + (f' Evidence: {e("; ".join(f["verdict_evidence"]))}' if f["verdict_evidence"] else "")
                 + (f'<br><span class="muted">Free system: {e(f["module"])}</span>' if f["module"] else "") + '</div>')
        if f["priced"]:
            o.append(f'<div><b>Yearly cost</b>{e(rng(f, c))}' + ("" if f["in_total"] else
                     f'<br><span class="muted">Left out of the total: {e(f["excluded_because"])}</span>') + '</div></div>'
                     f'<p class="kv">{e(f["rule"])}</p><details><summary>Formula and inputs</summary><p class="kv">{e(f["formula"])}; {e(f["oncost"])}</p>'
                     f'<p class="kv">' + ", ".join(f"{e(k)} = {e(str(v))}" for k, v in f["inputs"].items()) + '</p>'
                     + (f'<p class="kv">{e(f["note"])}</p>' if f.get("note") else "") + '</details>')
        else:
            o.append(f'<div><b>Yearly cost</b>Not priced. {e(f["not_priced"])}</div></div>')
        o.append('</article>')
    o.append(f'</div></main><div id="tip"></div><script>{JS}</script></body></html>')
    return "".join(o)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("extract")
    ap.add_argument("--currency", default="GBP")
    ap.add_argument("--format", choices=("md", "json", "html"), default="md")
    a = ap.parse_args(argv)
    doc = build(json.load(open(a.results, encoding="utf-8")), engine.read_tsv(a.extract), currency=a.currency)
    sys.stdout.write(json.dumps(doc, indent=1) + "\n" if a.format == "json" else html_page(doc) if a.format == "html"
                     else markdown(doc) + "\n")


if __name__ == "__main__":
    main()
