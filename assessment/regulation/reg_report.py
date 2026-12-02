#!/usr/bin/env python3
"""Render a regulation pack result (regpack.py) as markdown or a self-contained HTML page.

usage: reg_report.py regulation_report.json md|html|fragment > out
Aggregates only: the report never names a worker or shows a pay amount. Insights first; every rule says why it matters,
which article it implements and the date it takes effect."""
import html, json, pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from report_html import CSS, JS  # noqa: E402  shared look with the people and readiness reports

e = html.escape
TRIGGER = 0.05


def pct(v):
    return "–" if v is None else f"{v * 100:.1f}%"


def figure(r):
    """One line for a rule's result."""
    if not r["applies"]:
        return f"Does not apply: {r['reason']}."
    if r.get("withheld"):
        return f"Withheld: {r['note']}."
    m = r["measure"]
    if m in ("mean_gap", "median_gap"):
        return f"{pct(r['value'])} ({r['women']} women, {r['men']} men{', those who received it' if r.get('basis') else ''})."
    if m == "share_receiving":
        return f"Women {pct(r['women'])}, men {pct(r['men'])}." + (f" Note: {r['note']}." if r.get("note") else "")
    if m == "quartiles":
        return "Women: " + ", ".join(f"{b['band']} {pct(b['women'])}" for b in r["bands"]) + "."
    if m == "category_gaps":
        return (f"{len(r['categories'])} categories shown" + (f", {r['suppressed']} suppressed (too few women or men)" if r["suppressed"] else "") + ".")
    if m == "joint_assessment_trigger":
        return (f"{r['categories_at_or_over']} of {r['categories_assessed']} categories at or over {pct(r['threshold'])}"
                + (f"; {r['suppressed']} suppressed and not assessed here" if r["suppressed"] else "") + ".")
    if m == "category_averages":
        return (f"{r['categories']} categories in the Art. 7 dataset for the HR system" +
                (f"; {r['suppressed']} suppressed" if r["suppressed"] else "") + ".")
    return ""


def insights(rep):
    """(tone, title, text): tone is good, warning or critical."""
    out = []
    if not rep["regulations"]:
        return [("warning", "No pack for this country", rep["note"] or "")]
    if not rep["gate"]["ok"]:
        out.append(("critical", "No gap figures yet", rep["gate"]["note"]))
    for reg in rep["regulations"]:
        rs = {r["id"]: r for r in reg["rules"]}
        live = [r for r in reg["rules"] if r["applies"]]
        if not live:
            out.append(("warning", f"{reg['title']}: nothing due for {rep['reporting_year']}",
                        "; ".join(sorted({r["reason"] for r in reg["rules"]}))[:400] + "."))
            continue
        due = next((r["reason"] for r in live if r["duty"] == "report"), None)
        if due:
            out.append(("warning", f"{reg['title']}: report due", f"{due[0].upper()}{due[1:]}. Every figure below is "
                        "what that report will show if the data stays as it is."))
        head = next((r for r in live if r["measure"] == "mean_gap" and r.get("value") is not None and r["id"] in ("EU-9-1-a", "UK-8")), None)
        var = next((r for r in live if r["measure"] == "mean_gap" and r.get("value") is not None and r["id"] in ("EU-9-1-b", "UK-10")), None)
        if head:
            tone = "critical" if head["value"] >= TRIGGER else "warning" if head["value"] > 0 else "good"
            text = (f"Women's average pay is {pct(abs(head['value']))} {'below' if head['value'] >= 0 else 'above'} "
                    f"men's ({head['article']}).")
            if var and var["value"] is not None and abs(var["value"]) > abs(head["value"]):
                text += (f" The gap in bonus and other variable pay is wider, {pct(var['value'])}: start there, "
                         "because who receives variable pay and how much is decided case by case.")
            out.append((tone, "Headline gap", text))
        trig = rs.get("EU-10")
        if trig and trig.get("categories_assessed") is not None:
            n = trig["categories_at_or_over"]
            out.append(("critical" if n else "good", "Joint pay assessment",
                        f"{n} of {trig['categories_assessed']} categories {'has' if n == 1 else 'have'} a gap of 5% or more. Unless the employer can justify each "
                        "one by objective, gender-neutral criteria, or closes it within six months, a joint pay assessment "
                        "with workers' representatives is due (Art. 10)." if n else
                        "No category shown has a gap of 5% or more, so no joint pay assessment is triggered by the "
                        "categories that could be assessed."))
        hidden = max((r.get("suppressed") or 0 for r in live if r["measure"] in ("category_gaps", "category_averages")), default=0)
        held = [r["id"] for r in live if r.get("withheld") and rep["gate"]["ok"]]
        if hidden or held:
            parts = ([f"{hidden} {'category is' if hidden == 1 else 'categories are'} hidden"] if hidden else []) + \
                    ([f"{len(held)} {'figure is' if len(held) == 1 else 'figures are'} withheld ({', '.join(held)})"] if held else [])
            out.append(("warning", "Held back to protect individuals",
                        " and ".join(parts) + f", because a group had fewer than {reg['min_cohort']} women or men. "
                        "The statutory report may still need them: publish those through the employer's own process, "
                        "never in a shared deck."))
    return out


TONE = {"good": "var(--good)", "warning": "var(--warning)", "critical": "var(--critical)"}
GLYPH = {"good": "✓", "warning": "▲", "critical": "!"}


def cell(v):
    return str(v).replace("|", "\\|")


def render_md(rep):
    out = [f"# Pay reporting rules: {rep['country']}, reporting year {rep['reporting_year']}", "",
           f"Rules read at {rep['as_of']} for an employer of {rep['employer_workers']} workers ({rep['dataset_scope']}). "
           f"Rules {rep['rule_version']}. Aggregates only.", "", "## Key insights", ""]
    out += [f"- **{t}:** {x}" for _, t, x in insights(rep)]
    for reg in rep["regulations"]:
        out += ["", f"## Rules: {reg['title']}", "", f"> {reg['instrument']}. In force from {reg['in_force_from']} "
                f"({reg['in_force_basis']}). Pay basis: {reg['pay_basis']}. Minimum group: {reg['min_cohort']} women and "
                f"{reg['min_cohort']} men.", "", "| Rule | Article | In force from | Result |", "|---|---|---|---|"]
        out += [f"| {r['id']} {r['title']} | {r['article']} | {r['effective_from']} | {figure(r)} |" for r in reg["rules"]]
        for r in reg["rules"]:
            if r["applies"] and r["measure"] == "category_gaps" and r.get("categories"):
                out += ["", f"### {r['id']}: gaps by category", "", "| Category | Women | Men | Base pay gap | Variable pay gap |",
                        "|---|---|---|---|---|"]
                out += [f"| {cell(c['category'])} | {c['women']} | {c['men']} | {pct(c['base_gap'])} | {pct(c['variable_gap'])} |"
                        for c in r["categories"]]
        out += ["", "### Why each rule matters", ""]
        out += [f"- **{r['id']} ({r['article']}):** Why it matters: {r['why']}" for r in reg["rules"]]
    if rep["gate"]["ok"] is False and rep["regulations"]:
        out += ["", f"**{rep['gate']['note']}**"]
    out += ["", f"Dataset SHA-256 `{rep['dataset_sha256']}`. Rerun on the same frozen file and rules to get the same figures."]
    return "\n".join(out) + "\n"


def regpack_rules(reg):
    packs = json.loads((pathlib.Path(__file__).resolve().parent / "packs.json").read_text())
    return next((g["rules"] for g in packs["regulations"] if g["id"] == reg["regulation"]), [])


def gap_chart(reg):
    """Mean and median gaps, total and variable, on one axis with the 5% line."""
    name = {"total": "total pay", "ordinary": "hourly pay", "variable": "variable pay", "base": "base pay"}
    pay = {x["id"]: x.get("pay") for x in regpack_rules(reg)}
    bars = [(f"{r['measure'].split('_')[0].capitalize()}, {name.get(pay.get(r['id']), 'pay')}", r["value"], r["article"]) for r in reg["rules"]
            if r["applies"] and r["measure"] in ("mean_gap", "median_gap") and r.get("value") is not None]
    if not bars:
        return '<p class="muted">No gap figure could be shown.</p>'
    top = max(0.1, max(abs(v) for _, v, _ in bars) * 1.15)
    w, rowh, left = 1000, 34, 240
    h = rowh * len(bars) + 30
    x = lambda v: left + (w - left - 40) * (v + top) / (2 * top)  # noqa: E731
    s = [f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="Gender pay gaps">',
         f'<line x1="{x(0)}" y1="0" x2="{x(0)}" y2="{h - 24}" stroke="var(--rule)"/>',
         f'<line x1="{x(TRIGGER)}" y1="0" x2="{x(TRIGGER)}" y2="{h - 24}" stroke="var(--critical)" stroke-dasharray="4 4"/>',
         f'<text x="{x(TRIGGER) + 4}" y="{h - 8}" style="font-size:12px;fill:var(--ink-2)">5%</text>',
         f'<text x="{x(0) - 4}" y="{h - 8}" text-anchor="end" style="font-size:12px;fill:var(--ink-2)">0</text>']
    for i, (t, v, a) in enumerate(bars):
        y = i * rowh + 6
        x0, x1 = sorted((x(0), x(v)))
        col = "var(--critical)" if v >= TRIGGER else "var(--warning)" if v > 0 else "var(--good)"
        s.append(f'<g class="hit" data-tip="{e(t)}: {pct(v)} ({e(a)})"><text x="0" y="{y + 16}" style="font-size:13px;fill:var(--ink)">{e(t[:58])}</text>'
                 f'<rect x="{x0}" y="{y}" width="{max(x1 - x0, 1):.1f}" height="22" rx="3" fill="{col}"/>'
                 f'<text class="val" x="{x1 + 6 if v >= 0 else x0 - 6}" y="{y + 16}" text-anchor="{"start" if v >= 0 else "end"}" '
                 f'style="font-size:13px">{pct(v)}</text></g>')
    return "".join(s) + "</svg>"


def quartile_chart(r):
    s = []
    for b in r["bands"]:
        wv = b["women"] * 100
        s.append(f'<div class="score-row hit" data-tip="{e(b["band"])} quartile: {wv:.0f}% women, {100 - wv:.0f}% men">'
                 f'<span>{e(b["band"].capitalize())}</span><div style="display:flex;height:16px;border-radius:3px;overflow:hidden">'
                 f'<div style="width:{wv:.1f}%;background:var(--accent-2)"></div><div style="width:{100 - wv:.1f}%;background:var(--accent)"></div></div>'
                 f'<span class="muted" style="font-size:13px">{wv:.0f}% women</span></div>')
    return ("".join(s) + '<p class="legend"><span class="sw" style="background:var(--accent-2)"></span>women '
            '<span class="sw" style="background:var(--accent)"></span>men</p>')


def category_chart(r):
    rows = []
    for c in r["categories"]:
        for label, v in (("base", c["base_gap"]), ("variable", c["variable_gap"])):
            if v is None:
                continue
            col = "var(--critical)" if v >= TRIGGER else "var(--warning)" if v > 0 else "var(--good)"
            rows.append(f'<div class="score-row hit" data-tip="{e(c["category"])}, {label} pay: {pct(v)} ({c["women"]} women, {c["men"]} men)">'
                        f'<span style="font-size:13px">{e(c["category"])} · {label}</span><div style="height:12px;background:var(--track);border-radius:3px;overflow:hidden">'
                        f'<div style="height:100%;width:{min(abs(v) / 0.3, 1) * 100:.1f}%;background:{col}"></div></div>'
                        f'<span class="muted" style="font-size:13px">{pct(v)}</span></div>')
    return "".join(rows) + '<p class="basis">Bar length to a 30% gap; red is at or over the 5% trigger of Art. 10.</p>'


def rule_card(r):
    tone = "na" if not r["applies"] else "warning" if r.get("withheld") else "good"
    col = {"na": "var(--na)", "warning": "var(--warning)", "good": "var(--good)"}[tone]
    state = "Does not apply" if not r["applies"] else "Withheld" if r.get("withheld") else "Produced"
    return (f'<article class="card"><header><div><h3>{e(r["id"])}: {e(r["title"])}</h3>'
            f'<p class="sub" style="font-size:13px">{e(r["article"])} · in force from {e(r["effective_from"])}</p></div>'
            f'<span class="pill"><span class="dot" style="background:{col}"></span>{state}</span></header>'
            f'<p style="margin:10px 0 0"><span class="k">Result:</span> {e(figure(r))}</p>'
            f'<p class="muted" style="margin:4px 0 0;font-size:13px">{e(r["reason"])}</p>'
            f'<div class="why"><div><b>Why it matters</b>{e(r["why"])}</div></div></article>')


def render_html(rep, fragment=False):
    regs = rep["regulations"]
    live = [r for g in regs for r in g["rules"] if r["applies"]]
    produced = [r for r in live if not r.get("withheld")]
    trig = next((r for g in regs for r in g["rules"] if r["id"] == "EU-10" and r.get("categories_assessed") is not None), None)
    tiles = [(len(live), "rules in force for this employer"), (len(produced), "figures produced"),
             (len(live) - len(produced), "withheld")]
    if trig:
        tiles.append((trig["categories_at_or_over"], "categories at or over 5%"))
    tiles_html = "".join(f'<div class="tile"><div class="n">{n}</div><div class="l">{e(t)}</div></div>' for n, t in tiles)
    ins = "".join(f'<div class="insight"><span class="dot" style="background:{TONE[s]}">{GLYPH[s]}</span><div><span class="k">{e(t)}</span><p>{e(x)}</p></div></div>'
                  for s, t, x in insights(rep))
    body = [f'<main><h1>Pay reporting rules</h1><p class="sub">{e(rep["country"])} · reporting year {rep["reporting_year"]} · '
            f'{rep["employer_workers"]} workers · rules read at {e(rep["as_of"])} · aggregates only</p>',
            f'<div class="tiles">{tiles_html}</div><h2>Key insights</h2><div class="panel">{ins}</div>']
    for g in regs:
        body.append(f'<h2>{e(g["title"])}</h2><p class="basis">{e(g["instrument"])}. In force from {e(g["in_force_from"])} '
                    f'({e(g["in_force_basis"])}). {e(g["pay_basis"])}.</p>')
        if any(r["applies"] and not r.get("withheld") for r in g["rules"]):
            body.append(f'<div class="panel"><h3>Gender pay gaps</h3>{gap_chart(g)}</div>')
            q = next((r for r in g["rules"] if r["measure"] == "quartiles" and r.get("bands")), None)
            if q:
                body.append(f'<div class="panel" style="margin-top:12px"><h3>Women in each pay quartile ({e(q["article"])})</h3>{quartile_chart(q)}</div>')
            c = next((r for r in g["rules"] if r["measure"] == "category_gaps" and r.get("categories")), None)
            if c:
                body.append(f'<div class="panel" style="margin-top:12px"><h3>Gaps by category ({e(c["article"])})</h3>{category_chart(c)}</div>')
        body.append(f'<div class="cards" style="margin-top:12px">{"".join(rule_card(r) for r in g["rules"])}</div>')
    body.append(f'<p class="basis" style="margin-top:24px">Dataset SHA-256 <code style="word-break:break-all">{e(rep["dataset_sha256"])}</code> · '
                f'rules {e(rep["rule_version"])}. National law can add duties or move dates: confirm against the law of each country.</p></main><div id="tip"></div>')
    page = "".join(body)
    style = CSS + ".tile{min-width:0}svg text{fill:var(--ink)}"
    if fragment:
        return f"<style>{style}</style>{page}<script>{JS}</script>"
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Pay reporting rules</title><style>{style}</style></head><body>{page}<script>{JS}</script></body></html>')


if __name__ == "__main__":
    rep = json.loads(pathlib.Path(sys.argv[1]).read_text())
    mode = sys.argv[2] if len(sys.argv) > 2 else "md"
    sys.stdout.write(render_md(rep) if mode == "md" else render_html(rep, fragment=mode == "fragment"))
