#!/usr/bin/env python3
"""Render engine results (JSON) as a markdown findings report. usage: report.py results.json > report.md"""
import json, sys

ICON = {"red": "RED", "amber": "AMBER", "green": "green", "not_assessable": "n/a"}
PACKS = ["org_design", "job_architecture", "reward", "pay_equity", "data_quality"]


def _fmt(v):
    return f"{v:.1%}" if isinstance(v, float) and abs(v) < 1.5 else ("" if v is None else str(v))


def render(res, pack=None):
    by_id = {c["id"]: c for c in (pack or {}).get("checks", [])}
    rs = res["results"]
    count = {s: sum(r["status"] == s for r in rs) for s in ICON}
    out = [f"# People assessment, as of {res['as_of']}", "",
           f"{res['population']} workers, {len(rs)} checks: {count['red']} red, {count['amber']} amber, "
           f"{count['green']} green, {count['not_assessable']} not assessable.", "",
           "| Check | Status | Metric | Population | Basis |", "|---|---|---|---|---|"]
    order = sorted(rs, key=lambda r: (["red", "amber", "green", "not_assessable"].index(r["status"]), r["id"]))
    for r in order:
        out.append(f"| {r['id']} {r['title']} | {ICON[r['status']]} | {_fmt(r['metric'])} | {r['population']} | "
                   f"{r['basis']['type']} |")
    for p in PACKS:
        sec = [r for r in order if r["pack"] == p and r["status"] in ("red", "amber")]
        if not sec:
            continue
        out += ["", f"## {p.replace('_', ' ').capitalize()}"]
        for r in sec:
            c = by_id.get(r["id"], {})
            out += ["", f"### {r['title']} ({ICON[r['status']]})",
                    f"Metric {_fmt(r['metric'])} of {r['population']}; green up to {_fmt(c.get('green_max'))}, "
                    f"amber up to {_fmt(c.get('amber_max'))}. Basis: {r['basis']['source']}."]
            if c.get("fix_hint"):
                out.append(f"What to do: {c['fix_hint']}")
            if r.get("detail"):
                keys = list(r["detail"][0])
                out += ["", "| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
                out += ["| " + " | ".join(_fmt(d.get(k)) for k in keys) + " |" for d in r["detail"]]
            if r.get("suppressed_groups"):
                out.append(f"\n{r['suppressed_groups']} group(s) under 5 people not shown.")
            if r.get("evidence"):
                out.append(f"\nRestricted: {len(r['evidence'])} hashed worker ids in the results file.")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    res = json.load(open(sys.argv[1]))
    pack = json.load(open(sys.argv[2])) if len(sys.argv) > 2 else None
    sys.stdout.write(render(res, pack))
