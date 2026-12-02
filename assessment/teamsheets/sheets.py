#!/usr/bin/env python3
"""One-page team sheet per manager (ASM-020).

usage: sheets.py extract.tsv OUT_DIR [--as-of YYYY-MM-DD] [--issue-on YYYY-MM-DD]

Writes OUT_DIR/leadership.json (every manager's numbers in one table), one sheet per manager
(sheets/<manager>.md, .html, .json), and issued.json with the date each sheet was issued. The sheets are slices of
the leadership table, so every number on a sheet is the same manager's number in the leadership output.

Checks (catalogue refs): ORG-01 narrow spans, ORG-05 vacancy load (needs position data, so not assessable from a
worker extract) and DQ-02 missing mandatory attributes. A sheet covers only the manager's own organisation (everyone
below them), and never shows pay or names a report.

ASM-021: each line names who can fix it from the map (assessment/attribution/roles.json): the organisation
structure for ORG-01, and the role that may edit each missing field for DQ-02, marked inferred where the map is. It
never defaults to the manager. When the extract carries project span (PSA-018), ORG-01 shows the manager's project
span beside their line span. A team annotation (task-based, player-coach, interim) appears on the manager's own
sheet with its author, reason and date; it explains the line and never changes it.
"""
import argparse, datetime, hashlib, html, json, pathlib, re, sys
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
_ROLES = HERE.parent / "attribution" / "roles.json"
ROLES = json.loads(_ROLES.read_text(encoding="utf-8"))["entries"] if _ROLES.exists() else {}


def owner(label):
    a = ROLES.get(label)
    if not a or not a["roles"]:
        return OWNER
    return (f"the groups that may start {a['process']}: {', '.join(a['roles'])}"
            + (" (inferred from the map; confirm the groups in the tenant)" if a["basis"] == "inferred" else ""))
e = html.escape


MIN_ORG = 5    # below this an organisation gets counts only, never a band or a per-field split
MIN_COUNT = 3  # a per-field count of 1 or 2 is shown as "fewer than 3", so it cannot point at one report
DQ_WHAT = ("Ask HR operations to complete the missing records for your organisation: gender (self-declared where "
           "the law allows), grade and grade profile on each position, current rating and the pay range fit.")


def band(v, chk, population):
    if v is None:
        return "not_assessable"
    if population < MIN_ORG:
        return "too_small"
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


def safe(n):
    return n if n == 0 or n >= MIN_COUNT else f"fewer than {MIN_COUNT}"


def run_sql(db, chk, key):
    return [dict(r) for r in db.execute(chk[key])]


def leadership(rows, as_of, annotations=None):
    """Every manager's numbers, computed by running the engine's own ASM-ORG-01 and ASM-DQ-01 SQL over the manager's
    organisation (the manager plus everyone below them, spans taken from the whole extract). The top manager's
    organisation is the whole extract, so their numbers equal the leadership pack run. Sheets are cut from this."""
    rows = engine.derive(engine.normalise(rows))
    anns = engine.load_annotations(annotations, rows, as_of)
    by = {r["id"]: r for r in rows}
    children = defaultdict(list)
    absent = set()
    for r in rows:
        if r["manager"] and r["manager"] != r["id"]:
            if r["manager"] in by:
                children[r["manager"]].append(r["id"])
            else:
                absent.add(r["manager"])
    out = []
    for mid in sorted(children):
        team = [by[mid]] + [by[i] for i in sorted(subtree(children, mid))]
        db = engine.load(team)
        o1 = run_sql(db, ORG01, "metric_sql")[0]
        dq = run_sql(db, DQ02, "metric_sql")[0]
        fields = {d["field"]: d["missing"] for d in run_sql(db, DQ02, "detail_sql")}
        n, mgrs = len(team), int(o1["population"] or 0)
        narrow = round((o1["metric"] or 0) * mgrs)
        people_missing = round((dq["metric"] or 0) * n)
        own = by[mid]["span"]
        proj = by[mid].get("project_span")
        own_note = (f" You have {own} direct report{'s' if own != 1 else ''} yourself, which counts as narrow."
                    if NARROW[0] <= own <= NARROW[1] else "")
        if proj:
            comb = by[mid].get("combined_span")
            own_note += (f" You also lead {proj} people on customer projects (project span)"
                         + (f", so your combined span is {comb}." if comb is not None else "."))
        elif proj is None:
            own_note += " No project span is recorded for you, so any project team you lead is not counted here."
        lead_proj = sum(1 for x in team if x["id"] != mid and x["span"] and NARROW[0] <= x["span"] <= NARROW[1]
                        and (x.get("project_span") or 0) >= 3)
        if lead_proj:
            own_note += f" Of the other narrow-span managers, {safe(lead_proj)} lead a project team of 3 or more."
        small = n < MIN_ORG
        out.append({
            "manager": mid, "org": by[mid]["org"], "direct_reports": own, "organisation_size": n,
            "lines": [
                {"check": "ORG-01", "title": "Narrow spans in your organisation", "status": band(o1["metric"], ORG01, mgrs),
                 "found": (f"{narrow} of {mgrs} manager{'s' if mgrs != 1 else ''} in your organisation, you included, have 1 or 2 direct "
                           f"reports.{own_note}"),
                 "values": {"narrow_span_managers": narrow, "managers": mgrs, "metric": o1["metric"],
                            "own_span": own, "own_span_narrow": NARROW[0] <= own <= NARROW[1],
                            "own_project_span": proj, "own_combined_span": by[mid].get("combined_span")},
                 "annotation": anns.get(mid),
                 "why_it_matters": ORG01["why_it_matters"], "what_to_do": ORG01["fix_hint"], "owner": owner("ORG-01")},
                {"check": "ORG-05", "title": "Vacancies and acting managers", "status": "not_assessable",
                 "found": "Not assessable from a worker extract: it needs open positions and their vacancy dates.",
                 "values": {},
                 "why_it_matters": "A team that runs on vacancies or an interim manager carries work nobody is "
                                   "accountable for, and its spans look healthier than they are.",
                 "what_to_do": "Add the positions extract (staffing status and vacated date) to the next run.",
                 "owner": OWNER},
                {"check": "DQ-02", "title": "Records missing mandatory data", "status": band(dq["metric"], DQ02, n),
                 "found": (f"{safe(people_missing)} of {n} people in your organisation are missing at least one "
                           "mandatory field; cost centre is not in this extract." if not small else
                           f"Your organisation has {n} people, too few to show missing-data counts without pointing "
                           "at someone. HR sees the detail."),
                 "values": {"people_missing_any": None if small else safe(people_missing), "metric": dq["metric"],
                            "missing_by_field": {} if small else {k: safe(v) for k, v in fields.items()},
                            "not_in_extract": NOT_IN_EXTRACT},
                 "why_it_matters": DQ02["why_it_matters"], "what_to_do": DQ_WHAT,
                 "owner": "; ".join(f"{k}: {owner(k)}" for k, v in fields.items() if v) or "nothing is missing",
                 "owner_by_field": {k: owner(k) for k, v in fields.items() if v}},
            ]})
    return {"as_of": as_of, "library_version": library.load()["version"], "managers": out,
            "annotations_digest": engine.annotations_digest(anns),
            "managers_not_in_extract": len(absent),
            "note": (f"{len(absent)} managers named in the extract are not in it, so they get no sheet." if absent else "")}


def slug(mid, taken=None):
    s = re.sub(r"[^A-Za-z0-9_-]", "_", mid)[:60]
    if taken is not None and s in taken:
        s = f"{s}-{hashlib.sha256(mid.encode()).hexdigest()[:8]}"
    return s


def sheet_md(m, as_of, issued):
    o = [f"# Team sheet: {m['manager']} ({m['org']})", "",
         f"As of {as_of}. Issued {issued}. Your organisation: {m['organisation_size']} people, "
         f"{m['direct_reports']} direct reports. No pay data and no names of your reports are shown.", ""]
    for ln in m["lines"]:
        o += [f"## {ln['check']}: {ln['title']} ({ln['status'].replace('_', ' ')})", "", f"**Found:** {ln['found']}", "",
              f"**Why it matters:** {ln['why_it_matters']}", "", f"**What to do:** {ln['what_to_do']}", "",
              f"**Who can fix it:** {ln['owner']}.", ""]
        if ln.get("annotation"):
            a = ln["annotation"]
            o += [f"**Annotation ({a['kind'].replace('_', '-')}, by {a['author']} on {a['date']}):** {a['reason'].rstrip('.')}. "
                  "It explains this line and does not change it.", ""]
        if ln["check"] == "DQ-02":
            o += [f"- {k}: {v} missing" for k, v in ln["values"]["missing_by_field"].items()] + [""]
    return "\n".join(o)


COL = {"red": "var(--critical)", "amber": "var(--warning)", "green": "var(--good)", "not_assessable": "var(--na)",
       "too_small": "var(--na)"}
LAB = {"red": "Red", "amber": "Amber", "green": "Green", "not_assessable": "Not assessable", "too_small": "Too small to rate"}


def sheet_html(m, as_of, issued):
    n = max(m["organisation_size"], 1)
    dq = next(x for x in m["lines"] if x["check"] == "DQ-02")["values"]["missing_by_field"]
    bars = "".join(f'<div class="score-row"><span>{e(k)}</span><div style="height:10px;background:var(--track);border-radius:3px;'
                   f'overflow:hidden"><div style="height:100%;width:{(v / n * 100) if isinstance(v, int) else 0:.1f}%;'
                   f'background:var(--warning)"></div></div><span class="muted" style="font-size:13px">{e(str(v))} missing</span></div>'
                   for k, v in dq.items())
    org01 = next(x for x in m["lines"] if x["check"] == "ORG-01")["values"]
    tiles = "".join(f'<div class="tile"><div class="n">{v}</div><div class="l">{e(k)}</div></div>' for k, v in [
        ("people in your organisation", m["organisation_size"]), ("direct reports", m["direct_reports"]),
        ("managers with 1-2 reports", org01["narrow_span_managers"]),
        ("people missing data", next(x for x in m["lines"] if x["check"] == "DQ-02")["values"]["people_missing_any"]
         if m["organisation_size"] >= MIN_ORG else "–")])
    cards = "".join(
        f'<article class="card"><header><h3>{e(ln["check"])}: {e(ln["title"])}</h3><span class="pill">'
        f'<span class="dot" style="background:{COL[ln["status"]]}"></span>{LAB[ln["status"]]}</span></header>'
        f'<p style="margin:10px 0 0"><span class="k">Found:</span> {e(ln["found"])}</p>'
        + (bars if ln["check"] == "DQ-02" else "") +
        f'<div class="why"><div><b>Why it matters</b>{e(ln["why_it_matters"])}</div><div><b>What to do</b>{e(ln["what_to_do"])}</div></div>'
        f'<p class="basis">Who can fix it: {e(ln["owner"])}.</p>'
        + (f'<p class="basis">Annotation ({e(ln["annotation"]["kind"].replace("_", "-"))}, by {e(ln["annotation"]["author"])} on '
           f'{e(ln["annotation"]["date"])}): {e(ln["annotation"]["reason"].rstrip("."))}. It explains this line and does not change it.</p>'
           if ln.get("annotation") else "") + '</article>' for ln in m["lines"])
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Team sheet</title><style>{CSS}.tile{{min-width:0}}</style></head><body><main>'
            f'<h1>Team sheet: {e(m["manager"])}</h1><p class="sub">{e(m["org"] or "")} · as of {e(as_of)} · issued {e(issued)} · '
            f'no pay data, no names of your reports</p><div class="tiles">{tiles}</div><div class="cards">{cards}</div>'
            f'</main><div id="tip"></div><script>{JS}</script></body></html>')


def iso(d):
    return datetime.date.fromisoformat(d).isoformat()  # raises on 12/3/2026 or 2026-12-3


def run(rows, out_dir, as_of, issue_on, annotations=None):
    """rows: worker dicts (the CLI reads them from the extract). annotations: see engine.load_annotations."""
    as_of, issue_on = iso(as_of), iso(issue_on)
    lead = leadership(rows, as_of, annotations)
    out = pathlib.Path(out_dir)
    (out / "sheets").mkdir(parents=True, exist_ok=True)
    old = {}
    if (out / "issued.json").exists():
        prev = json.loads((out / "issued.json").read_text(encoding="utf-8"))
        old = prev.get("history", []) + [{"as_of": prev.get("as_of"), "issued": prev.get("issued")}]
    (out / "issued.json").unlink(missing_ok=True)  # a crash below leaves no issue record, so the gate stays shut
    (out / "leadership.json").write_text(json.dumps(lead, indent=1) + "\n", encoding="utf-8")
    issued, taken = {}, set()
    for m in lead["managers"]:
        s = slug(m["manager"], taken)
        taken.add(s)
        m["sheet"] = s
        (out / "sheets" / f"{s}.json").write_text(json.dumps(m, indent=1) + "\n", encoding="utf-8")
        (out / "sheets" / f"{s}.md").write_text(sheet_md(m, as_of, issue_on), encoding="utf-8")
        (out / "sheets" / f"{s}.html").write_text(sheet_html(m, as_of, issue_on), encoding="utf-8")
        issued[m["manager"]] = issue_on
    (out / "leadership.json").write_text(json.dumps(lead, indent=1) + "\n", encoding="utf-8")
    (out / "issued.json").write_text(json.dumps({"as_of": as_of, "issued": issued, "history": old or []}, indent=1) + "\n",
                                     encoding="utf-8")
    return lead, issued


def board_pack_allowed(out_dir, today):
    """The board pack (ASM-010) must call this and stop when it returns False: every manager sees their own sheet
    before the board sees the numbers. Returns (allowed, reason)."""
    out = pathlib.Path(out_dir)
    if not (out / "issued.json").exists() or not (out / "leadership.json").exists():
        return False, "no team sheets have been issued for this run"
    lead = json.loads((out / "leadership.json").read_text(encoding="utf-8"))
    rec = json.loads((out / "issued.json").read_text(encoding="utf-8"))
    if rec.get("as_of") != lead.get("as_of"):
        return False, "the issued sheets are from a different run than the leadership output"
    issued = rec["issued"]
    missing = [m["manager"] for m in lead["managers"] if m["manager"] not in issued]
    if missing:
        return False, f"{len(missing)} managers have no issued sheet"
    last = max(datetime.date.fromisoformat(d) for d in issued.values()) if issued else None
    if last and datetime.date.fromisoformat(iso(today)) < last:
        return False, f"team sheets are issued on {last.isoformat()}; the board pack cannot be generated before then"
    return True, "every manager's sheet was issued first"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("extract"), ap.add_argument("out_dir")
    ap.add_argument("--as-of", default=datetime.date.today().isoformat())
    ap.add_argument("--issue-on", default=datetime.date.today().isoformat())
    ap.add_argument("--annotations", help="team annotations JSON (ASM-021)")
    a = ap.parse_args()
    anns = json.loads(pathlib.Path(a.annotations).read_text(encoding="utf-8")) if a.annotations else None
    lead, issued = run(engine.read_tsv(a.extract), a.out_dir, a.as_of, a.issue_on, anns)
    print(f"{len(lead['managers'])} team sheets issued on {a.issue_on} in {a.out_dir}/sheets")
