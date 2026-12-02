"""Guided checklists for human_only steps that Workday has no web service for (TB-008). Stdlib only.

Creating security groups and changing domain security policies are human_only under SEC-002, and Workday offers no
web service write for either. For these steps Tenant Build turns the simplified template into:

  1. a checklist of the exact Workday tasks, in order, with what to type on each screen (checklist.md);
  2. a read-only capture request (WQL, GET only) a person pushes as capture/requests/NNNN-*.json;
  3. a read-back: verify() compares what the capture found with the template, row by row.

    python3 -m tb.cli guided <package> <out_dir> [<step>=<file.csv> ...]
    python3 -m tb.cli verify-guided <package> <capture_run_dir> [<step>=<file.csv> ...]

The read-back uses the WQL sources allSecurityGroups and domainSecurityPolicies, whose field names were read from
the demo tenant on 2026-12-02. It is not yet proven whether domainSecurityPolicies shows a pending change before it
is activated, so the activation step is reported as `unconfirmed`: the person who ran Activate Pending Security Policy
Changes confirms it, and the report says so instead of passing it.
"""
import gzip, json, os
from . import template as T

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GROUP_QUERY = "SELECT displayID, type, inactive, assignableRole FROM allSecurityGroups WHERE workday_Owned = false"
DOMAIN_FIELDS = "displayID, domainName, policyIsActive, modifySecurityGroups, view_OnlySecurityGroups, putSecurityGroups, get_OnlySecurityGroups"
REPORT_FIELD = {"modify": "modifySecurityGroups", "view": "view_OnlySecurityGroups"}
INTEGRATION_FIELD = {"put": "putSecurityGroups", "get": "get_OnlySecurityGroups"}
REPORT_LABEL = {"modify": "View and Modify", "view": "View Only"}
INTEGRATION_LABEL = {"put": "Get and Put", "get": "Get Only"}


def _quote(v):
    if '"' in v or "\\" in v:
        raise ValueError(f"{v!r}: a name with a double quote or backslash can't go in a read-back query")
    return f'"{v}"'


def domain_item(i, domain):
    return {"name": f"tb_domain_{i:02d}", "query": f"SELECT {DOMAIN_FIELDS} FROM domainSecurityPolicies WHERE domainName = {_quote(domain)}"}


def _true(v):
    return v is True or str(v).strip().lower() in ("true", "1", "yes")


def _names(v):
    """Group names out of a WQL value: one {descriptor, id} object, a list of them, or plain text."""
    if v is None:
        return []
    if isinstance(v, list):
        return [n for x in v for n in _names(x)]
    if isinstance(v, dict):
        return [v.get("descriptor")] if v.get("descriptor") else []
    return [str(v)]


# --- one handler per guided object ---------------------------------------------------------------------------------

class SecurityGroups:
    def check(self, rows):
        errs = []
        for r in rows:
            v = r["values"]
            role_based = v["type"].startswith("Role-Based")
            if role_based and not v.get("role"):
                errs.append({"line": r["line"], "key": v["group_name"], "errors": ["Role: required for a role-based group"]})
            if not role_based and v.get("role"):
                errs.append({"line": r["line"], "key": v["group_name"], "errors": ["Role: only role-based groups take a role"]})
        return errs

    def tasks(self, rows):
        out = []
        roles = sorted({r["values"]["role"] for r in rows if r["values"].get("role")})
        if roles:
            out.append({"task": "Maintain Assignable Roles", "do": [
                "Check each role below exists. Add any that does not (Enabled for: Supervisory Organization).",
                *[f"Role: {x}" for x in roles]], "check": None})
        for r in rows:
            v = r["values"]
            do = [f"Type of Tenanted Security Group: {v['type']}", f"Name: {v['group_name']}"]
            if v.get("role"):
                do += [f"Assignable Roles: {v['role']}",
                       "Access Rights to Organizations: Applies to Current Organization and Unassigned Subordinates"]
            if v.get("comment"):
                do.append(f"Comment: {v['comment']}")
            do.append("Leave Inactive unticked. Do not add members here.")
            out.append({"task": "Create Security Group", "do": do, "check": f"group {v['group_name']}"})
        return out

    def queries(self, rows):
        return [{"name": "tb_security_groups", "query": GROUP_QUERY}] if rows else []

    def verify(self, rows, cap):
        found = {}
        for g in cap.get("tb_security_groups", []):
            found.setdefault(g.get("displayID"), []).append(g)
        out = []
        for r in rows:
            v = r["values"]
            hits = found.get(v["group_name"], [])
            item = {"key": v["group_name"]}
            if "tb_security_groups" not in cap:
                item["result"] = "not_read"
            elif not hits:
                item["result"] = "missing"
            elif len(hits) > 1:
                item["result"], item["differences"] = "differs", {"name": f"{len(hits)} groups have this name"}
            else:
                g, diffs = hits[0], {}
                if g.get("type") != v["type"]:
                    diffs["type"] = {"from": g.get("type"), "to": v["type"]}
                if (v.get("role") or None) != (_names(g.get("assignableRole")) or [None])[0]:
                    diffs["role"] = {"from": _names(g.get("assignableRole")), "to": v.get("role")}
                if _true(g.get("inactive")):
                    diffs["inactive"] = {"from": True, "to": False}
                item["result"] = "differs" if diffs else "done"
                if diffs:
                    item["differences"] = diffs
            out.append(item)
        return out


class DomainPolicies:
    def check(self, rows):
        return [{"line": r["line"], "key": T.row_key(TEMPLATES["domain_security_policy"], r["values"]),
                 "errors": ["no access given: removing a permission is a separate change"]}
                for r in rows if r["values"]["report_access"] == "none" and r["values"]["integration_access"] == "none"]

    def tasks(self, rows):
        out, by_group = [], {}
        for r in rows:
            by_group.setdefault(r["values"]["group_name"], []).append(r["values"])
        for g, vs in by_group.items():
            do = ["Operation: Add", f"Source Security Group: {g}"]
            rep = [v for v in vs if v["report_access"] != "none"]
            integ = [v for v in vs if v["integration_access"] != "none"]
            if rep:
                do.append("Domain Security Policy Permissions, Report/Task Permissions tab: add a row per domain")
                do += [f"  {v['domain']}: {REPORT_LABEL[v['report_access']]}" for v in rep]
            if integ:
                do.append("Domain Security Policy Permissions, Integration Permissions tab: add a row per domain")
                do += [f"  {v['domain']}: {INTEGRATION_LABEL[v['integration_access']]}" for v in integ]
            do.append("Keep every permission the group already has: this adds, it does not replace.")
            out.append({"task": "Maintain Permissions for Security Group", "do": do,
                        "check": f"{len(vs)} domain permission(s) for {g}"})
        return out

    def queries(self, rows):
        return [domain_item(i, d) for i, d in enumerate(sorted({r["values"]["domain"] for r in rows}), start=1)]

    def verify(self, rows, cap):
        items = {q["query"]: q["name"] for q in self.queries(rows)}
        by_domain = {}
        for q, name in items.items():
            for d in cap.get(name, []):
                name = (_names(d.get("domainName")) or _names(d.get("displayID")) or [None])[0]
                by_domain.setdefault(name, d)
        out = []
        for r in rows:
            v = r["values"]
            item = {"key": T.row_key(TEMPLATES["domain_security_policy"], v)}
            name = domain_item(0, v["domain"])["query"]
            if items.get(name) not in cap:
                item["result"] = "not_read"; out.append(item); continue
            d = by_domain.get(v["domain"])
            if d is None:
                item["result"] = "missing"; item["differences"] = {"domain": "no domain with this name"}
                out.append(item); continue
            diffs = {}
            if not _true(d.get("policyIsActive")):
                diffs["policy"] = "the domain's policy is not active"
            for want, fields, label in ((v["report_access"], REPORT_FIELD, "report_access"),
                                        (v["integration_access"], INTEGRATION_FIELD, "integration_access")):
                has = [k for k, f in fields.items() if v["group_name"] in _names(d.get(f))]
                got = has[0] if has else "none"
                if want != "none" and got != want:
                    diffs[label] = {"from": got, "to": want}
            item["result"] = "differs" if diffs else "done"
            if diffs:
                item["differences"] = diffs
            out.append(item)
        return out


class Activation:
    """No rows of its own: one activation covers every pending change. Its read-back is the domain read-back, which
    only sees active policies."""

    def check(self, rows):
        return []

    def tasks(self, rows):
        return [{"task": "Activate Pending Security Policy Changes", "do": [
            "Comment: Tenant Build security package",
            "Read the list of pending changes: it should hold only the permissions above (and anything a colleague "
            "is part way through, which you should check with them first).",
            "Tick Confirm and click OK."], "check": None}]

    def queries(self, rows):
        return []

    def verify(self, rows, cap):
        return [{"key": "activation", "result": "unconfirmed",
                 "note": "Confirm in Workday that Activate Pending Security Policy Changes ran after the permission "
                         "changes (its event shows in the security history). The read-back can't tell yet."}]


HANDLERS = {"security_group": SecurityGroups, "domain_security_policy": DomainPolicies,
            "security_policy_activation": Activation}
TEMPLATES = {}


def _template(obj):
    if obj not in TEMPLATES:
        TEMPLATES[obj] = T.load(obj)
    return TEMPLATES[obj]


def steps(pkg, data=None):
    """[(step, handler, rows, rejects)] for the package's guided steps that are ready."""
    from .runner import data_path, package
    data, out = data or {}, []
    for s in package(pkg)["steps"]:
        if s["method"] != "guided" or s["status"] != "ready":
            continue
        h = HANDLERS[s["object"]]()
        if s.get("template"):
            t = _template(s["template"])
            rows, rejects = T.read(t, open(data_path(data.get(s["id"], s["demo"])), encoding="utf-8-sig").read())
            rejects += h.check(rows)
            bad = {x["line"] for x in rejects}
            rows = [r for r in rows if r["line"] not in bad]
        else:
            rows, rejects = [], []
        out.append((s, h, rows, rejects))
    return out


def build(pkg, data=None):
    """(checklist markdown, capture request, rejects by step)."""
    st = steps(pkg, data)
    md = [f"# Tenant Build checklist: {pkg}", "",
          "These steps are human_only under SEC-002: a person does them in Workday, in this order. Tick each box as "
          "you go. When you are done, push the read-back request (capture-request.json, as a new file in "
          "capture/requests/) and run `python3 -m tb.cli verify-guided` on the capture: it says which rows are done.", ""]
    n, items, rejects = 0, [], {}
    for s, h, rows, rej in st:
        if rej:
            rejects[s["id"]] = rej
        md.append(f"## {s['id'].replace('_', ' ').capitalize()}")
        md.append("")
        if rej:
            md += [f"> {len(rej)} row(s) left out because they failed the template: see rejects.json.", ""]
        for t in h.tasks(rows) if (rows or not s.get("template")) else []:
            n += 1
            md.append(f"{n}. [ ] Workday task **{t['task']}**")
            md += [f"     - {line.strip()}" if line.startswith("  ") else f"   - {line}" for line in t["do"]]
            if t["check"]:
                md.append(f"   - Read-back checks: {t['check']}")
            md.append("")
        items += h.queries(rows)
    req = {"note": f"Tenant Build read-back for the {pkg} checklist (TB-008). GET only.", "items": items}
    return "\n".join(md), req, rejects


def load_capture(run_dir):
    """{item name: rows} from an unsealed capture run (capture/fetch_artifact.sh output)."""
    m = json.load(open(os.path.join(run_dir, "manifest.json")))
    out = {}
    for it in m["items"]:
        if it.get("status") != "ok":
            continue
        rows = []
        for p in it.get("parts", []):
            with gzip.open(os.path.join(run_dir, p["file"]), "rt") as f:
                rows += [json.loads(line) for line in f if line.strip()]
        out[it["name"]] = rows
    return out


def verify(pkg, cap, data=None):
    rep = {"package": pkg, "steps": []}
    for s, h, rows, rej in steps(pkg, data):
        items = h.verify(rows, cap)
        rep["steps"].append({"step": s["id"], "rejected": rej, "items": items,
                             "counts": {k: sum(1 for i in items if i["result"] == k) for k in ("done", "differs", "missing", "not_read", "unconfirmed")}})
    # ok: every row read back as done; activation stays a person's confirmation, listed under needs_person
    rep["ok"] = all(not st["rejected"] and st["counts"]["done"] + st["counts"]["unconfirmed"] == len(st["items"]) for st in rep["steps"])
    rep["needs_person"] = [i["note"] for st in rep["steps"] for i in st["items"] if i["result"] == "unconfirmed"]
    return rep
