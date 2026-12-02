"""Maturity score per pack and a short board pack, generated from the findings (ASM-010).

    python3 assessment/teamsheets/sheets.py extract.tsv sheets --as-of 2026-12-01 --issue-on 2026-12-03
    python3 assessment/boardpack/pack.py results.json extract.tsv sheets --today 2026-12-03 > pack.md
    python3 assessment/boardpack/pack.py results.json extract.tsv sheets --today 2026-12-03 --format html > pack.html

The pack refuses to run (BoardPackBlocked) until every manager's team sheet (ASM-020) has been issued and the
issue date has passed: managers see their own numbers before the board does.

Maturity. Each people-side pack gets a score from 0 to 4 (SCORE_RULE, a plain paraphrase of the Gartner
importance-by-maturity approach with equal weights) and the list of findings that produced it. A pack where fewer
than half the checks could be assessed is not scored.

Everything in the pack comes from a finding: each line names the finding ids it rests on, and no sentence is
written by hand about this organisation. Money comes from the pricing (ASM-022): every figure is a range with its
basis, the cost of staying and the cost of fixing are kept apart, and figures resting on a heuristic or an
ill-fitting benchmark are listed but left out of the headline. Findings from checks the map only partly supports
are marked. The pack names no person: it carries metrics and counts only, never detail rows or ids.
Rerunning on the same snapshot gives the same pack."""
import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ASM = HERE.parent
REPO = ASM.parent
sys.path[:0] = [str(ASM), str(ASM / "pricing"), str(ASM / "teamsheets")]
import engine  # noqa: E402
import price  # noqa: E402
import report  # noqa: E402
import interview  # noqa: E402
import sheets  # noqa: E402

PACKS = {"org_design": "Org design", "job_architecture": "Job architecture", "reward": "Reward",
         "pay_equity": "Pay equity", "data_quality": "Data quality"}
CHECK_PACK = {c["id"]: c["pack"] for c in json.loads((ASM / "packs" / "people.json").read_text(encoding="utf-8"))["checks"]}
LEVELS = {0: "Absent", 1: "Ad hoc", 2: "Defined", 3: "Managed", 4: "Optimised"}
POINTS = {"green": 2, "amber": 1, "red": 0}
SCORE_RULE = ("Each assessable check scores 2 when green, 1 when amber and 0 when red. The pack's score is "
              "floor(4 x points / most points possible), so all green is 4. A pack with any red finding scores at "
              "most 2. A pack where fewer than half its checks could be assessed is not scored.")


OWNERS = json.loads((HERE / "owners.json").read_text(encoding="utf-8"))["checks"]   # ASM-024
NO_OWNER = "owner not yet determined"


def who_can_fix(check_id):
    """Who can fix a finding (ASM-024): the accountable function (a role, never a person) and, where the map names
    them, the Workday groups that may start the process that changes the data, with the map's basis."""
    o = OWNERS.get(check_id)
    if not o:
        return NO_OWNER
    text = o["accountable"][0].upper() + o["accountable"][1:]
    a = sheets.ROLES.get(o.get("map_key")) if o.get("map_key") else None
    if a and a["roles"]:
        text += (f". In Workday, the groups that may start {a['process']}: {', '.join(a['roles'])}"
                 + (" (inferred from the map; confirm the groups in the tenant)" if a["basis"] == "inferred" else ""))
    elif o.get("note"):
        text += f"; {o['note']}"
    else:
        text += ". The map does not yet name the Workday groups for this fix; confirm them in the tenant"
    return text + "."


class BoardPackBlocked(RuntimeError):
    """The team sheets have not all been issued yet, or were issued for another run."""


def score(pack_results):
    """0 to 4, or None when fewer than half the checks were assessable. Returns (score, findings used)."""
    used = [r for r in pack_results if r["status"] in POINTS]
    if not pack_results or len(used) * 2 < len(pack_results):
        return None, used
    s = math.floor(4 * sum(POINTS[r["status"]] for r in used) / (2 * len(used)) + 1e-9)
    if any(r["status"] == "red" for r in used):
        s = min(s, 2)
    return s, used


def map_support(data_dir):
    """catalogue check id -> (catalog-only support, support with the setup layer), from data/assessment_checks.parquet."""
    p = Path(data_dir) / "assessment_checks.parquet"
    if not p.exists():
        return {}
    import pyarrow.parquet as pq
    t = pq.read_table(p, columns=["check_id", "map_support", "map_support_with_setup"]).to_pydict()
    return {c: (a, b) for c, a, b in zip(t["check_id"], t["map_support"], t["map_support_with_setup"])}


def support_mark(r, support):
    ref = r.get("catalogue_ref")
    if ref not in support:
        return f"the check catalogue has no row {ref}, so the map's support for it is unknown"
    a, b = support[ref]
    if a == "supported":
        return ""
    what = "does not support" if a == "not_in_map" else "only partly supports"
    return (f"the map {what} check {ref} from the catalog alone ({a}; {b} with the setup layer), "
            "so confirm the data before acting")


def is_count(r):
    m = r.get("metric")
    return isinstance(m, (int, float)) and not isinstance(m, bool) and float(m).is_integer() and not r.get("unit") \
        and not (float(r.get("amber_max") or 0) <= 1 and 0 < m < 1)


def small(v):
    """A count of 1 to 4 people is shown as "fewer than 5" (MIN_COHORT); shares and larger counts pass through."""
    return f"fewer than {engine.MIN_COHORT}" if isinstance(v, int) and not isinstance(v, bool) and 0 < v < engine.MIN_COHORT else v


def fmt_metric(r):
    m = r.get("metric")
    if m is None:
        return "not assessable"
    if isinstance(m, float) and r.get("unit") is None and float(r.get("amber_max") or 0) <= 1 and 0 <= m <= 1:
        return f"{m:.1%}"
    if is_count(r) and 0 < m < engine.MIN_COHORT:
        return f"fewer than {engine.MIN_COHORT}"      # a group under the cohort size is never published
    return f"{m:g}" + (f" {r['unit']}" if r.get("unit") else "")


def build(results, rows, sheets_dir, today, data_dir=REPO / "data", currency="GBP"):
    ok, why = sheets.board_pack_allowed(sheets_dir, today)
    if not ok:
        raise BoardPackBlocked(why)
    issued = json.loads((Path(sheets_dir) / "issued.json").read_text(encoding="utf-8"))
    if issued.get("as_of") != results.get("as_of"):
        raise BoardPackBlocked(f"the team sheets are for {issued.get('as_of')} but the findings are for {results.get('as_of')}")
    want = {m["manager"] for m in sheets.leadership(rows, results["as_of"])["managers"]}
    if want != set(issued["issued"]):
        raise BoardPackBlocked("some managers in this extract have no issued team sheet "
                               "(the sheets were built from a different extract)")
    lead = json.loads((Path(sheets_dir) / "leadership.json").read_text(encoding="utf-8"))
    if lead.get("annotations_digest") != results.get("annotations_digest"):
        raise BoardPackBlocked("the team sheets and the findings were run with different team annotations, so a manager "
                               "may not have seen an annotation the board would")
    pricing = price.build(results, rows, currency=currency)
    prices = {f["finding"]: f for f in pricing["findings"]}
    support = map_support(data_dir)
    people = [r for r in results["results"] if r.get("pack") in PACKS]
    packs = []
    for key, label in PACKS.items():
        rs = [r for r in people if r["pack"] == key]
        s, used = score(rs)
        skipped = [c for c, pk in CHECK_PACK.items() if pk == key and c in ((results.get("interview") or {}).get("skipped") or {})]
        if skipped:
            s = None
        packs.append({"pack": key, "label": label, "score": s,
                      # a pack with skipped checks is not scored: scoring the checks that ran would change its maturity
                      # because of an answer, and answers only reorder findings
                      "level": ("Skipped by the interview" if skipped and not rs else
                                f"Not scored: {len(skipped)} check(s) skipped by the interview" if skipped else
                                LEVELS.get(s) if s is not None else "Not scored"),
                      "skipped": skipped,
                      "findings": [{"id": r["id"], "status": r["status"], "support_mark": support_mark(r, support)} for r in rs],
                      "counts": {k: sum(r["status"] == k for r in rs) for k in ("red", "amber", "green", "not_assessable")},
                      "assessed": len(used), "checks": len(rs)})
    shown = []
    iv = results.get("interview")
    order = {r["id"]: i for i, r in enumerate(interview.rank(results))}   # ASM-014: answers reorder, never restatus
    for r in sorted((r for r in people if r["status"] in ("red", "amber")),
                    key=lambda r: (order[r["id"]], r["status"] != "red", list(PACKS).index(r["pack"]), r["id"])) if iv else \
            sorted((r for r in people if r["status"] in ("red", "amber")),
                   key=lambda r: (r["status"] != "red", list(PACKS).index(r["pack"]), r["id"])):
        p = prices.get(r["id"], {})
        shown.append({"id": r["id"], "title": r["title"], "pack": PACKS[r["pack"]], "status": r["status"],
                      "metric": fmt_metric(r), "why": r.get("why_it_matters"), "todo": r.get("fix_hint"),
                      "owner": who_can_fix(r["id"]),
                      "basis": (r.get("benchmark") or {}).get("type"), "size_fit": (r.get("benchmark") or {}).get("size_fit"),
                      "verdict": p.get("verdict_label"),
                      "price": (None if not p.get("priced") else
                                {"low": p["low"], "high": p["high"], "basis": p["basis"], "rule": p["rule"],
                                 **{k: p[k] for k in ("staying_low", "staying_high", "fixing_low", "fixing_high")},
                                 "in_total": p["in_total"], "excluded_because": p.get("excluded_because")}),
                      "not_priced": p.get("not_priced"), "support_mark": support_mark(r, support),
                      # ASM-021: project span beside line span, and who can edit each gap (roles, never people);
                      # annotations are summarised by kind only, since they carry an author's name
                      "fair": report.fairness(dict(r, annotations=[], beside=[dict(b, value=small(b["value"])) for b in r.get("beside", [])],
                                                   attribution=[dict(x, missing=small(x["missing"])) for x in r.get("attribution", [])])),
                      "annotated": small(r.get("annotated", 0))})
    by = {r["id"]: r for r in people}
    signals = [{"id": i, "label": label, "value": fmt_metric(by[i]), "status": by[i]["status"],
                "support_mark": support_mark(by[i], support)}
               for i, label in (("ASM-ORG-04", "Layers from the top"), ("ASM-ORG-01", "Managers with one or two reports"),
                                ("ASM-ORG-03", "Managers with more than 15 reports"),
                                ("ASM-ORG-05", "Manager share of base pay"), ("ASM-JA-01", "Job profiles with one person"))
               if i in by]
    excl = [f for f in pricing["findings"] if f["priced"] and not f["in_total"]]
    anns = results.get("annotated_teams") or []
    kinds = {}
    for a in anns:
        kinds[a["kind"]] = kinds.get(a["kind"], 0) + 1
    return {"as_of": results["as_of"], "population": results.get("population"),
            "library_version": results.get("library_version"), "pricing_version": pricing["library_version"],
            "sheets_issued_on": max(issued["issued"].values()) if issued["issued"] else None,
            "managers_with_sheets": len(issued["issued"]), "score_rule": SCORE_RULE, "packs": packs,
            "findings": shown, "signals": signals, "money": pricing["rollup"], "currency": currency,
            "excluded": [{"id": f["finding"], "low": f["low"], "high": f["high"], "why": f["excluded_because"],
                          **{k: f[k] for k in ("staying_low", "staying_high", "fixing_low", "fixing_high")}} for f in excl],
            "excluded_money": {k: sum(f[k] for f in excl) for k in ("staying_low", "staying_high", "fixing_low", "fixing_high")},
            "pay_definition": pricing["pay_definition"],
            "interview": None if not iv else {"version": iv["version"], "answered": len(iv["answers"]),
                                              "why": [w for w in iv["why"] if not w["why"].startswith("No change")],
                                              "skipped": iv["skipped"], "digest": iv["digest"]},
            "annotations": {"teams": small(len(anns)), "by_kind": {k: small(v) for k, v in sorted(kinds.items())},
                            "findings": sorted({f for a in anns for f in a["findings"]}),
                            "unmatched": small(sum(not a["findings"] for a in anns))}}


# ---------- output: every line below is built from the fields above ----------

def rg(a, b, c):
    return price.fmt(a, c) if a == b else f"{price.fmt(a, c)} to {price.fmt(b, c)}"


def split(x, c):
    """Staying and fixing kept apart; they are never added together."""
    parts = []
    if x["staying_high"]:
        parts.append(f"staying {rg(x['staying_low'], x['staying_high'], c)} a year")
    if x["fixing_high"]:
        parts.append(f"fixing {rg(x['fixing_low'], x['fixing_high'], c)} a year")
    return " and ".join(parts) or "nothing"


def lines(doc):
    """The pack's statements, each with the finding ids it rests on."""
    c, m = doc["currency"], doc["money"]
    red = [f for f in doc["findings"] if f["status"] == "red"]
    amb = [f for f in doc["findings"] if f["status"] == "amber"]
    priced_in = [f["id"] for f in doc["findings"] if f["price"] and f["price"]["in_total"]]
    scored = [p for p in doc["packs"] if p["score"] is not None]
    lowest = [p for p in scored if p["score"] == min(q["score"] for q in scored)] if scored else []
    nskip = sum(len(p["skipped"]) for p in doc["packs"])
    out = [(f"{len(red)} red and {len(amb)} amber findings across {sum(p['checks'] for p in doc['packs'])} people checks"
            + (f" ({nskip} more skipped by the interview, listed below)." if nskip else "."),
            [f["id"] for f in red + amb])]
    if lowest:
        names = ", ".join(p["label"] for p in lowest)
        out.append((f"Lowest maturity: {names} at {lowest[0]['score']} of 4 ({lowest[0]['level']}).",
                    [f["id"] for p in lowest for f in p["findings"] if f["status"] in POINTS]))
    if priced_in:
        fixing = (f"fixing the priced gaps costs {rg(m['fixing_low'], m['fixing_high'], c)} a year in pay lifts. "
                  "The two are not added together." if m["fixing_high"] else "none of the priced fixes needs a pay lift.")
        out.append((f"Staying as you are costs {rg(m['staying_low'], m['staying_high'], c)} a year; {fixing}", priced_in))
    if doc["excluded"]:
        x = doc["excluded_money"]
        out.append((f"Listed below but left out of those figures (heuristic, ill-fitting benchmark, context only, or "
                    f"already counted): {split(x, c)}.", [e["id"] for e in doc["excluded"]]))
    leave = [f["id"] for f in doc["findings"] if f["verdict"] and f["verdict"].startswith("Cannot")]
    if doc["findings"]:
        out.append(((f"{len(leave)} finding(s) cannot be fixed without leaving Workday." if leave else
                     "Every finding can be fixed in Workday; none needs you to leave it."),
                    leave or [f["id"] for f in doc["findings"]]))
    if doc["interview"] and doc["findings"]:
        out.append((f"Findings are ranked by severity and {doc['interview']['answered']} interview answers; "
                    f"{doc['findings'][0]['id']} ranks first.", [f["id"] for f in doc["findings"]]))
    an = doc["annotations"]
    if an["findings"]:
        kinds = ", ".join(f"{v} {report.KINDS.get(k, k)}" for k, v in an["by_kind"].items())
        out.append((f"{an['teams']} team(s) carry an annotation ({kinds}); they explain findings and are still counted"
                    + (f", and {an['unmatched']} match no current finding." if an["unmatched"] else "."), an["findings"]))
    partial = [p["label"] for p in doc["packs"] if p["score"] is not None and any(f["support_mark"] for f in p["findings"])]
    if partial:
        out.append((f"Scores for {', '.join(partial)} rest partly on checks the map only partly supports.",
                    [f["id"] for p in doc["packs"] if p["label"] in partial for f in p["findings"] if f["support_mark"]]))
    return [(t, ids) for t, ids in out if ids]


def markdown(doc):
    c = doc["currency"]
    o = [f"# Board pack: people assessment ({doc['as_of']})", "",
         f"{doc['population']} people. Every manager's team sheet was issued on {doc['sheets_issued_on']} "
         f"({doc['managers_with_sheets']} sheets) before this pack. Benchmark library {doc['library_version']}, "
         f"pricing library {doc['pricing_version']}.", "", "## Summary", ""]
    o += [f"- {t} ({', '.join(ids)})" if ids else f"- {t}" for t, ids in lines(doc)]
    o += ["", "## Maturity by pack", "", f"Rule: {doc['score_rule']}", "",
          "| Pack | Score | Level | Red | Amber | Green | Not assessable | Findings behind it |", "|---|---|---|---|---|---|---|---|"]
    for p in doc["packs"]:
        k = p["counts"]
        o.append(f"| {p['label']} | {'' if p['score'] is None else p['score']} | {p['level']} | {k['red']} | {k['amber']} | "
                 f"{k['green']} | {k['not_assessable']} | {', '.join(f['id'] + ('*' if f['support_mark'] else '') for f in p['findings'])} |")
    o += ["", "\\* the map only partly supports this check from the catalog alone; confirm the data before acting."]
    o += ["", "## Operating model signals", ""]
    o += [f"- {s['label']}: {s['value']} ({s['status']}, {s['id']}{'*' if s['support_mark'] else ''})" for s in doc["signals"]]
    o += ["", "## Findings", ""]
    for f in doc["findings"]:
        o += [f"### {f['id']}: {f['title']} ({f['status']})", "", f"- Measured: {f['metric']} ({f['pack']}; threshold basis: {f['basis']})",
              f"- Why it matters: {f['why']}", f"- What to do: {f['todo']}",
              f"- Who can fix: {f['owner']}", f"- Verdict: {f['verdict']}"]
        if f["price"]:
            p = f["price"]
            o.append(f"- Yearly cost: {split(p, c)} ({p['basis']} basis: {p['rule']})"
                     + ("" if p["in_total"] else f" Left out of the headline: {p['excluded_because']}."))
        else:
            o.append(f"- Yearly cost: not priced. {f['not_priced']}")
        o += [f"- {t}" for t in f["fair"]]
        if f["annotated"]:
            o.append(f"- {f['annotated']} of the teams behind this finding carry an annotation; they are still counted.")
        if f["support_mark"]:
            o.append(f"- **Partly supported:** {f['support_mark']}.")
        o.append("")
    if doc["interview"]:
        o += ["## Interview", "", f"Questions {doc['interview']['version']}; the answers reorder findings and never change a status.", ""]
        o += [f"- {w['question']} {w['answer']}: {w['why']}" for w in doc["interview"]["why"]]
        o += [f"- Skipped {c}: {why}" for c, why in doc["interview"]["skipped"].items()] + [""]
    o += ["## Pay", "", doc["pay_definition"], "", "This pack names no person and carries no detail rows. "
          "Each manager has their own team sheet with the numbers for their organisation.", ""]
    return "\n".join(o)


def maturity_chart(doc, w=640):
    import html as h
    rows = doc["packs"]
    lw, rh = 150, 34
    span = w - lw - 60
    o = [f'<svg viewBox="0 0 {w} {rh * len(rows) + 30}" width="100%" role="img" aria-label="Maturity score by pack, 0 to 4">']
    for k in range(5):
        x = lw + span * k / 4
        o.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="4" y2="{rh * len(rows) + 4}" stroke="var(--rule)"/>'
                 f'<text x="{x:.1f}" y="{rh * len(rows) + 22}" text-anchor="middle">{k}</text>')
    for i, p in enumerate(rows):
        y = 8 + i * rh
        o.append(f'<text x="{lw - 8}" y="{y + 16}" text-anchor="end">{h.escape(p["label"])}</text>')
        if p["score"] is None:
            o.append(f'<text x="{lw + 4}" y="{y + 16}">not scored</text>')
            continue
        col = "var(--critical)" if p["counts"]["red"] else "var(--warning)" if p["counts"]["amber"] else "var(--good)"
        tip = f"{p['label']}: {p['score']} of 4 ({p['level']}); {p['counts']['red']} red, {p['counts']['amber']} amber"
        o.append(f'<rect class="hit" x="{lw}" y="{y + 4}" width="{max(3, span * p["score"] / 4):.1f}" height="18" rx="4" '
                 f'fill="{col}" data-tip="{h.escape(tip)}"/>'
                 f'<text class="val" x="{lw + span * p["score"] / 4 + 8:.1f}" y="{y + 18}">{p["score"]} · {h.escape(p["level"])}</text>')
    return "".join(o) + "</svg>"


def html_page(doc):
    import html as h
    from report_html import CSS, JS, dot
    e, c, m = h.escape, doc["currency"], doc["money"]
    o = ['<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
         f'<title>Board pack</title><style>{CSS}.ids{{font-size:12px;color:var(--ink-2)}}.flag{{font-size:13px;color:var(--critical)}}</style></head><body><main>',
         f'<h1>Board pack: people assessment</h1><p class="sub">As of {e(doc["as_of"])} · {doc["population"]} people · '
         f'team sheets issued on {e(str(doc["sheets_issued_on"]))} to {doc["managers_with_sheets"]} managers first</p>',
         '<div class="tiles">',
         f'<div class="tile"><div class="n">{sum(f["status"] == "red" for f in doc["findings"])}</div><div class="l">{dot("red")}Red findings</div></div>',
         f'<div class="tile"><div class="n">{e(rg(m["staying_low"], m["staying_high"], c))}</div><div class="l">Staying as you are, a year</div></div>',
         f'<div class="tile"><div class="n">{e(rg(m["fixing_low"], m["fixing_high"], c))}</div><div class="l">Fixing, a year in pay lifts</div></div>',
         f'<div class="tile"><div class="n">{len(doc["excluded"])}</div><div class="l">Priced findings listed but left out of the headline</div></div></div>',
         '<h2>Summary</h2><div class="panel">']
    o += [f'<div class="insight"><div></div><div><p>{e(t)}</p><p class="ids">{e(", ".join(ids))}</p></div></div>' for t, ids in lines(doc)]
    o += ['</div>', f'<h2>Maturity by pack</h2><div class="panel">{maturity_chart(doc)}<p class="basis">{e(doc["score_rule"])}</p>',
          '<details><summary>Findings behind each score</summary><table><tr><th>Pack</th><th>Score</th><th>Findings</th></tr>']
    o += [f'<tr><td>{e(p["label"])}</td><td class="num">{"" if p["score"] is None else p["score"]}</td><td>'
          + ", ".join(f'{dot(f["status"])} {e(f["id"])}' + ("*" if f["support_mark"] else "") for f in p["findings"]) + '</td></tr>'
          for p in doc["packs"]]
    o += ['<tr><td colspan="3" class="ids">* the map only partly supports this check from the catalog alone; confirm the data before acting.</td></tr>']
    o += ['</table></details></div>', '<h2>Operating model signals</h2><div class="panel"><table>']
    o += [f'<tr><td>{dot(s["status"])} {e(s["label"])}</td><td class="num">{e(s["value"])}</td><td class="ids">{e(s["id"])}{"*" if s["support_mark"] else ""}</td></tr>'
          for s in doc["signals"]]
    o += ['</table></div>', '<h2>Findings</h2><div class="cards">']
    for f in doc["findings"]:
        p = f["price"]
        cost = (e(split(p, c)) + f' <span class="ids">({e(p["basis"])} basis)</span>'
                + ("" if p["in_total"] else f'<br><span class="ids">Left out of the headline: {e(p["excluded_because"])}</span>')
                if p else f'Not priced. <span class="ids">{e(f["not_priced"] or "")}</span>')
        o.append(f'<article class="card"><header><div><h3>{e(f["title"])}</h3><p class="sub">{e(f["id"])} · {e(f["pack"])} · measured {e(f["metric"])}</p></div>'
                 f'<span class="pill">{dot(f["status"])}{e(f["status"].title())}</span></header>'
                 f'<div class="why"><div><b>Why it matters</b>{e(f["why"] or "")}</div><div><b>What to do</b>{e(f["todo"] or "")}</div>'
                 f'<div style="grid-column:1/-1"><b>Who can fix</b>{e(f["owner"])}</div>'
                 f'<div><b>Verdict</b>{e(f["verdict"] or "")}</div><div><b>Yearly cost</b>{cost}</div></div>'
                 + "".join(f'<p class="ids">{e(t)}</p>' for t in f["fair"])
                 + (f'<p class="ids">{f["annotated"]} of the teams behind this finding carry an annotation; they are still counted.</p>'
                    if f["annotated"] else "")
                 + (f'<p class="flag">Partly supported: {e(f["support_mark"])}.</p>' if f["support_mark"] else "") + '</article>')
    o.append('</div>')   # end of the findings cards
    if doc["interview"]:
        o.append('<h2>Interview</h2><div class="panel"><p class="basis">The answers reorder findings and never change a status.</p><ul>'
                 + "".join(f'<li>{e(w["question"])} {e(w["answer"])}: {e(w["why"])}</li>' for w in doc["interview"]["why"])
                 + "".join(f'<li>Skipped {e(c)}: {e(why)}</li>' for c, why in doc["interview"]["skipped"].items()) + '</ul></div>')
    o.append(f'<p class="muted">{e(doc["pay_definition"])} This pack names no person and carries no detail rows.</p>'
             f'</main><div id="tip"></div><script>{JS}</script></body></html>')
    return "".join(o)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("results"), ap.add_argument("extract"), ap.add_argument("sheets_dir")
    ap.add_argument("--today", required=True)
    ap.add_argument("--currency", default="GBP")
    ap.add_argument("--format", choices=("md", "json", "html"), default="md")
    a = ap.parse_args(argv)
    import datetime
    if a.today > datetime.date.today().isoformat():
        sys.exit(f"board pack not generated: --today {a.today} is after the real date, and the team sheet gate needs the real date")
    try:
        doc = build(json.load(open(a.results, encoding="utf-8")), engine.read_tsv(a.extract), a.sheets_dir, a.today,
                    currency=a.currency)
    except BoardPackBlocked as err:
        sys.exit(f"board pack not generated: {err}")
    sys.stdout.write(json.dumps(doc, indent=1) + "\n" if a.format == "json" else html_page(doc) if a.format == "html"
                     else markdown(doc))


if __name__ == "__main__":
    main()
