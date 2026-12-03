#!/usr/bin/env python3
"""What-if scenarios: a target span, a pay range, a pay equity remediation budget (ASM-015).

Leaders need to choose between fixes. Each scenario changes one input, recomputes the findings it affects through the
engine (so every privacy rule applies), and says what the change would mean at organisation level.

usage:
  scenario.py extract.tsv span TARGET --guard-store DIR [--annotations FILE] [--as-of DATE]
  scenario.py extract.tsv range LOW HIGH --guard-store DIR
  scenario.py extract.tsv remediation TARGET_GAP --guard-store DIR

The command line always runs with the differencing guard (ASM-026), bound to the extract's fingerprint.

Output is organisation level only. It never lists the people or roles a target span would touch, and no figure is
given as posts or people to remove: a span scenario says how many teams sit below the target and how far, not who.
Every group follows the minimum cohort; a cost is shown only where at least that many people share it.
"""
import argparse, contextlib, copy, json, math, pathlib, statistics, sys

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


def _finding(r, status=True):
    keys = ("id", "title", "status", "metric", "population", "note", "suppressed_groups")
    return {k: r.get(k) for k in keys if r.get(k) is not None and (status or k != "status")}


def _grid(v, step, what):
    """Scenario inputs sit on a coarse grid, so two runs a hair apart cannot be differenced to isolate one person."""
    if not math.isfinite(v) or abs(v / step - round(v / step)) > 1e-9:
        raise ValueError(f"{what} must be a multiple of {step}")
    return round(round(v / step) * step, 4)


def _k(v, k):
    """A count shown only from k."""
    return v if (v or 0) >= k else None


def _ids(db, where, params=()):
    return {r[0] for r in db.execute(f"SELECT id FROM worker WHERE {where}", params)}


def _hold_rows(rows, cols, key, held, metric_family):
    """A row's figures are sums of each other (below on line span = below target + lifted; outside the range is the
    sum of every grade's below and above), so one held figure holds its whole row and the share it adds up to."""
    hit = False
    for d in rows:
        fams = [f"{key(d)}.{c}" for c in cols]
        if any(f in held for f in fams):
            held.update(fams)
            hit = True
    if hit:
        held.add(metric_family)
    for d in rows:
        for c in cols:
            if f"{key(d)}.{c}" in held:
                d[c] = None
    return held


def _hold_small(rows, key, ties, k, held, log, check, derived=None):
    """ASM-030: a count of 1 to k-1 is held back, with the figures in its row that it could be worked out from.
    ties maps each count column to the columns held with it (below on line span = below target + lifted). derived
    gives counts the row implies without showing them (inside the range = n - below - above): one of 1 to k-1 holds
    the columns it is worked out from. Returns the families held as small, whose value is known to be 1 to k-1."""
    small, n = set(), 0

    def hold(d, cols):
        for c in cols:
            if d.get(c) is not None:
                d[c] = None
            held.add(f"{key(d)}.{c}")

    for d in rows:
        for col, tied in ties.items():
            v = d.get(col)
            if v is not None and 0 < v < k:
                small.add(f"{key(d)}.{col}")
                hold(d, (col, *tied))
                n += 1
        for name, (fn, cols) in (derived or {}).items():
            v = fn(d)
            if v is not None and 0 < v < k:
                hold(d, cols)
                n += 1
    if n:
        log.append({"check": check, "reason": f"a count of 1 to {k - 1} is held back, with the figures it adds up to", "figures": n})
    return small


def _feasible(sets, total):
    """For each cell, the values it can take when every cell takes a value from its set and they add up to total."""
    reach = [{0}]
    for s in sets:
        reach.append({a + v for a in reach[-1] for v in s if a + v <= total})
    back = [{0}]
    for s in reversed(sets):
        back.append({a + v for a in back[-1] for v in s if a + v <= total})
    back.reverse()
    out = []
    for i, s in enumerate(sets):
        others = {a + b for a in reach[i] for b in back[i + 1] if a + b <= total}
        out.append({v for v in s if total - v in others})
    return out


def _safe(f, prior, k, exact=False):
    """A held value is safe when the reader can't narrow it: small ones keep all of 1 to k-1, others keep their
    whole range or a spread of at least k-1."""
    if exact:
        return f == prior
    return f == prior or (len(f) > 1 and max(f) - min(f) >= k - 1)


def _protected(rows, parts, residual, hidden, population, k, small, fam):
    """Work through what a reader knows, row by row: each held part's own range, that a row's parts fit inside its n,
    and the shown total. Every held part, and every count the row implies (n less its parts), must stay safe."""
    if residual < 0:
        return False
    units = []        # (row or None, held columns, prior set per held column, cap on the held sum)
    for d in rows:
        cols = [c for c in parts if d.get(c) is None]
        if not cols:
            continue
        shown_sum = sum(d[c] for c in parts if d.get(c) is not None)
        n = d.get("n")
        cap = (n - shown_sum) if n is not None else (population or residual)
        top = n if n is not None else (population or residual)
        # what the reader starts from, before anything in the row narrows it: a part held as small is 1 to k-1, any
        # other part 0 or k up to the row's n. The row's shown parts then cap it: that cap is itself a narrowing.
        full = [set(range(1, k)) if fam(d, c) in small else ({0} | set(range(k, top + 1))) for c in cols]
        priors = [{v for v in pr if v <= cap} for pr in full]
        units.append((d, cols, priors, cap, full))
    sets = []
    for d, cols, priors, cap, _ in units:
        sums = {0}
        for pr in priors:
            sums = {a + v for a in sums for v in pr if a + v <= cap}
        sets.append(sums)
    if hidden:
        sets.append(set(range(0, hidden + 1)))
    feas = _feasible(sets, residual)
    if hidden and not _safe(feas[-1], sets[-1], k):
        return False
    for (d, cols, priors, cap, full), f_sum, prior_sum in zip(units, feas, sets):
        if not f_sum:
            return False
        for i, c in enumerate(cols):     # a part's values that fit some value of the row's other held parts
            others = {0}
            for j, pr in enumerate(priors):
                if j != i:
                    others = {a + v for a in others for v in pr}
            f = {v for v in priors[i] if any(v + o in f_sum for o in others)}
            if not _safe(f, full[i], k, exact=fam(d, c) in small):
                return False
        if d.get("n") is not None:      # the count the row implies: n less everything in it, from 0 to n
            if not _safe({cap - x for x in f_sum}, set(range(0, d["n"] + 1)), k):
                return False
    return True


def _complement(rows, key, parts, ties, total, population, k, held, small, log, check, guard=None, cells=None):
    """ASM-030: a shown total must not narrow down what is held back. Everyone who reads the output knows the total,
    the shown parts, that a part held as small is 1 to k-1, that any other part is 0 or k and over (a smaller one
    would have been held), and how many people the hidden groups hold. Worked through, every held part must keep
    its whole range: a small one any of 1 to k-1, another at least k apart. While one would not, the next shown part
    is held too, in a fixed order that says nothing of its size; parts an earlier run held stay held, and a part an
    earlier run published with the same people cannot hide anything. If nothing is left, the total is held.
    Returns True when the total must be held."""
    hidden = max((population or 0) - sum(d.get("n") or 0 for d in rows), 0)
    extra = 0
    ever = guard.ever_held() if guard is not None else set()

    def fam(d, c):
        return f"{key(d)}.{c}"

    def hold(d, c):
        for cc in (c, *ties.get(c, ())):
            if d.get(cc) is not None:
                d[cc] = None
            held.add(fam(d, cc))

    def known(d, c):
        return guard is not None and cells is not None and fam(d, c) in cells and guard.published_before(fam(d, c), cells[fam(d, c)])

    for d in rows:      # sticky: a part an earlier run held stays held, unless it was published before with these people
        for c in parts:
            if d.get(c) is not None and fam(d, c) in ever and not known(d, c):
                hold(d, c)
                extra += 1

    while True:
        held_cells = [(d, c) for d in rows for c in parts if d.get(c) is None]
        if not held_cells and not hidden:
            break
        residual = total - sum(d[c] for d in rows for c in parts if d.get(c) is not None)
        if _protected(rows, parts, residual, hidden, population, k, small, fam):
            break
        cands = [(key(d), c, i) for i, d in enumerate(rows) for c in parts
                 if d.get(c) is not None and not known(d, c)]
        if not cands:
            log.append({"check": check, "reason": "total held back: what is held back could otherwise be narrowed down", "figures": 1})
            return True
        _, c, i = min(cands)
        hold(rows[i], c)
        extra += 1
    if extra:
        log.append({"check": check, "reason": "secondary hold: a shown total would otherwise narrow down a held part", "figures": extra})
    return False


@contextlib.contextmanager
def _locked(guard):
    if guard is None:
        yield
    else:
        with guard.lock():
            yield


def _screen(guard, cells, log, check):
    """Families the guard holds back (ASM-026): a figure whose group differs from one already published for this
    snapshot by 1 to k-1 people."""
    if guard is None:
        return set()
    held = guard.screen(cells)
    if held:
        log.append({"check": check, "reason": "held back: differs from a figure already published for this snapshot by fewer than "
                    f"{guard.k} people", "figures": len(held)})
    return held


COST_ROUND = -3  # costs to the nearest thousand: a coarse figure cannot be differenced down to one person's pay


# ---------- span ----------

def span(rows, target, as_of="2026-12-01", annotations=None, min_cohort=engine.MIN_COHORT, guard=None):
    with _locked(guard):
        return _span(rows, target, as_of, annotations, min_cohort, guard)


def _span(rows, target, as_of, annotations, min_cohort, guard):
    """Teams below a target span, on line span and project span together. Team annotations explain a team but never
    change a figure: counting them apart would let whoever writes them learn where an annotated team sits."""
    if isinstance(target, bool) or not isinstance(target, int) or not 2 <= target <= 50:
        raise ValueError("the target span is a whole number from 2 to 50")
    db, _, anns = _db(rows, as_of, annotations)
    log = []
    core = (f"span > 0 AND span < {target} AND COALESCE(project_span, 0) < {target} AND COALESCE(combined_span, 0) < {target}")
    below = core  # an annotation explains a team, it never excuses it: annotations do not change any figure
    base = _run(db, _check("ASM-ORG-01"), as_of, log, min_cohort)
    scen = _run(db, _check("ASM-ORG-01", id="SCN-SPAN", title=f"Teams below a span of {target}",
                           metric_sql=f"SELECT 1.0 * SUM({below}) / NULLIF(SUM(span > 0), 0) AS metric, SUM(span > 0) AS population FROM worker",
                           detail_sql=(f"SELECT layer, COUNT(*) AS n, SUM(span < {target}) AS below_on_line_span, "
                                       f"SUM(span < {target} AND (COALESCE(project_span, 0) >= {target} OR COALESCE(combined_span, 0) >= {target})) AS lifted_by_project_span, "
                                       f"SUM({core}) AS below_target, ROUND(AVG(span), 1) AS avg_line_span, "
                                       f"SUM(CASE WHEN {core} THEN {target} - span ELSE 0 END) AS reports_short_of_target "
                                       "FROM worker WHERE span > 0 GROUP BY layer ORDER BY layer")),
                as_of, log, min_cohort)
    has_project = db.execute("SELECT COUNT(project_span) FROM worker").fetchone()[0] > 0
    finding = _finding(scen, status=False)
    lifted = (f"span < {target} AND (COALESCE(project_span, 0) >= {target} OR COALESCE(combined_span, 0) >= {target})")
    cols = {"below_on_line_span": f"span > 0 AND span < {target}", "lifted_by_project_span": f"span > 0 AND {lifted}",
            "below_target": core, "reports_short_of_target": core}
    cells = {"span.metric": _ids(db, below)}
    lkey = lambda d: f"span.layer.{d['layer']!r}"
    for d in scen["detail"]:
        for c, w in cols.items():
            cells[f"{lkey(d)}.{c}"] = _ids(db, f"({w}) AND layer IS ?", (d["layer"],))
    # the share also counts layers the engine suppressed: their remainder is a figure too, screened like any other
    cells["span.hidden"] = cells["span.metric"] - set().union(*[cells[f"{lkey(d)}.below_target"] for d in scen["detail"]])
    guard_held = _screen(guard, cells, log, "SCN-SPAN")
    held = _hold_rows(scen["detail"], list(cols), lkey, guard_held, "span.metric")
    for d in scen["detail"]:       # a row the guard holds keeps no figure that could be differenced
        if any(f"{lkey(d)}.{c}" in guard_held for c in cols):
            d["avg_line_span"] = None
    if "span.hidden" in held:
        held.add("span.metric")
    ties = {"below_target": ("below_on_line_span", "reports_short_of_target"),
            "lifted_by_project_span": ("below_on_line_span",), "below_on_line_span": ("lifted_by_project_span",)}
    derived = {"at_or_above_line": (lambda d: None if None in (d.get("n"), d.get("below_on_line_span")) else d["n"] - d["below_on_line_span"],
                                    ("below_on_line_span", "lifted_by_project_span")),
               "not_below": (lambda d: None if None in (d.get("n"), d.get("below_target")) else d["n"] - d["below_target"],
                             ("below_target", "below_on_line_span", "reports_short_of_target"))}
    small = _hold_small(scen["detail"], lkey, ties, min_cohort, held, log, "SCN-SPAN", derived)
    if "span.metric" not in held and _complement(scen["detail"], lkey, ["below_target"], ties, len(cells["span.metric"]),
                                                 scen.get("population"), min_cohort, held, small, log, "SCN-SPAN", guard, cells):
        held.add("span.metric")
    if "span.metric" in held:
        finding["metric"] = None
    if guard is not None:
        guard.record("span", {"target": target, "as_of": as_of}, cells, held)
    return {"scenario": "span", "target_span": target, "as_of": as_of,
            "baseline": _finding(base), "scenario_finding": finding, "by_layer": scen["detail"],
            "annotations_given": len(anns), "project_span_in_extract": has_project,
            "note": None if has_project else engine.NO_PROJECT_SPAN, "suppression_log": log}


# ---------- pay range ----------

PRICED = "compa_ratio > 0 AND base_pay > 0"


def pay_range(rows, low, high, as_of="2026-12-01", min_cohort=engine.MIN_COHORT, guard=None):
    with _locked(guard):
        return _pay_range(rows, low, high, as_of, min_cohort, guard)


def _pay_range(rows, low, high, as_of, min_cohort, guard):
    """Recompute the range finding (RW-01) for a new compa-ratio range, and the cost of lifting everyone to its floor."""
    low, high = _grid(low, 0.05, "the floor"), _grid(high, 0.05, "the ceiling")
    if not 0.5 <= low < 1 < high <= 2:
        raise ValueError("the range is a compa-ratio floor from 0.50 to 0.95 and a ceiling from 1.05 to 2.00, e.g. 0.85 1.15")
    db, _, _ = _db(rows, as_of)
    log = []
    base = _run(db, _check("ASM-RW-01"), as_of, log, min_cohort)
    # counts use the same population as RW-01 (everyone with a compa-ratio); costs only the people who can be priced
    cost = f"CASE WHEN compa_ratio < {low} AND {PRICED} THEN ({low} - compa_ratio) * base_pay / compa_ratio ELSE 0 END"
    priced_below = f"compa_ratio < {low} AND COALESCE({PRICED}, 0)"
    scen = _run(db, _check("ASM-RW-01", id="SCN-RANGE", title=f"Pay outside a {low:.2f}-{high:.2f} compa-ratio range",
                           metric_sql=f"SELECT 1.0 * SUM(compa_ratio < {low} OR compa_ratio > {high}) / COUNT(*) AS metric, COUNT(*) AS population FROM worker WHERE compa_ratio IS NOT NULL",
                           detail_sql=(f"SELECT grade, COUNT(*) AS n, SUM(compa_ratio < {low}) AS below_floor, SUM(compa_ratio > {high}) AS above_ceiling, "
                                       f"SUM({priced_below}) AS priced, SUM({cost}) AS cost_to_floor "
                                       "FROM worker WHERE compa_ratio IS NOT NULL GROUP BY grade ORDER BY grade")),
                as_of, log, min_cohort)
    finding = _finding(scen, status=False)
    cells = {"range.outside": _ids(db, f"compa_ratio IS NOT NULL AND (compa_ratio < {low} OR compa_ratio > {high})")}
    gkey = lambda d: f"range.grade.{d['grade']!r}"
    small = 0
    for d in scen["detail"]:
        g = ("grade IS ?", (d["grade"],))
        cells[f"{gkey(d)}.below_floor"] = _ids(db, f"compa_ratio < {low} AND {g[0]}", g[1])
        cells[f"{gkey(d)}.above_ceiling"] = _ids(db, f"compa_ratio > {high} AND {g[0]}", g[1])
        n, c = d.pop("priced", None) or 0, d.get("cost_to_floor")
        if n >= min_cohort and c is not None:  # published only
            cells[f"{gkey(d)}.cost_to_floor"] = _ids(db, f"{priced_below} AND {g[0]}", g[1])
            d["cost_to_floor"] = round(c, COST_ROUND)
            d["_raw"], d["_n"] = c, n
        else:
            d["cost_to_floor"] = 0 if not (d.get("below_floor") or 0) else None
            small += bool(d.get("below_floor"))
    # the share also counts grades the engine suppressed: their remainder is a figure too, screened like any other
    cells["range.hidden"] = cells["range.outside"] - set().union(
        *[cells[f"{gkey(d)}.{c}"] for d in scen["detail"] for c in ("below_floor", "above_ceiling")])
    guard_held = _screen(guard, cells, log, "SCN-RANGE")
    if "range.hidden" in guard_held:
        guard_held.add("range.outside")
    gheld = _hold_rows(scen["detail"], ["below_floor", "above_ceiling", "cost_to_floor"], gkey, guard_held, "range.outside")
    rties = {"below_floor": ("cost_to_floor",), "above_ceiling": ()}
    inside = lambda d: None if None in (d.get("n"), d.get("below_floor"), d.get("above_ceiling")) else d["n"] - d["below_floor"] - d["above_ceiling"]
    whole = ("below_floor", "above_ceiling", "cost_to_floor")
    rderived = {"inside": (inside, whole),
                # with one part shown, n less it is exact: not below the floor, not above the ceiling
                "not_below": (lambda d: None if None in (d.get("n"), d.get("below_floor")) else d["n"] - d["below_floor"], whole),
                "not_above": (lambda d: None if None in (d.get("n"), d.get("above_ceiling")) else d["n"] - d["above_ceiling"], whole),
                # everyone in a grade below the floor, or everyone above the ceiling, says it of each of them
                "all_one_side": (lambda d: (None if None in (d.get("n"), d.get("below_floor"), d.get("above_ceiling")) else
                                            1 if d["n"] and (d["below_floor"] == d["n"] or d["above_ceiling"] == d["n"]) else 0), whole)}
    small_fams = _hold_small(scen["detail"], gkey, rties, min_cohort, gheld, log, "SCN-RANGE", rderived)
    if "range.outside" not in gheld and _complement(scen["detail"], gkey, ["below_floor", "above_ceiling"], rties,
                                                    len(cells["range.outside"]), scen.get("population"), min_cohort, gheld,
                                                    small_fams, log, "SCN-RANGE", guard, cells):
        gheld.add("range.outside")
    if "range.outside" in gheld:
        finding["metric"] = None
    total, people, shown_ids = 0.0, 0, set()
    by_guard = 0
    for d in scen["detail"]:
        raw, n = d.pop("_raw", None), d.pop("_n", 0)
        if raw is None:
            continue
        if d["cost_to_floor"] is None:
            by_guard += 1
        else:
            shown_ids |= cells[f"{gkey(d)}.cost_to_floor"]
            total, people = total + raw, people + n
    held = small + by_guard
    unpriced = db.execute(f"SELECT COUNT(*) FROM worker WHERE compa_ratio IS NOT NULL AND NOT COALESCE({PRICED}, 0)").fetchone()[0]
    bill = db.execute("SELECT SUM(base_pay) FROM worker WHERE base_pay > 0").fetchone()[0] or 0
    theld = set()
    if people:
        cells["range.total"] = shown_ids
        theld = _screen(guard, {"range.total": shown_ids}, log, "SCN-RANGE")
    if theld:
        people = 0
        for d in scen["detail"]:      # a held total holds its grades too, or they would add up to it
            if d.get("cost_to_floor"):
                d["cost_to_floor"] = None
    gheld |= theld
    if guard is not None:
        guard.record("range", {"low": low, "high": high, "as_of": as_of}, cells, gheld)
    # the total is the sum of the shown grades only, so no held-back grade can be worked out from it
    budget = ({"cost_to_floor": round(total, COST_ROUND), "share_of_base_pay_bill": round(total / bill, 4) if bill else None,
               "people_priced": people} if people else
              {"note": ("the total is held back: it differs from a total already published for this snapshot by fewer than "
                        f"{min_cohort} people" if theld else
                        f"no grade has {min_cohort} or more priced people below the new floor, so no cost is shown")})
    if held:
        budget["grades_held_back"] = held
    if small:
        log.append({"check": "SCN-RANGE", "reason": f"grade cost held back: fewer than {min_cohort} priced people below the floor", "groups": small})
    if unpriced >= min_cohort:
        budget["unpriced"] = f"{unpriced} people have a compa-ratio but no usable base pay, so they are counted but not costed"
    return {"scenario": "range", "low": low, "high": high, "as_of": as_of, "baseline": _finding(base),
            "scenario_finding": finding, "by_grade": scen["detail"], "budget": budget, "suppression_log": log}


# ---------- pay equity remediation ----------

def remediation(rows, target_gap, by=("grade", "family"), as_of="2026-12-01", min_cohort=engine.MIN_COHORT, guard=None):
    with _locked(guard):
        return _remediation(rows, target_gap, by, as_of, min_cohort, guard)


def _remediation(rows, target_gap, by, as_of, min_cohort, guard):
    """The budget to bring each category's median gap (women vs men, pay per FTE) to target_gap or less, by raising
    the women below the target line to it. Categories without min_cohort women and men are not assessed."""
    target_gap = _grid(target_gap, 0.01, "the target gap")
    if not 0 <= target_gap <= 0.2:
        raise ValueError("the target gap is a share from 0 to 0.20 in steps of 0.01, e.g. 0.02")
    db, rows, _ = _db(rows, as_of)
    log = []
    groups = {}
    for r in db.execute(f"SELECT id, {', '.join(by)}, gender, pay_fte, fte FROM worker WHERE gender IN ('F', 'M') AND pay_fte > 0"):
        groups.setdefault(tuple(str(r[c]) for c in by), {"F": [], "M": []})[r["gender"]].append(dict(r))
    cats, skipped = [], 0
    for key, g in sorted(groups.items()):
        if min(len(g["F"]), len(g["M"])) < min_cohort:
            skipped += 1
            continue
        line = (1 - target_gap) * statistics.median(r["pay_fte"] for r in g["M"])
        if statistics.median(r["pay_fte"] for r in g["F"]) >= line:
            continue
        up = [r for r in g["F"] if r["pay_fte"] < line]
        cost = sum((line - r["pay_fte"]) * (r["fte"] or 1) for r in up)
        row = {"category": " / ".join(key), "n": len(g["F"]) + len(g["M"]), "women_raised": len(up),
               "_raw": cost, "_ids": {r["id"]: line for r in up}}
        if len(up) >= min_cohort:
            row["cost"] = round(cost, COST_ROUND)
        else:
            row["cost"] = None
            log.append({"check": "SCN-REMEDIATION", "reason": f"a category cost held back: fewer than {min_cohort} women raised in it"})
        cats.append(row)
    if skipped:
        log.append({"check": "SCN-REMEDIATION", "reason": f"category with fewer than {min_cohort} women or {min_cohort} men", "groups": skipped})
    bill = db.execute("SELECT SUM(base_pay) FROM worker WHERE base_pay > 0").fetchone()[0] or 0
    # totals and the after gap use the shown categories only, so a held-back category never shows through them
    cells = {f"remediation.category.{c['category']}": set(c["_ids"]) for c in cats if c["cost"] is not None}  # published only
    cheld = _screen(guard, cells, log, "SCN-REMEDIATION")
    for c in cats:
        if f"remediation.category.{c['category']}" in cheld:
            c["cost"] = None
    shown = [c for c in cats if c["cost"] is not None]
    theld = set()
    if shown:
        cells["remediation.total"] = {i for c in shown for i in c["_ids"]}
        theld = _screen(guard, {"remediation.total": cells["remediation.total"]}, log, "SCN-REMEDIATION")
    if guard is not None:
        guard.record("remediation", {"target_gap": target_gap, "by": list(by), "as_of": as_of}, cells, cheld | theld)
    held = len(cats) - len(shown)
    for row in cats:
        if row["cost"] is None:
            row["women_raised"] = None
    total = sum(c["_raw"] for c in shown)
    people = sum(c["women_raised"] for c in shown)
    ups = {} if theld else {i: v for c in shown for i, v in c["_ids"].items()}
    if theld:                         # a held budget holds its categories too, or they would add up to it
        for c in shown:
            c["cost"], c["women_raised"] = None, None
    for c in cats:
        c.pop("_raw"), c.pop("_ids")
    before = engine.headline_gap(db, {"min_cohort": min_cohort})
    db.executemany("UPDATE worker SET pay_fte = ? WHERE id = ?", [(v, k) for k, v in ups.items()])
    after = engine.headline_gap(db, {"min_cohort": min_cohort}) if ups else before
    budget = ({"budget": round(total, COST_ROUND), "share_of_base_pay_bill": round(total / bill, 4) if bill else None,
               "women_raised": people} if shown and not theld else
              {"note": ("the budget is held back: it differs from a budget already published for this snapshot by fewer than "
                        f"{min_cohort} women" if theld else
                        f"no category raises {min_cohort} or more women, so no budget is shown"), "women_raised": None})
    if held:
        budget["categories_held_back"] = held
    return {"scenario": "remediation", "target_gap": target_gap, "category": list(by), "as_of": as_of,
            "headline_median_gap": {"before": before.get("signed_metric"), "after": after.get("signed_metric")},
            "categories_adjusted": len(cats), "categories_not_assessed": skipped, "min_cohort": min_cohort,
            "by_category": cats, **budget, "suppression_log": log}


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


def shown(v):
    return "held back" if v is None else str(v)


def render_md(s):
    out = []
    if s["scenario"] == "span":
        b, n, t = s["baseline"], s["scenario_finding"], s["target_span"]
        out += [f"# Scenario: a target span of {t}", "", "## Key insights", "",
                f"- **{pct(n.get('metric'))} of line managers would lead a team below {t}** once project span is taken into account. "
                f"Today's narrow-span finding is {pct(b.get('metric'))} ({b.get('status')}). Each narrow team adds a management layer of "
                "cost and slows decisions, so the gap between the two figures is the size of the change a target of "
                f"{t} would ask for.",
                "- **This is a team count, not a list.** It says how many teams sit below the target and how many reports they "
                "are short of it, so leaders can choose where to merge teams or widen roles; it never names a team, a manager or a role."]
        if s["annotations_given"]:
            out.append(f"- **{s['annotations_given']} team annotation{'s' if s['annotations_given'] > 1 else ''} given.** An annotation "
                       "explains a team (task-based, player-coach, interim) but never changes a figure, so read the annotated teams "
                       "alongside this count rather than out of it.")
        if s["note"]:
            out.append(f"- **No project span in this extract.** {s['note']}")
        out += ["", "| Layer | Line managers | Below on line span | Lifted by project span | Below target | Reports short of target | Average line span |",
                "|---|---|---|---|---|---|---|"]
        out += ["| " + " | ".join(shown(d.get(c)) for c in ("layer", "n", "below_on_line_span", "lifted_by_project_span", "below_target",
                                                          "reports_short_of_target", "avg_line_span")) + " |" for d in s["by_layer"]]
    elif s["scenario"] == "range":
        b, n, bud = s["baseline"], s["scenario_finding"], s["budget"]
        out += [f"# Scenario: a {s['low']:.2f}-{s['high']:.2f} compa-ratio range", "", "## Key insights", "",
                f"- **{pct(n.get('metric'))} of people would sit outside the new range**, against {pct(b.get('metric'))} outside "
                f"today's 0.80-1.20 ({b.get('status')}). People paid below range are the likeliest to leave, and people above it "
                "cost a premium that buys nothing extra, so a tighter range is a promise the organisation has to fund.",
                (f"- **Lifting everyone to the new floor costs about {bud['cost_to_floor']:,.0f}** a year in base pay, "
                 f"{pct(bud['share_of_base_pay_bill'])} of the base pay bill. Set that against the cost of replacing the people "
                 "most at risk of leaving." + (f" {bud['grades_held_back']} more grade{'s' if bud.get('grades_held_back', 0) > 1 else ''} "
                 f"with fewer than {engine.MIN_COHORT} people to lift {'are' if bud.get('grades_held_back', 0) > 1 else 'is'} held back and not in this total."
                 if bud.get("grades_held_back") else "") if "cost_to_floor" in bud else f"- **{bud['note'][0].upper()}{bud['note'][1:]}.**")]
        if bud.get("unpriced"):
            out.append(f"- **{bud['unpriced'][0].upper()}{bud['unpriced'][1:]}.**")
        out += ["", "| Grade | People | Below floor | Above ceiling | Cost to floor |", "|---|---|---|---|---|"]
        out += [f"| {d['grade']} | {shown(d['n'])} | {shown(d['below_floor'])} | {shown(d['above_ceiling'])} | {money(d.get('cost_to_floor'))} |"
                for d in s["by_grade"]]
        out += ["", "Costs are rounded to the nearest thousand and shown only where at least "
                f"{engine.MIN_COHORT} people share them. A count of 1 to {engine.MIN_COHORT - 1} is held back, and so is any "
                "figure the held ones could be worked out from."]
    else:
        g, k = s["headline_median_gap"], s["min_cohort"]
        out += [f"# Scenario: a pay equity remediation budget for a {pct(s['target_gap'])} gap", "", "## Key insights", "",
                (f"- **About {s['budget']:,.0f} a year** ({pct(s['share_of_base_pay_bill'])} of the base pay bill) brings the median gap "
                 f"in the categories shown to {pct(s['target_gap'])} or less, by raising {s['women_raised']} women to the line. "
                 "Unequal pay for like work is a legal exposure as well as a fairness one, so this is the price of closing it."
                 + (f" {s['categories_held_back']} more categor{'ies' if s['categories_held_back'] > 1 else 'y'} with fewer than {k} "
                    "women to raise are held back and not in this total; review them by hand." if s.get("categories_held_back") else "")
                 if "budget" in s else f"- **{s['note'][0].upper()}{s['note'][1:]}.**")]
        if g["after"] is not None and g["before"] != g["after"]:
            out.append(f"- **The headline median gap moves from {gap(g['before'])} to {gap(g['after'])}.** Category fixes do not "
                       "close a gap that comes from who is in which grade: that needs progression, not pay.")
        else:
            out.append(f"- **The headline median gap is {gap(g['before'])} today.** Category fixes do not close a gap that comes "
                       "from who is in which grade: that needs progression, not pay.")
        if s["categories_not_assessed"]:
            out.append(f"- **{s['categories_not_assessed']} {'category' if s['categories_not_assessed'] == 1 else 'categories'} could not "
                       f"be assessed** because {'it holds' if s['categories_not_assessed'] == 1 else 'they hold'} fewer than {k} women or "
                       f"{k} men; review them by hand before setting the budget.")
        out += ["", "| Category | People | Women raised | Cost |", "|---|---|---|---|"]
        out += [f"| {d['category']} | {d['n']} | {d['women_raised'] if d['women_raised'] is not None else 'held back'} | {money(d.get('cost'))} |"
                for d in s["by_category"]]
    return "\n".join(out) + "\n"


NVALUES = {"span": 1, "range": 2, "remediation": 1}


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("extract")
    ap.add_argument("kind", choices=tuple(NVALUES))
    ap.add_argument("values", nargs="+")
    ap.add_argument("--annotations"), ap.add_argument("--as-of", default="2026-12-01")
    ap.add_argument("--format", choices=("md", "json"), default="md")
    ap.add_argument("--guard-store", required=True,
                    help="the private store folder; the snapshot's differencing log (ASM-026) is kept under it at "
                         "guard/<fingerprint>/, and a figure that differs from one already published by fewer than 5 people is held back")
    a = ap.parse_args(argv)
    if len(a.values) != NVALUES[a.kind]:
        ap.error(f"{a.kind} takes {NVALUES[a.kind]} value{'s' if NVALUES[a.kind] > 1 else ''}, not {len(a.values)}")
    if a.annotations and a.kind != "span":
        ap.error("--annotations applies to the span scenario only")
    rows = engine.read_tsv(a.extract)
    try:
        sys.path.insert(0, str(HERE.parent / "guard"))
        import guard as guardmod
        try:
            guard = guardmod.QueryLog(a.guard_store, guardmod.fingerprint(rows))
        except guardmod.GuardError as e:
            raise ValueError(str(e))
        if a.kind == "span":
            if not a.values[0].isdigit():
                raise ValueError("the target span is a whole number")
            anns = json.loads(pathlib.Path(a.annotations).read_text()) if a.annotations else None
            s = span(rows, int(a.values[0]), a.as_of, anns, guard=guard)
        elif a.kind == "range":
            s = pay_range(rows, float(a.values[0]), float(a.values[1]), a.as_of, guard=guard)
        else:
            s = remediation(rows, float(a.values[0]), as_of=a.as_of, guard=guard)
    except ValueError as e:
        ap.error(str(e))
    sys.stdout.write(json.dumps(s, indent=1) + "\n" if a.format == "json" else render_md(s))


if __name__ == "__main__":
    main(sys.argv[1:])
