"""What each knowledge base knows, and what it does not (MAP-023).

    from kb import coverage
    coverage.matrix("finance", kb_dir)        # one entry per fact type, rows by source, gap or covered
    coverage.process_status("finance", kb_dir) # one entry per business process and fact type: known or not_known + reason
    coverage.tenant_group_violations("finance", kb_dir)   # approve/view groups that only a tenant read supports

kb.validate writes the matrix into kb/reports/<kb>.json and .md and the per-process
status into kb/reports/<kb>.fact_status.csv. mcp/build_bundle.py and
pipeline/processes.py use process_status() so the MCP tools and the explorer say
"not known" with a reason instead of returning an empty list or a blank cell.

Sources are the contract's (catalog, workday_docs, public_api_directory, inferred),
plus tenant for a value whose only origin is a tenant read. A tenant value is never
publishable (SEC-003): it counts in the matrix as a tenant row and the fact stays a gap.

Reasons for not_known:
  no_documentation_source     no Workday document (nor the catalog, the API directory or an
                              inference the KB authors made) gives a value
  tenant_only_not_published   the only place the value exists is a tenant's configuration,
                              which is not published (SEC-003)
"""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

csv.field_size_limit(sys.maxsize)

SOURCES = ("catalog", "workday_docs", "public_api_directory", "inferred")
PUBLISHABLE = set(SOURCES)
GROUP_FACTS = ("initiate_groups", "approve_groups", "view_groups")
FACT_TYPES = GROUP_FACTS + ("process_to_operation", "table_to_process", "operation_to_table", "domain_to_group")
FACT_LABEL = {"initiate_groups": "initiate groups", "approve_groups": "approve groups", "view_groups": "view groups",
              "process_to_operation": "process to operation", "table_to_process": "table to process",
              "operation_to_table": "operation to table", "domain_to_group": "domain to group"}
ROLE_FACT = {"initiate": "initiate_groups", "approve": "approve_groups", "view": "view_groups"}
REASONS = {
    "no_documentation_source": "No Workday documentation source names a value for this, so the knowledge base holds none.",
    "tenant_only_not_published": "Workday documentation names no value; the only source is a tenant's own configuration, which is not published (SEC-003).",
}


# ---------------------------------------------------------------- source classes
def classify(text, default="inferred"):
    """Source class of a KB source cell. A value whose only named origin is a tenant is 'tenant'."""
    s = str(text or "").lower()
    named = [o for o in SOURCES if o in s]
    if "workday_docs" not in named and ("doc.workday.com" in s or "workday docs" in s):
        named.append("workday_docs")
    if named:
        # best published origin named (catalog first)
        return min(named, key=SOURCES.index)
    if "tenant" in s:
        return "tenant"
    return default


def weakest(*classes):
    order = {s: i for i, s in enumerate(SOURCES + ("tenant",))}
    cs = [c for c in classes if c]
    return max(cs, key=order.__getitem__) if cs else "inferred"


def split(v, seps=("|", ";")):
    s = "" if v is None else str(v)
    for sep in seps[1:]:
        s = s.replace(sep, seps[0])
    return [x.strip() for x in s.split(seps[0]) if x.strip()]


def read_csv(p: Path):
    if not p.is_file():
        return None
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------- per-KB adapters
# Each returns dict(processes=[{bp_id, groups: {role: (values, source)}, in_tenant, tenant_only}],
#                   relations={fact: [(bp_id or None, source)]}, columns_present={fact: bool})

def _hr(d: Path):
    procs = []
    bj = d / "data" / "business_processes_hr.json"
    data = json.load(open(bj, encoding="utf-8")) if bj.is_file() else []
    for b in data:
        sec = b.get("security") or {}
        srcs = " ".join(map(str, b.get("sources") or []))
        # The HR KB's groups are typical delivered groups from documentation or general knowledge;
        # the bundle publishes them as inferred (mcp/build_bundle.py), and so does the matrix.
        src = "tenant" if srcs.strip().lower().startswith("tenant") and "doc" not in srcs.lower() else "inferred"
        procs.append(dict(bp_id=b["bp_id"], tenant_only=False, in_tenant=False,
                          groups={r: (list(sec.get(r) or []), src) for r in ROLE_FACT}))
    rel = {f: [] for f in FACT_TYPES[3:]}
    links = read_csv(d / "data" / "bp_op_links.csv") or []
    origin = {"bp_file": "workday_docs", "ws_catalog": "public_api_directory"}
    for r in links:
        if r.get("op_id") and r.get("status") not in ("no_op_named", "not_found"):
            src = origin.get(r.get("link_origin"), "inferred") if r.get("confidence") != "low" else "inferred"
            rel["process_to_operation"].append((r["bp_id"], src))
    for r in read_csv(d / "data" / "kb_graph_edges.csv") or []:
        if r["rel"] == "touches":
            rel["table_to_process"].append((r["src"][3:] if r["src"].startswith("bp:") else None, "inferred"))
        elif r["rel"] == "acts_on":
            rel["operation_to_table"].append((None, "inferred"))
    for r in read_csv(d / "data" / "security_domains_hr.csv") or []:
        for g in split(r.get("typical_groups_view")) + split(r.get("typical_groups_modify")):
            rel["domain_to_group"].append((None, "inferred"))
    return dict(processes=procs, relations=rel,
                columns_present={"initiate_groups": True, "approve_groups": True, "view_groups": True})


def _psa(d: Path):
    sec = read_csv(d / "security" / "bp_security.csv") or []
    bps = read_csv(d / "business_processes" / "business_processes.csv") or []
    by = {r["bp_id"]: r for r in sec}
    cols = set(sec[0]) if sec else set()
    procs = []
    for b in bps:
        s = by.get(b["bp_id"], {})
        raw = s.get("source", "")
        # 'workday_docs(bp_name); inferred(groups)': the groups part is what counts for group facts
        gpart = [p for p in raw.split(";") if "groups" in p]
        src = classify(gpart[0] if gpart else raw)
        procs.append(dict(bp_id=b["bp_id"], tenant_only=False, in_tenant=False, groups={
            "initiate": (split(s.get("initiating_groups") or b.get("initiators")), src),
            "approve": (split(s.get("approving_groups")), src),
            "view": (split(s.get("view_groups")), src)}))
    rel = {f: [] for f in FACT_TYPES[3:]}
    for r in read_csv(d / "psa_chain.csv") or []:
        if r.get("bp_id") and r.get("op_id"):
            rel["process_to_operation"].append((r["bp_id"], "workday_docs" if r.get("op_confidence") == "high" else "inferred"))
        if r.get("bp_id") and r.get("table_id"):
            rel["table_to_process"].append((r["bp_id"], "inferred"))
    for r in read_csv(d / "apis" / "op_table_map.csv") or []:
        rel["operation_to_table"].append((None, weakest(*(classify(x) for x in r.get("source", "inferred").split("+")))))
    for r in read_csv(d / "security" / "domains.csv") or []:
        src = "workday_docs" if "workday_docs" in r.get("source", "") else "inferred"
        for g in split(r.get("typical_security_groups")):
            rel["domain_to_group"].append((None, src))
    return dict(processes=procs, relations=rel, columns_present={
        "initiate_groups": "initiating_groups" in cols, "approve_groups": "approving_groups" in cols,
        "view_groups": "view_groups" in cols})


def _finance(d: Path):
    sec = read_csv(d / "security" / "bp_security.csv") or []
    cols = set(sec[0]) if sec else set()
    procs = []
    for s in sec:
        src = classify(s.get("source"))
        tenant_only = src == "tenant"
        # FIN-024: 'none documented' is a literal saying the docs name no group, so it counts as not known.
        doc = lambda v: [g for g in split(v) if g != "none documented"]
        procs.append(dict(bp_id=s["bp_id"], tenant_only=tenant_only, in_tenant=s.get("in_tenant") == "True", groups={
            "initiate": (split(s.get("initiating_groups")), src),
            "approve": (doc(s.get("approving_groups")), src),
            "view": (doc(s.get("view_groups")), src)}))
    rel = {f: [] for f in FACT_TYPES[3:]}
    for r in read_csv(d / "finance_chain.csv") or []:
        if r.get("bp_id") and r.get("op_id"):
            rel["process_to_operation"].append((r["bp_id"], "workday_docs" if r.get("op_confidence") == "high" else "inferred"))
        if r.get("bp_id") and (r.get("table_id") or r.get("object_id")):
            rel["table_to_process"].append((r["bp_id"], "inferred"))
    for r in read_csv(d / "apis" / "op_table_map.csv") or []:
        rel["operation_to_table"].append((None, weakest(*(classify(x) for x in r.get("source", "inferred").split("+")))))
    for r in read_csv(d / "security" / "security_groups.csv") or []:
        for _ in split(r.get("typical_domains")):
            rel["domain_to_group"].append((None, classify(r.get("source"))))
    return dict(processes=procs, relations=rel, columns_present={
        "initiate_groups": "initiating_groups" in cols, "approve_groups": "approving_groups" in cols,
        "view_groups": "view_groups" in cols})


ADAPTERS = {"hr": _hr, "psa": _psa, "finance": _finance}


def facts(kb: str, kb_dir: Path):
    return ADAPTERS[kb](Path(kb_dir))


# ---------------------------------------------------------------- per-process status
def _not_known(p):
    reason = "tenant_only_not_published" if (p["tenant_only"] or p["in_tenant"]) else "no_documentation_source"
    return reason


def process_status(kb: str, kb_dir: Path, F=None):
    """{bp_id: {fact_type: {status, reason?, n, source?}}} for the group facts and process_to_operation."""
    F = F or facts(kb, kb_dir)
    ops = Counter(b for b, _ in F["relations"]["process_to_operation"] if b)
    op_src = {}
    for b, s in F["relations"]["process_to_operation"]:
        if b:
            op_src[b] = min(op_src.get(b, s), s, key=lambda x: (SOURCES + ("tenant",)).index(x))
    out = {}
    for p in F["processes"]:
        st = {}
        for role, fact in ROLE_FACT.items():
            vals, src = p["groups"][role]
            if vals and src in PUBLISHABLE:
                st[fact] = dict(status="known", n=len(vals), source=src)
            else:
                st[fact] = dict(status="not_known", n=0,
                                reason="tenant_only_not_published" if src == "tenant" else _not_known(p))
        if ops.get(p["bp_id"]):
            st["process_to_operation"] = dict(status="known", n=ops[p["bp_id"]], source=op_src[p["bp_id"]])
        else:
            st["process_to_operation"] = dict(status="not_known", n=0, reason="no_documentation_source")
        out[p["bp_id"]] = st
    return out


# ---------------------------------------------------------------- matrix
def matrix(kb: str, kb_dir: Path):
    """One entry per fact type: rows by source, publishable rows, and a gap when there are none."""
    F = facts(kb, kb_dir)
    n_proc = len(F["processes"])
    out = []
    for role, fact in ROLE_FACT.items():
        by = Counter()
        for p in F["processes"]:
            vals, src = p["groups"][role]
            if vals:
                by[src] += 1
        pub = sum(v for k, v in by.items() if k in PUBLISHABLE)
        e = dict(fact_type=fact, unit="processes", rows=pub, of=n_proc, by_source={k: by[k] for k in sorted(by)},
                 column_present=F["columns_present"].get(fact, True))
        out.append(e)
    for fact in FACT_TYPES[3:]:
        rows = F["relations"][fact]
        by = Counter(s for _, s in rows)
        pub = sum(v for k, v in by.items() if k in PUBLISHABLE)
        e = dict(fact_type=fact, unit="rows", rows=pub, of=None, by_source={k: by[k] for k in sorted(by)}, column_present=True)
        if fact in ("process_to_operation", "table_to_process"):
            covered = {b for b, s in rows if b and s in PUBLISHABLE}
            e["processes_covered"] = len(covered & {p["bp_id"] for p in F["processes"]})
            e["processes_total"] = n_proc
        out.append(e)
    for e in out:
        if e["rows"] == 0:
            e["status"] = "gap"
            e["reason"] = "tenant_only_not_published" if e["by_source"].get("tenant") else "no_documentation_source"
        else:
            e["status"] = "covered"
    return out


def gap_label(e):
    return f"{FACT_LABEL[e['fact_type']]}: {e['reason'].replace('_', ' ')}"


# ---------------------------------------------------------------- tenant guard (SEC-003)
def tenant_group_violations(kb: str, kb_dir: Path):
    """Approve or view groups whose only source is a tenant read, or a tenant_* approve/view column with
    values. Each violation is a message; the build fails on any (kb.validate, kb/tests/test_coverage.py)."""
    d = Path(kb_dir)
    bad = []
    for p in facts(kb, d)["processes"]:
        for role in ("approve", "view"):
            vals, src = p["groups"][role]
            if vals and src == "tenant":
                bad.append(f"{kb}/{p['bp_id']}: {role} groups {vals[:3]} have a tenant-only source")
    for f in sorted(d.rglob("*.csv")):
        with open(f, newline="", encoding="utf-8") as fh:
            rows = csv.DictReader(fh)
            cols = [c for c in (rows.fieldnames or []) if c.lower().startswith("tenant_")
                    and any(w in c.lower() for w in ("approv", "view"))]
            if cols:
                n = sum(1 for r in rows if any((r.get(c) or "").strip() for c in cols))
                if n:
                    bad.append(f"{f.relative_to(d).as_posix()}: {n} rows hold tenant approve/view groups in {cols}")
    return bad


def bundle_violations(B):
    """The same rule over an MCP bundle (mcp/data/map.json.gz, decoded)."""
    bad = []
    for b in B.get("business_processes", []):
        if not (b.get("approvers") or b.get("viewers")):
            continue
        if b.get("groups_source") == "tenant" or (b["kb"] == "finance" and not b.get("in_workday_docs", True)):
            bad.append(f"{b['id']}: approve/view groups from a tenant-only source")
    return bad
