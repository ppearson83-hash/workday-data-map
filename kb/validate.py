"""Validate a knowledge base folder against the KB contract (kb/kb-contract.md).

    python3 -m kb.validate hr [--report-dir kb/reports]      # a snapshot by id (kb/snapshot/hr)
    python3 -m kb.validate --all --report-dir kb/reports      # hr, psa, finance, assessment, integration (what CI runs)
    python3 -m kb.validate <kb folder> [--manifest <kb_manifest.json>] [--data-dir data]

--fail-on integrity exits 1 only for integrity errors (manifest schema, a file
missing, added, or changed since kb_manifest.json was generated), not for the
content errors a KB still carries (its report lists those). CI uses it so the
known content errors are tracked in kb/reports/ instead of blocking every build.

Checks, in order: the manifest against kb/schema/kb_manifest.schema.json; each
file's bytes, sha256, line and row counts against the manifest; primary-key
uniqueness; every declared key column's values for canonical format and for
resolution (table_id -> data/tables.parquet, op_id -> data/apis.parquet,
domain_id -> data/domains.parquet, bp_id -> kb/bp_registry.csv).

Then, for the HR, PSA and Finance knowledge bases, what the KB does not know
(MAP-023, kb/coverage.py): a coverage matrix per fact type with rows by source,
a named gap for each fact type with no publishable row, and <kb>.fact_status.csv
with known / not_known and a reason per business process and fact type. Two rules
fail the build as integrity errors: an approve or view group whose only source is a
tenant read (tenant_group_published, SEC-003), and a fact type that had rows in the
committed report and now has none (coverage_regression).

With --all, also the published datasets (MAP-004, kb/provenance.py): every relationship
dataset in data/ must have source and confidence with only contract values, processes an
evidence_grade, and no tenant row outside Finance. Any failure is an error (exit 1).

Writes <report-dir>/<kb id>.json and .md. Output is deterministic (sorted,
no timestamps). Exit code 0 when there are no errors, 1 when there are, 2 when
the manifest itself is unusable."""
import argparse
import ast
import csv
import json
import sys
from collections import Counter
from pathlib import Path

from kb import coverage, libraries, snapshot
from kb.keys import MULTI_SEP, REPO, TYPED_PREFIX, Resolver, check_format
from kb.gen_manifest import load_records, sha256

csv.field_size_limit(sys.maxsize)
SCHEMA = REPO / "kb" / "schema" / "kb_manifest.schema.json"
EXAMPLES = 5
# Issue codes that mean the files are not what the manifest describes.
INTEGRITY = {"manifest_schema", "file_not_in_manifest", "missing_file", "sha256_mismatch",
             "line_count_mismatch", "row_count_mismatch", "tenant_group_published", "coverage_regression"}


def split_values(v, sep):
    """Yield (value, problem) pairs for one cell."""
    if v is None:
        return
    if isinstance(v, list):
        for x in v:
            yield (x if isinstance(x, str) else json.dumps(x)), None
        return
    if not isinstance(v, str):
        yield json.dumps(v), None
        return
    s = v.strip()
    if s.startswith("[") and s.endswith("]"):
        try:
            items = ast.literal_eval(s)
            for x in items:
                yield str(x), "list stored as a string, not a JSON array"
            return
        except (ValueError, SyntaxError):
            pass
    parts = v.split(sep) if sep else [v]
    for p in parts:
        if p != "":
            yield p, None


SOFT_KINDS = ("domain_id", "group_id")


def soft_unresolved(kind, val):
    """True when an unresolved value is only a warning: a domain or group name (the
    catalog does not list every one), also as a typed reference (domain:..., group:...)."""
    if kind == "typed_ref":
        kind = TYPED_PREFIX.get(val.split(":", 1)[0], kind)
    return kind in SOFT_KINDS


def check_key(records, key, resolver):
    col, kind = key["column"], key["kind"]
    sep = key.get("separator") if key.get("multi") else None
    st = {"column": col, "kind": kind, "multi": key.get("multi", False), "separator": sep,
          "rows": 0, "rows_empty": 0, "values": 0, "distinct": 0,
          "format_fail_rows": 0, "unresolved_rows": 0, "unresolved_soft_rows": 0, "fail_rows": 0, "alias_fixable_rows": 0,
          "format_fail_examples": [], "unresolved_examples": []}
    fmt_bad, unres = Counter(), Counter()
    suggestions = {}
    distinct = set()
    for r in records:
        st["rows"] += 1
        v = r.get(col)
        if v in (None, "", []):
            st["rows_empty"] += 1
            continue
        row_fmt = row_unres = row_alias = False
        row_hard = False
        for val, problem in split_values(v, sep):
            st["values"] += 1
            distinct.add(val)
            reason = problem or check_format(kind, val)
            ok = None if reason else resolver.resolves(kind, val)
            if reason or ok is False:
                fix = resolver.suggest(kind, val)
                if fix:
                    row_alias = True
                    suggestions[val] = fix
            if reason:
                row_fmt = True
                fmt_bad[(val, reason)] += 1
            elif ok is False:
                row_unres = True
                row_hard = row_hard or not soft_unresolved(kind, val)
                unres[val] += 1
        st["alias_fixable_rows"] += row_alias
        st["format_fail_rows"] += row_fmt
        st["unresolved_rows"] += row_unres
        st["unresolved_soft_rows"] += row_unres and not row_hard
        st["fail_rows"] += row_fmt or row_unres
    st["distinct"] = len(distinct)
    st["format_fail_distinct"] = len(fmt_bad)
    st["unresolved_distinct"] = len(unres)
    st["alias_suggestions"] = dict(sorted(suggestions.items()))
    st["format_fail_examples"] = [{"value": v, "reason": why, "count": n, **({"canonical": suggestions[v]} if v in suggestions else {})}
                                  for (v, why), n in sorted(fmt_bad.items(), key=lambda x: (-x[1], x[0]))[:EXAMPLES]]
    st["unresolved_examples"] = [{"value": v, "count": n, **({"canonical": suggestions[v]} if v in suggestions else {})}
                                 for v, n in sorted(unres.items(), key=lambda x: (-x[1], x[0]))[:EXAMPLES]]
    return st


def validate(kb_dir: Path, manifest: dict, resolver: Resolver):
    issues = []   # (severity, path, code, message)

    def add(sev, path, code, msg):
        issues.append({"severity": sev, "file": path, "code": code, "message": msg})

    try:
        import jsonschema
        v = jsonschema.Draft202012Validator(json.load(open(SCHEMA)))
        for e in sorted(v.iter_errors(manifest), key=lambda e: list(map(str, e.path))):
            add("error", "<manifest>", "manifest_schema", f"{'/'.join(map(str, e.path))}: {e.message}")
    except ImportError:
        add("warning", "<manifest>", "schema_not_checked", "jsonschema not installed")

    listed = {f["path"] for f in manifest.get("files", [])}
    on_disk = {p.relative_to(kb_dir).as_posix() for p in kb_dir.rglob("*") if p.is_file()}
    on_disk.discard("kb_manifest.json")
    excluded = tuple(manifest.get("kb", {}).get("excluded_dirs", []))
    for p in sorted(on_disk - listed):
        if not p.startswith(excluded or ("\0",)):
            add("error", p, "file_not_in_manifest", "file exists but is not listed in the manifest")

    files = []
    for f in sorted(manifest.get("files", []), key=lambda f: f["path"]):
        path = kb_dir / f["path"]
        fr = {"path": f["path"], "format": f.get("format"), "declared_rows": f.get("rows"),
              "actual_rows": None, "declared_lines": f.get("lines"), "actual_lines": None,
              "sha256_ok": None, "primary_key": f.get("primary_key"), "pk_duplicates": None,
              "provenance": f.get("provenance"), "keys": []}
        files.append(fr)
        if not path.is_file():
            add("error", f["path"], "missing_file", "listed in manifest but not found")
            continue
        raw = path.read_bytes()
        fr["actual_lines"] = raw.count(b"\n")
        fr["sha256_ok"] = sha256(path) == f.get("sha256")
        if not fr["sha256_ok"]:
            add("error", f["path"], "sha256_mismatch", "file changed since the manifest was generated")
        if fr["actual_lines"] != f.get("lines"):
            add("error", f["path"], "line_count_mismatch", f"manifest says {f.get('lines')} lines, file has {fr['actual_lines']}")
        if not f.get("description"):
            add("warning", f["path"], "no_description", "file has no description")
        records, _ = load_records(path, f.get("format"), f.get("records_path"))
        if records is None:
            continue
        fr["actual_rows"] = len(records)
        if fr["actual_rows"] != f.get("rows"):
            add("error", f["path"], "row_count_mismatch", f"manifest says {f.get('rows')} rows, file has {fr['actual_rows']}")
        if not f.get("provenance"):
            add("warning", f["path"], "no_provenance", "no per-row source column (catalog | workday_docs | public_api_directory | tenant | inferred)")
        pk = f.get("primary_key")
        if pk:
            missing = [c for c in pk if records and c not in records[0]]
            if missing:
                add("error", f["path"], "pk_column_missing", f"primary key columns not in file: {missing}")
            else:
                c = Counter(tuple(json.dumps(r.get(k), sort_keys=True) for k in pk) for r in records)
                dups = sum(n - 1 for n in c.values() if n > 1)
                fr["pk_duplicates"] = dups
                if dups:
                    add("error", f["path"], "pk_not_unique", f"{dups} rows repeat an earlier primary key {pk}")
        elif f.get("format") == "csv":
            add("warning", f["path"], "no_primary_key", "no primary key declared")
        for k in f.get("keys", []):
            st = check_key(records, k, resolver)
            fr["keys"].append(st)
            if k.get("multi") and st["separator"] not in (None, MULTI_SEP):
                add("warning", f["path"], "nonstandard_separator",
                    f"{k['column']}: multi-values separated by {st['separator']!r}, contract says {MULTI_SEP!r}")
            if st["format_fail_rows"]:
                add("error", f["path"], "key_format", f"{k['column']} ({k['kind']}): {st['format_fail_rows']} rows not in canonical format")
            if st["unresolved_rows"]:
                # The catalog only lists domains that secure tables/columns; domains that
                # secure BPs, tasks and web services exist only in a tenant. So an
                # unresolved domain_id is a warning, every other unresolved key an error.
                # Typed references follow the rule for their prefix's kind.
                hard = st["unresolved_rows"] - st["unresolved_soft_rows"]
                if hard:
                    add("error", f["path"], "key_unresolved", f"{k['column']} ({k['kind']}): {hard} rows do not resolve")
                if st["unresolved_soft_rows"]:
                    what = "domain or group names" if k["kind"] == "typed_ref" else ""
                    add("warning", f["path"], "key_unresolved",
                        f"{k['column']} ({k['kind']}): {st['unresolved_soft_rows']} rows do not resolve" + (f" ({what})" if what else ""))
            if st["alias_fixable_rows"]:
                add("info", f["path"], "alias_fixable", f"{k['column']}: {st['alias_fixable_rows']} failing rows can be fixed from kb/bp_aliases.csv")
    kb_id = manifest.get("kb", {}).get("id")
    cov = None
    if kb_id in coverage.ADAPTERS:
        cov = coverage.matrix(kb_id, kb_dir)
        for msg in coverage.tenant_group_violations(kb_id, kb_dir):
            add("error", "<coverage>", "tenant_group_published", msg)
    lib = None
    if kb_id in libraries.LIBRARIES:   # MAP-018: check catalogue and concept library
        lib, extra = libraries.extra(kb_id, kb_dir, resolver, getattr(resolver, "data_dir", REPO / "data"))
        for sev, path, code, msg in extra:
            add(sev, path, code, msg)
    errors = sum(i["severity"] == "error" for i in issues)
    warnings = sum(i["severity"] == "warning" for i in issues)
    order = {"error": 0, "warning": 1, "info": 2}
    issues.sort(key=lambda i: (order[i["severity"]], i["file"], i["code"], i["message"]))
    return {"kb": manifest.get("kb", {}).get("id"), "contract_version": manifest.get("contract_version"),
            "summary": {"files": len(files), "errors": errors, "warnings": warnings,
                        "key_columns": sum(len(f["keys"]) for f in files),
                        "key_rows_failing": sum(k["fail_rows"] for f in files for k in f["keys"]),
                        **({"coverage_gaps": sum(e["status"] == "gap" for e in cov)} if cov is not None else {})},
            **({"coverage": cov, "coverage_gaps": [coverage.gap_label(e) for e in cov if e["status"] == "gap"]} if cov is not None else {}),
            **({"library": lib} if lib is not None else {}),
            "issues": issues, "files": files}


def coverage_regressions(rep, previous):
    """Fact types that had publishable rows in the previous (committed) report and have none now."""
    before = {e["fact_type"]: e["rows"] for e in (previous or {}).get("coverage", [])}
    return [e["fact_type"] for e in rep.get("coverage", []) if before.get(e["fact_type"], 0) > 0 and e["rows"] == 0]


def coverage_markdown(rep):
    if "coverage" not in rep:
        return []
    out = ["## Coverage: what this knowledge base knows", "",
           "One line per fact type. Group facts count business processes with at least one published group; "
           "the others count rows. A fact type with no publishable row is a gap, and the MCP tools and the explorer "
           "say `not_known` with the reason instead of returning an empty list (MAP-023). Tenant rows are never published (SEC-003).", "",
           "| Fact type | Rows | Of | " + " | ".join(coverage.SOURCES) + " | tenant | Processes covered | Status |",
           "|---|---|---|" + "---|" * len(coverage.SOURCES) + "---|---|---|"]
    for e in rep["coverage"]:
        bs = e["by_source"]
        cov = f"{e['processes_covered']} of {e['processes_total']}" if "processes_covered" in e else ""
        status = "covered" if e["status"] == "covered" else f"**gap**: {e['reason']}"
        out.append(f"| {coverage.FACT_LABEL[e['fact_type']]} | {e['rows']} | {e['of'] if e['of'] is not None else ''} | "
                   + " | ".join(str(bs.get(k, 0)) for k in coverage.SOURCES) + f" | {bs.get('tenant', 0)} | {cov} | {status} |")
    out += ["", "### Gaps", ""] + ([f"- {g}" for g in rep["coverage_gaps"]] or ["None."]) + [""]
    return out


def write_fact_status(kb_id, kb_dir, path):
    st = coverage.process_status(kb_id, kb_dir)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["bp_id", "fact_type", "status", "reason", "n", "source"])
        for bp in sorted(st):
            for fact, v in st[bp].items():
                w.writerow([bp, fact, v["status"], v.get("reason", ""), v["n"], v.get("source", "")])


def to_markdown(rep):
    s = rep["summary"]
    out = [f"# KB conformance report: {rep['kb']}", "",
           f"Contract version {rep['contract_version']}. {s['files']} files, {s['key_columns']} declared key columns, "
           f"{s['errors']} errors, {s['warnings']} warnings, {s['key_rows_failing']} failing key-column rows.", "",
           *([f"**{s['errors']} contract errors, {s['coverage_gaps']} coverage gaps**"
              + (": " + "; ".join(rep["coverage_gaps"]) + "." if rep["coverage_gaps"] else "."), ""] if "coverage_gaps" in s else []),
           "Generated by `python3 -m kb.validate`. Do not edit by hand.", "",
           *coverage_markdown(rep),
           *libraries.markdown(rep),
           "## Files and declared keys", "",
           "| File | Rows (manifest / file) | Lines | sha256 | PK dups | Key column | Kind | Rows with value | Format fails | Unresolved | Fixable by alias |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for f in rep["files"]:
        dash = lambda v: "-" if v is None else v
        head = (f"`{f['path']}` | {dash(f['declared_rows'])} / {dash(f['actual_rows'])} | {f['actual_lines']} | "
                f"{'ok' if f['sha256_ok'] else 'MISMATCH'} | {f['pk_duplicates'] if f['pk_duplicates'] is not None else ''}")
        if not f["keys"]:
            out.append(f"| {head} | | | | | | |")
        for i, k in enumerate(f["keys"]):
            lead = head if i == 0 else " | | | |"
            out.append(f"| {lead} | `{k['column']}` | {k['kind']} | {k['rows'] - k['rows_empty']} | "
                       f"{k['format_fail_rows']} | {k['unresolved_rows']} | {k['alias_fixable_rows']} |")
    out += ["", "## Issues", ""]
    for sev in ("error", "warning", "info"):
        items = [i for i in rep["issues"] if i["severity"] == sev]
        out.append(f"### {sev.title()}s ({len(items)})")
        out.append("")
        out += [f"- `{i['file']}` {i['code']}: {i['message']}" for i in items] or ["None."]
        out.append("")
    out += ["## Examples of failing keys", ""]
    for f in rep["files"]:
        for k in f["keys"]:
            fix = lambda e: f" -> `{e['canonical']}`" if "canonical" in e else ""
            ex = [f"`{e['value']}`{fix(e)} ({e['reason']}, {e['count']}x)" for e in k["format_fail_examples"]]
            ex += [f"`{e['value']}`{fix(e)} (unresolved, {e['count']}x)" for e in k["unresolved_examples"]]
            if ex:
                out.append(f"- `{f['path']}` `{k['column']}`: " + "; ".join(ex))
    return "\n".join(out) + "\n"


def run_one(kb_dir: Path, mpath: Path, resolver, report_dir, fail_on):
    try:
        manifest = json.load(open(mpath))
    except (OSError, ValueError) as e:
        print(f"cannot read manifest {mpath}: {e}", file=sys.stderr)
        return 2
    rep = validate(kb_dir, manifest, resolver)
    if report_dir:
        d = Path(report_dir)
        prev_path = d / f"{rep['kb']}.json"
        try:
            previous = json.load(open(prev_path)) if prev_path.is_file() else None
        except ValueError:
            previous = None
        for fact in coverage_regressions(rep, previous):
            rep["issues"].insert(0, {"severity": "error", "file": "<coverage>", "code": "coverage_regression",
                                     "message": f"{coverage.FACT_LABEL[fact]} had rows in the committed report and now has none"})
            rep["summary"]["errors"] += 1
        d.mkdir(parents=True, exist_ok=True)
        if "coverage" in rep:
            write_fact_status(rep["kb"], kb_dir, d / f"{rep['kb']}.fact_status.csv")
        (d / f"{rep['kb']}.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False) + "\n")
        (d / f"{rep['kb']}.md").write_text(to_markdown(rep))
    s = rep["summary"]
    errors = [i for i in rep["issues"] if i["severity"] == "error"]
    integrity = [i for i in errors if i["code"] in INTEGRITY]
    print(f"{rep['kb']}: {s['files']} files, {s['errors']} errors ({len(integrity)} integrity), {s['warnings']} warnings, "
          f"{s['key_rows_failing']} failing key-column rows"
          + (f", {s['coverage_gaps']} coverage gaps" + (f" ({'; '.join(rep['coverage_gaps'])})" if rep['coverage_gaps'] else "") if "coverage_gaps" in s else ""))
    for i in (integrity if fail_on == "integrity" else errors):
        print(f"  ERROR {i['file']}: {i['code']}: {i['message']}")
    return 1 if (integrity if fail_on == "integrity" else errors) else 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("kb_dir", nargs="?", help="a KB folder, or a snapshot id (hr, psa, finance)")
    ap.add_argument("--all", action="store_true", help="validate every snapshot in kb/snapshot/")
    ap.add_argument("--manifest", help="default: <kb_dir>/kb_manifest.json")
    ap.add_argument("--report-dir", default=None, help="where to write <kb>.json and <kb>.md")
    ap.add_argument("--data-dir", default=str(REPO / "data"))
    ap.add_argument("--bp-registry", default=str(REPO / "kb" / "bp_registry.csv"))
    ap.add_argument("--fail-on", choices=("any", "integrity"), default="any",
                    help="exit 1 on any error (default) or only on integrity errors")
    a = ap.parse_args(argv)
    if a.all == bool(a.kb_dir):
        ap.error("give one KB folder or snapshot id, or --all")
    if a.all and a.manifest:
        ap.error("--manifest applies to one KB, not --all")
    targets = list(snapshot.KBS) + list(libraries.LIBRARIES) if a.all else [a.kb_dir]
    resolver = Resolver(a.data_dir, a.bp_registry)
    worst = 0
    for t in targets:
        kb_dir = (snapshot.kb_dir(t) if t in snapshot.KBS          # a bare id always means the snapshot
                  else libraries.kb_dir(t) if t in libraries.LIBRARIES else Path(t))
        mpath = Path(a.manifest) if a.manifest else kb_dir / "kb_manifest.json"
        worst = max(worst, run_one(kb_dir, mpath, resolver, a.report_dir, a.fail_on))
    if a.all:
        from kb import provenance
        errs = provenance.check_published(a.data_dir)
        for e in errs:
            print(f"error: published {e}", file=sys.stderr)
        print(f"published datasets (source, confidence, evidence_grade): {len(errs)} errors")
        if errs:
            worst = max(worst, 1)
    return worst


if __name__ == "__main__":
    sys.exit(main())
