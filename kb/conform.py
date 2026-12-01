"""Make the HR and PSA knowledge base masters conform to the KB contract (kb/kb-contract.md).

    python3 -m kb.conform hr psa          # rewrite the masters in place (kb.snapshot.MASTERS)
    python3 -m kb.conform hr --kb-dir <dir>

Then run python3 -m kb.refresh, pipeline/run.sh and python3 -m kb.validate --all.
Finance has its own conform step (finance-kb/scripts/conform_contract.py).

Idempotent: a second run leaves the files byte-identical. What it changes:

HR
- Every `bp_type` (a BP display name) becomes `bp_name`, next to a new canonical
  `bp_id` from kb/bp_aliases.csv (blank for "any (cancel)" style values).
- `op:<Operation>` and "Segment: Operation (note)" become `<Service>.<Operation>`
  op_ids that resolve in data/apis.parquet. The text as written stays in
  `web_service_ops_raw`; only exact matches from bp_op_links become op_ids.
- Graph ids `bp:<name>` -> `bp:<bp_id>`, `op:<Operation>` -> `op:<Service>.<Operation>`.
- security_groups_hr.typical_domains: notes move to `typical_domains_note`.

PSA
- op_ids that do not resolve: SOAP ops renamed by Workday get the current name;
  REST endpoints get the catalog tool name (`Projects.create_projects_plan_phases`)
  with the method and path in `http_method` / `rest_path`. Operations still not in
  the catalog move to apis/operations_unresolved.csv (`candidate_op_id`), and
  rows that point at them keep the text in `op_candidate`.
- Non-canonical bp_ids go through kb/bp_aliases.csv; notes in typical_bps move
  to `typical_bps_note`.
- Multi-value cells use ' | ' instead of '; '."""
import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

from kb import snapshot
from kb.keys import MULTI_SEP, REPO, Resolver, bp_id_from_name, check_format, slug

csv.field_size_limit(sys.maxsize)
R = None


def resolver():
    global R
    if R is None:
        R = Resolver()
    return R


# ---------- io ----------

def read_csv(p):
    text = p.read_text(encoding="utf-8")
    nl = "\r\n" if "\r\n" in text[:4096] else "\n"
    rows = list(csv.DictReader(io.StringIO(text, newline="")))
    head = next(csv.reader(io.StringIO(text, newline="")))
    return head, rows, nl


def write_csv(p, head, rows, nl="\n"):
    buf = io.StringIO()
    w = csv.DictWriter(buf, head, lineterminator=nl, extrasaction="raise")
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c, "") for c in head})
    new = buf.getvalue()
    if p.read_text(encoding="utf-8") != new:
        p.write_text(new, encoding="utf-8")
        print(f"  wrote {p}")


def write_json(p, obj):
    new = json.dumps(obj, indent=2, ensure_ascii=False) + "\n"
    old = p.read_text(encoding="utf-8")
    if old != new:
        p.write_text(new, encoding="utf-8")
        print(f"  wrote {p}")


def insert_after(head, after, col):
    if col in head:
        return head
    i = head.index(after) + 1 if after in head else len(head)
    return head[:i] + [col] + head[i:]


def split(cell, seps=(MULTI_SEP, "; ")):
    if not cell:
        return []
    for s in seps:
        cell = cell.replace(s, "\x00")
    return [v.strip() for v in cell.split("\x00") if v.strip()]


def resep(cell):
    return MULTI_SEP.join(split(cell))


def seg_cap(segment):
    return re.sub(r"[^A-Za-z0-9]+", "_", segment).strip("_")


def op_id_for(segment, tool_name, name=""):
    """Canonical op_id for a catalog tool: Workday's spelling of the operation when
    the tool is <segment>_<operation>, else the tool name without the segment prefix."""
    if not segment or not tool_name:
        return ""
    # A few catalog tools are the same endpoint with a query string
    # (find_..._attachments?type=view_file): they share the base operation's op_id.
    tool_name, name = tool_name.split("?", 1)[0], name.split("?", 1)[0]
    s = slug(segment)
    if name and tool_name.lower() == f"{s}_{name.lower()}":
        op = name
    else:
        op = tool_name[len(s) + 1:] if tool_name.lower().startswith(s + "_") else tool_name
    oid = f"{seg_cap(segment)}.{op}"
    if check_format("op_id", oid):   # e.g. a tool name with a query string
        return ""
    return oid if resolver().op_key(oid) in resolver().ops else ""


# ---------- BP ids ----------

def bp_lookup(kb):
    """alias -> canonical bp_id for one KB, from kb/bp_aliases.csv."""
    with open(REPO / "kb" / "bp_aliases.csv", newline="") as f:
        return {r["alias"]: r["canonical_bp_id"] for r in csv.DictReader(f) if r["source_kb"] == kb}


def hr_bp_id(name, aliases):
    if not name:
        return ""
    bid = aliases.get(name) or bp_id_from_name(name)
    return bid if bid in resolver().bps else ""


def rename_bp_type(head, rows, aliases):
    """bp_type -> bp_name plus a canonical bp_id column in front of it."""
    if "bp_type" in head:
        head = ["bp_name" if c == "bp_type" else c for c in head]
        for r in rows:
            r["bp_name"] = r.pop("bp_type")
    if "bp_id" not in head:
        i = head.index("bp_name")
        head = head[:i] + ["bp_id"] + head[i:]
    for r in rows:
        r["bp_id"] = hr_bp_id(r["bp_name"], aliases)
    return head


# ---------- HR ----------

def conform_hr(kb_dir: Path):
    d = kb_dir / "data"
    aliases = bp_lookup("hr")
    good = ("exact_same_segment", "exact_other_segment")

    # bp_op_links: the verified BP -> op matches. Build the op_id maps from it first.
    p = d / "bp_op_links.csv"
    head, links, nl = read_csv(p)
    head = rename_bp_type(head, links, aliases)
    for r in links:
        if r["op_id"].startswith("op:"):
            r["op_id"] = op_id_for(r["matched_segment"], r["matched_tool_name"], r["op_id"][3:])
    write_csv(p, head, links, nl)
    by_raw = {}       # (bp_name, raw entry) -> [op_id] (exact matches only)
    by_title = {}     # (bp_name, matched_title) -> op_id; crosswalk api rows name the op by title
    for r in links:
        if r["op_id"]:
            by_title[(r["bp_name"], r["matched_title"])] = r["op_id"]
            if r["status"] in good and r["raw_entry"]:
                by_raw.setdefault((r["bp_name"], r["raw_entry"]), []).append(r["op_id"])

    def ops_for(bp_name, raws):
        out = []
        for raw in raws:
            for o in by_raw.get((bp_name, raw), []):
                if o not in out:
                    out.append(o)
        return out

    # business_processes_hr.csv / .json
    p = d / "business_processes_hr.csv"
    head, rows, nl = read_csv(p)
    head = rename_bp_type(head, rows, aliases)
    head = insert_after(head, "web_service_ops", "web_service_ops_raw")
    for r in rows:
        if not r.get("web_service_ops_raw"):
            r["web_service_ops_raw"] = r["web_service_ops"]
        r["web_service_ops"] = MULTI_SEP.join(ops_for(r["bp_name"], split(r["web_service_ops_raw"], (MULTI_SEP,))))
    write_csv(p, head, rows, nl)

    p = d / "business_processes_hr.json"
    recs = json.loads(p.read_text(encoding="utf-8"))
    out = []
    for b in recs:
        name = b.get("bp_name", b.get("bp_type"))
        raw = b.get("web_service_ops_raw", b.get("web_service_ops", []))
        nb = {"bp_id": hr_bp_id(name, aliases), "bp_name": name}
        for k, v in b.items():
            if k in ("bp_type", "bp_name", "bp_id", "web_service_ops_raw"):
                continue
            if k == "web_service_ops":
                nb["web_service_ops"] = ops_for(name, raw)
                nb["web_service_ops_raw"] = raw
            else:
                nb[k] = v
        out.append(nb)
    write_json(p, out)

    # bp_steps_hr, web_services_hr
    p = d / "bp_steps_hr.csv"
    head, rows, nl = read_csv(p)
    write_csv(p, rename_bp_type(head, rows, aliases), rows, nl)

    p = d / "web_services_hr.csv"
    head, rows, nl = read_csv(p)
    head = rename_bp_type(head, rows, aliases)
    if "op_id" not in head:
        head = ["op_id"] + head
    for r in rows:
        r["op_id"] = op_id_for(r["segment"], r["tool_name"], r["title"].replace(" ", "_"))
    write_csv(p, head, rows, nl)
    tool2op = {r["tool_name"]: r["op_id"] for r in rows}

    # crosswalk: api rows carry op:<Operation>; resolve through the BP's links.
    p = d / "crosswalk.csv"
    head, rows, nl = read_csv(p)
    head = rename_bp_type(head, rows, aliases)
    for r in rows:
        if r["op_id"].startswith("op:") or (not r["op_id"] and r["web_service_op"]):
            r["op_id"] = by_title.get((r["bp_name"], r["web_service_op"]), "")
    write_csv(p, head, rows, nl)

    # web_services_key_ops.json
    p = d / "web_services_key_ops.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    ops = []
    for o in doc["operations"]:
        name = o.get("bp_name", o.get("bp_type"))
        no = {}
        for k, v in o.items():
            if k in ("bp_type", "bp_name", "bp_id"):
                if "bp_id" not in no:
                    no["bp_id"] = hr_bp_id(name, aliases) or None
                    no["bp_name"] = name
            else:
                no[k] = v
        ops.append(no)
    doc["operations"] = ops
    write_json(p, doc)

    # Graph: typed ids
    p = d / "kb_graph_nodes.csv"
    head, nodes, nl = read_csv(p)
    idmap = {}
    for n in nodes:
        old = n["id"]
        if old.startswith("bp:"):
            bid = hr_bp_id(old[3:], aliases)
            idmap[old] = f"bp:{bid}" if bid else old
        elif old.startswith("op:") and "." not in old:
            at = json.loads(n["attributes"] or "{}")
            segs, tools = at.get("segments", []), at.get("tool_names", [])
            oid = op_id_for(segs[0], tools[0], old[3:]) if segs and tools else ""
            if not oid and tools:
                oid = tool2op.get(tools[0], "")
            idmap[old] = f"op:{oid}" if oid else old
    seen, keep = set(), []
    for n in nodes:
        n["id"] = idmap.get(n["id"], n["id"])
        if n["id"] not in seen:
            seen.add(n["id"])
            keep.append(n)
    write_csv(p, head, keep, nl)

    p = d / "kb_graph_edges.csv"
    head, edges, nl = read_csv(p)
    seen, keep = set(), []
    for e in edges:
        for c in ("src", "dst"):
            v = e[c]
            if v.startswith("bp:") and v not in idmap:
                bid = hr_bp_id(v[3:], aliases)
                idmap[v] = f"bp:{bid}" if bid else v
            e[c] = idmap.get(v, v)
        k = (e["src"], e["dst"], e["rel"], e["source"])
        if k not in seen:
            seen.add(k)
            keep.append(e)
    write_csv(p, head, keep, nl)

    # security_groups_hr: notes out of the domain names.
    p = d / "security_groups_hr.csv"
    head, rows, nl = read_csv(p)
    head = insert_after(head, "typical_domains", "typical_domains_note")
    for r in rows:
        doms, notes = [], split(r.get("typical_domains_note", ""), (MULTI_SEP,))
        for v in split(r["typical_domains"], (MULTI_SEP,)):
            if v.startswith("Domains needed"):
                notes.append(v)
                continue
            if "(name varies)" in v:
                v = v.replace(" (name varies)", "")
                notes.append(f"{v}: name varies by tenant")
            doms.append(v)
        r["typical_domains"] = MULTI_SEP.join(doms)
        r["typical_domains_note"] = MULTI_SEP.join(dict.fromkeys(notes))
    write_csv(p, head, rows, nl)


# ---------- PSA ----------

# SOAP operations the PSA research named by an older or guessed name.
PSA_SOAP_RENAMES = {
    "Resource_Management.Put_Project_Role": "Resource_Management.Put_Project_Worker_Role",
    "Revenue_Management.Put_Customer_Contract": "Revenue_Management.Submit_Customer_Contract",
    "Revenue_Management.Put_Customer_Invoice": "Revenue_Management.Submit_Customer_Invoice",
}
# REST endpoints whose catalog tool name does not follow <verb>_<api>_<path> (checked by hand
# against data/apis.parquet; method + path in http_method / rest_path).
PSA_REST_IDS = {
    "projects.GET_projects": "Projects.find_project",
    "projects.GET_resourcePlanLines": "Projects.find_project_resource_plan_line",
    "projects.GET_taskResources": "Projects.find_project_task_resource",
    "projects.GET_adHocProjectTimeTransactions": "Projects.find_projects_adhoc_time_transaction",
    "projects.POST_resourceForecastLines_allocations": "Projects.create_resource_forecast_allocations",
    "timeTracking.POST_workers_workerTimeBlocks": "Time_Tracking.create_timeTracking_workers_workerTimeBlock",
    "timeTracking.PATCH_workers_workerTimeBlocks": "Time_Tracking.update_timeTracking_workers_worker_time_block",
    "timeTracking.DELETE_workers_workerTimeBlocks": "Time_Tracking.delete_timeTracking_workers_worker_time_block",
    "timeTracking.GET_workerTimeBlocks": "Time_Tracking.find_worker_time_block",
    "timeTracking.GET_workers_period": "Time_Tracking.find_time_tracking_worker_period",
    "timeTracking.GET_timeValidations": "Time_Tracking.list_time_tracking_validations",
    "timeTracking.POST_timeClockEvents": "Time_Tracking.create_time_tracking_clock_event",
    "timeTracking.POST_workers_timeReviewEvents": "Time_Tracking.create_timeTracking_workers_timeReviewEvents",
    "customerAccounts.GET_invoices": "Customer_Accounts.find_customer_account_invoices",
    "customerAccounts.GET_customers": "Customers.find_customer_account_customer",
}
REST_VERBS = {"GET": ["get", "find", "list"], "POST": ["create", "post"], "PUT": ["put", "update"],
              "PATCH": ["update", "patch"], "DELETE": ["delete", "remove"]}


def _camel(s):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", s).lower()


def rest_op_id(api, method, path):
    """Catalog op_id for a REST endpoint, e.g. POST /ccx/api/projects/v1/{tenant}/planPhases
    -> Projects.create_projects_plan_phases. '' when the catalog has no such tool."""
    R = resolver()
    by_name = {}
    for key, name in R.ops.items():
        by_name.setdefault(name.lower(), key)
    parts = [x for x in path.split("/")[5:] if x and not x.startswith("{")]
    body = "_".join(_camel(x) for x in parts)
    for v in REST_VERBS.get(method, []):
        for a in dict.fromkeys((_camel(api), api.lower())):
            for nm in (f"{v}_{a}_{body}", f"{v}_{body}"):
                key = by_name.get(nm.lower())
                if key:
                    seg = key.split(".", 1)[0]
                    seg_name = next(s for s in _segments() if slug(s) == seg)
                    name = R.ops[key]
                    op = name[len(seg) + 1:] if name.lower().startswith(seg + "_") else name
                    return f"{seg_cap(seg_name)}.{op}"
    return ""


_SEGS = None


def _segments():
    global _SEGS
    if _SEGS is None:
        import pyarrow.parquet as pq
        _SEGS = sorted(set(pq.read_table(REPO / "data" / "apis.parquet", columns=["segment"]).column(0).to_pylist()))
    return _SEGS


def conform_psa(kb_dir: Path):
    R = resolver()
    aliases = bp_lookup("psa")

    def canon_bp(b):
        b = aliases.get(b, b)
        return b if b in R.bps else ""

    ok = lambda o: bool(o) and R.op_key(o) in R.ops

    # operations
    p = kb_dir / "apis" / "operations.csv"
    head, ops, nl = read_csv(p)
    up = kb_dir / "apis" / "operations_unresolved.csv"
    unres_prev = read_csv(up)[1] if up.exists() else []
    head = insert_after(head, "protocol", "http_method")
    rmap = {}
    keep, unres = [], []
    for r in ops + [dict(x, op_id=x["candidate_op_id"]) for x in unres_prev]:
        cand = r["op_id"]
        if r["protocol"] == "REST" and " " not in cand and "_" in cand.split(".", 1)[-1] and not ok(cand):
            api, rest = cand.split(".", 1)
            method = rest.split("_", 1)[0]
            r["http_method"] = method
            new = PSA_REST_IDS.get(cand) or rest_op_id(api, method, r["rest_path"])
            new = new if ok(new) else ""
        elif ok(cand):
            new = cand
        else:
            new = PSA_SOAP_RENAMES.get(cand, "")
            new = new if ok(new) else ""
        rmap[cand] = new
        if r.get("related_bp_id"):
            r["related_bp_id"] = MULTI_SEP.join(dict.fromkeys(filter(None, (canon_bp(b) for b in split(r["related_bp_id"])))))
        if new:
            r["op_id"] = new
            keep.append(r)
        else:
            r["candidate_op_id"] = cand
            unres.append(r)
    seen, dedup = set(), []
    for r in keep:
        if r["op_id"] not in seen:
            seen.add(r["op_id"])
            dedup.append(r)
    write_csv(p, head, dedup, nl)
    uhead = ["candidate_op_id"] + [c for c in head if c != "op_id"]
    if not up.exists():
        up.write_text("")
    for x in unres_prev:
        rmap.setdefault(x["candidate_op_id"], "")

    # op_table_map; tables an unresolved op touches keep their access in
    # operations_unresolved.table_access ("table:read | table:write").
    p = kb_dir / "apis" / "op_table_map.csv"
    head, rows, nl = read_csv(p)
    access = {}
    for x in unres_prev:
        access.setdefault(x["candidate_op_id"], []).extend(split(x.get("table_access", ""), (MULTI_SEP,)))
    for r in rows:
        o = rmap.get(r["op_id"], r["op_id"])
        if not ok(o):
            access.setdefault(r["op_id"], []).append(f"{r['table_id']}:{r['access']}")
    for r in unres:
        r["table_access"] = MULTI_SEP.join(dict.fromkeys(access.get(r["candidate_op_id"], [])))
    if "table_access" not in uhead:
        uhead.append("table_access")
    write_csv(up, uhead, sorted(unres, key=lambda r: r["candidate_op_id"]), nl)
    seen, out = set(), []
    for r in rows:
        r["op_id"] = rmap.get(r["op_id"], r["op_id"])
        k = (r["op_id"], r["table_id"], r["access"])
        if ok(r["op_id"]) and k not in seen:
            seen.add(k)
            out.append(r)
    write_csv(p, head, out, nl)

    # chain
    p = kb_dir / "psa_chain.csv"
    head, rows, nl = read_csv(p)
    head = insert_after(head, "op_id", "op_candidate")
    for r in rows:
        vals = split(r["op_id"]) + split(r.get("op_candidate", ""))
        good = [rmap.get(o, o) for o in vals if ok(rmap.get(o, o))]
        bad = [o for o in vals if not ok(rmap.get(o, o))]
        r["op_id"] = MULTI_SEP.join(dict.fromkeys(good))
        r["op_candidate"] = MULTI_SEP.join(dict.fromkeys(bad))
        for c in ("bp_initiators", "bp_approvers", "table_domains"):
            r[c] = resep(r[c])
        if r["bp_id"]:
            r["bp_id"] = canon_bp(r["bp_id"]) or r["bp_id"]
    # A renamed op can now repeat a row that already named the current op: keep the
    # row with the higher op_confidence.
    rank = {"high": 0, "medium": 1, "low": 2}
    best = {}
    for i, r in enumerate(rows):
        k = (r["table_id"], r["bp_id"], r["bp_access"], r["op_id"], r["op_candidate"])
        if k not in best or rank.get(r["op_confidence"], 3) < rank.get(rows[best[k]]["op_confidence"], 3):
            best[k] = i
    rows = [r for i, r in enumerate(rows) if best[(r["table_id"], r["bp_id"], r["bp_access"], r["op_id"], r["op_candidate"])] == i]
    write_csv(p, head, rows, nl)

    # security
    p = kb_dir / "security" / "bp_security.csv"
    head, rows, nl = read_csv(p)
    out, canonical_row = {}, set()
    for r in rows:
        orig = r["bp_id"]
        r["bp_id"] = canon_bp(orig) or orig
        for c in head:
            if c.endswith("_groups"):
                r[c] = resep(r[c])
        if r["bp_id"] not in out:
            out[r["bp_id"]] = r
            if orig == r["bp_id"]:
                canonical_row.add(orig)
            continue
        # An alias row (correct_time_entry -> enter_time) folds into its canonical row,
        # whichever comes first in the file.
        if orig == r["bp_id"] and r["bp_id"] not in canonical_row:
            a, b = r, out[r["bp_id"]]
            canonical_row.add(orig)
        else:
            a, b = out[r["bp_id"]], r
        for c in head:
            if c.endswith("_groups"):
                a[c] = MULTI_SEP.join(dict.fromkeys(split(a[c]) + split(b[c])))
        a["notes"] = MULTI_SEP.join(filter(None, [a["notes"], f"{b['bp_name']}: {b['notes']}" if b["notes"] else ""]))
        out[r["bp_id"]] = a
    write_csv(p, head, list(out.values()), nl)

    p = kb_dir / "security" / "domains.csv"
    head, rows, nl = read_csv(p)
    for r in rows:
        r["typical_security_groups"] = resep(r["typical_security_groups"])
    write_csv(p, head, rows, nl)

    p = kb_dir / "security" / "security_groups.csv"
    head, rows, nl = read_csv(p)
    head = insert_after(head, "typical_bps", "typical_bps_note")
    for r in rows:
        bps, notes = [], split(r.get("typical_bps_note", ""), (MULTI_SEP,))
        for v in split(r["typical_bps"]):
            m = re.fullmatch(r"([a-z0-9_]+)\s*(\((.*)\))?", v)
            b = canon_bp(m.group(1)) if m else ""
            if b:
                bps.append(b)
                if m.group(3):
                    notes.append(f"{b}: {m.group(3)}")
            else:
                notes.append(v)
        r["typical_bps"] = MULTI_SEP.join(dict.fromkeys(bps))
        r["typical_bps_note"] = MULTI_SEP.join(dict.fromkeys(notes))
        r["typical_domains"] = resep(r["typical_domains"])
    write_csv(p, head, rows, nl)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kbs", nargs="+", choices=("hr", "psa"))
    ap.add_argument("--kb-dir", type=Path, help="conform this folder instead of the master (one KB only)")
    a = ap.parse_args()
    if a.kb_dir and len(a.kbs) > 1:
        ap.error("--kb-dir applies to one KB, not several")
    for kb in a.kbs:
        d = a.kb_dir or snapshot.MASTERS[kb]
        print(f"{kb}: {d}")
        {"hr": conform_hr, "psa": conform_psa}[kb](d)


if __name__ == "__main__":
    main()
