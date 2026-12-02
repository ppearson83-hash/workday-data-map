#!/usr/bin/env python3
"""Render a pay transparency readiness result as markdown or a self-contained HTML page.

usage: pt_report.py readiness.json md|html|fragment > out
Counts only: the report never names a worker. Insights first; every check says why it matters and what to do."""
import html, json, pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from report_html import CSS, JS  # noqa: E402  shared look with the people and controls reports

CAPTURE = json.loads((pathlib.Path(__file__).resolve().parent / "capture_list.json").read_text())
LABEL = {"computable": "Computable", "blocked": "Blocked", "not_in_export": "No data given"}
GLYPH = {"computable": "✓", "blocked": "!", "not_in_export": "–"}
COLOR = {"computable": "var(--good)", "blocked": "var(--critical)", "not_in_export": "var(--na)"}
e = html.escape


def count(v, k):
    """'1 workers missing x' -> '1 worker missing x'."""
    if v == 1:
        head, _, rest = k.partition(" ")
        k = (head[:-1] if head.endswith("s") else head) + (" " + rest if rest else "")
    return f"{v} {k}"


def blockers_text(r):
    parts = [count(v, k) for k, v in r.get("blocking", {}).items() if v]
    if r.get("not_in_export"):
        parts.append("not in the export: " + ", ".join(CAPTURE["fields"].get(f, {}).get("label", f).lower()
                                                       for f in r["not_in_export"]))
    if r["status"] == "not_in_export":
        return r.get("note", "No data was given for this check.")
    return "; ".join(parts) if parts else "Nothing blocks this check."


def insights(res):
    out = [("computable" if res["categories_can_be_formed"] else "blocked", "Worker categories", res["categories_summary"])]
    if res["categories_can_be_formed"]:
        n, k = res["categories"], res["categories_reportable"]
        out.append(("computable" if k else "blocked", "Categories with enough people",
                    f"{k} of {n} {'categories has' if k == 1 else 'categories have'} at least 5 women and 5 men, so only those can show a gap without "
                    "pointing at individuals. The others still count in the joint assessment, but expect most of the "
                    "category table to be suppressed." if n else "No categories were formed."))
    absent = [f for f in res["fields"] if not f["in_export"]]
    pay_absent = [f["label"].lower() for f in absent if CAPTURE["fields"][f["field"]].get("component")]
    if pay_absent:
        out.append(("blocked", "Pay components missing",
                    "The export has no " + ", ".join(pay_absent) + ". Article 3 counts every component of pay, so a "
                    "gap on base pay alone understates or overstates the reported gap. Add these to the extract."))
    gaps = sorted((f for f in res["fields"] if f["in_export"] and f["missing"]), key=lambda f: -f["missing"])
    if gaps:
        out.append(("blocked", "Records to fix before 31 December",
                    "; ".join(count(f['missing'], "workers without") + f" {f['label'].lower()}" for f in gaps[:4]) +
                    ". The HR-only file lists who they are; it stays with HR."))
    return out


def render_md(res, man=None):
    out = [f"# Pay transparency readiness, reporting year {res['reporting_year']}", "",
           f"{res['workers']} workers in the export. Capture list {res['capture_list_version']}.", "",
           f"> {CAPTURE['law']}", "", "## Key insights", ""]
    out += [f"- **{t}:** {x}" for _, t, x in insights(res)]
    out += ["", "## Checks, in order", "", "| Check | Status | What blocks it | Article |", "|---|---|---|---|"]
    out += [f"| {r['id']} {r['title']} | {LABEL[r['status']]} | {blockers_text(r)} | {r['article']} |" for r in res["results"]]
    for r in res["results"]:
        out += ["", f"### {r['id']}: {r['title']}", "", f"**Status:** {LABEL[r['status']]}. {blockers_text(r)}", "",
                f"**Why it matters:** {r['why_it_matters']}", "", f"**What to do:** {r['fix_hint']}", "",
                f"*Needs:* {needs(r)}. *Article:* {r['article']}."]
        if r.get("incomplete_profiles") or r.get("incomplete_profiles_unnamed"):
            out.append(f"\n{profiles_text(r)}")
    out += ["", "## Field coverage", "", "| Field | Workday source | In export | Workers missing |", "|---|---|---|---|"]
    out += [f"| {f['label']} | {f['source']} | {'yes' if f['in_export'] else 'no'} | "
            f"{'' if f['missing'] is None else f['missing']} |" for f in res["fields"]]
    if man:
        out += ["", "## Frozen dataset", "", f"- Content SHA-256: `{man['content_sha256']}`",
                f"- Rows: {man['rows']}; run date {man['run_date']}; rules {man['rule_version']}",
                f"- Result SHA-256: `{man['result_sha256']}`",
                "", "Rerun on frozen_workers.csv to reproduce the same hash and the same result."]
    return "\n".join(out) + "\n"


def ladder(res):
    """The checks as a left-to-right path: PE-03 and JA-01 gate the rest."""
    rs, w, h = res["results"], 1000, 96
    step = w / len(rs)
    s = [f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="Readiness of each check in order">']
    for i, r in enumerate(rs):
        cx = step * i + step / 2
        if i:
            s.append(f'<line x1="{cx - step + 22}" y1="30" x2="{cx - 22}" y2="30" stroke="var(--rule)" stroke-width="2"/>')
        s.append(f'<g class="hit" data-tip="{e(r["id"] + ": " + LABEL[r["status"]] + ". " + blockers_text(r))}">'
                 f'<circle cx="{cx}" cy="30" r="18" fill="{COLOR[r["status"]]}"/>'
                 f'<text x="{cx}" y="35" text-anchor="middle" style="fill:#fff;font-size:14px;font-weight:700">{GLYPH[r["status"]]}</text>'
                 f'<text class="val" x="{cx}" y="70" text-anchor="middle">{e(r["id"])}</text>'
                 f'<text x="{cx}" y="88" text-anchor="middle">{e(LABEL[r["status"]])}</text></g>')
    return "".join(s) + "</svg>"


def coverage_bars(res):
    n = max(res["workers"], 1)
    rows = []
    for f in res["fields"]:
        if not f["in_export"]:
            bar, val, tip = '<div style="height:100%;width:100%;background:repeating-linear-gradient(45deg,var(--track),var(--track) 4px,var(--surface) 4px,var(--surface) 8px)"></div>', "not in export", "Not in the export"
        else:
            ok = (n - f["missing"]) / n
            col = "var(--good)" if not f["missing"] else "var(--warning)"
            bar = f'<div style="height:100%;width:{ok * 100:.1f}%;background:{col};border-radius:3px"></div>'
            val = "complete" if not f["missing"] else f"{f['missing']} missing"
            tip = f"{n - f['missing']} of {n} workers have {f['label'].lower()}"
        rows.append(f'<div class="score-row hit" data-tip="{e(tip)}"><span>{e(f["label"])}</span>'
                    f'<div style="height:12px;background:var(--track);border-radius:3px;overflow:hidden">{bar}</div>'
                    f'<span class="muted" style="font-size:13px">{e(val)}</span></div>')
    return "".join(rows)


def profiles_text(r):
    named, more = r.get("incomplete_profiles", []), r.get("incomplete_profiles_unnamed", 0)
    t = ("Incomplete job profiles: " + ", ".join(named) + ".") if named else ""
    if more:
        t += f" {more} more held by fewer than 5 workers are not named here; the HR-only file lists their holders."
    return t.strip()


def needs(r):
    return ", ".join(dict.fromkeys(r["needs"] + r["pay_components"] + r.get("requisition_fields", []))) or "a requisitions export"


def card(r):
    counts = [(k, v) for k, v in r.get("blocking", {}).items() if v]
    pop = r.get("population") or 1
    bars = "".join(f'<div class="score-row"><span style="font-size:13px">{e(k)}</span><div style="height:10px;background:var(--track);'
                   f'border-radius:3px;overflow:hidden"><div style="height:100%;width:{min(v / pop, 1) * 100:.1f}%;background:var(--critical)"></div>'
                   f'</div><span class="muted" style="font-size:13px">{v} of {pop}</span></div>' for k, v in counts)  # noqa: E501
    n_inc = len(r.get("incomplete_profiles", [])) + r.get("incomplete_profiles_unnamed", 0)
    prof = (f'<details><summary>{n_inc} incomplete job profiles</summary><p>{e(profiles_text(r))}</p></details>') if n_inc else ""
    return (f'<article class="card"><header><div><h3>{e(r["id"])}: {e(r["title"])}</h3>'
            f'<p class="sub" style="font-size:13px">{e(r["article"])} · needs {e(needs(r))}</p></div>'
            f'<span class="pill"><span class="dot" style="background:{COLOR[r["status"]]}">{GLYPH[r["status"]]}</span>{LABEL[r["status"]]}</span></header>'
            f'<p style="margin:10px 0 0"><span class="k">Found:</span> {e(blockers_text(r))}</p>{bars}'
            f'<div class="why"><div><b>Why it matters</b>{e(r["why_it_matters"])}</div><div><b>What to do</b>{e(r["fix_hint"])}</div></div>{prof}</article>')


def render_html(res, man=None, fragment=False):
    counts = {s: sum(r["status"] == s for r in res["results"]) for s in LABEL}
    tiles = "".join(f'<div class="tile"><div class="n">{v}</div><div class="l"><span class="dot" style="background:{COLOR[s]}">{GLYPH[s]}</span>{LABEL[s]}</div></div>'
                    for s, v in counts.items())
    tiles += (f'<div class="tile"><div class="n">{res["categories_reportable"]}<span class="muted" style="font-size:18px"> / {res["categories"]}</span></div>'
              '<div class="l">categories with 5+ of each gender</div></div>')
    ins = "".join(f'<div class="insight"><span class="dot" style="background:{COLOR[s]}">{GLYPH[s]}</span><div><span class="k">{e(t)}</span><p>{e(x)}</p></div></div>'
                  for s, t, x in insights(res))
    frozen = (f'<h2>Frozen dataset</h2><div class="panel"><p style="margin:0">Content SHA-256 <code style="word-break:break-all">{e(man["content_sha256"])}</code></p>'
              f'<p class="muted" style="margin:6px 0 0">{man["rows"]} rows · run {e(man["run_date"])} · rules {e(man["rule_version"])}. '
              'Rerunning on the frozen file gives the same hash and the same result.</p></div>') if man else ""
    body = (f'<main><h1>Pay transparency readiness</h1><p class="sub">Reporting year {res["reporting_year"]} · {res["workers"]} workers · '
            f'counts only, no names</p><div class="tiles">{tiles}</div>'
            f'<h2>Key insights</h2><div class="panel">{ins}</div>'
            f'<h2>The path to a report</h2><div class="panel">{ladder(res)}<p class="muted" style="font-size:13px;margin:8px 0 0">'
            'Categories (PE-03) and complete job profiles (JA-01) come first: every gap the directive asks for is cut by category.</p></div>'
            f'<h2>Field coverage</h2><div class="panel">{coverage_bars(res)}<p class="basis">Hatched: the export has no such column.</p></div>'
            f'<h2>Checks</h2><div class="cards">{"".join(card(r) for r in res["results"])}</div>{frozen}'
            f'<p class="basis" style="margin-top:24px">{e(CAPTURE["law"])}</p></main><div id="tip"></div>')
    style = CSS + ".tile{min-width:0}"
    if fragment:
        return f"<style>{style}</style>{body}<script>{JS}</script>"
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Pay transparency readiness</title><style>{style}</style></head><body>{body}<script>{JS}</script></body></html>')


if __name__ == "__main__":
    res = json.loads(pathlib.Path(sys.argv[1]).read_text())
    mp = pathlib.Path(sys.argv[1]).with_name("manifest.json")
    man = json.loads(mp.read_text()) if mp.exists() else None
    mode = sys.argv[2] if len(sys.argv) > 2 else "md"
    sys.stdout.write(render_md(res, man) if mode == "md" else render_html(res, man, fragment=mode == "fragment"))
