#!/usr/bin/env python3
"""Render engine results (JSON) as one self-contained HTML page: insights first, then a visual card per check.

usage: report_html.py results.json > report.html
The full page carries the shared site header and footer (design/chrome.py, AI-036); fragment=True leaves them to the host.
No external assets; inline SVG charts; light and dark themes; hover tooltips; every chart has its numbers in text.
The page shows only what the engine returned, so the engine's privacy rules carry over unchanged."""
import html, json, sys
import pathlib
_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from design.chrome import SITE, chrome_css, site_footer, site_header  # noqa: E402  (AI-036: the shared header and footer)
CHROME_CSS = chrome_css()  # tokens and header/footer rules only, scoped to .ds
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "benchmarks"))
import library  # noqa: E402
from report import PACKS, RANK, fmt, headline, is_share, metric, ordered, finding, fairness, annotated_list, top_findings, interview_lines

LABEL = {"red": "Red", "amber": "Amber", "green": "Green", "not_assessable": "Not assessable"}
GLYPH = {"red": "!", "amber": "▲", "green": "✓", "not_assessable": "–"}
e = html.escape

CSS = """
:root{color-scheme:light;--bg:#f6f6f4;--surface:#ffffff;--ink:#191919;--ink-2:#666666;--rule:#e4e4e0;--track:#efefef;
--good:#0aac23;--warning:#fbb315;--critical:#dc3c3d;--na:#9c9c9c;--accent:#257de0;--accent-2:#f47230}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#111111;--surface:#191919;--ink:#efefef;
--ink-2:#9c9c9c;--rule:#2c2c2c;--track:#383838;--accent:#338ced;--accent-2:#e76624;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#111111;--surface:#191919;--ink:#efefef;--ink-2:#9c9c9c;--rule:#2c2c2c;--track:#383838;
--accent:#338ced;--accent-2:#e76624;color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1040px;margin:0 auto;padding-block:32px 64px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}
h1{font-size:28px;margin:0 0 4px;letter-spacing:-.01em}h2{font-size:20px;margin:40px 0 12px}
h3{font-size:16px;margin:0}.sub{color:var(--ink-2);margin:0}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:24px 0}
.tile{background:var(--surface);border:1px solid var(--rule);border-radius:12px;padding:14px 16px}
.tile .n{font-size:34px;font-weight:650;line-height:1.1}.tile .l{color:var(--ink-2);font-size:13px;display:flex;gap:6px;align-items:center}
.dot{display:inline-grid;place-items:center;width:18px;height:18px;border-radius:50%;color:#fff;font-size:11px;font-weight:700;flex:none}
.dot.red{background:var(--critical)}.dot.amber{background:var(--warning);color:#191919}.dot.green{background:var(--good)}.dot.not_assessable{background:var(--na)}
.panel{background:var(--surface);border:1px solid var(--rule);border-radius:12px;padding:20px}
.insight{display:grid;grid-template-columns:auto 1fr;gap:12px;padding:16px 0;border-top:1px solid var(--rule)}
.insight:first-child{border-top:0;padding-top:0}.insight p{margin:4px 0 0}
.k{font-weight:600}.muted{color:var(--ink-2)}
.score-row{display:grid;grid-template-columns:150px 1fr 70px;gap:12px;align-items:center;margin:8px 0}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:13px;color:var(--ink-2);margin-top:12px}
.legend span{display:flex;gap:6px;align-items:center}.sw{width:10px;height:10px;border-radius:2px;display:inline-block}
.cards{display:grid;gap:12px}.card{background:var(--surface);border:1px solid var(--rule);border-radius:12px;padding:18px 20px}
.card header{display:flex;gap:10px;align-items:flex-start;justify-content:space-between}
.pill{font-size:12px;font-weight:600;padding:2px 8px;border-radius:999px;border:1px solid var(--rule);white-space:nowrap;display:flex;gap:6px;align-items:center}
.why{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:12px}.why div{font-size:14px}
.why b{display:block;font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--ink-2);margin-bottom:2px}
.basis{font-size:12px;color:var(--ink-2);margin-top:10px}
svg text{fill:var(--ink-2);font-size:11px}svg .val{fill:var(--ink);font-weight:600;font-size:12px;paint-order:stroke;stroke:var(--surface);stroke-width:4px;stroke-linejoin:round}
.fair{margin:10px 0 0;padding-left:18px;font-size:14px;color:var(--ink-2)}.fair li{margin:3px 0}
details{margin-top:10px}summary{cursor:pointer;color:var(--accent);font-size:13px}
table{border-collapse:collapse;width:100%;font-size:13px;margin-top:8px}th,td{text-align:left;padding:4px 8px;border-bottom:1px solid var(--rule)}
th{color:var(--ink-2);font-weight:600}td.num{text-align:right;font-variant-numeric:tabular-nums}
#tip{position:fixed;pointer-events:none;background:var(--ink);color:var(--surface);font-size:12px;padding:6px 8px;border-radius:6px;opacity:0;transition:opacity .1s;max-width:260px;z-index:9}
.hit{cursor:default}
@media (max-width:640px){.tiles{grid-template-columns:repeat(2,1fr)}.why{grid-template-columns:1fr}.score-row{grid-template-columns:100px 1fr 50px}}
"""

JS = """
const tip=document.getElementById('tip');
document.addEventListener('pointermove',ev=>{const t=ev.target.closest('[data-tip]');
if(!t){tip.style.opacity=0;return}tip.textContent=t.dataset.tip;tip.style.opacity=1;
const x=Math.min(ev.clientX+12,innerWidth-tip.offsetWidth-8);tip.style.left=x+'px';tip.style.top=(ev.clientY+14)+'px'});
"""

COLOR = {"red": "var(--critical)", "amber": "var(--warning)", "green": "var(--good)", "not_assessable": "var(--na)"}


def dot(s):
    return f'<span class="dot {s}" aria-hidden="true">{GLYPH[s]}</span>'


def gauge(r, w=640):
    """Bullet gauge: where the metric sits against the green and amber thresholds."""
    m, g, a = r["metric"], r["green_max"], r["amber_max"]
    if m is None:
        return ""
    share = is_share(r)
    top = max(a * 2 if a else 1, m * 1.15, g + 1 if not share else 0.0) or 1
    if share:
        top = min(max(top, a * 1.5), 1.0) if m <= 1 else top
    x = lambda v: 8 + (w - 16) * min(v, top) / top
    lab = lambda v: fmt(v, share)
    zones = [(0, g, "var(--good)", f"Green: up to {lab(g)}"), (g, a, "var(--warning)", f"Amber: up to {lab(a)}"),
             (a, top, "var(--critical)", f"Red: above {lab(a)}")]
    parts = [f'<svg viewBox="0 0 {w} 64" width="100%" role="img" aria-label="{e(r["title"])}: {e(metric(r))}">']
    for lo, hi, col, tipt in zones:
        if hi > lo:
            parts.append(f'<rect class="hit" x="{x(lo):.1f}" y="22" width="{max(x(hi) - x(lo) - 2, 1):.1f}" height="10" rx="2" '
                         f'fill="{col}" opacity=".28" data-tip="{e(tipt)}"/>')
    mx = x(m)
    parts.append(f'<rect x="8" y="24" width="{max(mx - 8, 0):.1f}" height="6" rx="3" fill="{COLOR[r["status"]]}"/>')
    parts.append(f'<circle class="hit" cx="{mx:.1f}" cy="27" r="7" fill="{COLOR[r["status"]]}" stroke="var(--surface)" '
                 f'stroke-width="2" data-tip="{e(r["title"])}: {e(metric(r))}"/>')
    anchor = "end" if mx > w * 0.8 else "start"
    parts.append(f'<text class="val" x="{mx + (-10 if anchor == "end" else 10):.1f}" y="14" text-anchor="{anchor}">{e(metric(r))}</text>')
    for v in sorted({g, a} - {0}):
        parts.append(f'<text x="{x(v):.1f}" y="50" text-anchor="middle">{e(lab(v))}</text>')
    parts.append(f'<text x="8" y="50">0</text></svg>')
    return "".join(parts)


def bars(rows, label, value, pct=False, ref=None, w=640, title=""):
    """Small vertical bar chart for one detail table (e.g. women by pay quartile, people by layer)."""
    if not rows:
        return ""
    vals = [r[value] or 0 for r in rows]
    top = max(vals + ([ref] if ref else [])) * 1.15 or 1
    n, h, pad = len(rows), 150, 28
    bw = (w - 16) / n
    parts = [f'<svg viewBox="0 0 {w} {h + 40}" width="100%" role="img" aria-label="{e(title)}">',
             f'<line x1="8" x2="{w - 8}" y1="{h}" y2="{h}" stroke="var(--rule)"/>']
    if ref is not None:
        ry = h - (h - pad) * ref / top
        parts.append(f'<line x1="8" x2="{w - 8}" y1="{ry:.1f}" y2="{ry:.1f}" stroke="var(--ink-2)" stroke-dasharray="4 4"/>')
    for i, r in enumerate(rows):
        v = r[value] or 0
        bh = (h - pad) * v / top
        bx = 8 + i * bw + bw * 0.2
        t = f"{r[label]}: {fmt(v, pct)}"
        parts.append(f'<rect class="hit" x="{bx:.1f}" y="{h - bh:.1f}" width="{bw * 0.6:.1f}" height="{bh:.1f}" rx="4" '
                     f'fill="var(--accent)" data-tip="{e(t)}"/>')
        parts.append(f'<text class="val" x="{bx + bw * 0.3:.1f}" y="{h - bh - 6:.1f}" text-anchor="middle">{e(fmt(v, pct))}</text>')
        parts.append(f'<text x="{bx + bw * 0.3:.1f}" y="{h + 16}" text-anchor="middle">{e(str(r[label]))}</text>')
    return "".join(parts) + "</svg>"


def extra_chart(r):
    d = r.get("detail") or []
    if r["id"] == "ASM-PE-01":
        q = [{"q": x["measure"].replace("women in ", "").replace(" quartile", ""), "v": x["value"]}
             for x in d if x["measure"].startswith("women in")]
        return ('<p class="muted" style="margin:12px 0 0">Share of women in each pay quartile, lowest to highest. Dashed line: 50% parity.</p>'
                + bars(q, "q", "v", pct=True, ref=0.5, title="Women by pay quartile"))
    if r["id"] == "ASM-ORG-04":
        return ('<p class="muted" style="margin:12px 0 0">People at each layer from the top</p>'
                + bars(d, "layer", "n", title="People by layer"))
    return ""


def table(d):
    if not d:
        return ""
    keys = list(d[0])
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    head = "".join(f"<th>{e(k.replace('_', ' '))}</th>" for k in keys)
    body = "".join("<tr>" + "".join(f'<td class="{"num" if num(x.get(k)) else ""}">{e(fmt(x.get(k)))}</td>' for k in keys)
                   + "</tr>" for x in d)
    return f"<details><summary>Show the numbers ({len(d)} row{"s" if len(d) != 1 else ""})</summary><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></details>"


def card(r):
    act = r["status"] in ("red", "amber", "not_assessable")
    out = [f'<article class="card" id="{e(r["id"])}"><header><div><h3>{e(r["title"])}</h3>',
           f'<p class="sub">{e(finding(r))}</p></div>',
           f'<span class="pill">{dot(r["status"])}{LABEL[r["status"]]}</span></header>', gauge(r), extra_chart(r)]
    if act:
        out.append(f'<div class="why"><div><b>Why it matters</b>{e(r["why_it_matters"] or "")}</div>'
                   f'<div><b>What to do</b>{e(r["fix_hint"] or "")}</div></div>')
    else:
        out.append(f'<p class="muted" style="font-size:14px;margin:8px 0 0">{e(r["why_it_matters"] or "")}</p>')
    fair = fairness(r) if (act and r["status"] != "not_assessable") or r.get("annotations") else []
    if fair:
        out.append('<ul class="fair">' + "".join(f"<li>{e(t)}</li>" for t in fair) + "</ul>")
    notes = []
    if r.get("suppressed_groups"):
        notes.append(f'{r["suppressed_groups"]} group(s) hidden to protect individuals.')
    if r.get("evidence"):
        notes.append(f'{len(r["evidence"])} people affected; hashed ids are in the restricted results file.')
    notes.insert(0, library.basis_line(r))
    out.append(f'<p class="basis">Threshold basis ({e(r["basis"]["type"])}): {e(r["basis"]["source"])}'
               f'{(" · " + e(" ".join(n for n in notes if n))) if any(notes) else ""}</p>')
    out.append(table(r.get("detail")) + "</article>")
    return "".join(out)


def render(res, fragment=False):
    """fragment=True leaves out doctype/html/head/body for hosts that wrap the page themselves."""
    rs = res["results"]
    count = {s: sum(r["status"] == s for r in rs) for s in RANK}
    act = [r for r in ordered(rs) if r["status"] in ("red", "amber")]
    top = top_findings(res)
    head = (f'<title>People assessment</title><meta name="claude:viewport-fit-sides" content="cover"><style>{CSS}</style>'
            if fragment else
            f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>People assessment</title><style>{CHROME_CSS}</style><style>{CSS}</style></head><body>'
            + '<div class="ds" style="display:contents">' + site_header("check", "People assessment", toggle=False, base=SITE) + '</div>')
    o = [head + '<main>',
         f'<h1>People assessment</h1><p class="sub">As of {e(res["as_of"])} · {res["population"]} workers · {len(rs)} checks '
         f'across org design, job architecture, reward, pay equity and data quality</p><div class="tiles">']
    for s in RANK:
        o.append(f'<div class="tile"><div class="n">{count[s]}</div><div class="l">{dot(s)}{LABEL[s]}</div></div>')
    o.append('</div><h2>Key insights</h2><div class="panel">')
    for r in top:
        o.append(f'<div class="insight">{dot(r["status"])}<div><span class="k">{e(r["title"])}: {e(headline(r))}.</span>'
                 + (f'<p>{e(fairness(r)[0])}</p>' if r.get("beside") else "") + f'<p>{e(r["why_it_matters"])}</p><p><span class="k">Next step:</span> {e(r["fix_hint"])} '
                 f'<a href="#{e(r["id"])}" style="color:var(--accent)">Details</a></p></div></div>')
    iv = [x for x in interview_lines(res) if x]
    if iv:
        o.append(f'<p class="basis">{e(iv[0])}</p><ul class="fair">' + "".join(f"<li>{e(x[2:])}</li>" for x in iv[1:]) + "</ul>")
    o.append('</div><h2>Scorecard by area</h2><div class="panel">')
    most = max(sum(1 for r in rs if r["pack"] == p) for p in PACKS) or 1
    for p, name in PACKS.items():
        c = [r for r in rs if r["pack"] == p]
        if not c:
            continue
        bar = "".join(f'<div class="hit" style="flex:{sum(r["status"] == s for r in c)};background:{COLOR[s]};height:18px;border-radius:4px" '
                      f'data-tip="{e(name)}: {sum(r["status"] == s for r in c)} {LABEL[s].lower()}"></div>'
                      for s in RANK if any(r["status"] == s for r in c))
        o.append(f'<div class="score-row"><span>{e(name)}</span><div style="display:flex;gap:2px;width:{100 * len(c) / most:.1f}%">{bar}</div>'
                 f'<span class="muted" style="font-size:13px">{len(c)} checks</span></div>')
    o.append('<div class="legend">' + "".join(f'<span><i class="sw" style="background:{COLOR[s]}"></i>{LABEL[s]}</span>' for s in RANK)
             + '</div></div>')
    for p, name in PACKS.items():
        sec = [r for r in ordered(rs) if r["pack"] == p]
        if sec:
            o.append(f'<h2>{e(name)}</h2><div class="cards">' + "".join(card(r) for r in sec) + "</div>")
    if res.get("annotated_teams"):
        o.append(f'<h2>Annotated teams</h2><div class="panel"><p>{len(res["annotated_teams"])} team(s) carry an annotation. '
                 'Annotations explain a finding; they never remove a team from a count.</p><ul class="fair">'
                 + "".join(f"<li>{e(t)}</li>" for t in annotated_list(res)) + "</ul></div>")
    o.append(f'<p class="basis" style="margin-top:32px">Groups under 5 people are hidden. No individual pay is shown. '
             f'Thresholds are tagged benchmark, regulation or heuristic; heuristics are defaults to tune.</p>'
             f'</main><div id="tip" role="tooltip"></div><script>{JS}</script>' + ("" if fragment else '<div class="ds" style="display:contents">' + site_footer(base=SITE, local=True) + '</div></body></html>'))
    return "".join(o)


if __name__ == "__main__":
    sys.stdout.write(render(json.load(open(sys.argv[1])), fragment="--fragment" in sys.argv))
