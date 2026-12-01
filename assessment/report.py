#!/usr/bin/env python3
"""Render engine results (JSON) as a markdown findings report. usage: report.py results.json > report.md"""
import json, sys

ICON = {"red": "RED", "amber": "AMBER", "green": "green", "not_assessable": "n/a"}
PACKS = ["org_design", "job_architecture", "reward", "pay_equity", "data_quality"]


def _fmt(v, pct=False):
    if v is None:
        return ""
    if pct and isinstance(v, (int, float)):
        return f"{v:.1%}"
    return f"{v:.4g}" if isinstance(v, float) else str(v)


def _metric(r, c):
    if r.get("signed_metric") is not None:  # gender gaps: say who is paid less
        v = r["signed_metric"]
        return f"{abs(v):.1%} " + ("women paid less" if v > 0 else "men paid less" if v < 0 else "no gap")
    return _fmt(r["metric"], _is_share(c))


def _is_share(c):
    return isinstance(c.get("amber_max"), float) and c["amber_max"] < 1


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
        out.append(f"| {r['id']} {r['title']} | {ICON[r['status']]} | {_metric(r, by_id.get(r['id'], {}))} | {r['population']} | "
                   f"{r['basis']['type']} |")
    for p in PACKS:
        sec = [r for r in order if r["pack"] == p and r["status"] in ("red", "amber")]
        if not sec:
            continue
        out += ["", f"## {p.replace('_', ' ').capitalize()}"]
        for r in sec:
            c = by_id.get(r["id"], {})
            sh = _is_share(c)
            out += ["", f"### {r['title']} ({ICON[r['status']]})",
                    f"Metric {_metric(r, c)} of {r['population']}; green up to {_fmt(c.get('green_max'), sh)}, "
                    f"amber up to {_fmt(c.get('amber_max'), sh)}. Basis: {r['basis']['source']}."]
            if c.get("fix_hint"):
                out.append(f"What to do: {c['fix_hint']}")
            if r.get("detail"):
                keys = list(r["detail"][0])
                out += ["", "| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
                out += ["| " + " | ".join(_fmt(d.get(k)) for k in keys) + " |" for d in r["detail"]]
            if r.get("suppressed_groups"):
                out.append(f"\n{r['suppressed_groups']} group(s) too small to show.")
            if r.get("evidence"):
                out.append(f"\nRestricted: {len(r['evidence'])} hashed worker ids in the results file.")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    res = json.load(open(sys.argv[1]))
    pack = json.load(open(sys.argv[2])) if len(sys.argv) > 2 else None
    sys.stdout.write(render(res, pack))
