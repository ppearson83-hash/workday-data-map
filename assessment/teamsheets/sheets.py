#!/usr/bin/env python3
"""One-page team sheet per manager (ASM-020).

usage: sheets.py extract.tsv OUT_DIR [--as-of YYYY-MM-DD] [--issue-on YYYY-MM-DD]

Writes OUT_DIR/leadership.json (every manager's numbers in one table), one sheet per manager
(sheets/<manager>.md, .html, .json), and issued.json with the date each sheet was issued. The sheets are slices of
the leadership table, so every number on a sheet is the same manager's number in the leadership output.

Checks (catalogue refs): ORG-01 narrow spans, ORG-05 vacancy load (needs position data, so not assessable from a
worker extract) and DQ-02 missing mandatory attributes. A sheet covers only the manager's own organisation (everyone
below them), and never shows pay or names a report. Until ASM-021 attributes findings, every line says the owner is
not yet determined: it never defaults to the manager.
"""
import argparse, datetime, html, json, pathlib, re, sys
from collections import defaultdict

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "benchmarks"))
import engine  # noqa: E402
import library  # noqa: E402
from report_html import CSS, JS  # noqa: E402

PACK = {c["id"]: c for c in json.loads((HERE.parent / "packs" / "people.json").read_text())["checks"]}
ORG01 = PACK["ASM-ORG-01"]  # catalogue ORG-01: bands for the narrow-span share
DQ02 = PACK["ASM-DQ-01"]    # catalogue DQ-02: bands for the missing-attribute share
NARROW = (1, 2)          # span 1-2 is narrow, as in ASM-ORG-01's SQL (library entry BM-ORG-01)
DQ_FIELDS = {"gender": "gender", "location": "location", "profile": "job profile", "grade": "grade"}
NOT_IN_EXTRACT = ["cost centre"]  # DQ-02 asks for it; the worker extract does not carry it
OWNER = "owner not yet determined"
e = html.escape


def band(v, chk):
    if v is None:
        return "not_assessable"
    return "green" if v <= chk["green_max"] else "amber" if v <= chk["amber_max"] else "red"


def subtree(children, mid):
    seen, stack = set(), list(children.get(mid, []))
    while stack:
        x = stack.pop()
        if x in seen or x == mid:
            continue
        seen.add(x)
        stack.extend(children.get(x, []))
    return seen


def leadership(rows, as_of):
    """Every manager's numbers. Sheets are cut from this table and nothing else."""
    rows = engine.derive(engine.normalise(rows))
    by = {r["id"]: r for r in rows}
    children = defaultdict(list)
    for r in rows:
        if r["manager"] and r["manager"] != r["id"] and r["manager"] in by:
            children[r["manager"]].append(r["id"])
    out = []
    for mid in sorted(m for m in children):
        org_ids = subtree(children, mid)
        team = [by[i] for i in org_ids]
        mgrs = [r for r in team if r["span"] > 0]
        narrow = sum(NARROW[0] <= r["span"] <= NARROW[1] for r in mgrs)
        missing = {label: sum(r[f] is None for r in team) for f, label in DQ_FIELDS.items()}
        any_missing = sum(any(r[f] is None for f in DQ_FIELDS) for r in team)
        share_narrow = narrow / len(mgrs) if mgrs else None
        share_missing = any_missing / len(team) if team else None
        out.append({
            "manager": mid, "org": by[mid]["org"], "direct_reports": by[mid]["span"], "organisation_size": len(team),
            "lines": [
                {"check": "ORG-01", "title": "Narrow spans in your organisation", "status": band(share_narrow, ORG01),
                 "found": (f"{narrow} of {len(mgrs)} managers below you have 1 or 2 direct reports"
                           if mgrs else "No managers below you, so spans below you do not apply"),
                 "values": {"narrow_span_managers": narrow, "managers": len(mgrs), "own_span": by[mid]["span"],
                            "own_span_narrow": NARROW[0] <= by[mid]["span"] <= NARROW[1]},
                 "why_it_matters": ORG01["why_it_matters"], "what_to_do": ORG01["fix_hint"], "owner": OWNER},
                {"check": "ORG-05", "title": "Vacancies and acting managers", "status": "not_assessable",
                 "found": "Not assessable from a worker extract: it needs open positions and their vacancy dates",
                 "values": {},
                 "why_it_matters": "A team that runs on vacancies or an interim manager carries work nobody is "
                                   "accountable for, and its spans look healthier than they are.",
                 "what_to_do": "Add the positions extract (staffing status and vacated date) to the next run.",
                 "owner": OWNER},
                {"check": "DQ-02", "title": "Records missing mandatory data", "status": band(share_missing, DQ02),
                 "found": (f"{any_missing} of {len(team)} people in your organisation are missing at least one of "
                           f"{', '.join(DQ_FIELDS.values())}; cost centre is not in this extract"),
                 "values": {"people_missing_any": any_missing, "missing_by_field": missing,
                            "not_in_extract": NOT_IN_EXTRACT},
                 "why_it_matters": DQ02["why_it_matters"], "what_to_do": DQ02["fix_hint"], "owner": OWNER},
            ]})
    return {"as_of": as_of, "library_version": library.load()["version"], "managers": out}


def slug(mid):
    return re.sub(r"[^A-Za-z0-9_-]", "_", mid)[:60]


def sheet_md(m, as_of, issued):
    o = [f"# Team sheet: {m['manager']} ({m['org']})", "",
         f"As of {as_of}. Issued {issued}. Your organisation: {m['organisation_size']} people, "
         f"{m['direct_reports']} direct reports. No pay data and no names of your reports are shown.", ""]
    for ln in m["lines"]:
        o += [f"## {ln['check']}: {ln['title']} ({ln['status'].replace('_', ' ')})", "", f"**Found:** {ln['found']}.", "",
              f"**Why it matters:** {ln['why_it_matters']}", "", f"**What to do:** {ln['what_to_do']}", "",
              f"**Who can fix it:** {ln['owner']}.", ""]
        if ln["check"] == "DQ-02":
            o += [f"- {k}: {v} missing" for k, v in ln["values"]["missing_by_field"].items()] + [""]
    return "\n".join(o)


COL = {"red": "var(--critical)", "amber": "var(--warning)", "green": "var(--good)", "not_assessable": "var(--na)"}
LAB = {"red": "Red", "amber": "Amber", "green": "Green", "not_assessable": "Not assessable"}


def sheet_html(m, as_of, issued):
    n = max(m["organisation_size"], 1)
    dq = next(x for x in m["lines"] if x["check"] == "DQ-02")["values"]["missing_by_field"]
    bars = "".join(f'<div class="score-row"><span>{e(k)}</span><div style="height:10px;background:var(--track);border-radius:3px;'
                   f'overflow:hidden"><div style="height:100%;width:{v / n * 100:.1f}%;background:var(--warning)"></div></div>'
                   f'<span class="muted" style="font-size:13px">{v} missing</span></div>' for k, v in dq.items())
    org01 = next(x for x in m["lines"] if x["check"] == "ORG-01")["values"]
    tiles = "".join(f'<div class="tile"><div class="n">{v}</div><div class="l">{e(k)}</div></div>' for k, v in [
        ("people in your organisation", m["organisation_size"]), ("direct reports", m["direct_reports"]),
        ("managers below you with 1-2 reports", org01["narrow_span_managers"]),
        ("people missing data", next(x for x in m["lines"] if x["check"] == "DQ-02")["values"]["people_missing_any"])])
    cards = "".join(
        f'<article class="card"><header><h3>{e(ln["check"])}: {e(ln["title"])}</h3><span class="pill">'
        f'<span class="dot" style="background:{COL[ln["status"]]}"></span>{LAB[ln["status"]]}</span></header>'
        f'<p style="margin:10px 0 0"><span class="k">Found:</span> {e(ln["found"])}.</p>'
        + (bars if ln["check"] == "DQ-02" else "") +
        f'<div class="why"><div><b>Why it matters</b>{e(ln["why_it_matters"])}</div><div><b>What to do</b>{e(ln["what_to_do"])}</div></div>'
        f'<p class="basis">Who can fix it: {e(ln["owner"])}.</p></article>' for ln in m["lines"])
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Team sheet</title><style>{CSS}.tile{{min-width:0}}</style></head><body><main>'
            f'<h1>Team sheet: {e(m["manager"])}</h1><p class="sub">{e(m["org"] or "")} · as of {e(as_of)} · issued {e(issued)} · '
            f'no pay data, no names of your reports</p><div class="tiles">{tiles}</div><div class="cards">{cards}</div>'
            f'</main><div id="tip"></div><script>{JS}</script></body></html>')


def run(extract, out_dir, as_of, issue_on):
    lead = leadership(engine.read_tsv(extract) if str(extract).endswith(".tsv") else extract, as_of)
    out = pathlib.Path(out_dir)
    (out / "sheets").mkdir(parents=True, exist_ok=True)
    (out / "leadership.json").write_text(json.dumps(lead, indent=1) + "\n", encoding="utf-8")
    issued = {}
    for m in lead["managers"]:
        s = slug(m["manager"])
        (out / "sheets" / f"{s}.json").write_text(json.dumps(m, indent=1) + "\n", encoding="utf-8")
        (out / "sheets" / f"{s}.md").write_text(sheet_md(m, as_of, issue_on), encoding="utf-8")
        (out / "sheets" / f"{s}.html").write_text(sheet_html(m, as_of, issue_on), encoding="utf-8")
        issued[m["manager"]] = issue_on
    (out / "issued.json").write_text(json.dumps({"as_of": as_of, "issued": issued}, indent=1) + "\n", encoding="utf-8")
    return lead, issued


def board_pack_allowed(out_dir, today):
    """The board pack (ASM-010) may only be generated once every manager has had their own sheet: managers see
    their numbers before the board does. Returns (allowed, reason)."""
    p = pathlib.Path(out_dir) / "issued.json"
    if not p.exists():
        return False, "no team sheets have been issued for this run"
    lead = json.loads((pathlib.Path(out_dir) / "leadership.json").read_text(encoding="utf-8"))
    issued = json.loads(p.read_text(encoding="utf-8"))["issued"]
    missing = [m["manager"] for m in lead["managers"] if m["manager"] not in issued]
    if missing:
        return False, f"{len(missing)} managers have no issued sheet"
    last = max(issued.values()) if issued else None
    if last and today < last:
        return False, f"team sheets are issued on {last}; the board pack cannot be generated before then"
    return True, "every manager's sheet was issued first"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("extract"), ap.add_argument("out_dir")
    ap.add_argument("--as-of", default=datetime.date.today().isoformat())
    ap.add_argument("--issue-on", default=datetime.date.today().isoformat())
    a = ap.parse_args()
    lead, issued = run(a.extract, a.out_dir, a.as_of, a.issue_on)
    print(f"{len(lead['managers'])} team sheets issued on {a.issue_on} in {a.out_dir}/sheets")
