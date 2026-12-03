#!/usr/bin/env python3
"""TH-010: the data quality and configuration integrity pack as one page of charts with insights.

    python3 health/dataconfig/pack_page.py results.json > dataconfig.html
    python3 health/dataconfig/pack_page.py --sample > health/dataconfig/sample.html

results.json is the output of pack_run.py. Every chart and every check carries what was found, why it matters and what
to do: the building blocks (shared with the what-if page) refuse one without them, the design system's insight rule.
The page shows statuses, counts, field labels and setup object names only: no person, worker id, custom report name or
Workday problem text (the delivered audits are named, as Workday names them). A page made from a customer's run holds their figures, so it stays in the private store
(SEC-003); --sample draws the made-up tenant of sample_tenant.py and is the only page kept in the repository.
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "assessment" / "scenarios"), str(HERE)]
from design.chrome import SITE, site_footer, site_header  # noqa: E402
from page import CSS, UI_JS, bars, chart, insight, plural, section, stacked, stat, table  # noqa: E402  (what-if page blocks)

e = html.escape
TONE = {"red": "critical", "amber": "warning", "green": "good"}
WORD = {"red": "Red", "amber": "Amber", "green": "Green", "error": "Not read", "skipped": "Not run",
        "not_assessable": "Withheld"}
SETUP = {r["setup_id"]: r["name"] for r in csv.DictReader(open(ROOT / "kb/library/assessment/setup_objects.csv", encoding="utf-8"))}
LABEL = {"cost_center": "Cost centre", "location": "Location", "supervisory_organization": "Supervisory organisation",
         "job_profile": "Job profile", "report": "Custom reports", "calculated_field": "Calculated fields",
         "integration": "Integrations", "web_service": "Web-service reports"}


def tone(status: str) -> str:
    return TONE.get(status, "info")


def rule(res: dict, rid: str) -> dict | None:
    for r in res["results"]:
        for x in r.get("rules", []):
            if x["id"] == rid:
                return x
    return None


def check(res: dict, cid: str) -> dict:
    return next(r for r in res["results"] if r["id"] == cid)


def ran(r: dict | None) -> bool:
    return bool(r) and r["status"] in ("red", "amber", "green")


def _value(d: dict) -> int:
    return next(v for k, v in d.items() if k not in ("measure", "field") and isinstance(v, (int, float)))


# ---------------------------------------------------------------- one card per check

def found_line(r: dict) -> str:
    if r["status"] not in ("red", "amber", "green"):
        return f"{WORD[r['status']]}: {r.get('reason') or 'no source for this check in the run'}."
    if r["source"] == "assessment":
        parts = []
        for x in r["rules"]:
            if x["status"] not in ("red", "amber", "green"):
                parts.append(f"{x['title']}: {WORD[x['status']].lower()}")
            elif x.get("unit") != "count":
                parts.append(f"{x['title']}: {x['metric'] * 100:.1f}% of {x['population']} records")
            else:
                parts.append(f"{x['title']}: {x['metric']:g} (green at {x['green_max']:g}, amber up to {x['amber_max']:g})")
        return "; ".join(parts) + "."
    if r["source"] == "native_audit":
        c = r["audit"]["counts"] or {}
        return (f"Workday's own audits list {plural(c.get('Critical', 0), 'Critical row')} and "
                f"{plural(c.get('Warning', 0), 'Warning row')} ({c.get('Information', 0)} for information).")
    b = r.get("bands") or {}
    if r.get("metric") is None:
        return f"{WORD[r['status']]}, as scored by an earlier run of its pack; that run holds the counts."
    return (f"{r.get('metric', 0):g} of {r.get('population', 0)} counted"
            + (f" (green at {b['green_max']:g}, amber up to {b['amber_max']:g})." if b else "."))


def card(r: dict) -> str:
    setup = r.get("setup_object") or next((x.get("setup_object") for x in (r.get("audit") or {}).get("reports", [])
                                           if x.get("setup_object")), None)
    title = f"{r['id']} {r['title']}" + (f" (setup: {SETUP[setup]})" if setup else "")
    return insight(tone(r["status"]), title, found_line(r), r["why_it_matters"], r["next_step"])


# ---------------------------------------------------------------- charts

def people_chart(res: dict) -> str:
    dq2, dq3 = rule(res, "ASM-DQ-02"), rule(res, "ASM-DQ-03")
    if not ran(dq2):
        return ""
    rows = [(d["measure"].capitalize(), _value(d), f"{d['measure']}: {_value(d)}") for d in dq2["detail"]]
    both = next((d["pairs"] for d in (dq3 or {}).get("detail", []) if d["measure"] == "both records active"), 0) if ran(dq3) else 0
    top = max(rows, key=lambda x: x[1])
    if not dq2["metric"]:
        take = f"No duplicate people and no impossible dates in {dq2['population']} employment records."
    else:
        take = (f"{plural(dq2['metric'], 'problem')} across {dq2['population']} employment records (a record with two "
                f"wrong dates is one problem, shown under both bars); the largest is '{top[0].lower()}' ({top[1]})"
                + (f", and {plural(both, 'duplicate pair')} {'has' if both == 1 else 'have'} both records active." if both else "."))
    return chart("People records that cannot be right", "Duplicate people and impossible dates (ASM-DQ-02, ASM-DQ-03)",
                 take, check(res, "HC-D-019")["why_it_matters"], check(res, "HC-D-019")["next_step"],
                 bars(rows, color="s4"),
                 table([("measure", "Problem", False), ("records", "Count", True)],
                       [{"measure": r[0], "records": r[1]} for r in rows], "People record problems"))


def missing_chart(res: dict) -> str:
    dq1, dq4 = rule(res, "ASM-DQ-01"), rule(res, "ASM-DQ-04")
    rows = []
    if ran(dq1):
        rows += [(d["field"].replace("no ", "Missing ", 1), d["missing"], f"{d['field']}: {d['missing']} workers")
                 for d in dq1["detail"] if d.get("missing")]
    if ran(dq4):
        rows += [(f"On an inactive or unknown {LABEL.get(d['measure'], d['measure']).lower()}", d["workers"],
                  f"{d['workers']} workers on {plural(d['inactive_objects'], 'inactive object')} and "
                  f"{plural(d['unknown_objects'], 'unknown object')}") for d in dq4["detail"]]
    if not (ran(dq1) or ran(dq4)):
        return ""
    gaps = sum(r[1] for r in rows if r[0].startswith("Missing"))
    parts = []
    if ran(dq1):
        parts.append(f"{plural(gaps, 'missing value')} on worker records")
    if ran(dq4):
        parts.append(f"{plural(dq4['metric'], 'active worker')} on a cost centre, location, organisation or job profile "
                     "that is closed or not in the object list")
    take = " and ".join(parts) + "." + ("" if ran(dq4) else " Retired objects were not checked: the extract has no object list.")
    if not rows:
        rows = [("Nothing missing", 0, "nothing missing")]
    return chart("Records that point at nothing", "Missing attributes (ASM-DQ-01) and retired objects in use (ASM-DQ-04)",
                 take, check(res, "HC-D-020")["why_it_matters"], check(res, "HC-D-020")["next_step"],
                 bars(sorted(rows, key=lambda x: -x[1]), color="s2"),
                 table([("label", "What", False), ("n", "Workers", True)], [{"label": r[0], "n": r[1]} for r in rows],
                       "Missing and retired"))


def deprecated_chart(res: dict) -> str:
    c1, c2 = rule(res, "ASM-CFG-01"), rule(res, "ASM-CFG-02")
    rows = [(LABEL.get(d["measure"], d["measure"]), d["reports"], f"{d['reports']} using {plural(d['deprecated_fields'], 'deprecated field')}")
            for x in (c1, c2) if ran(x) for d in x["detail"]]
    if not (ran(c1) or ran(c2)):
        return ""
    feeds = c2["metric"] if ran(c2) else 0
    reps = c1["metric"] if ran(c1) else 0
    if not (reps or feeds):
        take = "No report, calculated field or interface checked uses a field Workday marks Do Not Use or Deprecated."
    else:
        take = (f"{plural(reps, 'report')} and calculated fields, and {plural(feeds, 'interface')}, still use a field "
                "Workday marks Do Not Use or Deprecated" + ("; the interfaces are the urgent part." if feeds else "."))
    if not (ran(c1) and ran(c2)):
        take += " " + ("Interfaces" if ran(c1) else "Reports") + " were not checked in this run."
    return chart("What breaks at the next release", "Deprecated fields in use (ASM-CFG-01, ASM-CFG-02)", take,
                 check(res, "HC-C-023")["why_it_matters"], check(res, "HC-C-023")["next_step"],
                 bars(rows, color="s5") if rows else '<p class="ds-chart__sub">None found.</p>',
                 table([("label", "Used by", False), ("n", "Reports or interfaces", True)],
                       [{"label": r[0], "n": r[1]} for r in rows], "Deprecated fields in use"))


def audit_chart(res: dict) -> str:
    rows, flat = [], []
    for r in res["results"]:
        if r["source"] != "native_audit":
            continue
        for rep in r["audit"]["reports"]:
            c = rep.get("counts") or {"Critical": 0, "Warning": 0, "Information": 0}
            if rep["status"] != "read":
                continue
            rows.append((rep["report"], [("Critical", c["Critical"], "critical"), ("Warning", c["Warning"], "warning"),
                                         ("Information", c["Information"], "info")]))
            flat.append({"report": rep["report"], "check": r["id"], **c, "setup": SETUP.get(rep.get("setup_object"), "")})
    if not rows:
        return ""
    crit = sum(f["Critical"] for f in flat)
    worst = max(flat, key=lambda f: (f["Critical"], f["Warning"]))
    take = f"{plural(len(flat), 'delivered audit')} read: {plural(crit, 'Critical row')} in all"
    take += (f"; the heaviest is {worst['report']} ({worst['Critical']} Critical, {worst['Warning']} Warning)."
             if worst["Critical"] or worst["Warning"] else ", and no Warning rows.")
    return chart("Workday's own configuration audits", "Rows by severity per delivered audit (HC-C-027 to HC-C-030)", take,
                 "These audits are Workday's own list of broken configuration: a calculated field reading a deleted field, an "
                 "organisation with no manager, a business process routing to nobody. Each row already says what is wrong.",
                 "Fix every Critical row first, using the solution Workday gives in the audit, then bring Warning rows under "
                 "the green line and rerun the audit after each release.",
                 stacked(rows),
                 table([("report", "Audit", False), ("check", "Check", False), ("Critical", "Critical", True),
                        ("Warning", "Warning", True), ("Information", "Information", True), ("setup", "Setup object", False)],
                       flat, "Delivered audit rows by severity"),
                 keys=[("Critical", "critical"), ("Warning", "warning"), ("Information", "info")])


def setup_chart(res: dict) -> str:
    """Findings per ASM-006 setup object: where the configuration work lands."""
    count = {}
    for r in res["results"]:
        if r["status"] not in ("red", "amber"):
            continue
        if r["source"] == "native_audit":
            for f in r["audit"]["findings"]:
                if f.get("setup_object") and f["severity"] in ("Critical", "Warning"):
                    count[f["setup_object"]] = count.get(f["setup_object"], 0) + 1
        elif r.get("setup_object"):
            n = sum(x["metric"] for x in r.get("rules", []) if ran(x) and x["status"] != "green" and x.get("unit") == "count") \
                if r["source"] == "assessment" else (r["metric"] if r.get("metric") is not None else 1)
            count[r["setup_object"]] = count.get(r["setup_object"], 0) + int(n)
    if not count:
        return ""
    rows = sorted(((SETUP[k], v, f"{SETUP[k]}: {v}") for k, v in count.items()), key=lambda x: -x[1])
    take = f"The findings fall on {plural(len(rows), 'setup object')}; {rows[0][0].lower()} carries the most ({rows[0][1]})."
    return chart("Where the configuration work lands", "Findings by setup object (ASM-006 setup layer)", take,
                 "A finding tied to its setup object tells the team which part of Workday to open and who owns it, so the "
                 "fix goes to one place instead of a list of symptoms.",
                 "Give each setup object here a named owner and work the list from the top; the same object usually "
                 "explains several findings at once.",
                 bars(rows, color="s3"),
                 table([("label", "Setup object", False), ("n", "Findings", True)], [{"label": r[0], "n": r[1]} for r in rows],
                       "Findings by setup object"))


def render(res: dict, sample: bool = False) -> str:
    results = res["results"]
    by = {s: sum(1 for r in results if r["status"] == s) for s in ("red", "amber", "green")}
    not_run = len(results) - sum(by.values())
    audits = sum(1 for r in results if r["source"] == "native_audit" for x in r["audit"]["reports"] if x["status"] == "read")
    stats = [stat("Checks", str(len(results)), f"{by['red']} red, {by['amber']} amber, {by['green']} green"
                  + (f", {not_run} not run" if not_run else "")),
             stat("Rules reused", str(sum(len(r.get("rules", [])) for r in results)), "assessment engine rules, no copies"),
             stat("Delivered audits read", str(audits), "through the native audit importer")]
    charts = [c for c in (people_chart(res), missing_chart(res), deprecated_chart(res), audit_chart(res), setup_chart(res)) if c]
    order = {"red": 0, "amber": 1, "error": 2, "not_assessable": 3, "skipped": 4, "green": 5}
    cards = [card(r) for r in sorted(results, key=lambda r: (order.get(r["status"], 9), r["id"]))]
    note = ("Made-up sample tenant: invented records, reports and audits." if sample else
            "Built from a customer's own run: it holds their figures, so keep it in the private store.")
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Data quality and configuration</title><style>{CSS}\n.wi-why{{margin-top:.25rem}}</style></head><body class="ds">'
            f'{site_header("check", "Data quality and configuration", base=SITE)}<main class="ds-page">'
            '<header class="ds-section"><h1>Data quality and configuration integrity</h1>'
            f'<p class="ds-chart__sub">{e(note)} Run on {e(res["as_of"])}. Counts and field labels only: no person, worker '
            'id, custom report name or Workday problem text is shown.</p></header>'
            + section("What the pack found", "Each chart says what it shows, why it matters and what to do.", charts, stats)
            + section("Every check", "Worst first. Each check names the setup object its findings are about, where there is one.",
                      cards, [])
            + f'</main>{site_footer(base=SITE, local=True)}<script>{UI_JS}</script></body></html>')


def sample() -> str:
    import pack_run as run
    import sample_tenant as st
    rows, extra, audits, call = st.build()
    return render(run.run(rows, extra, st.AS_OF, audit_rows=audits, call=call, salt="sample"), sample=True)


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
