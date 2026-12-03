#!/usr/bin/env python3
"""ASM-028: what-if scenarios and rerun differences as one page of charts with insights, on the shared design system.

    python3 assessment/scenarios/page.py --scenario span.json --scenario range.json --scenario remediation.json \\
        --diff what-changed.json > whatif.html
    python3 assessment/scenarios/page.py --sample > assessment/sample/whatif.html

Each --scenario is the JSON of one scenario.py run (--format json), and --diff the JSON of `rerun.py diff ... json`.
The page draws only what those runs released: they already went through the engine's minimum cohort, secondary
suppression and the differencing guard (ASM-026), so this module computes no new figure from people. It never runs a
scenario itself, so it cannot be used to step an input past the guard.

Every chart carries a takeaway (what it shows, with the number), why it matters and what to do: chart() refuses one
without them, the design system's insight rule (design/README.md). The page names no person, manager, team or id:
grades, layers, job families and check titles only. A page made from a customer's runs holds their figures, so it
stays in the private store (SEC-003); --sample draws the synthetic tenant and is the only page kept in the repository.
"""
from __future__ import annotations

import argparse
import copy
import html
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(ROOT), str(HERE.parent), str(HERE), str(HERE.parent / "rerun")]
from design.chrome import SITE, site_footer, site_header  # noqa: E402  (AI-036: the shared header and footer)

CSS = (ROOT / "design/dist/design.css").read_text()
UI_JS = (ROOT / "design/dist/ui.js").read_text()
e = html.escape
STATES = [("new", "New", "critical"), ("worse", "Worse", "serious"), ("withheld", "Withheld", "neutral"),
          ("better", "Better", "info"), ("resolved", "Resolved", "good"), ("unchanged", "Unchanged", "muted"),
          ("now_assessable", "Now assessable", "info"), ("added_clear", "New check, clear", "good"),
          ("dropped", "Dropped", "muted")]


MIN_COHORT = 5   # engine.MIN_COHORT; a scenario output carries its own min_cohort


class MissingInsight(ValueError):
    pass


# ---------------------------------------------------------------- building blocks (the markup of design/src/charts.mjs)

def _need(title, **parts):
    missing = [k for k, v in parts.items() if v in (None, "", [])]
    if missing:
        raise MissingInsight(f'"{title}": {", ".join(missing)} is required (the design system\'s insight rule)')


def badge(status: str, label: str | None = None) -> str:
    return f'<span class="ds-badge ds-badge--{e(status)}">{e(label or status.title())}</span>'


def insight(status: str, title: str, found: str, why: str, todo: str) -> str:
    _need(title, found=found, why=why, todo=todo)
    part = lambda k, label, text: (f'<div class="ds-insight__part ds-insight__part--{k}"><span class="ds-insight__label">'
                                   f'{label}</span><p>{e(text)}</p></div>')
    return (f'<article class="ds-insight ds-insight--{e(status)}"><div class="ds-insight__head">{badge(status)}'
            f'<h3 class="ds-insight__title">{e(title)}</h3></div><div class="ds-insight__body">'
            + part("found", "What we found", found) + part("why", "Why it matters", why) + part("do", "What to do", todo)
            + "</div></article>")


def table(columns: list[tuple[str, str, bool]], rows: list[dict], caption: str) -> str:
    head = "".join(f'<th scope="col"{" class=\"ds-num\"" if num else ""}>{e(label)}</th>' for _, label, num in columns)
    body = "".join("<tr>" + "".join(f'<td{" class=\"ds-num\"" if num else ""}>{e(cell(r.get(k)))}</td>'
                                    for k, _, num in columns) + "</tr>" for r in rows)
    return (f'<details class="ds-dataview"><summary>Show as table</summary><div class="ds-table-wrap"><table class="ds-table">'
            f'<caption class="ds-sr">{e(caption)}</caption><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div></details>')


def legend(items: list[tuple[str, str]]) -> str:
    return '<ul class="ds-legend">' + "".join(
        f'<li><svg viewBox="0 0 12 12" aria-hidden="true"><rect class="{cls(c)}" x="1" y="1" width="10" height="10" rx="2"/></svg>'
        f'{e(label)}</li>' for label, c in items) + "</ul>"


def cls(c: str) -> str:
    return f"ds-{c}" if c.startswith("s") and c[1:].isdigit() else ("ds-smuted" if c == "muted" else f"ds-s{c}")


def chart(title: str, sub: str, takeaway: str, why: str, todo: str, body: str, tbl: str = "", keys=None) -> str:
    """A chart with the insight rule: the takeaway says what it shows, then why it matters and what to do."""
    _need(title, takeaway=takeaway, why=why, todo=todo)
    return (f'<figure class="ds-chart ds-card"><figcaption class="ds-chart__head"><span class="ds-chart__title">{e(title)}</span>'
            + (f'<span class="ds-chart__sub">{e(sub)}</span>' if sub else "") + "</figcaption>"
            f'<p class="ds-chart__takeaway">{e(takeaway)}</p>{body}' + (legend(keys) if keys else "")
            + f'<div class="ds-insight__body wi-why"><div class="ds-insight__part ds-insight__part--why"><span class="ds-insight__label">'
            f'Why it matters</span><p>{e(why)}</p></div><div class="ds-insight__part ds-insight__part--do"><span class="ds-insight__label">'
            f'What to do</span><p>{e(todo)}</p></div></div>{tbl}</figure>')


def bars(rows: list[tuple[str, float, str]], fmt=lambda v: f"{v:,.0f}", color: str = "s1") -> str:
    """Ranked horizontal bars, from zero. rows: (label, value, tip)."""
    top = max([v for _, v, _ in rows] + [0]) or 1
    out = []
    for label, v, tip in rows:
        pct = max(0.0, min(100.0, v / top * 100))
        fill = f'<rect class="{cls(color)}" x="0" y="0" width="{pct:.2f}%" height="100%" rx="4"/>' if pct > 0 else ""
        out.append(f'<li class="ds-bar" tabindex="0" data-tip="{e(tip)}"><span class="ds-bar__label">{e(label)}</span>'
                   f'<svg aria-hidden="true"><title>{e(tip)}</title>{fill}</svg><span class="ds-bar__value">{e(fmt(v))}</span></li>')
    return '<ul class="ds-bars">' + "".join(out) + "</ul>"


def stacked(rows: list[tuple[str, list[tuple[str, float, str]]]], fmt=lambda v: f"{v:,.0f}") -> str:
    """One 100% bar per row, split into parts: (row label, [(part label, value, colour)])."""
    out = []
    for label, parts in rows:
        total = sum(v for _, v, _ in parts) or 1
        acc, segs = 0.0, []
        for plabel, v, c in parts:
            w = v / total * 100
            tip = f"{label}, {plabel}: {fmt(v)} ({round(w)}%)"
            if w > 0:
                segs.append(f'<rect class="ds-seg {cls(c)}" x="{acc:.2f}%" y="0" width="{w:.2f}%" height="100%" data-tip="{e(tip)}">'
                            f'<title>{e(tip)}</title></rect>')
            acc += w
        out.append(f'<li class="ds-bar"><span class="ds-bar__label">{e(label)}</span><svg aria-hidden="true">{"".join(segs)}</svg>'
                   f'<span class="ds-bar__value">{e(fmt(sum(v for _, v, _ in parts)))}</span></li>')
    return '<ul class="ds-bars">' + "".join(out) + "</ul>"


def diverging(rows: list[tuple[str, float, str]], fmt) -> str:
    """Bars either side of a zero line, for values that can be negative (a pay gap, a change)."""
    top = max([abs(r[1]) for r in rows] + [0]) or 1
    out = []
    for label, v, c, *text in rows:        # an optional fourth item is the value's own text, when bars share no unit
        w = abs(v) / top * 50
        x = 50 if v >= 0 else 50 - w
        shown = text[0] if text else fmt(v)
        tip = f"{label}: {shown}"
        out.append(f'<li class="ds-bar" tabindex="0" data-tip="{e(tip)}"><span class="ds-bar__label">{e(label)}</span>'
                   f'<svg aria-hidden="true"><title>{e(tip)}</title><line class="ds-grid-line" x1="50%" x2="50%" y1="0" y2="100%"/>'
                   + (f'<rect class="{cls(c)}" x="{x:.2f}%" y="0" width="{w:.2f}%" height="100%" rx="3"/>' if w > 0 else "")
                   + f'</svg><span class="ds-bar__value">{e(shown)}</span></li>')
    return '<ul class="ds-bars">' + "".join(out) + "</ul>"


def stat(label: str, value: str, note: str = "") -> str:
    return (f'<div class="ds-stat"><span class="ds-stat__label">{e(label)}</span><span class="ds-stat__value">{e(value)}</span>'
            + (f'<span class="ds-stat__note">{e(note)}</span>' if note else "") + "</div>")


def cell(v) -> str:
    if v is None:
        return "held back"
    if isinstance(v, float):
        return f"{v:,.4g}" if abs(v) < 10 else f"{v:,.0f}"
    return str(v)


def pct(v) -> str:
    return "held back" if v is None else f"{v * 100:.1f}%"


def gap(v) -> str:
    return "held back" if v is None else f"{v * 100:+.1f} pts"


def level(v) -> str:
    """A gap's level is a percentage; only a change between two levels is in points."""
    return "held back" if v is None else f"{v * 100:+.1f}%"


def plural(n, word) -> str:
    many = word[:-1] + "ies" if word.endswith("y") else word + "s"
    return f"{n} {word if n == 1 else many}"


def money(v) -> str:
    return "held back" if v is None else f"{v:,.0f}"


# ---------------------------------------------------------------- the four sections

def span_section(s: dict) -> str:
    t, rows = s["target_span"], s.get("by_layer") or []
    base, scen = s["baseline"], s["scenario_finding"]
    parts = []
    for d in rows:
        below, lifted, n = d.get("below_target"), d.get("lifted_by_project_span"), d.get("n")
        if None in (below, n):
            continue
        if lifted is None:      # a small count is held back (ASM-030): lifted and at-or-above are drawn together
            parts.append((f"Layer {d['layer']}", [("Below the target", below, "warning"),
                                                  ("At or above the target, or lifted (held back)", max(n - below, 0), "muted")]))
            continue
        parts.append((f"Layer {d['layer']}", [("Below the target", below, "warning"), ("Lifted by project span", lifted, "info"),
                                              ("At or above the target", max(n - below - lifted, 0), "s1")]))
    worst = max((d for d in rows if d.get("below_target") is not None and d.get("n")),
                key=lambda d: d["below_target"] / d["n"], default=None)
    takeaway = (f"At a target span of {t}, {pct(scen.get('metric'))} of teams sit below it, against {pct(base.get('metric'))} "
                f"below the narrow-span line today"
                + (f"; layer {worst['layer']} has the largest share below ({worst['below_target']} of {worst['n']} teams)." if worst else "."))
    avg = [(f"Layer {d['layer']}", d["avg_line_span"], f"Layer {d['layer']}: average line span {d['avg_line_span']}")
           for d in rows if d.get("avg_line_span") is not None and d.get("below_target") is not None]   # a held layer stays held
    body = stacked(parts) if parts else ('<p class="ds-chart__sub">Every layer was held back to protect people.</p>' if rows else
                                         '<p class="ds-chart__sub">No layer has teams to compare.</p>')
    out = [chart(f"Teams below a span of {t}, by layer", "Teams per layer, split by where they sit against the target",
                 takeaway,
                 "Narrow spans add layers, slow decisions and cost manager time that could go to the work. A layer with many "
                 "teams below the target is where the structure is heaviest.",
                 "Review the layer with the largest share below the target first: merge teams that do the same work, or widen "
                 "roles, before adding managers. Count project leadership too, as the chart already does.",
                 body, table([("layer", "Layer", False), ("n", "Teams", True), ("below_target", "Below the target", True),
                              ("lifted_by_project_span", "Lifted by project span", True), ("avg_line_span", "Average line span", True)],
                             rows, "Teams by layer against the target span"),
                 keys=[("Below the target", "warning"), ("Lifted by project span", "info"), ("At or above the target", "s1")]
                 + ([("Not split: a small count is held back", "muted")] if any(d.get("lifted_by_project_span") is None
                                                                               and d.get("below_target") is not None for d in rows) else []))]
    if avg:
        out.append(chart("Average line span by layer", f"Direct reports per manager; the target is {t}",
                         f"The narrowest layer averages {min(v for _, v, _ in avg):.1f} direct reports against a target of {t}.",
                         "The average shows whether a layer is narrow everywhere or only in a few teams: the fix differs.",
                         "Where the average is near the target, fix the few narrow teams; where it is well below, review the layer's design.",
                         bars(avg, fmt=lambda v: f"{v:.1f}", color="s2")))
    if s.get("note"):
        out.append(f'<p class="ds-chart__sub">{e(s["note"])}</p>')
    return section("Span of control", f"What a target span of {t} would mean", out,
                   [stat("Below the target", pct(scen.get("metric")),
                         f"of {scen['population']} managers" if scen.get("population") is not None else ""),
                    stat("Below the narrow-span line today", pct(base.get("metric")))])


def range_section(s: dict) -> str:
    lo, hi, rows, b = s["low"], s["high"], s.get("by_grade") or [], s.get("budget") or {}
    scen, base = s["scenario_finding"], s["baseline"]
    parts = [(f"Grade {d['grade']}", [("Below the floor", d["below_floor"], "critical"),
                                      ("Inside the range", max(d["n"] - d["below_floor"] - d["above_ceiling"], 0), "s1"),
                                      ("Above the ceiling", d["above_ceiling"], "warning")])
             for d in rows if None not in (d.get("n"), d.get("below_floor"), d.get("above_ceiling"))]
    total_shown = b.get("cost_to_floor") is not None      # a held total holds its grades too, or they would add up to it
    costs = [(f"Grade {d['grade']}", d["cost_to_floor"], f"Grade {d['grade']}: {money(d['cost_to_floor'])} a year", d["grade"])
             for d in rows if d.get("cost_to_floor") and total_shown]
    top = max(costs, key=lambda x: x[1], default=None)
    held = b.get("grades_held_back") or 0
    out = [chart(f"Pay against a {lo:.2f} to {hi:.2f} range, by grade", "People per grade below, inside and above the range",
                 f"{pct(scen.get('metric'))} of people with a compa-ratio sit outside the new range, against {pct(base.get('metric'))} "
                 "outside the 0.80 to 1.20 line the pay check uses today.",
                 "People paid below the floor are a retention and equal pay risk; people above the ceiling stop progressing and "
                 "become hard to move. A tighter range shows both sooner.",
                 "Bring people below the floor up in the next pay review, starting with the grade with the most below; hold "
                 "increases above the ceiling to lump sums until the range catches up.",
                 stacked(parts) if parts else '<p class="ds-chart__sub">Every grade was held back by the minimum cohort.</p>',
                 table([("grade", "Grade", False), ("n", "People", True), ("below_floor", "Below the floor", True),
                        ("above_ceiling", "Above the ceiling", True), ("cost_to_floor", "Yearly cost to the floor", True)],
                       rows if total_shown else [dict(d, cost_to_floor=None) for d in rows], "People by grade against the range"),
                 keys=[("Below the floor", "critical"), ("Inside the range", "s1"), ("Above the ceiling", "warning")])]
    if costs:
        out.append(chart("Yearly cost of lifting everyone to the floor, by grade", "Rounded to the nearest thousand; shown grades only",
                         f"Lifting everyone to the floor costs {money(b.get('cost_to_floor'))} a year "
                         + (f"({pct(b['share_of_base_pay_bill'])} of the base pay bill) " if b.get("share_of_base_pay_bill") is not None else "")
                         + f"for the shown grades; grade {top[3]} carries the most"
                         + (f"; {plural(held, 'grade')} held back to protect people are not in the total." if held else "."),
                         "The cost tells leaders whether the range is affordable this year or needs phasing, and where the money goes.",
                         "Budget the shown cost in the next review; if it is too high, phase it over two cycles starting with the "
                         "people furthest below the floor.",
                         bars([c[:3] for c in costs], fmt=money, color="s3")))
    return section("Pay ranges", f"What a {lo:.2f} to {hi:.2f} compa-ratio range would mean", out,
                   [stat("Outside the range", pct(scen.get("metric")), f"of {scen.get('population')} people"),
                    stat("Yearly cost to the floor", money(b.get("cost_to_floor")),
                         f"{pct(b['share_of_base_pay_bill'])} of base pay" if b.get("share_of_base_pay_bill") is not None
                         else (b.get("note") or ""))])


def remediation_section(s: dict) -> str:
    h, rows = s.get("headline_median_gap") or {}, s.get("by_category") or []
    before, after = h.get("before"), h.get("after")
    applied = s.get("budget") is not None                 # no budget shown: no raise was modelled, so there is no after
    if not applied:
        after = None
    gaps = [(lbl, v, "s4" if v >= 0 else "s5") for lbl, v in (("Before", before), ("After", after)) if v is not None]
    costs = [(d["category"], d["cost"], f"{d['category']}: {money(d['cost'])} a year, {d['women_raised']} women raised")
             for d in rows if d.get("cost") and applied]
    moved = None if None in (before, after) else after - before
    held, small, k = s.get("categories_held_back") or 0, s.get("categories_not_assessed") or 0, s.get("min_cohort", 5)
    if applied:
        gap_take = (f"Raising women to the target gap of {s['target_gap'] * 100:.0f}% in each shown category moves the headline gap "
                    f"from {level(before)} to {level(after)}" + (f" ({moved * 100:+.1f} pts)." if moved is not None else "."))
    else:
        gap_take = (f"The headline gap is {level(before)}. No category raise could be shown ({s.get('note') or 'held back'}), so the "
                    "gap after remediation is not modelled.")
    out = [chart("Headline median pay gap, before and after", "Women's median pay against men's; positive means women are paid less",
                 gap_take,
                 "Fixing pay inside each grade and family closes like-for-like gaps; a headline gap that barely moves comes from "
                 "who sits in which grade, which pay alone cannot fix.",
                 "Fund the category raises below; for the part of the gap that does not move, look at progression and hiring "
                 "into the higher grades.",
                 diverging(gaps, fmt=level) if gaps else '<p class="ds-chart__sub">The headline gap was held back.</p>')]
    if costs:
        out.append(chart("Yearly budget to reach the target, by grade and family",
                         f"Categories with at least {k} women and {k} men; rounded",
                         f"The budget is {money(s.get('budget'))} a year"
                         + (f" ({pct(s['share_of_base_pay_bill'])} of the base pay bill)" if s.get("share_of_base_pay_bill") is not None else "")
                         + f" across the {plural(len(costs), 'category')} shown"
                         + (f"; {plural(held, 'category')} held back to protect people are not in it" if held else "")
                         + (f"; {plural(small, 'category')} too small to assess." if small else "."),
                         "The budget shows what equal pay for like work costs and where it lands, so it can be planned instead of "
                         "found in a claim.",
                         "Approve the budget for the next pay review and record the reason for any gap left above the target.",
                         bars(costs, fmt=money, color="s4"),
                         table([("category", "Grade / family", False), ("n", "People", True), ("women_raised", "Women raised", True),
                                ("cost", "Yearly cost", True)], rows, "Remediation budget by category")))
    return section("Pay equity remediation", f"What closing gaps to {s['target_gap'] * 100:.0f}% would cost", out,
                   [stat("Budget", money(s.get("budget")),
                         f"{pct(s['share_of_base_pay_bill'])} of base pay" if s.get("share_of_base_pay_bill") is not None else ""),
                    stat("Headline gap after", level(after) if applied else "not modelled", f"from {level(before)}")])


def _share(r) -> bool:
    """A check's figure is a share when both runs give a fraction (0.18), not a count (3)."""
    vals = [r.get("last_metric"), r.get("new_metric")]
    return all(isinstance(v, float) and abs(v) <= 1 for v in vals if v is not None)


def _figure(r, v) -> str:
    return pct(v) if _share(r) else cell(v)


def _move(r) -> str:
    return gap(r["metric_change"]) if _share(r) else f"{r['metric_change']:+,.4g}"


def _direction(r) -> str:
    worse = {"new", "worse"}
    better = {"resolved", "better"}
    return "critical" if r["state"] in worse else "good" if r["state"] in better else "muted"


def diff_section(d: dict) -> str:
    c, rows = d["counts"], d["findings"]
    label = {k: (lbl, col) for k, lbl, col in STATES}
    shown = [(k, c.get(k, 0)) for k, _, _ in STATES if c.get(k)]
    total = sum(v for _, v in shown) or 1
    segs, acc = [], 0.0
    for k, v in shown:
        w = v / total * 100
        tip = f"{label[k][0]}: {v}"
        segs.append(f'<rect class="ds-seg {cls(label[k][1])}" x="{acc:.2f}%" y="0" width="{w:.2f}%" height="14" data-tip="{e(tip)}">'
                    f'<title>{e(tip)}</title></rect>')
        acc += w
    body = f'<svg class="ds-svg ds-segbar" width="100%" height="14" role="img" aria-label="Findings by change">{"".join(segs)}</svg>'
    moved = [r for r in rows if r.get("metric_change") not in (None, 0)]

    def rel(r):
        return r["metric_change"] / (max(abs(r["last_metric"] or 0), abs(r["new_metric"] or 0)) or 1)

    def move_take(rs):
        up = [r for r in rs if _direction(r) == "critical"]
        down = [r for r in rs if _direction(r) == "good"]
        name = lambda r: f"{r['title'].split(' (')[0].lower()} ({_move(r)})"
        return (f"{plural(len(rs), 'check')} with a figure in both runs moved: "
                + (f"towards risk, {', '.join(map(name, up))}" if up else "none towards risk")
                + (f"; away from risk, {', '.join(map(name, down))}." if down else "."))
    out = [chart(f"What changed between {d['last_as_of']} and {d['new_as_of']}", "Every check of the pack, by how its finding moved",
                 f"{c.get('new', 0)} new and {c.get('worse', 0)} worse findings, {c.get('resolved', 0)} resolved and "
                 f"{c.get('better', 0)} better; {c.get('withheld', 0)} withheld so the two runs cannot be subtracted.",
                 "New and worse findings are where risk grew since the last review; resolved ones show which fixes worked; a "
                 "withheld finding is not a change, it is a figure hidden to protect people.",
                 "Act on the new and worse findings first (below); confirm each resolved one was fixed on purpose and not by "
                 "people leaving; read withheld ones at the next run, never by comparing the two pages.",
                 body, table([("state", "Change", False), ("n", "Checks", True)],
                             [{"state": label[k][0], "n": v} for k, v in shown], "Checks by change"),
                 keys=[(f"{label[k][0]} {v}", label[k][1]) for k, v in shown])]
    if moved:
        out.append(chart("How far each measured finding moved",
                         "Bar length is the move against the larger of the two figures, so shares and counts compare",
                         move_take(moved),
                         "The size of a move says whether a change is noise or a trend worth a decision; red bars moved towards "
                         "risk, green ones away from it.",
                         "Look at the largest red moves first, and check what changed in the organisation between the two runs "
                         "(a reorganisation, a pay review, a data fix).",
                         diverging([(r["title"].split(" (")[0], rel(r), _direction(r), _move(r)) for r in moved], fmt=str),
                         table([("check", "Check", False), ("last", "Last run", True), ("new", "New run", True), ("move", "Move", True)],
                               [{"check": r["title"], "last": _figure(r, r["last_metric"]), "new": _figure(r, r["new_metric"]),
                                 "move": _move(r)} for r in moved], "Moves by check"),
                         keys=[("Towards risk", "critical"), ("Away from risk", "good"), ("Status unchanged", "muted")]))
    acts = [r for r in rows if r["state"] in ("new", "worse")]
    cards = [insight("critical" if r.get("new_status") == "red" else "warning", r["title"],
                     f"{label[r['state']][0]} since {d['last_as_of']}" + (f": {_figure(r, r['last_metric'])} then {_figure(r, r['new_metric'])}."
                                                                         if r.get("new_metric") is not None and r.get("last_metric") is not None else "."),
                     r.get("why_it_matters") or "This check moved towards risk since the last run.",
                     r.get("fix_hint") or "Open the check's own report for the fix and its owner.") for r in acts]
    return section("Rerun differences", "What changed since the last run", out + cards,
                   [stat("New or worse", str(c.get("new", 0) + c.get("worse", 0))),
                    stat("Resolved or better", str(c.get("resolved", 0) + c.get("better", 0))),
                    stat("Withheld", str(c.get("withheld", 0)), "not compared, to protect people")])


def section(title: str, sub: str, body: list[str], stats: list[str]) -> str:
    return (f'<section class="ds-section"><div class="ds-section__head"><h2>{e(title)}</h2><p>{e(sub)}</p></div>'
            f'<div class="ds-grid ds-grid--stats">{"".join(stats)}</div><div class="ds-grid ds-grid--2">{"".join(body)}</div></section>')


SECTIONS = {"span": span_section, "range": range_section, "remediation": remediation_section}


def render(scenarios: list[dict], diff: dict | None = None, sample: bool = False) -> str:
    parts = [SECTIONS[s["scenario"]](s) for s in scenarios]
    if diff:
        parts.append(diff_section(diff))
    note = ("Synthetic sample tenant: invented people and figures." if sample else
            "Built from a customer's own runs: it holds their figures, so keep it in the private store.")
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>What-if and what changed</title><style>{CSS}\n.wi-why{{margin-top:.25rem}}</style></head><body class="ds">'
            f'{site_header("check", "What-if and what changed", base=SITE)}<main class="ds-page">'
            '<header class="ds-section"><h1>What-if scenarios and what changed</h1>'
            f'<p class="ds-chart__sub">{e(note)} Organisation level only: no person, manager or team is named, and groups '
            f'under {min((x.get("min_cohort") or MIN_COHORT) for x in scenarios) if scenarios else MIN_COHORT} people are held back.</p></header>'
            + "".join(parts) + f'</main>{site_footer(base=SITE, local=True)}<script>{UI_JS}</script></body></html>')


# ---------------------------------------------------------------- the sample (synthetic tenant only)

def _four_times(rows):
    """The synthetic tenant four times over, under new ids: invented people with the same shape. Two of the copies
    sit under one more manager, so the company has two layers of line managers to compare."""
    out = []
    for k in range(4):
        top = None
        if k >= 2:
            top = dict(rows[0], id=f"T{k}", manager=None, is_manager=1, combined_span=None, project_span=None)
            out.append(top)
        for r in rows:
            boss = f"{r['manager']}-{k}" if r.get("manager") else (top["id"] if top else None)
            out.append(dict(r, id=f"{r['id']}-{k}", manager=boss, combined_span=None))
    return out


def _six_months_on(rows):
    """The synthetic tenant six months later: missing fields filled, manager flags matched to the reporting line,
    and one team merged into the largest, so the rerun has new, resolved and withheld findings to draw."""
    from collections import Counter
    out = copy.deepcopy(rows)
    for r in out:
        r.pop("combined_span", None)          # recomputed from the new reporting line
        if r.get("gender") in (None, ""):
            r["gender"] = "F"
        if r.get("rating") in (None, ""):
            r["rating"] = 3
    reports = Counter(r["manager"] for r in rows if r["manager"])
    for r in out:
        r["is_manager"] = 1 if reports.get(r["id"]) else 0
    big = min(m for m in reports if reports[m] == max(reports.values()))
    movers = [r for r in out if r["manager"] and r["manager"] != big and not reports.get(r["id"])]
    for r in movers[:17 - reports[big]]:
        r["manager"] = big
    return out


def sample():
    """The scenarios and a rerun on the synthetic tenant. No guard: invented people, and the page is the sample."""
    import engine
    import rerun
    import scenario
    import synthetic
    rows, _ = synthetic.build()
    big = _four_times(rows)   # scenarios hold back counts of 1 to 4 (ASM-030): a larger invented company shows the charts
    runs = [scenario.span(big, 8), scenario.pay_range(big, 0.9, 1.1), scenario.remediation(big, 0.02)]
    pack = json.loads((HERE.parent / "packs" / "people.json").read_text())
    last = engine.run_pack(pack, rows, "2026-06-01", "s")
    fixed = _six_months_on(rows)
    new = engine.run_pack(pack, fixed, "2026-12-01", "s", prior=last)
    return runs, rerun.diff_findings(last, new)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", action="append", default=[], help="a scenario.py --format json output")
    ap.add_argument("--diff", help="a rerun.py diff ... json output")
    ap.add_argument("--sample", action="store_true", help="draw the synthetic tenant (the page kept in the repository)")
    a = ap.parse_args(argv)
    if a.sample:
        runs, diff = sample()
    else:
        if not a.scenario and not a.diff:
            ap.error("give at least one --scenario or a --diff, or --sample")
        runs = [json.loads(Path(p).read_text()) for p in a.scenario]
        diff = json.loads(Path(a.diff).read_text()) if a.diff else None
    sys.stdout.write(render(runs, diff, sample=a.sample))
    return 0


if __name__ == "__main__":
    sys.exit(main())
