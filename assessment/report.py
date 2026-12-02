#!/usr/bin/env python3
"""Render engine results (JSON) as a markdown findings report that leads with insights.

usage: report.py results.json > report.md   (see report_html.py for the visual page)
Every red or amber finding says what we found, why it matters and what to do."""
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "benchmarks"))
import library  # noqa: E402

ICON = {"red": "🔴 Red", "amber": "🟠 Amber", "green": "🟢 Green", "not_assessable": "⚪ Not assessable"}
PACKS = {"org_design": "Org design", "job_architecture": "Job architecture", "reward": "Reward",
         "pay_equity": "Pay equity", "data_quality": "Data quality"}
RANK = ["red", "amber", "green", "not_assessable"]


def is_share(r):
    return isinstance(r.get("amber_max"), float) and r["amber_max"] < 1


def fmt(v, pct=False):
    if v is None:
        return ""
    if pct and isinstance(v, (int, float)):
        return f"{v:.1%}"
    return f"{v:.4g}" if isinstance(v, float) else str(v)


def metric(r):
    if r.get("signed_metric") is not None:  # gender gaps: say who is paid less
        v = r["signed_metric"]
        return f"{abs(v):.1%} " + ("women paid less" if v > 0 else "men paid less" if v < 0 else "no gap")
    if r["metric"] is None:
        return "not assessable"
    return fmt(r["metric"], is_share(r))


def headline(r):
    if r.get("unit"):
        return f"{metric(r)} {r['unit']}"
    pop = f" of {r['population']}" if r.get("population") and r.get("signed_metric") is None else ""
    return f"{metric(r)}{pop}"


def finding(r):
    """One plain sentence: the number against its threshold."""
    if r["status"] == "not_assessable":
        return f"Could not assess: {r.get('note') or 'not enough data'}."
    return (f"{headline(r)}. Green is up to {fmt(r['green_max'], is_share(r))}, "
            f"amber up to {fmt(r['amber_max'], is_share(r))}.")


def ordered(rs):
    return sorted(rs, key=lambda r: (RANK.index(r["status"]), r["pack"], r["id"]))


def render(res):
    rs = res["results"]
    count = {s: sum(r["status"] == s for r in rs) for s in RANK}
    act = [r for r in ordered(rs) if r["status"] in ("red", "amber")]
    out = [f"# People assessment, as of {res['as_of']}", "",
           f"{res['population']} workers, {len(rs)} checks: **{count['red']} red, {count['amber']} amber**, "
           f"{count['green']} green, {count['not_assessable']} not assessable.", "", "## Key insights", ""]
    for r in [x for x in act if x["status"] == "red"][:5] or act[:5]:
        out.append(f"- **{r['title']}**: {headline(r)}. {r['why_it_matters']} *Next step:* {r['fix_hint']}")
    out += ["", "## Scorecard", "", "| Area | 🔴 | 🟠 | 🟢 | ⚪ |", "|---|---|---|---|---|"]
    for p, name in PACKS.items():
        c = [r for r in rs if r["pack"] == p]
        if c:
            out.append(f"| {name} | " + " | ".join(str(sum(r['status'] == s for r in c)) for s in RANK) + " |")
    for p, name in PACKS.items():
        sec = [r for r in ordered(rs) if r["pack"] == p]
        if not sec:
            continue
        out += ["", f"## {name}"]
        for r in sec:
            out += ["", f"### {ICON[r['status']]}: {r['title']}", "", f"**Found:** {finding(r)}"]
            if r["status"] in ("red", "amber", "not_assessable"):
                out += ["", f"**Why it matters:** {r['why_it_matters']}", "", f"**What to do:** {r['fix_hint']}"]
            out += ["", f"*Threshold basis ({r['basis']['type']}):* {r['basis']['source'].rstrip('.')}. {library.basis_line(r)}".rstrip()]
            if r.get("detail") and r["status"] in ("red", "amber"):
                keys = list(r["detail"][0])
                out += ["", "| " + " | ".join(k.replace("_", " ") for k in keys) + " |", "|" + "---|" * len(keys)]
                out += ["| " + " | ".join(fmt(d.get(k)) for k in keys) + " |" for d in r["detail"]]
            if r.get("suppressed_groups"):
                out.append(f"\n{r['suppressed_groups']} group(s) hidden to protect individuals.")
            if r.get("evidence"):
                out.append(f"\n{len(r['evidence'])} people affected; hashed ids are in the restricted results file.")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.stdout.write(render(json.load(open(sys.argv[1]))))
