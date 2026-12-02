"""Render the usage model as one self-contained page on the shared design system (design/dist/design.css inlined).

Insight first: proposals with found / why / todo and a value range, then the module heat map, base vs automatic vs
agent work, and API volume with the yearly forecast. Tenant pages are private (SEC-003); the synthetic one is a sample.
"""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from design.chrome import SITE, site_footer, site_header  # noqa: E402  (AI-036: the shared header and footer)
CSS = (ROOT / "design/dist/design.css").read_text()
UI_JS = (ROOT / "design/dist/ui.js").read_text()
e = html.escape
STATE = {"in_use": ("good", "In use"), "falling": ("warning", "Falling"), "idle": ("serious", "On, no activity"),
         "no_processes": ("neutral", "On, nothing to count"), "off": ("neutral", "Switched off")}
BASIS = {"computed": "Computed from the capture", "contract": "From the order form", "third_party": "Third-party figure, check the order form",
         "heuristic": "Assumption, replace with the customer's own", "not_priced": "Not priced",
         "illustrative": "Illustrative order form, not the customer's"}

EXTRA_CSS = """
.use-heat{border-collapse:separate;border-spacing:2px;font-size:var(--fs-xs);min-width:100%}
.use-heat th{font-weight:var(--fw-medium);color:var(--ink-2);text-align:left;white-space:nowrap;padding:.15rem .4rem}
.use-heat thead th{writing-mode:vertical-rl;transform:rotate(180deg);height:3.2rem;padding:.2rem 0;text-align:left;font-family:var(--font-mono)}
.use-heat td{width:1.6rem;min-width:1.6rem;height:1.4rem;border-radius:3px;text-align:center;font-family:var(--font-mono);color:transparent}
.use-heat td:hover,.use-heat td:focus{color:var(--ink);outline:2px solid var(--focus)}
.use-heat td.q0{background:var(--surface-sunken)}
.use-heat td.q1{background:var(--seq-1)}.use-heat td.q2{background:var(--seq-2)}.use-heat td.q3{background:var(--seq-3)}
.use-heat td.q4{background:var(--seq-5)}.use-heat td.q5{background:var(--seq-7)}
.use-heat td.q4:hover,.use-heat td.q5:hover{color:var(--ink-on-fill)}
.use-heat td.off{background:repeating-linear-gradient(45deg,var(--surface-sunken),var(--surface-sunken) 3px,var(--surface) 3px,var(--surface) 6px)}
.use-heat .use-tot{color:var(--ink);text-align:right;width:auto;padding:0 .4rem;font-variant-numeric:tabular-nums}
.use-heat tr[hidden]{display:none}
.use-key{display:flex;gap:.35rem;align-items:center;font-size:var(--fs-xs);color:var(--ink-2);flex-wrap:wrap;margin:.5rem 0}
.use-key i{display:inline-block;width:1rem;height:.8rem;border-radius:2px}
.use-chips{display:flex;flex-wrap:wrap;gap:.4rem;margin:.5rem 0}
.use-chip{font:inherit;font-size:var(--fs-sm);padding:.2rem .6rem;border-radius:999px;border:1px solid var(--line-strong);background:transparent;color:var(--ink-2);cursor:pointer}
.use-chip[aria-pressed=true]{background:var(--accent-soft);color:var(--accent-ink);border-color:var(--accent)}
.use-val{font-size:var(--fs-sm);color:var(--ink-2);margin-top:.35rem}
.use-svg{width:100%;height:auto;max-height:260px;display:block}
.use-svg text{fill:var(--ink-2);font-size:11px;font-family:var(--font-sans)}
.use-small{font-size:var(--fs-sm);color:var(--ink-2)}
"""

HEAT_JS = """
(function(){
  const rows = document.querySelectorAll('#use-heat tbody tr'), on = new Set(['in_use','falling','idle','no_processes','off']);
  document.querySelectorAll('[data-state-chip]').forEach(b => b.addEventListener('click', () => {
    const s = b.dataset.stateChip; on.has(s) ? on.delete(s) : on.add(s); b.setAttribute('aria-pressed', on.has(s));
    rows.forEach(r => r.hidden = !on.has(r.dataset.state));
  }));
})();
"""


def badge(status: str, label: str) -> str:
    return f'<span class="ds-badge ds-badge--{e(status)}">{e(label)}</span>'


def stat(label: str, value, note: str = "") -> str:
    return (f'<div class="ds-stat"><span class="ds-stat__label">{e(label)}</span><span class="ds-stat__value">{e(str(value))}</span>'
            + (f'<span class="ds-stat__note">{e(note)}</span>' if note else "") + "</div>")


def fmt(n) -> str:
    n = float(n or 0)
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if abs(n) >= div:
            return f"{n / div:.1f}{suf}".replace(".0", "")
    return f"{n:,.0f}"


def value_line(v: dict | None) -> str:
    if not v:
        return ""
    basis = BASIS.get(v.get("basis"), v.get("basis", ""))
    if "low" in v:
        rng = f"{fmt(v['low'])}" + (f" to {fmt(v['high'])}" if v["high"] != v["low"] else "")
        inc = "counts in the total" if v.get("in_total") else "left out of the total"
        tag = badge("warning", "Illustrative prices") + " " if v.get("basis") == "illustrative" else ""
        return f'<p class="use-val">{tag}<b>Value:</b> {e(rng)} {e(v.get("unit", ""))}. {e(basis)}; {inc}. <span class="ds-meta">{e(v.get("formula", ""))}</span></p>'
    return f'<p class="use-val"><b>Value:</b> {e(basis)}. {e(v.get("reason", ""))}</p>'


def insight(p: dict) -> str:
    for k in ("found", "why", "todo"):
        if not p.get(k):
            raise ValueError(f"proposal {p.get('id')}: '{k}' is required (design rule: insight first)")
    return (f'<article class="ds-insight ds-insight--{e(p["status"])}"><div class="ds-insight__head">{badge(p["status"], p["status"].title())}'
            f'<span class="ds-insight__id">{e(p["id"])}</span><h3 class="ds-insight__title">{e(p["title"])}</h3></div><div class="ds-insight__body">'
            f'<div class="ds-insight__part ds-insight__part--found"><span class="ds-insight__label">What we found</span><p>{e(p["found"])}</p></div>'
            f'<div class="ds-insight__part ds-insight__part--why"><span class="ds-insight__label">Why it matters</span><p>{e(p["why"])}</p></div>'
            f'<div class="ds-insight__part ds-insight__part--do"><span class="ds-insight__label">What to do</span><p>{e(p["todo"])}</p></div>'
            f'</div>{value_line(p.get("value"))}<p class="ds-meta">Evidence: {e(p.get("evidence", ""))}</p></article>')


def q(v: int) -> str:
    return "q0" if v <= 0 else "q1" if v < 10 else "q2" if v < 50 else "q3" if v < 200 else "q4" if v < 1000 else "q5"


def heat_table(hm: dict) -> str:
    months = hm["months"]
    head = "".join(f'<th scope="col">{e(m)}</th>' for m in months)
    body = []
    for a in hm["areas"]:
        st, label = STATE[a["state"]]
        cells = "".join(f'<td class="{"off" if a["enabled"] is False else q(v)}" tabindex="0" title="{e(a["area"])} {m}: {v}">{v if v else ""}</td>'
                        for m, v in zip(months, a["series"]))
        tip = e(a["description"][:200] + (" Top processes: " + ", ".join(a["top_types"]) if a["top_types"] else ""))
        body.append(f'<tr data-state="{a["state"]}"><th scope="row" title="{tip}">{e(a["area"])}</th><td class="use-tot">{badge(st, label)}</td>'
                    f'{cells}<td class="use-tot">{a["events_12m"]:,}</td></tr>')
    return (f'<div class="ds-table-wrap"><table class="use-heat" id="use-heat"><caption class="ds-sr">Business process events per functional area per month</caption>'
            f'<thead><tr><th scope="col">Functional area</th><th scope="col">State</th>{head}<th scope="col">Last 12 months</th></tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def layers_table(hm: dict) -> str:
    layers = hm.get("layers") or []
    if not layers:
        return '<p class="use-small">No sign-on, report run or Workday Usage Metrics layers in this capture.</p>'
    months = hm["months"]
    head = "".join(f'<th scope="col">{e(m)}</th>' for m in months)
    body = []
    for l in layers:
        cells = "".join(f'<td class="{q(v)}" tabindex="0" title="{e(l["layer"])} {e(m)}: {v:,} {e(l["unit"])}">{v if v else ""}</td>'
                        for m, v in zip(months, l["series"]))
        body.append(f'<tr><th scope="row" title="{e(l["unit"])}">{e(l["layer"])}</th>{cells}<td class="use-tot">{l["total_12m"]:,}</td></tr>')
    sources = "".join(f'<li><b>{e(l["layer"])}</b> ({e(l["unit"])}): {e(l["source"])}. {e(l["retention"])}</li>' for l in layers)
    return (f'<h3>Other layers</h3><div class="ds-table-wrap"><table class="use-heat"><caption class="ds-sr">Other usage layers per month</caption>'
            f'<thead><tr><th scope="col">Layer</th>{head}<th scope="col">Last 12 months</th></tr></thead><tbody>{"".join(body)}</tbody></table></div>'
            f'<ul class="use-small">{sources}</ul>')


def stacked_columns(months: list[str], series: list[tuple[str, str, list[int]]], height: int = 180, label_every: int = 3,
                    aria: str = "Events per month by who started them") -> str:
    n = len(months)
    w = 960
    step = (w - 10) / max(n, 1)
    top = max((sum(s[2][i] for s in series) for i in range(n)), default=0) or 1
    bars, labels = [], []
    for i, m in enumerate(months):
        y = height - 20
        for name, var, vals in series:
            h = vals[i] / top * (height - 30)
            if h > 0:
                bars.append(f'<rect x="{5 + i * step:.1f}" y="{y - h:.1f}" width="{step * 0.72:.1f}" height="{h:.1f}" fill="var({var})"><title>{e(m)} {e(name)}: {vals[i]:,}</title></rect>')
            y -= h
        if i % label_every == 0:
            labels.append(f'<text x="{5 + i * step:.1f}" y="{height - 4}">{e(m)}</text>')
    return f'<svg class="use-svg" viewBox="0 0 {w} {height}" role="img" aria-label="{e(aria)}">{"".join(bars)}{"".join(labels)}</svg>'


def forecast_chart(hist: dict, fc: dict, label: str, height: int = 200) -> str:
    hm = sorted(hist)[-24:]
    pts = [(m, hist[m]) for m in hm] + list(zip(fc["months"], fc["point"]))
    n = len(pts)
    if not n:
        return '<p class="ds-empty">No history.</p>'
    top = max([v for _, v in pts] + fc["high"] + [1])
    w = 960
    X = lambda i: 40 + i * (w - 60) / max(n - 1, 1)
    Y = lambda v: height - 22 - v / top * (height - 34)
    h0 = len(hm)
    band = " ".join(f"{X(h0 + i):.1f},{Y(v):.1f}" for i, v in enumerate(fc["high"])) + " " + " ".join(
        f"{X(h0 + i):.1f},{Y(v):.1f}" for i, v in reversed(list(enumerate(fc["low"]))))
    hist_line = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, (_, v) in enumerate(pts[:h0]))
    fc_line = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, (_, v) in enumerate(pts) if i >= h0 - 1)
    labels = "".join(f'<text x="{X(i) - 14:.1f}" y="{height - 6}">{e(m)}</text>' for i, (m, _) in enumerate(pts) if i % 4 == 0)
    return (f'<svg class="use-svg" viewBox="0 0 {w} {height}" role="img" aria-label="{e(label)}: history and forecast with 80% range">'
            f'<polygon points="{band}" fill="var(--accent-soft)"/><polyline points="{hist_line}" fill="none" stroke="var(--series-1)" stroke-width="2"/>'
            f'<polyline points="{fc_line}" fill="none" stroke="var(--series-2)" stroke-width="2" stroke-dasharray="5 3"/>'
            f'<text x="30" y="12">{e(fmt(top))}</text>{labels}</svg>')


def burn_chart(c: dict, height: int = 220) -> str:
    months, cum = c["months"], c["cumulative"]
    if not months:
        return '<p class="ds-empty">Nothing to plot.</p>'
    pool = c.get("pool") or 0
    top = max(cum["high"] + [pool, 1]) * 1.05
    w, n = 960, len(months)
    X = lambda i: 50 + i * (w - 70) / max(n - 1, 1)
    Y = lambda v: height - 24 - v / top * (height - 36)
    band = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(cum["high"])) + " " + " ".join(
        f"{X(i):.1f},{Y(v):.1f}" for i, v in reversed(list(enumerate(cum["low"]))))
    line = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(cum["point"]))
    pool_line = (f'<line x1="{X(0):.1f}" x2="{X(n - 1):.1f}" y1="{Y(pool):.1f}" y2="{Y(pool):.1f}" stroke="var(--critical)" stroke-dasharray="6 4"/>'
                 f'<text x="{X(0):.1f}" y="{Y(pool) - 4:.1f}">Pool {e(fmt(pool))}</text>') if pool else ""
    labels = "".join(f'<text x="{X(i) - 14:.1f}" y="{height - 6}">{e(m)}</text>' for i, m in enumerate(months) if i % 2 == 0)
    return (f'<svg class="use-svg" viewBox="0 0 {w} {height}" role="img" aria-label="Cumulative Flex Credits used against the pool">'
            f'<polygon points="{band}" fill="var(--accent-soft)"/><polyline points="{line}" fill="none" stroke="var(--series-1)" stroke-width="2"/>'
            f'{pool_line}<text x="4" y="14">{e(fmt(top))}</text>{labels}</svg>')


def credits_section(c: dict) -> str:
    y = c["year"]
    pool = c.get("pool")
    run = c.get("runout") or {}
    run_txt = (run.get("point") or (f"not this year (worst case {run['high']})" if run.get("high") else "not this year")) if pool else "no pool given"
    money = c.get("money")
    tiles = (stat("Flex Credits next 12 months", fmt(y["point"]), f"80% range {fmt(y['low'])} to {fmt(y['high'])}")
             + stat("Credit pool", fmt(pool) if pool else "Not given", "from the order form")
             + stat("Pool runs out", run_txt, "at the forecast rate")
             + stat("Cost", f"{money['currency']} {fmt(money['year_point'])}" if money else "No price given",
                    f"{fmt(money['year_low'])} to {fmt(money['year_high'])}" if money else "pass price_per_credit"))
    rows = [{"l": e(l["label"]), "b": e(l["basis"]), "u": f"{sum(l['units']):,}", "p": f"{sum(l['point']):,}",
             "r": f"{sum(l['low']):,} to {sum(l['high']):,}"} for l in c["lines"]]
    def _alert(a):
        pct = "{:.0%}".format(a["threshold"])
        case = "forecast" if a["case"] == "point" else "worst case"
        return f"<li>{badge(a['status'], pct)} {e(a['month'])} ({case})</li>"
    alerts = "".join(_alert(a) for a in c["alerts"])
    rc = c["rate_card"]
    per = rc["api_rate"][1]
    illus = (f'<p>{badge("warning", "Illustrative rates")} No rate card was given, so these credits use example rates, not Workday\'s. '
             'Build with --ratecard to use the real card.</p>') if rc.get("illustrative") else ""
    updated = f' (updated {e(rc["updated"])})' if rc.get("updated") else ""
    api_rate = f'{e(str(rc["api_rate"][0]))} credits per {per:,} calls' if per else "its meter"
    return (f'<section class="ds-section" aria-labelledby="h-credits"><div class="ds-section__head"><h2 id="h-credits">4. Flex Credits</h2>{illus}'
            f'<p>The forecast above turned into Flex Credits with rate card {e(rc["version"])}{updated}: API calls above the yearly allowance at {api_rate}, '
            'and each agent at its meter. Pool, allowance and price come from the order form.</p></div>'
            f'<div class="ds-grid ds-grid--stats">{tiles}</div>'
            f'<div class="ds-chart"><div class="ds-chart__head"><h3 class="ds-chart__title">Cumulative credits against the pool</h3>'
            f'<p class="ds-chart__sub">Line: forecast. Shaded: 80% range. Dashed: the pool.</p></div>{burn_chart(c)}</div>'
            + (f'<h3>Alerts</h3><ul>{alerts}</ul>' if alerts else "")
            + table([("l", "Meter", False), ("b", "Basis", False), ("u", "Units, 12 months", True), ("p", "Credits", True), ("r", "Range", True)], rows, "Credits by meter")
            + (f'<p class="use-small">{e(" ".join(c["notes"]))}</p>' if c["notes"] else "")
            + f'<p class="use-small">Rate card: <a href="{e(rc["source"])}">{e(rc["source"])}</a>. Rates for skills Workday marks as not generally available may change.</p></section>')


def worth_section(w: dict) -> str:
    if not w["rows"] and not w["skipped"]:
        return ""
    cur, ccur = e(w["currency"]), e(w.get("credit_currency") or w["currency"])
    vb = {"worth it": "good", "not worth it": "serious", "depends": "warning", "needs price": "neutral", "currencies differ": "neutral"}
    def per_hour(r):
        b, wst = r["credits_per_hour_saved"]["best"], r["credits_per_hour_saved"]["worst"]
        return f'{b} to {wst} credits per hour saved' if b is not None and wst is not None else "n/a"
    rows = [{"a": f'{e(r["agent"])} <span class="use-small">({e(r["status"])})</span>',
             "p": e(", ".join(f'{x["process"]} ({x["people_started"]:,})' for x in r["processes"])),
             "m": e(r["meter_label"]), "c": f'{r["credits"]["low"]:,} to {r["credits"]["high"]:,}',
             "h": f'{r["hours"]["low"]:,} to {r["hours"]["high"]:,}',
             "v": f'{cur} {fmt(r["time_value"]["low"])} to {fmt(r["time_value"]["high"])}',
             "k": (f'{ccur} {fmt(r["credit_cost"]["low"])} to {fmt(r["credit_cost"]["high"])}' if r.get("credit_cost") else per_hour(r)),
             "d": badge(vb.get(r["verdict"], "neutral"), r["verdict"].capitalize())} for r in w["rows"]]
    skipped = "; ".join(f'{x["agent"]}: {x["reason"]}' for x in w["skipped"])
    return (f'<section class="ds-section" aria-labelledby="h-worth"><div class="ds-section__head"><h2 id="h-worth">5. Is this agent worth it</h2>'
            f'<p>For each agent, the credits it would use on the people-started work it could take, against the time that work costs now. '
            f'{e(w["assumptions"])} Every figure here is an assumption to test with a pilot.</p></div>'
            + (f'<p>{badge("warning", "Illustrative rates")} Credits use the example rate card, not Workday\'s.</p>' if w["illustrative"] else "")
            + table([("a", "Agent", False), ("p", "Processes (people-started, 12 months)", False), ("m", "Meter", False),
                     ("c", "Credits a year", True), ("h", "Hours saved", True), ("v", "Time value", True),
                     ("k", "Credit cost" if w["price_per_credit"] else "Cost", True), ("d", "Verdict", False)], rows, "Agents: credits against time saved")
            + (f'<p class="use-small">Not assessed: {e(skipped)}.</p>' if skipped else "")
            + '<p class="use-small">Time freed is capacity, not a cash saving, unless the customer banks it. A verdict needs a price per credit from the order form.</p></section>')


def diet_section(d: dict) -> str:
    if not d:
        return ""
    head = (f'<section class="ds-section" aria-labelledby="h-diet"><div class="ds-section__head"><h2 id="h-diet">6. API diet</h2>'
            '<p>Which APIs and integrations use next year\'s calls, and what fixing them would save. Calls are shared out by integration runs, '
            'a failed run is assumed to be rerun once, and a daily or more frequent schedule is a candidate for change-only or event-driven loads. '
            'Savings are heuristic ranges; confirm them with the API Activity Report\'s top clients.</p></div>')
    if not d.get("year_calls"):
        return head + f'<p>{e(" ".join(d["notes"]))}</p></section>'
    rng = lambda v: fmt(v["low"]) if v["low"] == v["high"] else f'{fmt(v["low"])} to {fmt(v["high"])}'
    fixes = [{"i": e(f["integration"]), "f": e(f["fix"]), "w": e(f["why"]), "c": rng(f["calls_saved"]),
              "k": rng(f["credits_saved"]) if f.get("credits_saved") else "n/a",
              "m": (e(d["currency"]) + " " + rng(f["money_saved"])) if f.get("money_saved") else ""} for f in d["fixes"]]
    ints = [{"i": e(r["integration"]), "r": f'{r["runs_12m"]:,}', "s": "{:.0%}".format(r["share"]), "c": rng(r["calls"]),
             "g": fmt(r["gross_credits"]) if r["gross_credits"] is not None else "n/a", "x": "{:.0%}".format(r["error_share"])} for r in d["rows"]]
    apis = [{"a": e(a["api"] or ""), "t": e(a["transport"] or ""), "s": "{:.0%}".format(a["share_of_top10"]), "h": e(a["hint"])} for a in d["apis"]]
    return (head
            + (f'<p>{badge("warning", "Illustrative rates")} Credits use the example rate card, not Workday\'s.</p>' if d["illustrative"] else "")
            + (('<h3>Fixes</h3>' + table([("i", "Integration", False), ("f", "Fix", False), ("w", "Why", False), ("c", "Calls saved a year", True),
                                           ("k", "Credits saved", True), ("m", "Money saved", True)], fixes, "API fixes and their savings")
                + '<p class="use-small">Fixes on the same integration overlap, so do not add them up.</p>') if fixes else "<p>No integration fixes found.</p>")
            + '<h3>Where the calls go</h3>'
            + table([("i", "Integration", False), ("r", "Runs, 12 months", True), ("s", "Share", True), ("c", "Calls next year", True),
                     ("g", "Gross credits", True), ("x", "Failed runs", True)], ints, "Integrations by share of API calls")
            + (('<h3>Top APIs (Workday\'s top 10 list)</h3>' + table([("a", "API", False), ("t", "Transport", False), ("s", "Share of top 10", True),
                                                                      ("h", "What to try", False)], apis, "Top APIs")) if apis else "")
            + (f'<p class="use-small">{e(" ".join(d["notes"]))}</p>' if d["notes"] else "") + '</section>')


def meter_section(c: dict) -> str:
    if not c or not c["meters"]:
        return ""
    vars_ = [f"--series-{i}" for i in range(1, 9)]
    series = [(m["label"], vars_[i % len(vars_)], [round(v) for v in m["credits"]]) for i, m in enumerate(c["meters"])]
    legend = "".join(f'<span class="use-key"><i style="background:var({v})"></i>{e(n)}</span>' for n, v, _ in series)
    alerts = "".join(f'<li>{badge("serious", "Spike")} {e(a["label"])}. Source: {e(a["source"])}, {a["rows"]:,} rows on that day.</li>' for a in c["alerts"][-10:])
    mom = [{"l": e(x["label"]), "a": f'{e(x["from"])}: {x["before"]:,}', "b": f'{e(x["to"])}: {x["after"]:,}',
            "c": "{:+.0%}".format(x["change"]) if x["change"] is not None else "new"} for x in c["month_on_month"]]
    return (f'<section class="ds-section" aria-labelledby="h-meter"><div class="ds-section__head"><h2 id="h-meter">7. Daily credit meter</h2>'
            f'<p>Credits used per day over the last {len(c["days"])} days, from the daily snapshots, with an alert when a meter jumps. '
            f'{e(c["gross_note"])}</p></div>'
            + (f'<p>{badge("warning", "Illustrative rates")} Credits use the example rate card, not Workday\'s.</p>' if c["illustrative"] else "")
            + f'<div class="ds-chart"><div class="ds-chart__head"><h3 class="ds-chart__title">Credits per day</h3><p class="ds-chart__sub">{legend}</p></div>'
            + stacked_columns(c["days"], series, label_every=14, aria="Credits per day by meter") + '</div>'
            + (f'<h3>Spikes</h3><ul>{alerts}</ul>' if alerts else '<p>No spikes in this window.</p>')
            + (table([("l", "Meter", False), ("a", "Month before", True), ("b", "Last month", True), ("c", "Change", True)], mom, "Month on month") if mom else "")
            + (f'<p class="use-small">{e(" ".join(c["notes"]))}</p>' if c["notes"] else "") + '</section>')


VERDICT = {"idle": ("warning", "No area in use"), "falling": ("warning", "Falling"), "in_use": ("good", "In use"),
           "unknown": ("neutral", "No process data"), "not_in_tenant": ("neutral", "Not switched on")}


def orderform_section(of: dict | None) -> str:
    if not of:
        return ""
    rws = [{"s": e(l["sku"]), "p": f'{fmt(l["annual_price"])}', "v": badge(*VERDICT[l["verdict"]]),
            "a": e(", ".join(f'{a["area"]} ({a["state"].replace("_", " ")})' for a in l["areas"]) or "none in the tenant"),
            "t": "Yes" if l["in_total"] else "No"} for l in of["lines"]]
    cur = e(of["currency"])
    unm = ", ".join(f'{e(u["sku"])} ({fmt(u["annual_price"])})' for u in of["unmapped"])
    return (f'<section class="ds-section" aria-labelledby="h-order"><div class="ds-section__head"><h2 id="h-order">8. Order form lines</h2>'
            f'<p>Each subscription line mapped to the functional areas it switches on (usage/sku_areas.json, version {e(of["map_version"] or "")}). '
            f'A line counts as a saving only when none of its areas is in use, because part of a line cannot be dropped. '
            f'Idle lines: {fmt(of["idle"])} {cur} a year. Falling lines: {fmt(of["falling"])} {cur} a year.</p></div>'
            + (f'<p>{badge("warning", "Illustrative prices")} This order form is made up, not the customer\'s.</p>' if of["illustrative"] else "")
            + table([("s", "Order-form line", False), ("p", f"Yearly price {of['currency']}".strip(), True), ("v", "Usage", False), ("a", "Areas", False), ("t", "Counts in total", False)], rws, "Order form lines")
            + (f'<p>Not mapped to any functional area, so not priced: {unm}. Add an "areas" list to these lines or a row to usage/sku_areas.json.</p>' if unm else "")
            + f'<p class="use-small">{e(of["map_basis"] or "")}</p></section>')


def table(cols, rws, caption) -> str:
    head = "".join(f'<th scope="col"{" class=ds-num" if num else ""}>{e(lab)}</th>' for _, lab, num in cols)
    body = "".join("<tr>" + "".join(f'<td{" class=ds-num" if num else ""}>{r.get(k, "")}</td>' for k, _, num in cols) + "</tr>" for r in rws)
    return f'<div class="ds-table-wrap"><table class="ds-table"><caption class="ds-sr">{e(caption)}</caption><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def render(m: dict) -> str:
    hm, ai, api = m["heat_map"], m["ai"], m["api"]
    s = hm["summary"]
    on = sum(1 for a in hm["areas"] if a["enabled"])
    pf, cf, ent = api["proxy_forecast"], api.get("calls_forecast"), api.get("entitlement")
    banner = ("Synthetic sample data: every name and number here is made up." if m.get("synthetic")
              else "PRIVATE: tenant data. Do not publish or commit this page (SEC-003).")
    chips = "".join(f'<button type="button" class="use-chip" aria-pressed="true" data-state-chip="{k}">{e(v[1])} ({s.get(k, 0)})</button>' for k, v in STATE.items())
    share = ai["share_12m"]
    ai_cols = stacked_columns(ai["months"], [("Started by people", "--series-1", ai["series"]["person"]),
                                             ("Started automatically", "--series-3", ai["series"]["automatic"]),
                                             ("Started by an agent", "--series-2", ai["series"]["agent"])])
    agents_rows = [{"a": e(a["agent"] or ""), "by": e(a["built_by"]), "st": badge({"active": "good", "registered": "warning"}.get(a["status"], "neutral"), a["status"].title()),
                    "sk": a["skills"]} for a in ai["agents"]]
    int_rows = [{"n": e(i["name"]), "r": f"{i['runs']:,}", "er": f"{i['error_share']:.0%}",
                 "last": f"{sum(v for k, v in i['monthly'].items() if k in set(hm['months'][-12:])):,}"} for i in api["integrations"][:25]]
    so_rows = [{"a": e(x["account"]), "t": f"{x['total']:,}", "m": e(", ".join(f"{k}: {v}" for k, v in list(x["monthly"].items())[-6:]))} for x in api["api_signons"][:15]]
    auth = api["authoritative"]
    if cf:
        calls_html = (f'<p><b>Forecast API calls, next 12 months: {fmt(cf["total"])}</b> (80% range {fmt(cf["total_low"])} to {fmt(cf["total_high"])}, '
                      f'{e(cf["confidence"])} confidence). Basis: {e(cf["basis"])}' + (f', {cf["calls_per_proxy_unit"]} calls per {e(api["proxy_label"])} unit over {len(cf["calibration_months"])} shared months' if cf.get("calls_per_proxy_unit") else "") + ".</p>")
    else:
        calls_html = ("<p><b>API calls are not forecast yet:</b> Workday's API Activity Report (the number Workday meters, from July 2026) has no rows in this capture. "
                      "With one month of it, the forecast below is converted to calls (calls per integration run in the shared months); with 12 months, it is forecast directly.</p>")
    ent_html = (f'<p class="use-small">Yearly allowance for {api["headcount"]:,} employees: about {fmt(ent["calls"])} calls. {e(ent["note"])} Source: {e(ent["source"])}.</p>' if ent else
                '<p class="use-small">Allowance not shown: headcount unknown (pass --headcount).</p>')
    seas = pf.get("seasonal") or {}
    peak = sorted(seas.items(), key=lambda kv: -kv[1])[:3] if seas else []
    feats = hm["features"]
    feat_list = "".join(f"<li><b>{e(a)}</b>: {e(', '.join(n[:60] for n in v[:12]))}{'...' if len(v) > 12 else ''}</li>" for a, v in list(feats["areas"].items())[:40])
    roll = m["rollup"]
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Module usage and API forecast</title><style>{CSS}{EXTRA_CSS}</style></head>
<body class="ds">{site_header("check", "Module usage", base=SITE)}<main class="ds-page">
<section class="ds-hero"><p class="ds-eyebrow">Check · Module usage</p><h1 class="ds-title">What the customer has, what they use, and what their APIs will cost</h1>
<p class="ds-lede">Functional areas switched on against business process activity per month, work done by people, automation and agents, and integration and API volume with a 12-month forecast. Captured {e(str(m.get('captured_at') or ''))}.</p>
<div class="ds-callout ds-callout--{'good' if m.get('synthetic') else 'critical'}">{e(banner)}</div></section>
<section class="ds-section" aria-labelledby="h-top"><div class="ds-section__head"><h2 id="h-top">What we found</h2></div>
<div class="ds-grid ds-grid--stats">{stat('Functional areas switched on', on, f"of {len(hm['areas'])}; {s.get('in_use', 0)} in use, {s.get('idle', 0)} with no activity")}
{stat('Work started by people', f"{share['person']:.0%}", f"automatic {share['automatic']:.0%}, agents {share['agent']:.0%}, last 12 months")}
{stat('Integrations that ran', len(api['integrations']), 'in the capture window')}
{stat('Integration runs next 12 months', fmt(pf['total']), f"80% range {fmt(pf['total_low'])} to {fmt(pf['total_high'])}, {pf['confidence']} confidence")}</div>
<p class="use-small">{badge('warning', 'Illustrative prices') + ' ' if roll.get('illustrative') else ''}Value roll-up (order-form prices only): {fmt(roll['in_total'][0])} to {fmt(roll['in_total'][1])} a year. Shown but left out: {fmt(roll['left_out'][0])} to {fmt(roll['left_out'][1])} of time value based on assumptions. {e(roll['note'])}</p>
<div class="ds-stack">{''.join(insight(p) for p in m['proposals']) or '<p class="ds-empty">No proposals from this capture.</p>'}</div></section>
<section class="ds-section" aria-labelledby="h-heat"><div class="ds-section__head"><h2 id="h-heat">1. Module heat map</h2>
<p>Each row is a Workday functional area; each cell counts business process events started that month for the process types in that area (a type in two areas counts in both). Hatched rows are switched off. Hover or focus a cell for the number.</p></div>
<div class="use-chips" role="group" aria-label="Filter by state">{chips}</div>
<div class="use-key" aria-hidden="true">Events: <i class="q0" style="background:var(--surface-sunken)"></i>0 <i style="background:var(--seq-1)"></i>1-9 <i style="background:var(--seq-2)"></i>10-49 <i style="background:var(--seq-3)"></i>50-199 <i style="background:var(--seq-5)"></i>200-999 <i style="background:var(--seq-7)"></i>1,000+</div>
{heat_table(hm)}
{layers_table(hm)}
<details><summary>Features Workday itself measures ({feats['defined']} Workday Usage Metrics{', values present' if feats['has_values'] else ', no values in this capture'})</summary>
<p class="use-small">Workday's own adoption flags ("Uses ...") per area. Their monthly values come from the Workday Usage Metrics source, which Workday fills in production tenants.</p><ul>{feat_list}</ul></details></section>
<section class="ds-section" aria-labelledby="h-ai"><div class="ds-section__head"><h2 id="h-ai">2. Base use and AI use</h2>
<p>Business process events per month (integrations left out) by who started them: a person, Workday automatically, or an agent (initiatingAgent). Agent sessions come from Agent Sessions by Day.</p></div>
{ai_cols}
<div class="use-key" aria-hidden="true"><i style="background:var(--series-1)"></i>People <i style="background:var(--series-3)"></i>Automatic <i style="background:var(--series-2)"></i>Agent</div>
<p class="use-small">Agent sessions in the capture: {sum(ai['agent_sessions']):,}. AI switches: {e(', '.join(f"{x['name']} {'on' if x['on'] else 'off'}" for x in ai['switches']) or 'not captured')}. AI-related adoption items: {sum(1 for x in ai['adoption'] if x['ai'])} of {len(ai['adoption'])}.</p>
{table([('a', 'Agent', False), ('by', 'Built by', False), ('st', 'Status', False), ('sk', 'Skills', True)], agents_rows, 'Workday agents')}</section>
<section class="ds-section" aria-labelledby="h-api"><div class="ds-section__head"><h2 id="h-api">3. Integrations and API calls</h2>
<p>Workday meters API requests per billing ID (the API Activity Report). Until that report has months in it, volume is tracked from integration runs and API sign-ons, which drive most calls.</p></div>
{calls_html}
<div class="ds-chart"><div class="ds-chart__head"><h3 class="ds-chart__title">{e(api['proxy_label'].capitalize())}: last 24 months and next 12</h3>
<p class="ds-chart__sub">Solid: history. Dashed: forecast. Shaded: 80% range. Total next 12 months {fmt(pf['total'])} ({fmt(pf['total_low'])} to {fmt(pf['total_high'])}). Busiest months: {e(', '.join(f"{k} x{v:.2f}" for k, v in peak)) or 'no seasonal pattern'}.</p></div>
{forecast_chart(api['long_integration_monthly'] if api['proxy_label'].startswith('integration process') else api['integration_monthly'], pf, api['proxy_label'])}</div>
<p class="use-small">Method: {e(pf['method'])}. {pf['history_months']} months of history, trend {pf.get('trend_per_year', 0):+.0%} a year. {e(' '.join(pf['notes']))}</p>
{ent_html}
<p class="use-small">API Activity Report months in this capture: {len(auth)}{(' (' + ', '.join(f'{k}: {fmt(v)}' for k, v in auth.items()) + ')') if auth else ''}.</p>
<h3>Integrations by runs</h3>
{table([('n', 'Integration system', False), ('r', 'Runs', True), ('last', 'Runs, last 12 months', True), ('er', 'Error share', True)], int_rows, 'Integrations')}
<h3>API sign-ons by account</h3><p class="use-small">OAuth 2.0 sign-ons and Web Services sign-ons: API clients and integration system users. Workday keeps sign-on history for a limited window, so the daily snapshot keeps it.</p>
{table([('a', 'Account', False), ('t', 'Sign-ons', True), ('m', 'Last months', False)], so_rows, 'API sign-ons')}</section>
{credits_section(m['credits']) if m.get('credits') else ''}
{worth_section(m['agent_worth']) if m.get('agent_worth') else ''}
{diet_section(m.get('api_diet'))}
{meter_section(m.get('credit_meter'))}
{orderform_section(m.get('order_form'))}
<footer class="ds-footer">Built by usage/build.py (levers {e(m['levers_version'])}). Sources and queries: usage/sources.json. Rules and assumptions: usage/levers.json.</footer>
</main>{site_footer(base=SITE, local=True)}<script>{HEAT_JS}</script><script>{UI_JS}</script></body></html>"""


def render_renewal(m: dict) -> str:
    """USE-012: the one-page renewal pack."""
    r = m["renewal"]
    mods, pool = r["modules"], r["pool"]
    cur = e(mods["currency"])
    banner = ("Synthetic sample data: every name and number here is made up." if m.get("synthetic")
              else "PRIVATE: tenant data and order-form figures. Do not publish or commit this page (SEC-003).")

    def mod_rows(lst):
        return [{"n": e(x["name"]), "p": fmt(x["price"]) if x["price"] is not None else "Not priced", "a": e(", ".join(x["areas"]))} for x in lst]
    cols = [("n", "Order-form line" if mods["priced"] else "Functional area", False), ("p", f"Yearly price {mods['currency']}".strip(), True), ("a", "Areas", False)]
    rec = pool.get("recommended")
    tiles = (stat("Idle modules", len(mods["idle"]), f"{fmt(mods['idle_total'])} {mods['currency']} a year".strip() if mods["priced"] else "not priced")
             + stat("Falling modules", len(mods["falling"]), f"{fmt(mods['falling_total'])} {mods['currency']} a year".strip() if mods["priced"] else "not priced")
             + stat("Recommended credit pool", fmt(rec) if rec is not None else "No forecast",
                    f"80% range {fmt(pool['range'][0])} to {fmt(pool['range'][1])}" if rec is not None else "")
             + stat("Current pool", fmt(pool["current"]) if pool.get("current") else "Not given",
                    pool.get("current_verdict", "pass pool_credits in the contract file")))
    money = pool.get("money")
    pool_txt = ("" if rec is None else
                f'<p><b>Recommendation: {fmt(rec)} Flex Credits</b>, {e(pool["case_label"])}, in blocks of {fmt(pool["block"])}. '
                f'Point forecast {fmt(pool["point"])}; 80% range {fmt(pool["range"][0])} to {fmt(pool["range"][1])}.'
                + (f' The current pool of {fmt(pool["current"])} is {e(pool["current_verdict"])} ({pool["gap"]:+,} credits against the {e(pool["case"])} case).' if pool.get("current") else "")
                + (f' At the contract price that is {(e(money["currency"]) + " ") if money["currency"] else ""}{fmt(money["recommended"])} a year (range {fmt(money["range"][0])} to {fmt(money["range"][1])}).' if money else "")
                + f'</p><p class="use-small">{e(pool["note"])}' + (f' {e(pool["reason"])}' if pool.get("reason") else "") + "</p>")
    badges = ((badge("warning", "Illustrative prices") + " " if mods["illustrative"] else "")
              + (badge("warning", "Illustrative rates") + " " if pool.get("illustrative") else ""))
    agents = ", ".join(r["agents_not_worth_it"])
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Renewal pack</title><style>{CSS}{EXTRA_CSS}</style></head>
<body class="ds">{site_header("check", "Renewal pack", base=SITE)}<main class="ds-page">
<section class="ds-hero"><p class="ds-eyebrow">Check · Renewal pack</p><h1 class="ds-title">What to drop, and how many Flex Credits to buy</h1>
<p class="ds-lede">{e(r["headline"])} Captured {e(str(m.get('captured_at') or ''))}.</p>
<div class="ds-callout ds-callout--{'good' if m.get('synthetic') else 'critical'}">{e(banner)}</div>{('<p>' + badges + '</p>') if badges else ''}</section>
<section class="ds-section" aria-labelledby="h-r-sum"><h2 id="h-r-sum" class="ds-sr">Summary</h2><div class="ds-grid ds-grid--stats">{tiles}</div></section>
<section class="ds-section" aria-labelledby="h-r-idle"><div class="ds-section__head"><h2 id="h-r-idle">1. Modules with no activity</h2>
<p>{'Order-form lines where none of the areas had a business process event in 12 months. Dropping one saves its whole price.' if mods['priced'] else e(mods.get('reason', ''))}</p></div>
{table(cols, mod_rows(mods['idle']), 'Idle modules') if mods['idle'] else '<p>None.</p>'}</section>
<section class="ds-section" aria-labelledby="h-r-fall"><div class="ds-section__head"><h2 id="h-r-fall">2. Modules falling away</h2>
<p>Use fell to under a quarter of the usual monthly volume in the last 3 months and nothing in the line is still in steady use. Ask what replaced it before dropping it.</p></div>
{table(cols, mod_rows(mods['falling']), 'Falling modules') if mods['falling'] else '<p>None.</p>'}
{('<p class="use-small">Order-form lines not mapped to areas, so not judged: ' + e(', '.join(mods['unmapped'])) + '.</p>') if mods['unmapped'] else ''}</section>
<section class="ds-section" aria-labelledby="h-r-pool"><div class="ds-section__head"><h2 id="h-r-pool">3. Flex Credit pool</h2>
<p>From the 12-month credit forecast: API calls above the allowance and agent use at their meters.</p></div>{pool_txt or '<p>No credit forecast in this build.</p>'}
{('<p>Agents whose credit cost beats the time they save at current settings: ' + e(agents) + '. Leave them out of the pool or change how they are used.</p>') if agents else ''}</section>
<footer class="ds-footer">Built by usage/build.py from model.json (levers {e(m['levers_version'])}). Full detail: usage.html.</footer>
</main>{site_footer(base=SITE, local=True)}<script>{UI_JS}</script></body></html>"""
