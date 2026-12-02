"""The two KB-contract libraries that are not Workday knowledge bases (MAP-018):
the assessment check catalogue and the integration concept library.

kb.validate runs the ordinary contract checks on them (manifest, hashes, key
format and resolution) and then the extra section here:

- assessment: per check, how many data needs (tables, columns) and read sources
  (op_ids, typed data sources) resolve in the map, a map_support value computed
  from that, and every check where it disagrees with the hand-written label.
- integration: per concept, whether its Workday sources resolve in the map, the
  concepts with no source in the core catalog, and the operations the API
  catalog does not list.

Computed map_support for a check (RULES, shown in the report too):
  supported   every table and column resolves, none of the tables is a stub
              (3 columns or fewer), nothing is listed in not_in_catalog, and at
              least one read source is usable (an op_id that resolves, or wql:)
  not_in_map  no table or column resolves
  partial     anything in between
  derived checks (derived_from, no data needs of their own): supported when
  every check they combine is, not_in_map when none is in the map, else
  partial; '*' means every non-derived check.

The setup layer (ASM-006): setup_objects.csv names the configuration objects the
checks need beyond the catalog (grade ranges, business process definitions and
steps, security policies, and so on), each with its read path and how far that
path is evidenced (evidenced in a live system, documented by Workday, or none).
A check's setup_needed lists them. map_support_with_setup is the computed value
once the setup layer is read:
  supported   already supported, or every setup object it needs has a read path
              (evidenced or documented)
  partial     some of them do, or the check was partial and none does
  derived checks combine the with-setup values of the checks they name."""
import csv
from pathlib import Path

from kb.keys import MULTI_SEP, REPO

ROOT = REPO / "kb" / "library"
LIBRARIES = ("assessment", "integration")
STUB_MAX_COLUMNS = 3
ORDER = {"supported": 2, "partial": 1, "not_in_map": 0}
READABLE = ("evidenced", "documented")
EVIDENCE = ("evidenced", "documented", "none")
SETUP_RULES = ("with the setup layer: supported when already supported or when every setup object the check needs "
               "has a read path (evidenced or documented); partial when only some do; derived checks combine the "
               "with-setup values of the checks they name.")
RULES = ("supported: every table and column resolves, no stub table, nothing listed as not in the catalog, "
         "and an op_id that resolves or a WQL source; not_in_map: no table or column resolves; partial: in between; "
         "derived checks are supported when every check they combine is, not_in_map when none is in the map, else partial.")


def kb_dir(lib: str) -> Path:
    if lib not in LIBRARIES:
        raise KeyError(f"unknown library {lib!r}; expected one of {LIBRARIES}")
    return ROOT / lib


def _vals(cell):
    return [v for v in (cell or "").split(MULTI_SEP) if v]


def _read(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _n_columns(data_dir):
    import pyarrow.parquet as pq
    t = pq.read_table(Path(data_dir) / "tables.parquet", columns=["table_name", "n_columns"]).to_pydict()
    return dict(zip(t["table_name"], t["n_columns"]))


def check_support(rows, resolver, n_columns):
    """Per check: resolution counts and the computed map_support."""
    out = {}
    for r in rows:
        tables, cols = _vals(r["tables"]), _vals(r["column_refs"])
        ops, srcs = _vals(r["op_ids"]), _vals(r["data_sources"])
        t_ok = [t for t in tables if resolver.resolves("table_id", t)]
        c_ok = [c for c in cols if resolver.resolves("column_ref", c)]
        o_ok = [o for o in ops if resolver.resolves("op_id", o)]
        stubs = [t for t in t_ok if n_columns.get(t, 0) <= STUB_MAX_COLUMNS]
        usable_read = bool(o_ok) or any(s.startswith("wql:") for s in srcs)
        e = {"check_id": r["check_id"], "pack": r["pack"],
             "tables": len(tables), "tables_resolved": len(t_ok), "stub_tables": stubs,
             "columns": len(cols), "columns_resolved": len(c_ok),
             "op_ids": len(ops), "op_ids_resolved": len(o_ok), "other_sources": srcs,
             "not_in_catalog": r["not_in_catalog"], "derived_from": _vals(r["derived_from"]),
             "stated": r["map_support_stated"]}
        if e["derived_from"] and not tables and not cols:
            e["computed"] = None
        elif not t_ok and not c_ok:
            e["computed"] = "not_in_map"
        elif (len(t_ok) == len(tables) and len(c_ok) == len(cols) and not stubs
              and not r["not_in_catalog"].strip() and usable_read):
            e["computed"] = "supported"
        else:
            e["computed"] = "partial"
        out[r["check_id"]] = e
    _resolve_derived(out, "computed")
    return list(out.values())


def _resolve_derived(out, key):
    """Fill out[k][key] for derived checks (key is None) from the checks they name."""
    plain = [k for k, e in out.items() if not e["derived_from"]]
    # Derived checks can name other derived checks, in any file order: resolve until nothing changes.
    # A check left unresolved (a cycle, or only unknown references) counts as not_in_map.
    pending = [e for e in out.values() if e[key] is None]
    while pending:
        progress = False
        for e in pending:
            refs = [k for k in (plain if e["derived_from"] == ["*"] else e["derived_from"]) if k in out]
            if any(out[k][key] is None for k in refs):
                continue
            vals = [out[k][key] for k in refs]
            e[key] = (vals[0] if vals and len(set(vals)) == 1 else "partial" if vals else "not_in_map")
            progress = True
        pending = [e for e in pending if e[key] is None]
        if not progress:
            for e in pending:
                e[key] = "not_in_map"
                e["cycle"] = True
            break


def setup_objects(rows, resolver, n_columns):
    """Per setup object: how its catalog keys resolve and whether it has a read path."""
    out = {}
    for r in rows:
        tables, ops = _vals(r["tables"]), _vals(r["op_ids"])
        t_ok = [t for t in tables if resolver.resolves("table_id", t)]
        out[r["setup_id"]] = {
            "setup_id": r["setup_id"], "name": r["name"], "area": r["area"], "evidence": r["evidence"],
            "readable": r["evidence"] in READABLE, "source": r["source"],
            "evidence_areas": _vals(r.get("evidence_areas")) or (["all"] if r["evidence"] == "evidenced" else []),
            "tables": len(tables), "tables_resolved": len(t_ok),
            "stub_tables": [t for t in t_ok if n_columns.get(t, 0) <= STUB_MAX_COLUMNS],
            "op_ids": len(ops), "op_ids_resolved": sum(resolver.resolves("op_id", o) for o in ops),
            "data_sources": _vals(r["data_sources"]), "read_path": r["read_path"], "limits": r["limits"]}
    return out


def _evidenced_for(s, pack):
    """An evidenced read path counts as evidence for a check only in the areas it was read for."""
    return s["evidence"] == "evidenced" and ("all" in s["evidence_areas"] or pack in s["evidence_areas"])


def with_setup(checks, needed, setup):
    """Add map_support_with_setup, the setup basis and the setup gaps to each check (ASM-006).

    An unknown setup id counts as a gap (never as readable). A derived check combines the
    with-setup values of the checks it names; setup_needed on a derived check is refused by
    validation, and ignored here."""
    out = {c["check_id"]: c for c in checks}
    for c in checks:
        ids = needed.get(c["check_id"], [])
        readable = [setup[i] for i in ids if i in setup and setup[i]["readable"]]
        c["setup_needed"] = ids
        c["setup_gaps"] = [i for i in ids if i not in setup or not setup[i]["readable"]]
        c["setup_basis"] = ("" if not readable else "evidenced" if all(_evidenced_for(s, c["pack"]) for s in readable)
                            else "documented")
        if c["derived_from"] and c["tables"] == 0 and c["columns"] == 0:
            c["with_setup"] = None
        elif c["computed"] == "supported" or (ids and not c["setup_gaps"]):
            c["with_setup"] = "supported"
        elif readable or c["computed"] == "partial":
            c["with_setup"] = "partial"
        else:
            c["with_setup"] = c["computed"]
    _resolve_derived(out, "with_setup")
    return checks


def assessment(kb_dir_, resolver, data_dir):
    if not (kb_dir_ / "checks.csv").is_file():   # reported as missing_file by the contract checks
        return None, []
    rows = _read(kb_dir_ / "checks.csv")
    ids = {r["check_id"] for r in rows}
    issues = []
    for r in rows:
        for ref in _vals(r["derived_from"]):
            if ref != "*" and ref not in ids:
                issues.append(("error", "checks.csv", "unknown_check",
                               f"{r['check_id']} derived_from names {ref}, which is not a check"))
        if r["map_support_stated"] not in ORDER:
            issues.append(("error", "checks.csv", "bad_map_support",
                           f"{r['check_id']} map_support_stated {r['map_support_stated']!r} is not one of {sorted(ORDER)}"))
    n_columns = _n_columns(data_dir)
    checks = check_support(rows, resolver, n_columns)
    setup_rows = _read(kb_dir_ / "setup_objects.csv") if (kb_dir_ / "setup_objects.csv").is_file() else []
    setup = setup_objects(setup_rows, resolver, n_columns)
    seen = set()
    for r in setup_rows:
        if r["setup_id"] in seen:
            issues.append(("error", "setup_objects.csv", "duplicate_setup", f"{r['setup_id']} is listed twice"))
        seen.add(r["setup_id"])
        if r["evidence"] == "evidenced" and not _vals(r.get("evidence_areas")):
            issues.append(("error", "setup_objects.csv", "evidence_scope",
                           f"{r['setup_id']} is evidenced but names no evidence_areas (a pack name, or all)"))
    for r in setup_rows:
        if r["evidence"] not in EVIDENCE:
            issues.append(("error", "setup_objects.csv", "bad_evidence",
                           f"{r['setup_id']} evidence {r['evidence']!r} is not one of {list(EVIDENCE)}"))
        if not r["read_path"].strip():
            issues.append(("error", "setup_objects.csv", "no_read_path", f"{r['setup_id']} has no read_path"))
    needed = {}
    for r in rows:
        needed[r["check_id"]] = _vals(r.get("setup_needed"))
        for ref in needed[r["check_id"]]:
            if ref not in setup:
                issues.append(("error", "checks.csv", "unknown_setup",
                               f"{r['check_id']} setup_needed names {ref}, which is not in setup_objects.csv"))
        if _vals(r["derived_from"]) and needed[r["check_id"]]:
            issues.append(("error", "checks.csv", "derived_with_setup",
                           f"{r['check_id']} is derived; name the setup on the checks it combines instead"))
        if r["map_support_stated"] == "partial" and not _vals(r["derived_from"]) and not needed[r["check_id"]]:
            issues.append(("error", "checks.csv", "partial_without_setup",
                           f"{r['check_id']} is partial but names no setup object it is missing"))
    with_setup(checks, needed, setup)
    issues += [("error", "checks.csv", "derived_cycle", f"{c['check_id']}: derived_from never resolves (a cycle)")
               for c in checks if c.get("cycle")]
    disagree = [c for c in checks if c["computed"] != c["stated"]]
    for c in disagree:
        issues.append(("info", "checks.csv", "map_support_differs",
                       f"{c['check_id']}: computed {c['computed']}, stated {c['stated']}"))
    summary = {"checks": len(checks), "disagreements": len(disagree),
               **{f"computed_{k}": sum(c["computed"] == k for c in checks) for k in ORDER},
               **{f"stated_{k}": sum(c["stated"] == k for c in checks) for k in ORDER},
               **{f"with_setup_{k}": sum(c["with_setup"] == k for c in checks) for k in ORDER},
               "setup_objects": len(setup),
               **{f"setup_{k}": sum(s["evidence"] == k for s in setup.values()) for k in EVIDENCE}}
    return {"rules": RULES, "setup_rules": SETUP_RULES, "summary": summary, "checks": checks,
            "setup_objects": list(setup.values())}, issues


def integration(kb_dir_, resolver, data_dir):
    if not (kb_dir_ / "concepts.csv").is_file():   # reported as missing_file by the contract checks
        return None, []
    rows = _read(kb_dir_ / "concepts.csv")
    by = {}
    for r in rows:
        by.setdefault(r["concept_id"], []).append(r)
    concepts = []
    for cid in sorted(by):
        src = [r for r in by[cid] if r["rank"] != "0"]
        ok = [r for r in src if r["column_ref"] and resolver.resolves("column_ref", r["column_ref"])]
        status = ("no_workday_source" if not src else "resolved" if len(ok) == len(src)
                  else "partly_resolved" if ok else "unresolved")
        concepts.append({"concept_id": cid, "group": by[cid][0]["group"], "sources": len(src),
                         "sources_resolved": len(ok), "status": status,
                         "op_ids": sorted({r["op_id"] for r in src if r["op_id"]}),
                         "ops_not_in_catalog": sorted({r["ws_operation"] for r in src if r["ws_operation"]}),
                         "note": by[cid][0]["notes"] if not src else ""})
    issues = [("info", "concepts.csv", "concept_unresolved", f"{c['concept_id']}: {c['status']}")
              for c in concepts if c["status"] != "resolved"]
    summary = {"concepts": len(concepts), **{s: sum(c["status"] == s for c in concepts)
               for s in ("resolved", "partly_resolved", "unresolved", "no_workday_source")},
               "rows_with_op_id": sum(1 for r in rows if r["op_id"]),
               "ops_not_in_catalog": sorted({r["ws_operation"] for r in rows if r["ws_operation"]})}
    return {"summary": summary, "concepts": concepts}, issues


EXTRA = {"assessment": assessment, "integration": integration}


def extra(kb_id, kb_dir_, resolver, data_dir=REPO / "data"):
    return EXTRA[kb_id](Path(kb_dir_), resolver, data_dir)


def markdown(rep):
    lib = rep.get("library")
    if not lib:
        return []
    s = lib["summary"]
    if rep["kb"] == "assessment":
        out = ["## Map support per check (MAP-018)", "",
               f"{s['checks']} checks. Computed: {s['computed_supported']} supported, {s['computed_partial']} partial, "
               f"{s['computed_not_in_map']} not in map. Stated by hand: {s['stated_supported']} supported, "
               f"{s['stated_partial']} partial, {s['stated_not_in_map']} not in map. "
               f"**{s['disagreements']} checks disagree**, marked below.", "",
               f"Rules: {lib['rules']}", "",
               "| Check | Pack | Tables resolved | Columns resolved | Stub tables | op_ids resolved | Other sources | Computed | Stated | |",
               "|---|---|---|---|---|---|---|---|---|---|"]
        for c in lib["checks"]:
            other = ", ".join(f"`{x}`" for x in c["other_sources"])
            if c["derived_from"]:
                other = (other + "; " if other else "") + "derived from " + ", ".join(c["derived_from"])
            out.append(f"| {c['check_id']} | {c['pack']} | {c['tables_resolved']} of {c['tables']} | "
                       f"{c['columns_resolved']} of {c['columns']} | {', '.join(c['stub_tables'])} | "
                       f"{c['op_ids_resolved']} of {c['op_ids']} | {other} | {c['computed']} | {c['stated']} | "
                       f"{'' if c['computed'] == c['stated'] else '**differs**'} |")
        out += ["", "## The setup layer (ASM-006)", "",
                f"With the setup layer read, {s['with_setup_supported']} checks are supported "
                f"(up from {s['computed_supported']}), {s['with_setup_partial']} partial and "
                f"{s['with_setup_not_in_map']} not in map. {s['setup_objects']} setup objects: "
                f"{s['setup_evidenced']} with an evidenced read path, {s['setup_documented']} documented, "
                f"{s['setup_none']} with no documented read path yet.", "",
                f"Rules: {lib['setup_rules']}", "",
                "| Setup object | Area | Evidence | Tables resolved | op_ids resolved | Read path | Limits |",
                "|---|---|---|---|---|---|---|"]
        for o in lib["setup_objects"]:
            out.append(f"| `{o['setup_id']}` {o['name']} | {o['area']} | {o['evidence']} | "
                       f"{o['tables_resolved']} of {o['tables']} | {o['op_ids_resolved']} of {o['op_ids']} | "
                       f"{o['read_path']} | {o['limits']} |")
        out += ["", "| Check | Setup needed | Without setup | With setup | Basis | Gaps |", "|---|---|---|---|---|---|"]
        for c in lib["checks"]:
            if c["setup_needed"] or c["with_setup"] != c["computed"]:
                out.append(f"| {c['check_id']} | {', '.join(c['setup_needed'])} | {c['computed']} | {c['with_setup']} | "
                           f"{c['setup_basis']} | {', '.join(c['setup_gaps'])} |")
        return out + [""]
    out = ["## Concepts resolved against the map (MAP-018)", "",
           f"{s['concepts']} concepts: {s['resolved']} resolve on every Workday source, {s['partly_resolved']} on some, "
           f"{s['unresolved']} on none, {s['no_workday_source']} have no source in the core catalog. "
           f"{s['rows_with_op_id']} source rows carry an op_id; operations the API catalog does not list: "
           + (", ".join(f"`{o}`" for o in s["ops_not_in_catalog"]) or "none") + ".", "",
           "### Not resolved", "", "| Concept | Group | Status | Note |", "|---|---|---|---|"]
    rest = [c for c in lib["concepts"] if c["status"] != "resolved"]
    out += [f"| `{c['concept_id']}` | {c['group']} | {c['status']} | {c['note'][:160]} |" for c in rest] or ["| none | | | |"]
    return out + [""]
