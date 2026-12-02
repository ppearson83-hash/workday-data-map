#!/usr/bin/env python3
"""Render control-check results as a markdown report and a self-contained HTML page.

usage: report.py results.json md|html|fragment > out
Insights first; every finding says why it matters and what to do, cites its source rows, and states what the
capture cannot show."""
import html, json, pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "benchmarks"))
import library  # noqa: E402
from report_html import CSS, JS  # noqa: E402  shared look with the people report

ORDER = ["red", "amber", "partial", "policy_needed", "not_answerable", "green"]
LABEL = {"red": "Red", "amber": "Amber", "green": "Green", "partial": "Partial: nothing found in what was captured",
         "policy_needed": "Needs autonomy policy", "not_answerable": "Not answerable from the capture"}
SHORT = {"red": "Red", "amber": "Amber", "green": "Green", "partial": "Partial", "policy_needed": "Needs policy",
         "not_answerable": "Not answerable"}
GLYPH = {"red": "!", "amber": "▲", "green": "✓", "partial": "?", "policy_needed": "§", "not_answerable": "–"}
COLOR = {"red": "var(--critical)", "amber": "var(--warning)", "green": "var(--good)", "partial": "var(--accent)",
         "policy_needed": "var(--accent-2)", "not_answerable": "var(--na)"}
e = html.escape


def ordered(rs):
    return sorted(rs, key=lambda r: (ORDER.index(r["status"]), r["id"]))


def found(r):
    if r["status"] == "not_answerable":
        return r.get("note") or "Cannot be answered from this capture."
    base = f"{r['metric']} {r.get('unit') or ''}".strip()
    if r.get("population") is not None:
        base += f" (out of {r['population']} {r.get('population_unit') or ''})".rstrip()
    if r["status"] == "policy_needed":
        allc = sum(str(d.get("effect", "")).startswith("every") for d in r.get("detail", []))
        extra = f" In {allc} definitions every approval step has a condition, so items that meet none skip approval." if allc else ""
        return base + "." + extra + " Listed for the autonomy policy, not as findings."
    return base + "."


def example(r):
    return ("For example: " + "; ".join(r["examples"]) + ".") if r.get("examples") else ""


def render_md(res):
    rs = res["results"]
    out = ["# Finance controls assessment", "",
           "Rows read: " + ", ".join(f"{k} {v:,}" for k, v in res["rows_read"].items()) + ".", ""]
    for lim in res.get("capture_limits", []):
        out.append(f"Capture limit: {lim['truncated_rows']} domain rows say 'More (n)' groups were not shown "
                   f"({lim['domains_with_truncated_groups']} domains), so group lists there are incomplete.")
    out += ["", "## Key insights", ""]
    for r in [x for x in ordered(rs) if x["status"] in ("red", "amber", "policy_needed")]:
        out.append(f"- **{r['title']}**: {found(r)} {example(r)} {r['why_it_matters']} *Next step:* {r['fix_hint']}")
    for r in ordered(rs):
        out += ["", f"## {SHORT[r['status']]}: {r['title']} ({r['id']}, catalogue {r['catalogue_ref']})", "",
                f"**Question:** {r['question']}", "", f"**Found:** {found(r)}", "",
                f"**Why it matters:** {r['why_it_matters']}", "", f"**What to do:** {r['fix_hint']}", "",
                f"**What the capture cannot show ({r['coverage']['level']}):**"]
        out += [f"- {x}" for x in r["coverage"]["limits"]]
        out.append(f"\n*Basis ({r['basis']['type']}):* {r['basis']['source']} {library.basis_line(r)}".rstrip())
        for name, rows in (("Evidence", r.get("evidence")), ("Context", r.get("detail"))):
            if rows:
                keys = list(rows[0])
                out += ["", f"**{name}** ({len(rows)} rows)", "", "| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
                out += ["| " + " | ".join(str(x.get(k, "")).replace("|", "/")[:160] for k in keys) + " |" for x in rows]
    return "\n".join(out) + "\n"


def dot(s):
    fg = "#191919" if s == "amber" else "#fff"
    return f'<span class="dot" style="background:{COLOR[s]};color:{fg}" aria-hidden="true">{GLYPH[s]}</span>'


def table(rows, title):
    if not rows:
        return ""
    keys = list(rows[0])
    head = "".join(f"<th>{e(k.replace('_', ' '))}</th>" for k in keys)
    body = "".join("<tr>" + "".join(f"<td>{e(str(x.get(k, '')))}</td>" for k in keys) + "</tr>" for x in rows)
    return (f'<details><summary>{e(title)} ({len(rows)} row{"s" if len(rows) != 1 else ""})</summary>'
            f'<div style="overflow-x:auto"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div></details>')


def hbars(rows, caption, ref=None):
    """Horizontal bars: long labels stay readable at any width."""
    top = max([v for _, v in rows] + [ref or 0]) or 1
    out = [f'<p class="muted" style="margin:12px 0 0">{e(caption)}</p><div class="hb" role="img" aria-label="{e(caption)}">']
    for label, v in rows:
        out.append(f'<span>{e(label)}</span><span class="row"><span class="bar hit" style="width:{70 * v / top:.1f}%" '
                   f'data-tip="{e(label)}: {v}"></span><span class="v">{v}</span></span>')
    return "".join(out) + "</div>"


def chart(r):
    if r["id"] == "CTL-SEC-03" and r["evidence"]:
        return hbars([(x["bp_name"], int(x["initiating_groups"])) for x in r["evidence"][:6]],
                     f"Groups that can start each process (top 6); the threshold is more than {r.get('threshold', '')}".rstrip())
    if r["id"] == "CTL-SEC-05" and r["detail"]:
        return hbars([(x["group_name"], int(x["domain_rows"])) for x in r["detail"][:6]],
                     "How far each admin group reaches: domain permission rows")
    if r["id"] == "CTL-BP-04b" and r["evidence"]:
        from collections import Counter
        c = Counter(x["group_name"] for x in r["evidence"])
        return hbars(c.most_common(6), "Money processes each group can both start and approve")
    return ""


def card(r):
    lim = "".join(f"<li>{e(x)}</li>" for x in r["coverage"]["limits"])
    return (f'<article class="card" id="{e(r["id"])}"><header><div><h3>{e(r["title"])}</h3>'
            f'<p class="sub">{e(found(r))}</p></div><span class="pill">{dot(r["status"])}{SHORT[r["status"]]}</span></header>'
            f'{chart(r)}<div class="why"><div><b>Why it matters</b>{e(r["why_it_matters"])}</div>'
            f'<div><b>What to do</b>{e(r["fix_hint"])}</div></div>'
            f'<div class="limits"><b>What the capture cannot show</b><ul>{lim}</ul></div>'
            f'<p class="basis">{e(r["id"])} · catalogue {e(r["catalogue_ref"])} · basis ({e(r["basis"]["type"])}): {e(r["basis"]["source"])} {e(library.basis_line(r))}</p>'
            f'{table(r.get("evidence"), "Evidence with source rows")}{table(r.get("detail"), "Context")}</article>')


def render_html(res, fragment=False):
    rs = res["results"]
    count = {s: sum(r["status"] == s for r in rs) for s in ORDER}
    css = CSS + (".limits{margin-top:12px;font-size:13px;background:var(--bg);border-radius:8px;padding:10px 12px}"
                 ".limits b{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--ink-2)}"
                 ".limits ul{margin:4px 0 0;padding-left:18px}.tiles{grid-template-columns:repeat(auto-fit,minmax(150px,1fr))}"
                 ".hb{display:grid;grid-template-columns:minmax(0,190px) 1fr;gap:6px 12px;align-items:center;margin-top:10px;font-size:13px}"
                 ".hb .bar{height:14px;border-radius:0 4px 4px 0;background:var(--accent);min-width:2px}"
                 ".hb .row{display:flex;align-items:center;gap:8px}.hb .v{font-variant-numeric:tabular-nums;font-weight:600}")
    head = (f'<title>Finance controls assessment</title><meta name="claude:viewport-fit-sides" content="cover"><style>{css}</style>'
            if fragment else f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>Finance controls assessment</title><style>{css}</style></head><body>')
    total = sum(res["rows_read"].values())
    o = [head, '<main><h1>Finance controls assessment</h1>',
         f'<p class="sub">Security and business process controls, checked over a read-only capture of {total:,} '
         f'configuration rows. Every finding cites the rows it came from.</p><div class="tiles">']
    for s in ORDER:
        if count[s]:
            o.append(f'<div class="tile"><div class="n">{count[s]}</div><div class="l">{dot(s)}{SHORT[s]}</div></div>')
    o.append('</div><h2>Key insights</h2><div class="panel">')
    for r in [x for x in ordered(rs) if x["status"] in ("red", "amber", "policy_needed")]:
        o.append(f'<div class="insight">{dot(r["status"])}<div><span class="k">{e(r["title"])}: {e(found(r))}</span>'
                 f'{("<p class=muted>" + e(example(r)) + "</p>") if r.get("examples") else ""}'
                 f'<p>{e(r["why_it_matters"])}</p><p><span class="k">Next step:</span> {e(r["fix_hint"])} '
                 f'<a href="#{e(r["id"])}" style="color:var(--accent)">Evidence</a></p></div></div>')
    o.append('</div><h2>What this capture can and cannot tell you</h2><div class="panel"><p style="margin:0">Rows read: '
             + ", ".join(f"{e(k)} <b>{v:,}</b>" for k, v in res["rows_read"].items()) + ".</p>")
    for lim in res.get("capture_limits", []):
        o.append(f'<p class="muted">{lim["truncated_rows"]} domain rows end in "More (n)": the group lists on '
                 f'{lim["domains_with_truncated_groups"]} domains are incomplete, so a missing group there proves nothing.</p>')
    o.append('<p class="muted" style="margin-bottom:0">Partial and not-answerable checks are never marked green. '
             'Groups are not people: no member counts or user assignments were captured.</p></div>')
    o.append('<h2>Checks</h2><div class="cards">' + "".join(card(r) for r in ordered(rs)) + "</div>")
    o.append(f'</main><div id="tip" role="tooltip"></div><script>{JS}</script>' + ("" if fragment else "</body></html>"))
    return "".join(o)


if __name__ == "__main__":
    res = json.load(open(sys.argv[1]))
    mode = sys.argv[2] if len(sys.argv) > 2 else "md"
    sys.stdout.write(render_md(res) if mode == "md" else render_html(res, fragment=mode == "fragment"))
