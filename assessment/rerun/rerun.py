#!/usr/bin/env python3
"""Rerun the checks and diff the results between snapshots and between Workday releases (ASM-012).

A one-off review goes stale. Rerun the same pack on each new snapshot, compare it with the last run, and see which
findings are new, resolved or unchanged; and when Workday ships a release (R1, R2), see which checks the catalog
change touches.

usage:
  rerun.py run PACK.json EXTRACT.tsv AS_OF OUT.json [--prior LAST.json]   run a pack, guarded against LAST (ASM-003)
  rerun.py diff LAST.json NEW.json [md|json]                              new, resolved and unchanged findings
  rerun.py catalog-snapshot LABEL OUT.json [--data DIR]                   the catalog's columns and operations now
  rerun.py catalog-diff OLD.json NEW.json [md|json]                       what changed between releases, by check

Diffs pass through the ASM-003 rule: a diff is only made between two runs where the second was run with the first as
`prior`, so every figure it compares was released under the differencing guard; a figure withheld in either run is
reported as withheld, never as a change, and group rows are compared only where both runs released them.
Run it where the extracts live (the private snapshot store, ASM-005); nothing here reaches the tenant.
"""
import argparse, csv, datetime, json, pathlib, re, sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
import engine  # noqa: E402

SEVERITY = {"green": 0, "amber": 1, "red": 2}
CHECKS_CSV = ROOT / "kb" / "library" / "assessment" / "checks.csv"
SEP = " | "


# ---------- findings between two runs ----------

def _state(a, b):
    """a, b: a check's result in the last and the new run (either may be None)."""
    if b is None:
        return "dropped"
    if b["status"] == "not_assessable":
        return "withheld"
    if a is None:
        return "new" if b["status"] in ("red", "amber") else "added_clear"
    if a["status"] == "not_assessable":
        return "now_assessable"
    sa, sb = SEVERITY[a["status"]], SEVERITY[b["status"]]
    if sa == 0 and sb > 0:
        return "new"
    if sa > 0 and sb == 0:
        return "resolved"
    if sb > sa:
        return "worse"
    if sb < sa:
        return "better"
    return "unchanged"


def _groups(a, b):
    """Group rows released in both runs, with the change in size and in each other number. Rows released in only
    one run are counted, never compared."""
    cell = engine._cell
    old = {cell(d): d for d in (a or {}).get("detail", []) if "n" in d}
    new = {cell(d): d for d in (b or {}).get("detail", []) if "n" in d}
    both = []
    for k in sorted(set(old) & set(new)):
        o, n = old[k], new[k]
        label = {x: v for x, v in n.items() if isinstance(v, str)}
        moved = {x: round(n[x] - o[x], 4) for x in n
                 if x in o and isinstance(n[x], (int, float)) and not isinstance(n[x], bool) and isinstance(o[x], (int, float))
                 and n[x] != o[x]}
        if moved:
            both.append(dict(label, change=moved))
    return {"changed": both, "only_last": len(set(old) - set(new)), "only_new": len(set(new) - set(old))}


def diff_findings(last, new):
    """Compare two run_pack results. `new` must have been run with `last` as prior (ASM-003)."""
    if last.get("pack") != new.get("pack"):
        raise ValueError("the two runs are of different packs")
    priv = new.get("privacy")
    if not priv or "privacy" not in last or priv.get("prior_digest") != engine.privacy_digest(last):
        raise ValueError("the new run was not made with the last run as prior, so its figures were not guarded "
                         "against it: rerun it with --prior LAST.json (ASM-003)")
    if priv.get("min_cohort") != last["privacy"].get("min_cohort"):
        raise ValueError("the two runs use different minimum cohorts, so their figures are not comparable")
    guarded = {e["check"] for e in new.get("suppression_log", []) if "earlier run" in e["reason"]}
    a = {r["id"]: r for r in last["results"]}
    b = {r["id"]: r for r in new["results"]}
    rows = []
    for cid in list(b) + [c for c in a if c not in b]:
        x, y = a.get(cid), b.get(cid)
        st = _state(x, y)
        if cid in guarded and st not in ("dropped", "withheld"):
            st = "withheld"  # groups were hidden to stop the runs being subtracted: what is left is not like for like
        r = {"id": cid, "title": (y or x)["title"], "state": st,
             "last_status": x["status"] if x else None, "new_status": y["status"] if y else None,
             "why_it_matters": (y or x).get("why_it_matters"), "fix_hint": (y or x).get("fix_hint")}
        if st not in ("withheld", "dropped", "now_assessable") and x and y and x["metric"] is not None and y["metric"] is not None:
            r.update(last_metric=x["metric"], new_metric=y["metric"], metric_change=round(y["metric"] - x["metric"], 4))
        if st == "withheld":
            r["note"] = ("groups were hidden so the two runs cannot be subtracted, so the figures are not compared"
                         if cid in guarded else y.get("note") or "not assessable in the new run, so it is not compared")
        else:
            g = _groups(x, y)
            if (y or {}).get("grouped_by_special_category") or (x or {}).get("grouped_by_special_category"):
                g["changed"] = len(g["changed"])  # group labels are special-category values: counts only
            if g["changed"] or g["only_last"] or g["only_new"]:
                r["groups"] = g
        rows.append(r)
    counts = {s: sum(r["state"] == s for r in rows) for s in
              ("new", "resolved", "worse", "better", "unchanged", "withheld", "now_assessable", "added_clear", "dropped")}
    return {"pack": new["pack"], "last_as_of": last["as_of"], "new_as_of": new["as_of"],
            "population": {"last": last.get("population"), "new": new.get("population")},
            "counts": counts, "findings": rows, "suppression_log": new.get("suppression_log", [])}


# ---------- catalog between releases ----------

def catalog_snapshot(label, data_dir=ROOT / "data"):
    """The catalog's column refs and API operations as one JSON document, kept per Workday release."""
    import duckdb
    d = pathlib.Path(data_dir)
    cols = [f"{t}.{c}" for t, c in duckdb.read_parquet(str(d / "columns.parquet")).project("table_name, column_name").fetchall()]
    ops = [canonical_op(s, n) for s, n in duckdb.read_parquet(str(d / "apis.parquet")).project("segment, name").fetchall()]
    return {"release": label, "taken": datetime.date.today().isoformat(),
            "column_refs": sorted(set(cols)), "op_ids": sorted(set(ops))}


def canonical_op(segment, name):
    """One spelling for an operation: the map stores `Human Resources` / `human_resources_get_organizations`, the
    check catalogue `Human_Resources.get_organizations`. Both become `human_resources.get_organizations`."""
    seg = re.sub(r"[\s-]+", "_", segment.strip()).lower()
    n = name.strip().lower()
    return f"{seg}.{n[len(seg) + 1:] if n.startswith(seg + '_') else n}"


def _canon(op):
    seg, _, name = op.partition(".")
    return canonical_op(seg, name)


def _split(cell):
    return [v.strip() for v in (cell or "").split("|") if v.strip()]


def catalog_diff(old, new, checks_csv=CHECKS_CSV):
    """What changed in the catalog, and each check it touches: a column or operation a check reads that went away,
    and new columns on the tables a check reads (worth a look: a check may now be able to use them)."""
    oc, nc = set(old["column_refs"]), set(new["column_refs"])
    oo, no = {_canon(o) for o in old["op_ids"]}, {_canon(o) for o in new["op_ids"]}
    removed_cols, added_cols = sorted(oc - nc), sorted(nc - oc)
    removed_ops = sorted(o for o in old["op_ids"] if _canon(o) not in no)
    added_ops = sorted(o for o in new["op_ids"] if _canon(o) not in oo)
    added_by_table = {}
    for c in added_cols:
        added_by_table.setdefault(c.split(".", 1)[0], []).append(c)
    with open(checks_csv, newline="", encoding="utf-8") as f:
        checks = list(csv.DictReader(f))
    affected = []
    for c in checks:
        refs, ops, tables = _split(c["column_refs"]), _split(c["op_ids"]), _split(c["tables"])
        lost = [r for r in refs if r in oc and r not in nc]
        lost_ops = [o for o in ops if _canon(o) in oo and _canon(o) not in no]
        gained = sorted(x for t in tables for x in added_by_table.get(t, []))
        if lost or lost_ops or gained:
            affected.append({"check": c["check_id"], "pack": c["pack"], "title": c["check"],
                             "impact": "breaks" if lost or lost_ops else "review",
                             "columns_removed": lost, "operations_removed": lost_ops, "new_columns_on_its_tables": gained})
    affected.sort(key=lambda a: (a["impact"] != "breaks", a["check"]))
    return {"from": old["release"], "to": new["release"],
            "columns": {"removed": removed_cols, "added": len(added_cols)},
            "operations": {"removed": removed_ops, "added": added_ops},
            "checks_affected": affected,
            "checks_broken": sum(a["impact"] == "breaks" for a in affected)}


# ---------- rendering ----------

LABEL = {"new": "New", "resolved": "Resolved", "worse": "Worse", "better": "Better", "unchanged": "Unchanged",
         "withheld": "Withheld", "now_assessable": "Now assessable", "added_clear": "New check, clear", "dropped": "Dropped"}


def findings_md(d):
    c = d["counts"]
    out = [f"# What changed: {d['pack']}, {d['last_as_of']} to {d['new_as_of']}", "",
           "## Key insights", ""]
    if c["new"] or c["worse"]:
        out.append(f"- **{c['new'] + c['worse']} findings need attention:** {c['new']} new and {c['worse']} worse since the "
                   "last run. Each is listed first below with why it matters and what to do.")
    if c["resolved"] or c["better"]:
        out.append(f"- **{c['resolved'] + c['better']} improved:** {c['resolved']} resolved and {c['better']} better. "
                   "Keep the fix in place: a resolved finding that comes back in the next run shows a process gap, not a one-off.")
    out.append(f"- **{c['unchanged']} unchanged.** A finding unchanged across runs has an owner problem more often than a data one.")
    if c["withheld"]:
        out.append(f"- **{c['withheld']} withheld:** their figures could be subtracted from the last run to reveal a small group, "
                   "or they could not be assessed, so they are not compared (ASM-003).")
    order = ["new", "worse", "resolved", "better", "now_assessable", "withheld", "unchanged", "added_clear", "dropped"]
    out += ["", "## Findings", "", "| Check | Change | Last | Now | Metric change |", "|---|---|---|---|---|"]
    for r in sorted(d["findings"], key=lambda r: order.index(r["state"])):
        mc = "" if "metric_change" not in r else f"{r['last_metric']} to {r['new_metric']} ({r['metric_change']:+g})"
        out.append(f"| {r['id']} {r['title']} | {LABEL[r['state']]} | {r['last_status'] or '–'} | {r['new_status'] or '–'} | {mc} |")
    for r in d["findings"]:
        if r["state"] in ("new", "worse"):
            out += ["", f"### {r['id']}: {r['title']} ({LABEL[r['state']].lower()})", "",
                    f"**Why it matters:** {r.get('why_it_matters') or ''}", "", f"**What to do:** {r.get('fix_hint') or ''}"]
    return "\n".join(out) + "\n"


def catalog_md(d):
    out = [f"# Catalog change: {d['from']} to {d['to']}", "", "## Key insights", "",
           f"- **{d['checks_broken']} checks lose a column or operation they read.** Each needs a new read path before the "
           "next run, or it will report not assessable.",
           f"- **{len(d['columns']['removed'])} columns removed, {d['columns']['added']} added; "
           f"{len(d['operations']['removed'])} operations removed, {len(d['operations']['added'])} added.**",
           "- **Checks marked review** read a table that gained columns: a new field may let them say more.", "",
           "## Checks affected", "", "| Check | Impact | Removed | New columns on its tables |", "|---|---|---|---|"]
    for a in d["checks_affected"]:
        out.append(f"| {a['check']} {a['title']} | {a['impact']} | {', '.join(a['columns_removed'] + a['operations_removed']) or '–'} | "
                   f"{len(a['new_columns_on_its_tables']) or '–'} |")
    return "\n".join(out) + "\n"


def _load(p):
    return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("pack"), r.add_argument("extract"), r.add_argument("as_of"), r.add_argument("out")
    r.add_argument("--prior"), r.add_argument("--answers", help="the guided interview answers used for the last run")
    d = sub.add_parser("diff")
    d.add_argument("last"), d.add_argument("new"), d.add_argument("fmt", nargs="?", default="md", choices=("md", "json"))
    c = sub.add_parser("catalog-snapshot")
    c.add_argument("label"), c.add_argument("out"), c.add_argument("--data", default=str(ROOT / "data"))
    cd = sub.add_parser("catalog-diff")
    cd.add_argument("old"), cd.add_argument("new"), cd.add_argument("fmt", nargs="?", default="md", choices=("md", "json"))
    a = ap.parse_args(argv)
    if a.cmd == "run":
        res = engine.run_pack(_load(a.pack), engine.read_tsv(a.extract), a.as_of,
                              answers=_load(a.answers) if a.answers else None, prior=_load(a.prior) if a.prior else None)
        pathlib.Path(a.out).write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    elif a.cmd == "diff":
        out = diff_findings(_load(a.last), _load(a.new))
        sys.stdout.write(json.dumps(out, indent=1) + "\n" if a.fmt == "json" else findings_md(out))
    elif a.cmd == "catalog-snapshot":
        pathlib.Path(a.out).write_text(json.dumps(catalog_snapshot(a.label, a.data), indent=1) + "\n", encoding="utf-8")
    else:
        out = catalog_diff(_load(a.old), _load(a.new))
        sys.stdout.write(json.dumps(out, indent=1) + "\n" if a.fmt == "json" else catalog_md(out))


if __name__ == "__main__":
    main(sys.argv[1:])
