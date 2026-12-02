"""Fix plan per finding, from the map chain (ASM-008).

    python3 assessment/fixplan/plan.py results.json > plans.md
    python3 assessment/fixplan/plan.py results.json --format json > plans.json
    python3 assessment/fixplan/plan.py results.json --format html > plans.html   # same, as a visual page

For every red or amber finding from the people-side packs (engine.py results), the
plan names what to change and how, step by step, each step taken from one row of
data/chain.parquet (MAP-007):

- object: the catalog table the step changes (one of the chain row's tables)
- process: the business process (bp_id) and the API operation (op_id) that carry it
- domains: the security domains that secure that table, among the row's domains
- role: the security groups the map says may initiate that process (the chain's
  initiators), never "the manager" by default
- evidence: whether the step is evidenced or inferred, and which hops are inferred

Templates are in fixes.json. The builder refuses (FixPlanError) a template that
points at a process not in the chain, at a forbidden process or operation (termination, job
change and the other per-person processes), or at a step with no role in the map,
so a plan never drafts a termination, a job change or a list of people or roles.
Org design plans stop at the organisation and carry the consultation duty when
headcount reduction is implied. Plans hold no worker data: only the finding's id,
status and metric are copied from results.json."""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
FIXES = HERE / "fixes.json"
PEOPLE_PACKS = ("org_design", "job_architecture", "reward", "pay_equity", "data_quality")
EXPLORER = "https://workday-data-map.wdmap.workers.dev/"
HOPS = ("src_table", "src_table_to_bp", "src_bp", "src_bp_to_op", "src_op", "src_domains")
GRADE_ORDER = {"A": 0, "B": 1, "C": 2, "D": 3}


class FixPlanError(ValueError):
    """A template cannot be turned into a plan from the map."""


def load_map(data_dir):
    import duckdb
    con = duckdb.connect()
    chain = con.execute(f"select * from read_parquet('{Path(data_dir) / 'chain.parquet'}') where bp_id is not null and op_id is not null").fetchdf()
    rows = {}
    for r in chain.to_dict("records"):
        rows.setdefault((r["bp_id"], r["op_id"]), []).append(r)
    doms = {}
    for t, d in con.execute(f"select distinct table_name, domain from read_parquet('{Path(data_dir) / 'domains.parquet'}')").fetchall():
        doms.setdefault(t, set()).add(d)
    return rows, doms


def roles(row):
    """Initiating groups from the map; entries like '(launched by parent BP)' are not roles."""
    return [g for g in (row.get("initiators") if row.get("initiators") is not None else []) if g and not str(g).startswith("(")]


def _tables(row):
    return list(row["table_ids"]) if row.get("table_ids") is not None else ([row["table_id"]] if row.get("table_id") else [])


def pick_row(rows, obj):
    """Best-evidenced chain row for (bp, op) whose tables include the object; ties go to the lowest id."""
    fit = [r for r in rows if obj in _tables(r)]
    return min(fit, key=lambda r: (GRADE_ORDER.get(r["evidence_grade"], 9), str(r["id"]))) if fit else None


def is_forbidden_op(op, forbidden):
    return op in forbidden["ops"] or any(op.startswith(p) for p in forbidden["op_prefixes"])


def build_step(n, tpl, chain, doms, forbidden):
    bp, op, obj = tpl["bp_id"], tpl["op_id"], tpl["object"]
    if bp in forbidden["bps"]:
        raise FixPlanError(f"{bp} is a per-person process; a fix plan may not draft it")
    if is_forbidden_op(op, forbidden):
        raise FixPlanError(f"{op} is a per-person operation (pay, job change or termination); a fix plan may not draft it")
    rows = chain.get((bp, op))
    if not rows:
        raise FixPlanError(f"no chain row for {bp} -> {op}")
    row = pick_row(rows, obj)
    if row is None:
        tables = sorted({t for r in rows for t in _tables(r)})
        raise FixPlanError(f"{obj} is not one of the tables the chain links to {bp}: {tables}")
    who = roles(row)
    if tpl.get("initiators_only"):
        who = [g for g in who if g in tpl["initiators_only"]]
    if not who:
        raise FixPlanError(f"the map names no permitted initiating group for {bp}")
    row_doms = list(row["domain_ids"]) if row.get("domain_ids") is not None else []
    secured = sorted(d for d in row_doms if d in doms.get(obj, set()))
    inferred = [h[4:] for h in HOPS if row.get(h) == "inferred"]
    return {
        "step": n, "action": tpl["action"],
        "object": obj, "bp_id": bp, "bp_name": row["bp_name"], "op_id": op,
        "domains": secured or row_doms,
        "domains_basis": "domains that secure the object" if secured else "all domains on the chain row (none secures the object directly)",
        "role": who,
        "approvers": [g for g in (row.get("approvers") if row.get("approvers") is not None else []) if g and not str(g).startswith("(")],
        "evidence": "evidenced" if not inferred else "inferred",
        "inferred_hops": inferred, "evidence_grade": row["evidence_grade"], "confidence": row["confidence"],
        "chain_id": row["id"],
        "explorer": {"process": f"{EXPLORER}#processes/{bp}", "object": f"{EXPLORER}#tables/{obj}",
                     "sql": f"select table_ids, bp_name, op_id, domain_ids, initiators, evidence_grade from chain where id = '{row['id']}';"},
    }


def build(results, data_dir=REPO / "data", fixes=None):
    fixes = fixes or json.load(open(FIXES, encoding="utf-8"))
    chain, doms = load_map(data_dir)
    forbidden = {"bps": set(fixes["forbidden_bps"]), "ops": set(fixes.get("forbidden_ops", [])),
                 "op_prefixes": tuple(fixes.get("forbidden_op_prefixes", []))}
    plans = []
    for r in results["results"]:
        if r.get("pack") not in PEOPLE_PACKS or r.get("status") not in ("red", "amber"):
            continue
        tpl = fixes["fixes"].get(r["id"])
        if tpl is None:
            raise FixPlanError(f"{r['id']}: no fix template in fixes.json")
        steps = [build_step(i, s, chain, doms, forbidden) for i, s in enumerate(tpl["steps"], 1)]
        plans.append({
            "finding": r["id"], "title": r["title"], "pack": r["pack"], "status": r["status"],
            "metric": r.get("metric"), "catalogue_ref": r.get("catalogue_ref"),
            "why_it_matters": r.get("why_it_matters"), "fix_hint": r.get("fix_hint"),
            "steps": steps,
            "configuration": tpl.get("config", []),
            "consultation": fixes["consultation_text"] if tpl.get("consultation") else None,
            "inferred_steps": sum(s["evidence"] == "inferred" for s in steps),
        })
    return {"as_of": results.get("as_of"), "fixes_version": fixes["version"], "plans": plans}


def markdown(doc):
    out = [f"# Fix plans ({len(doc['plans'])} findings, as of {doc['as_of']})", "",
           "Each step is one row of the map chain: the table it changes, the business process and API operation that carry "
           "the change, the security domains on that table, and the groups the map says may start it. "
           "**Inferred** means at least one link in that row comes from the knowledge base's inference rather than "
           "documentation or a live system; check it before acting. No plan names people, and none drafts a termination "
           "or a job change.", ""]
    for p in doc["plans"]:
        out += [f"## {p['finding']}: {p['title']} ({p['status']})", "",
                f"**Why it matters.** {p['why_it_matters']}", ""]
        if p["consultation"]:
            out += [f"> **Consultation duty.** {p['consultation']}", ""]
        for s in p["steps"]:
            hops = f" (inferred: {', '.join(s['inferred_hops'])})" if s["inferred_hops"] else ""
            out += [f"{s['step']}. {s['action']}",
                    f"   - Object: [`{s['object']}`]({s['explorer']['object']})",
                    f"   - Process: [{s['bp_name']}]({s['explorer']['process']}) via `{s['op_id']}`",
                    f"   - Security domains: {', '.join(s['domains'])}",
                    f"   - Who may start it: {', '.join(s['role'])}" + (f"; approved by {', '.join(s['approvers'])}" if s["approvers"] else ""),
                    f"   - Evidence: {s['evidence']}, grade {s['evidence_grade']}, confidence {s['confidence']}{hops}",
                    f"   - Trace in the explorer's SQL tab: `{s['explorer']['sql']}`"]
        for c in p["configuration"]:
            out.append(f"- Configuration outside a business process: `{c['op']}`, to {c['what']}. The map has no role for it; your security administrator grants it.")
        out.append("")
    return "\n".join(out) + "\n"


FLOW_CSS = """
.flow{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:0;margin-top:12px;align-items:stretch}
.hop{position:relative;background:var(--bg);border:1px solid var(--rule);border-radius:10px;padding:8px 10px;margin-right:14px;font-size:13px;min-width:0;overflow-wrap:anywhere}
.hop:not(:last-child)::after{content:"";position:absolute;right:-12px;top:50%;width:10px;height:2px;background:var(--ink-2)}
.hop b{display:block;font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:var(--ink-2);margin-bottom:2px}
.hop a{color:var(--accent)}.hop.inf{border-style:dashed}
.step{border-top:1px solid var(--rule);padding-top:12px;margin-top:12px}.step:first-of-type{border-top:0}
.callout{border-left:3px solid var(--warning);padding:8px 12px;background:var(--bg);border-radius:0 8px 8px 0;font-size:14px;margin-top:12px}
code{font-size:12px;overflow-wrap:anywhere;word-break:break-word}.basis{overflow-wrap:anywhere}
@media (max-width:760px){.flow{grid-template-columns:minmax(0,1fr)}.hop{margin:0 0 12px}.hop:not(:last-child)::after{right:auto;left:50%;top:auto;bottom:-11px;width:2px;height:10px}}
"""


def html_page(doc):
    """The plans as one self-contained page, in the assessment report's style: one card per finding,
    each step drawn as the chain it follows (object, process, operation, domains, who may start it)."""
    import html as h
    sys.path.insert(0, str(HERE.parent))
    from report_html import CSS, LABEL, dot
    e = h.escape
    ps = doc["plans"]
    n_steps = sum(len(p["steps"]) for p in ps)
    n_inf = sum(p["inferred_steps"] for p in ps)
    o = ['<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
         f'<title>Fix plans</title><style>{CSS}{FLOW_CSS}</style></head><body><main>',
         f'<h1>Fix plans</h1><p class="sub">As of {e(str(doc["as_of"]))} · one plan per red or amber finding, built from the map chain</p>'
         '<div class="tiles">',
         f'<div class="tile"><div class="n">{len(ps)}</div><div class="l">Findings with a plan</div></div>',
         f'<div class="tile"><div class="n">{n_steps}</div><div class="l">Steps</div></div>',
         f'<div class="tile"><div class="n">{n_inf}</div><div class="l">Steps resting on an inferred link</div></div>',
         f'<div class="tile"><div class="n">{sum(1 for p in ps if p["consultation"])}</div><div class="l">Plans with a consultation duty</div></div></div>',
         '<p class="muted">Each step follows one row of the map: the table it changes, the business process and API operation '
         'that carry the change, the security domains on that table, and the groups the map says may start it. A dashed box is '
         'an inferred link: check it before acting. No plan names people, and none drafts a termination or a job change.</p>',
         '<div class="cards">']
    for p in ps:
        o.append(f'<article class="card" id="{e(p["finding"])}"><header><div><h3>{e(p["title"])}</h3>'
                 f'<p class="sub">{e(p["finding"])} · {e(p["pack"].replace("_", " "))}</p></div>'
                 f'<span class="pill">{dot(p["status"])}{LABEL[p["status"]]}</span></header>'
                 f'<div class="why"><div><b>Why it matters</b>{e(p["why_it_matters"] or "")}</div>'
                 f'<div><b>What to do</b>{e(p["fix_hint"] or "")}</div></div>')
        if p["consultation"]:
            o.append(f'<div class="callout"><b>Consultation duty.</b> {e(p["consultation"])}</div>')
        for s in p["steps"]:
            inf = set(s["inferred_hops"])
            cls = lambda *hops: "hop inf" if inf & set(hops) else "hop"
            o.append(f'<div class="step"><p style="margin:0"><span class="k">Step {s["step"]}.</span> {e(s["action"])}</p><div class="flow">'
                     f'<div class="{cls("table")}"><b>Object</b><a href="{e(s["explorer"]["object"])}">{e(s["object"])}</a></div>'
                     f'<div class="{cls("table_to_bp", "bp")}"><b>Process</b><a href="{e(s["explorer"]["process"])}">{e(s["bp_name"])}</a></div>'
                     f'<div class="{cls("bp_to_op", "op")}"><b>Operation</b><code>{e(s["op_id"])}</code></div>'
                     f'<div class="{cls("domains")}"><b>Security domains</b>{e(", ".join(s["domains"]))}</div>'
                     f'<div class="hop"><b>Who may start it</b>{e(", ".join(s["role"]))}</div></div>'
                     f'<p class="basis">Evidence: {e(s["evidence"])}, grade {e(s["evidence_grade"])}, confidence {e(str(s["confidence"]))}'
                     + (f' (inferred: {e(", ".join(s["inferred_hops"]))})' if s["inferred_hops"] else "")
                     + (f' · approved by {e(", ".join(s["approvers"]))}' if s["approvers"] else "")
                     + f' · trace in the explorer\'s SQL tab: <code>{e(s["explorer"]["sql"])}</code></p></div>')
        for c in p["configuration"]:
            o.append(f'<p class="basis">Configuration outside a business process: <code>{e(c["op"])}</code>, to {e(c["what"])}. '
                     'The map has no role for it; your security administrator grants it.</p>')
        o.append('</article>')
    o.append('</div></main></body></html>')
    return "".join(o)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--data-dir", default=str(REPO / "data"))
    ap.add_argument("--format", choices=("md", "json", "html"), default="md")
    a = ap.parse_args(argv)
    doc = build(json.load(open(a.results, encoding="utf-8")), a.data_dir)
    out = {"json": lambda d: json.dumps(d, indent=1, ensure_ascii=False, default=str) + "\n", "md": markdown, "html": html_page}
    sys.stdout.write(out[a.format](doc))


if __name__ == "__main__":
    main()
