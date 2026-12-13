#!/usr/bin/env python3
"""Trend view and board one-pager for the Tenant Health Score (TH-013). Private: tenant data, never published (SEC-003).

usage: python3 health/onepager.py <store> [--run RUN_ID]     writes <store>/onepager/<run id>.html

- **Scores table.** `scores_table(store)` is the one place the chart and the one-pager read scores from: one row per
  run (run id, extract time, score, band, uncapped, cap, coverage, pillar scores, catalogue and scoring version),
  oldest first. Today it reads the scored snapshots `capture.py score` and `extract.py score` write to
  <store>/snapshots/<run id>.json; when the hash-chained ledger (TH-011, health/ledger.py) lands, only this function
  changes to read its scores table. A run whose catalogue or scoring version differs from the newest run is marked
  restated (SCORE.md: it is not comparable until restated).
- **Trend chart.** `trend_svg(rows)` draws the overall score and the three pillar scores on the 300-850 scale with
  the bands shaded. A restated run gets a diamond and a run under 60% coverage gets a hollow ring on the baseline
  with a "<60%" label (a run under the minimum coverage is not scored), so neither can be read as a fall in health.
- **One-pager.** `model(...)` builds a layout-neutral page model (title, tiles, chart, sections, statement);
  `render(model)` prints it on one A4 page. The board pack (ASM-010, assessment/boardpack/pack.py) can build its own
  model in the same shape and call `render`. The model holds catalogue titles, scores, counts and the reasons a check
  was not tested: never a result row, an evidence hash, a worker id or any person-level data.
Stdlib only.
"""
import argparse, glob, html, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "backlog", "health"))
sys.path.insert(0, HERE)

PILLARS = ("config", "data", "integration")
PILLAR_LABEL = {"config": "Configuration", "data": "Data", "integration": "Integration"}
LIST_MAX = 6  # rows per list on the page; the rest is counted, so the page stays one A4 sheet
FRAMEWORK_MAX = 8
STATEMENT = "This score is a diagnostic of the checks that ran. It is not an audit opinion."


def _config():
    with open(os.path.join(HERE, "scoring.json"), encoding="utf-8") as f:
        return json.load(f)


def _catalogue():
    with open(os.path.join(ROOT, "backlog", "health", "checks.json"), encoding="utf-8") as f:
        return {c["id"]: c for c in json.load(f)["checks"]}


# ---------------------------------------------------------------- the scores table
def _row(doc):
    s = doc["score"]
    return {"run_id": s.get("run_id") or doc["snapshot"]["run_id"], "extracted_at": s.get("extracted_at") or doc["snapshot"].get("extracted_at"),
            "score": s["score"], "band": s["band"], "uncapped": s["uncapped"], "cap": s["cap"], "coverage": s["coverage"],
            "pillars": {p: (s["pillars"].get(p) or {}).get("score") for p in PILLARS},
            "catalogue_version": s["catalogue_version"], "scoring_version": s["scoring_version"]}


def snapshot_docs(store):
    """{run id: scored snapshot document} from <store>/snapshots."""
    out = {}
    for p in sorted(glob.glob(os.path.join(store, "snapshots", "*.json"))):
        with open(p, encoding="utf-8") as f:
            doc = json.load(f)
        if isinstance(doc, dict) and isinstance(doc.get("score"), dict) and isinstance(doc.get("snapshot"), dict):
            out[doc["snapshot"]["run_id"]] = doc
    return out


def scores_table(store, docs=None):
    """One row per run, oldest first, with `restated` against the newest run's catalogue and scoring version."""
    rows = [_row(d) for d in (docs if docs is not None else snapshot_docs(store)).values()]
    rows.sort(key=lambda r: (r["extracted_at"] or "", r["run_id"]))
    if rows:
        cv, sv = rows[-1]["catalogue_version"], rows[-1]["scoring_version"]
        for r in rows:
            r["restated"] = r["catalogue_version"] != cv or r["scoring_version"] != sv
    return rows


# ---------------------------------------------------------------- the trend chart
def trend_svg(rows, width=680, height=210, min_coverage=None):
    """SVG of the overall and pillar scores over time, from scores_table rows only."""
    cfg = _config()
    lo, hi = cfg["scale"]["floor"], cfg["scale"]["ceil"]
    min_cov = cfg["min_coverage"] if min_coverage is None else min_coverage
    m = {"l": 34, "r": 84, "t": 10, "b": 24}
    pw, ph = width - m["l"] - m["r"], height - m["t"] - m["b"]
    n = len(rows)
    X = lambda i: m["l"] + (pw / 2 if n == 1 else 8 + i * (pw - 16) / (n - 1))
    Y = lambda v: m["t"] + ph * (1 - (v - lo) / (hi - lo))
    e = html.escape
    out = [f'<svg class="op-chart" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" '
           f'aria-label="{e(_chart_label(rows))}">']
    bands = sorted(cfg["bands"], key=lambda b: b["min"])
    for k, b in enumerate(bands):
        top = bands[k + 1]["min"] if k + 1 < len(bands) else hi
        out.append(f'<rect class="op-band op-band{k}" x="{m["l"]}" y="{Y(top):.1f}" width="{pw}" height="{Y(b["min"]) - Y(top):.1f}"/>')
        out.append(f'<text class="op-axis" x="{m["l"] + pw + 6}" y="{(Y(top) + Y(b["min"])) / 2 + 3:.1f}">{e(b["name"])}</text>')
    for v in [lo] + [b["min"] for b in bands if b["min"] > lo] + [hi]:
        out.append(f'<text class="op-axis" x="{m["l"] - 4}" y="{Y(v) + 3:.1f}" text-anchor="end">{v}</text>')
    series = [("score", "Overall", "op-s0")] + [(p, PILLAR_LABEL[p], f"op-s{k + 1}") for k, p in enumerate(PILLARS)]
    for key, _, cls in reversed(series):
        val = (lambda r, key=key: r["score"] if key == "score" else r["pillars"].get(key))
        d, pen = "", False
        for i, r in enumerate(rows):
            v = val(r)
            if v is None:
                pen = False
                continue
            d += f'{" L " if pen else " M "}{X(i):.1f} {Y(v):.1f}'
            pen = True
        if d:
            out.append(f'<path class="op-line {cls}" d="{d.strip()}"/>')
    for i, r in enumerate(rows):
        x = X(i)
        low = r["coverage"] is None or r["coverage"] < min_cov
        if r["score"] is None or low:
            out.append(f'<circle class="op-low" cx="{x:.1f}" cy="{Y(lo):.1f}" r="5"><title>Coverage {_pct(r["coverage"])}, under {_pct(min_cov)}: not scored</title></circle>')
            out.append(f'<text class="op-axis op-lowtext" x="{x:.1f}" y="{Y(lo) - 8:.1f}" text-anchor="middle">&lt;{round(100 * min_cov)}%</text>')
        if r["score"] is not None:
            y = Y(r["score"])
            if r.get("restated"):
                out.append(f'<rect class="op-restated" x="{x - 5:.1f}" y="{y - 5:.1f}" width="10" height="10" transform="rotate(45 {x:.1f} {y:.1f})">'
                           f'<title>Restated: taken under catalogue {e(str(r["catalogue_version"]))}, scoring {e(str(r["scoring_version"]))}</title></rect>')
            else:
                out.append(f'<circle class="op-dot" cx="{x:.1f}" cy="{y:.1f}" r="3.5"/>')
        if n <= 8 or i in (0, n - 1) or i % max(1, n // 6) == 0:
            out.append(f'<text class="op-axis" x="{x:.1f}" y="{height - 6}" text-anchor="middle">{e(str(r["extracted_at"] or r["run_id"])[:10])}</text>')
    out.append("</svg>")
    return "".join(out)


def _chart_label(rows):
    if not rows:
        return "No scored runs yet."
    last = rows[-1]
    return (f"Score over {len(rows)} runs. Latest: " + ("not scored" if last["score"] is None else f'{last["score"]}, {last["band"]}')
            + f', coverage {_pct(last["coverage"])}.')


# ---------------------------------------------------------------- the one-pager
def _pct(x):
    return "n/a" if x is None else f"{round(100 * x)}%"


def _more(items, n=LIST_MAX):
    return items[:n] + ([f"and {len(items) - n} more"] if len(items) > n else [])


def model(doc, rows, catalogue=None):
    """The one-pager for one scored snapshot document and the scores table it belongs to."""
    cat = catalogue or _catalogue()
    s, snap = doc["score"], doc["snapshot"]
    run = snap["run_id"]
    row = next(r for r in rows if r["run_id"] == run)
    i = rows.index(row)
    prev = rows[i - 1] if i else None
    top = _config()["caps"]["severity"]
    title = lambda cid: cat[cid]["title"] if cid in cat else cid
    delta = None
    if prev is None:
        movement = "first run in the table"
    elif prev.get("restated") or row.get("restated"):
        movement = "not comparable: the previous run used another catalogue or scoring version"
    elif prev["score"] is None or row["score"] is None:
        movement = "not comparable: one of the two runs was not scored"
    else:
        delta = row["score"] - prev["score"]
        movement = f'since {str(prev["extracted_at"] or prev["run_id"])[:10]} ({prev["score"]})'
    results = snap.get("results", {})
    open5 = sorted(cid for cid, c in cat.items() if c["severity"] == top and (results.get(cid) or {}).get("status") in ("red", "amber"))
    untested5 = [x for x in s["not_tested"] if x["severity"] == top]
    tiles = [{"label": "Score", "value": "Not scored" if row["score"] is None else str(row["score"]), "note": row["band"]},
             {"label": "Cap", "value": "none" if row["cap"] is None else str(row["cap"]),
              "note": f'uncapped {row["uncapped"]}' if row["uncapped"] is not None else ""},
             {"label": "Movement", "value": "n/a" if delta is None else f'{"+" if delta > 0 else ""}{delta}', "note": movement},
             {"label": "Coverage", "value": _pct(row["coverage"]), "note": "a run under 60% is not scored"}]
    sections = [
        {"heading": "What costs the most points", "kind": "list",
         "items": [f'{title(c)} ({abs(s["contributions"].get(c, 0)):g} points)' for c in s["reason_codes"][:4]] or ["Nothing: every check that ran passed"]},
        {"heading": f"Open severity-{top} findings", "kind": "list", "items": _more([title(c) for c in open5]) or ["None"]},
        {"heading": f"Severity-{top} checks not tested", "kind": "list",
         "items": _more([f'{title(x["check"])}: {_reason(x["reason"])}' for x in untested5]) or ["None"]},
        {"heading": "Coverage by framework", "kind": "table",
         "columns": ["Framework", "Checks", "Tested", "Passed", "Amber", "Failed", "Not tested"],
         "rows": [[f["framework"], f["checks"], f["tested"], f["passed"], f["amber"], f["failed"], f["not_tested"]]
                  for f in s["frameworks"][:FRAMEWORK_MAX]]},
    ]
    return {"title": "Tenant Health Score", "eyebrow": "Board summary · private",
            "meta": f'Run {run} · as of {snap.get("as_of") or "n/a"} · catalogue {s["catalogue_version"]} · scoring {s["scoring_version"]}',
            "tiles": tiles, "chart": trend_svg(rows), "sections": sections,
            "statement": s.get("disclaimer") or STATEMENT, "numbers": dict(row, delta=delta)}


def _reason(text):
    """The short reason a check was not tested: its first clause, without capture provenance."""
    t = re.split(r"\s*\(", str(text), maxsplit=1)[0]
    return t[:90]


CSS = """
@page{size:A4;margin:12mm}
*{box-sizing:border-box}
body{margin:0;font:11px/1.35 var(--font-sans);color:var(--ink);background:var(--surface)}
.op{width:186mm;margin:0 auto}
.op-eyebrow{font-size:9px;letter-spacing:var(--tracking-caps);text-transform:uppercase;color:var(--ink-3);margin:0}
.op h1{font-size:20px;margin:2px 0}
.op-meta{color:var(--ink-2);margin:0 0 8px}
.op-tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-bottom:6px}
.op-tile{border:1px solid var(--line);border-radius:var(--radius-sm);padding:6px}
.op-tile b{display:block;font-size:18px}
.op-tile span{color:var(--ink-2);font-size:10px}
.op-chart{width:100%;height:auto;display:block}
.op-band{opacity:.18}.op-band0{fill:var(--critical)}.op-band1{fill:var(--serious)}.op-band2{fill:var(--warning)}.op-band3{fill:var(--good)}.op-band4{fill:var(--info)}
.op-axis{font-size:9px;fill:var(--ink-3)}
.op-line{fill:none;stroke-width:1.5}.op-s0{stroke:var(--ink);stroke-width:2.5}.op-s1{stroke:var(--series-1)}.op-s2{stroke:var(--series-2)}.op-s3{stroke:var(--series-3)}
.op-dot{fill:var(--ink)}.op-restated{fill:var(--surface);stroke:var(--accent);stroke-width:2}
.op-low{fill:none;stroke:var(--critical);stroke-width:2}.op-lowtext{fill:var(--critical-ink)}
.op-key{display:flex;gap:10px;flex-wrap:wrap;color:var(--ink-2);font-size:9px;margin:2px 0 6px;padding:0;list-style:none}
.op-grid{display:grid;grid-template-columns:1fr 1fr;gap:4px 14px}
.op h2{font-size:12px;margin:6px 0 2px}
.op ul{margin:0;padding-left:14px}
.op table{border-collapse:collapse;width:100%;font-size:10px}
.op th,.op td{border-bottom:1px solid var(--line);padding:2px 4px;text-align:left}
.op td.n,.op th.n{text-align:right}
.op-wide{grid-column:1 / -1}
.op-statement{margin-top:8px;padding-top:6px;border-top:1px solid var(--line-strong);font-weight:600}
"""
KEY = ('<ul class="op-key"><li>Black: overall score</li><li>Blue: configuration</li><li>Orange: data</li><li>Green: integration</li>'
       '<li>Diamond: restated run</li><li>Red ring: coverage under 60%, not scored</li><li>Shading: bands</li></ul>')


def _tokens():
    with open(os.path.join(ROOT, "design", "dist", "tokens.css"), encoding="utf-8") as f:
        return f.read()


def render(m):
    """One A4 page from a model. Every value is escaped; only the chart is pre-built SVG."""
    e = lambda v: html.escape(str(v))
    tiles = "".join(f'<div class="op-tile"><span>{e(t["label"])}</span><b>{e(t["value"])}</b><span>{e(t["note"])}</span></div>' for t in m["tiles"])
    secs = []
    for s in m["sections"]:
        if s["kind"] == "list":
            body = "<ul>" + "".join(f"<li>{e(x)}</li>" for x in s["items"]) + "</ul>"
            secs.append(f'<section><h2>{e(s["heading"])}</h2>{body}</section>')
        else:
            num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
            n_cls = ' class="n"'
            head = "".join(f'<th{n_cls if k else ""}>{e(c)}</th>' for k, c in enumerate(s["columns"]))
            rows = "".join("<tr>" + "".join(f'<td{n_cls if num(v) else ""}>{e(v)}</td>' for v in r) + "</tr>" for r in s["rows"])
            secs.append(f'<section class="op-wide"><h2>{e(s["heading"])}</h2><table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></section>')
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(m["title"])}</title>'
            f'<style>{_tokens()}{CSS}</style></head><body><main class="op">'
            f'<p class="op-eyebrow">{e(m["eyebrow"])}</p><h1>{e(m["title"])}</h1><p class="op-meta">{e(m["meta"])}</p>'
            f'<div class="op-tiles">{tiles}</div>{m["chart"]}{KEY}<div class="op-grid">{"".join(secs)}</div>'
            f'<p class="op-statement">{e(m["statement"])}</p></main></body></html>\n')


def write(store, run=None):
    """Write <store>/onepager/<run>.html for one run (default: the newest). Refuses a folder in a repository."""
    import snapshot
    docs = snapshot_docs(store)
    if not docs:
        raise SystemExit("no scored snapshots in <store>/snapshots: run health/capture.py score first")
    rows = scores_table(store, docs)
    run = run or rows[-1]["run_id"]
    if run not in docs:
        raise SystemExit(f"no snapshot {run!r} in the store")
    out = os.path.join(os.path.abspath(store), "onepager")
    if snapshot.in_a_repository(out):
        raise ValueError("the one-pager is tenant data: write it to the private store, not into a repository")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}", run):
        raise ValueError("run id must be letters, digits, dot, dash or underscore")
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, run + ".html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render(model(docs[run], rows)))
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description="Tenant Health trend and board one-pager (TH-013)")
    ap.add_argument("store")
    ap.add_argument("--run")
    a = ap.parse_args(argv)
    print(write(a.store, a.run))


if __name__ == "__main__":
    main()
