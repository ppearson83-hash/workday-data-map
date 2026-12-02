#!/usr/bin/env python3
"""Render engine results (JSON) as a markdown findings report that leads with insights.

usage: report.py results.json > report.md   (see report_html.py for the visual page)
Every red or amber finding says what we found, why it matters and what to do."""
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "benchmarks"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "interview"))
import library  # noqa: E402
import interview  # noqa: E402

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


def small(v, n=5):
    """A count of 1 to n-1 is shown as "fewer than n", so a count beside an annotation cannot single out one team."""
    return f"fewer than {n}" if 0 < v < n else str(v)


KINDS = {"task_based": "task-based", "player_coach": "player-coach", "interim": "interim"}


def fairness(r):
    """Plain sentences that keep a finding fair (ASM-021): project span beside line span, team annotations (which
    never change the count) and who can edit each missing field. Shared by the markdown and HTML reports."""
    out = []
    if r.get("beside"):
        out.append("Line span and project span side by side: " + "; ".join(
            f"{b['measure']}: {small(b['value']) if isinstance(b['value'], int) else fmt(b['value'], isinstance(b['value'], float) and b['value'] < 1)}"
            for b in r["beside"]) + ".")
    elif r.get("beside_note"):
        out.append(r["beside_note"])
    for a in r.get("annotations", []):
        out.append(f"Annotated {KINDS.get(a['kind'], a['kind'])} by {a['author']} on {a['date']}: {a['reason'].rstrip('.')}. "
                   "Still counted above.")
    for a in r.get("attribution", []):
        who = ", ".join(a["roles"]) or "nobody the map names"
        tag = " (inferred from the map, confirm in the tenant)" if a.get("basis") == "inferred" else ""
        how = "derived, fills in once the grade profile is set" if a.get("derived") else f"{a.get('process')}"
        out.append(f"{a['field']} ({a['missing']}): the groups that may start the process that sets it ({how}) are {who}{tag}."
                   + (" The worker declares it; HR does not supply it." if a.get("self_service") else ""))
    return out


def annotated_list(res):
    """Every annotation, matched to a finding or not, so none can hide a finding unnoticed."""
    a = res.get("annotated_teams") or []
    return [f"{KINDS.get(x['kind'], x['kind'])} by {x['author']} on {x['date']}: {x['reason']} "
            f"({', '.join(x['findings']) or 'matches no current finding'})" for x in a]


def top_findings(res, n=5):
    """Key insights: reds first by default; with interview answers, severity times the answers' weights, so a
    weighted amber can outrank a red."""
    ranked = interview.rank(res)
    if res.get("interview"):
        return ranked[:n]
    return [x for x in ranked if x["status"] == "red"][:n] or ranked[:n]


def interview_lines(res):
    """What the interview changed: answers that reorder the key insights, and every check it skipped."""
    iv = res.get("interview")
    if not iv:
        return []
    o = ["", f"Key insights are ranked by severity and the interview answers (questions {iv['version']}, "
              f"{len(iv['answers'])} of 10 answered)."]
    o += [f"- {w['question']} {w['answer']}: {w['why']}" for w in iv["why"] if w["why"] not in ("No change.", "No change to the ranking.")]
    o += [f"- Skipped {c}: {why}" for c, why in iv["skipped"].items()]
    return o


def ordered(rs):
    return sorted(rs, key=lambda r: (RANK.index(r["status"]), r["pack"], r["id"]))


def render(res):
    rs = res["results"]
    count = {s: sum(r["status"] == s for r in rs) for s in RANK}
    act = [r for r in ordered(rs) if r["status"] in ("red", "amber")]
    out = [f"# People assessment, as of {res['as_of']}", "",
           f"{res['population']} workers, {len(rs)} checks: **{count['red']} red, {count['amber']} amber**, "
           f"{count['green']} green, {count['not_assessable']} not assessable.", "", "## Key insights", ""]
    for r in top_findings(res):
        side = " " + fairness(r)[0] if r.get("beside") else ""
        out.append(f"- **{r['title']}**: {headline(r)}.{side} {r['why_it_matters']} *Next step:* {r['fix_hint']}")
    out += interview_lines(res)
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
            if r["status"] in ("red", "amber") or r.get("annotations"):
                out += [""] + [f"- {t}" for t in fairness(r)] if fairness(r) else []
            if r.get("suppressed_groups"):
                out.append(f"\n{r['suppressed_groups']} group(s) hidden to protect individuals.")
            if r.get("evidence"):
                out.append(f"\n{len(r['evidence'])} people affected; hashed ids are in the restricted results file.")
    if res.get("annotated_teams"):
        out += ["", "## Annotated teams", "", f"{len(res['annotated_teams'])} team(s) carry an annotation. Annotations explain "
                "a finding; they never remove a team from a count."] + [""] + [f"- {t}" for t in annotated_list(res)]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.stdout.write(render(json.load(open(sys.argv[1]))))
