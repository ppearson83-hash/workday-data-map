#!/usr/bin/env python3
"""TH-022: the staff-side pack as one page of charts with insights.

    python3 health/staffside/staff_page.py results.json > staffside.html
    python3 health/staffside/staff_page.py --sample > health/staffside/sample.html

results.json is the output of health/dataconfig/pack_run.py run with health/staffside/pack.json. The page draws
shares, counts, medians and age bands by request type or pay period, exactly as the engine released them (groups
under the minimum cohort already suppressed): no worker, manager or approver is named or counted on their own. Every
chart and check carries what was found, why it matters and what to do (the design system's insight rule). A page
from a customer's run holds their figures, so it stays in the private store (SEC-003); --sample is the made-up
tenant of staff_sample.py and is the only page kept in the repository.
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "assessment" / "scenarios"), str(ROOT / "health" / "dataconfig"), str(HERE)]
from design.chrome import SITE, site_footer, site_header  # noqa: E402
from page import CSS, UI_JS, bars, chart, plural, section, stacked, stat, table  # noqa: E402  (what-if page blocks)
from pack_page import card, ran, rule  # noqa: E402  (the data quality page's check cards)
from pack_run import engine, engine_pack  # noqa: E402

e = html.escape
PACK = HERE / "pack.json"
BANDS = [("up_to_5_days", "Up to 5 days", "good"), ("days_6_to_10", "6 to 10 days", "info"),
         ("days_11_to_30", "11 to 30 days", "warning"), ("over_30_days", "Over 30 days", "critical")]


def _check(res, cid):
    return next(r for r in res["results"] if r["id"] == cid)


def _pct(v) -> str:
    return f"{v * 100:.1f}%"


def wait_charts(res: dict) -> list[str]:
    r = rule(res, "ASM-ST-01")
    if not ran(r) or not r["detail"]:
        return []
    chk, d = _check(res, "HC-D-060"), r["detail"]
    slow = max(d, key=lambda x: (x["median_days"] or 0))
    medians = chart("How long staff wait for a decision", "Median days from request to decision, by request type (ASM-ST-01)",
                    f"{slow['request_type'].capitalize()} wait longest, a median of {slow['median_days'] or 0:g} working days; "
                    f"overall {_pct(r['metric'])} of {r['population']} measured requests waited more than 10.",
                    chk["why_it_matters"], chk["next_step"],
                    bars([(x["request_type"].capitalize(), x["median_days"] or 0, f"{x['request_type']}: median {x['median_days'] or 0:g} working days, "
                           f"{x['n']} requests") for x in d], fmt=lambda v: f"{v:g} day" + ("" if v == 1 else "s"), color="s1"),
                    table([("request_type", "Request type", False), ("n", "Requests", True), ("median_days", "Median days", True)],
                          d, "Median wait by request type"))
    worst = max(d, key=lambda x: (x["days_11_to_30"] + x["over_30_days"]) / max(x["n"], 1))
    late = worst["days_11_to_30"] + worst["over_30_days"]
    unmeasured = sum(x.get("not_measured") or 0 for x in d)
    take = (f"{late} of {worst['n']} {worst['request_type']} requests ({_pct(late / max(worst['n'], 1))}) took more than 10 working "
            f"days, {plural(worst['over_30_days'], 'request')} over 30." if late else
            "No request in the groups shown took more than 10 working days.")
    if unmeasured:
        take += f" {plural(unmeasured, 'request')} had no start date and could not be measured."
    bands = chart("Where the long waits are", "Requests by age band and request type", take,
                  "The median hides the tail: a few requests left for a month are the ones staff remember and escalate.",
                  "Chase every request over 30 days now, then add an escalation to the step those requests sat on.",
                  stacked([(x["request_type"].capitalize(), [(lab, x[k], c) for k, lab, c in BANDS]) for x in d]),
                  table([("request_type", "Request type", False)] + [(k, lab, True) for k, lab, _ in BANDS], d, "Age bands"),
                  keys=[(lab, c) for _, lab, c in BANDS])
    return [medians, bands]


def rework_chart(res: dict) -> str:
    a, b = rule(res, "ASM-ST-02"), rule(res, "ASM-ST-03")
    if not ran(a) or not a["detail"]:  # every group held back, or the rule did not run: the check cards say why
        return ""
    d = a["detail"]  # came_back counts a request once even when it was both sent back and reversed
    rows = [(x["request_type"].capitalize(), [("Came back: reversed by HR or sent back", x["came_back"], "warning"),
                                              ("Went through first time", max(x["n"] - x["came_back"], 0), "s1")]) for x in d]
    worst = max(d, key=lambda x: x["came_back"] / max(x["n"], 1))
    if worst["came_back"]:
        take = f"{worst['request_type'].capitalize()} requests come back most: {worst['came_back']} of {worst['n']} were reversed by HR or sent back."
    elif a["metric"] or (ran(b) and b["metric"]):
        take = "Requests came back only in request types too small to show."
    else:
        take = "No staff request was reversed by HR or sent back."
    flat = [{"type": x["request_type"], "n": x["n"], "redone": x["reversed_or_redone"], "sent_back": x["sent_back"],
             "came_back": x["came_back"]} for x in d]
    return chart("Requests that did not go through first time", "Reversed or redone by HR (ASM-ST-02) and sent back (ASM-ST-03)",
                 take, _check(res, "HC-D-061")["why_it_matters"], _check(res, "HC-D-061")["next_step"], stacked(rows),
                 table([("type", "Request type", False), ("n", "Requests", True), ("redone", "Reversed or redone", True),
                        ("sent_back", "Sent back", True), ("came_back", "Either", True)], flat, "Rework by request type"),
                 keys=[("Came back: reversed by HR or sent back", "warning"), ("Went through first time", "s1")])


def pay_chart(res: dict) -> str:
    r = rule(res, "ASM-ST-04")
    if not ran(r) or not r["detail"]:
        return ""
    d = r["detail"]
    rows = [(x["period"], x["with_retro_or_error"] / max(x["n"], 1),
             f"{x['period']}: {x['with_retro_or_error']} of {x['n']} paid workers ({x['with_retro']} retro, "
             f"{x['with_error']} reversed or corrected)") for x in d]
    chk = _check(res, "HC-D-063")
    return chart("Pay that was not right first time", "Share of paid workers with a retro or an error, by pay period (ASM-ST-04)",
                 f"Across {plural(len(d), 'period')}, {_pct(r['metric'])} of paid workers had pay with a retro payment or a "
                 "reversal or correction; green is 2% or fewer.",
                 chk["why_it_matters"], chk["next_step"], bars(rows, fmt=_pct, color="s4"),
                 table([("period", "Pay period", False), ("n", "Paid workers", True), ("with_retro", "With retro", True),
                        ("with_error", "Reversed or corrected", True), ("with_retro_or_error", "Either", True)], d, "Pay by period"))


def render(res: dict, sample: bool = False) -> str:
    min_cohort = engine.pack_min_cohort(engine_pack("staff_side"))
    results = res["results"]
    by = {s: sum(1 for r in results if r["status"] == s) for s in ("red", "amber", "green")}
    st1 = rule(res, "ASM-ST-01")
    stats = [stat("Checks", str(len(results)), f"{by['red']} red, {by['amber']} amber, {by['green']} green"
                  + (f", {len(results) - sum(by.values())} not run" if len(results) > sum(by.values()) else "")),
             stat("Staff requests", str(st1["population"]) if ran(st1) else "not read", "leave, expenses and personal data"),
             stat("Waited over 10 working days", _pct(st1["metric"]) if ran(st1) else "not read", "green is 5% or fewer")]
    charts = wait_charts(res) + [c for c in (rework_chart(res), pay_chart(res)) if c]
    order = {"red": 0, "amber": 1, "error": 2, "not_assessable": 3, "skipped": 4, "green": 5}
    cards = [card(r) for r in sorted(results, key=lambda r: (order.get(r["status"], 9), r["id"]))]
    note = ("Made-up sample tenant: invented requests and pay results." if sample else
            "Built from a customer's own run: it holds their figures, so keep it in the private store.")
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Staff-side health</title><style>{CSS}\n.wi-why{{margin-top:.25rem}}</style></head><body class="ds">'
            f'{site_header("check", "Staff-side health", base=SITE)}<main class="ds-page">'
            '<header class="ds-section"><h1>Is this tenant healthy for the people in it?</h1>'
            f'<p class="ds-chart__sub">{e(note)} Run on {e(res["as_of"])}. Shares, counts, medians and age bands by request '
            f'type or pay period only: no worker, manager or approver is named, and groups under {e(str(min_cohort))} are held '
            'back.</p></header>'
            + section("What staff experience", "Each chart says what it shows, why it matters and what to do.", charts, stats)
            + section("Every check", "Worst first.", cards, [])
            + f'</main>{site_footer(base=SITE, local=True)}<script>{UI_JS}</script></body></html>')


def sample() -> str:
    import pack_run
    import staff_sample as st
    rows, extra = st.build()
    return render(pack_run.run(rows, extra, st.AS_OF, pack=pack_run.load_pack(PACK), salt="sample"), sample=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("results", nargs="?")
    ap.add_argument("--sample", action="store_true")
    a = ap.parse_args(argv)
    if a.sample:
        sys.stdout.write(sample())
    elif a.results:
        sys.stdout.write(render(json.loads(Path(a.results).read_text())))
    else:
        ap.error("give results.json or --sample")


if __name__ == "__main__":
    main()
