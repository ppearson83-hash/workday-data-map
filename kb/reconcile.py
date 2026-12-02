"""Reconcile the HR, PSA and Finance knowledge bases (MAP-006).

    python -m kb.reconcile [--report-dir kb/reports]

Reads only the pinned snapshot (kb/snapshot/{hr,psa,finance}), the alias table kb/bp_aliases.csv and the published
data/ files (for the operation -> table map of MAP-005 and for link counts), and writes

  kb/reports/reconcile.csv   one row per pair of knowledge bases that hold the same table, process, operation,
                             domain or group, with both values, both sources and both files
  kb/reports/reconcile.md    totals per type and the five highest-impact conflicts

Rerunning gives byte-identical output: every input is pinned and every list is sorted.

Row types (column `type`; `base_type` keeps the underlying kind when `type` is tenant_vs_inferred):

  table_area      a table both KBs list, with both classifications side by side. status 'conflict' when the two
                  disagree on which KB owns it, else 'overlap' (listed so the overlap count can be checked).
  bp_alias        one process spelled with different bp_ids, resolved through kb/bp_aliases.csv.
  op_link         an operation two KBs both link, with different tables or access, a different process, or a
                  different confidence.
  domain_mapping  a security domain two KBs both describe, with a different functional area or different groups.
  group_mapping   a security group two KBs both describe, with different typical domains or a different kind.
  tenant_vs_inferred  any of the above where one side was read from a tenant (Finance) and the other is inferred.
                  The tenant side's value is not printed (SEC-003): the report is public, the tenant read is not.

`proposed_resolution` is left empty for a person to fill in.
"""
import argparse
import csv
import io
import re
import sys
from collections import defaultdict
from pathlib import Path

from kb import keys, provenance

csv.field_size_limit(sys.maxsize)
REPO = Path(__file__).resolve().parent.parent
SNAP = REPO / "kb" / "snapshot"
DATA = REPO / "data"
KBS = ("hr", "psa", "finance")
TYPES = ("table_area", "bp_alias", "op_link", "domain_mapping", "group_mapping", "tenant_vs_inferred")
COLS = ("type", "base_type", "status", "key", "aspect", "kb_a", "value_a", "source_a", "file_a",
        "kb_b", "value_b", "source_b", "file_b", "inbound_links", "proposed_resolution")
WITHHELD = "(read from a tenant; not published, SEC-003)"
SEP = keys.MULTI_SEP


def rows(kb, rel):
    with open(SNAP / kb / rel, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def split(v):
    return sorted({x.strip() for x in re.split(r"\s*\|\s*", v or "") if x.strip()})


def src(text, field=None):
    """Source of one field from a KB's free-text source. Texts such as 'catalog(domain,tables); inferred(functional_area,
    groups)' or 'catalog; functional_area/sensitivity/groups=inferred' name an origin per field; use that origin when
    the field is named, else the text's overall source."""
    t = str(text or "")
    if field:
        for origin, fields in re.findall(r"([a-z_]+)\(([^)]*)\)", t):
            if field in re.split(r"[,/ ]+", fields):
                return provenance.source_of(origin)
        for fields, origin in re.findall(r"([a-z_/]+)\s*=\s*([a-z_]+)", t):
            if field in fields.split("/"):
                return provenance.source_of(origin)
    return provenance.source_of(t)


def gnorm(groups):
    """A set of group names compared without qualifiers: 'Employee As Self (own record)' is 'Employee As Self'."""
    return {re.sub(r"\s*\([^)]*\)", "", g).strip().lower() for g in groups} - {""}


def norm(v):
    return re.sub(r"[^a-z0-9]+", " ", str(v).lower()).strip()


class Report:
    def __init__(self):
        self.out = []

    def add(self, base, key, aspect, a, b, inbound, status="conflict"):
        """a, b: (kb, value, source, file). Sides are ordered by KBS so a row reads the same on every run."""
        if KBS.index(a[0]) > KBS.index(b[0]):
            a, b = b, a
        t = base
        if {a[2], b[2]} == {"tenant", "inferred"} and status == "conflict":
            t = "tenant_vs_inferred"
        va = WITHHELD if a[2] == "tenant" else a[1]
        vb = WITHHELD if b[2] == "tenant" else b[1]
        self.out.append(dict(type=t, base_type=base, status=status, key=key, aspect=aspect,
                             kb_a=a[0], value_a=va, source_a=a[2], file_a=f"{a[0]}/{a[3]}",
                             kb_b=b[0], value_b=vb, source_b=b[2], file_b=f"{b[0]}/{b[3]}",
                             inbound_links=inbound, proposed_resolution=""))

    def pairs(self, base, key, aspect, sides, inbound, differ=lambda x, y: norm(x) != norm(y), status=None):
        """sides: {kb: (value, source, file)}. One row per pair of KBs whose values differ (or every pair when
        status is given)."""
        ks = [k for k in KBS if k in sides]
        for i, ka in enumerate(ks):
            for kb_ in ks[i + 1:]:
                va, vb = sides[ka], sides[kb_]
                st = status(ka, kb_) if status else ("conflict" if differ(va[0], vb[0]) else None)
                if st:
                    self.add(base, key, aspect, (ka, *va), (kb_, *vb), inbound, st)


# ------------------------------------------------------------------ link counts (impact)
def link_counts():
    import duckdb
    con = duckdb.connect()
    d = str(DATA)
    q = lambda s: dict(con.execute(s.replace("{d}", d)).fetchall())
    return dict(
        table=q("select to_table, count(*) from '{d}/relationships.parquet' group by 1"),
        domain=q("select domain, count(distinct table_name) from '{d}/domains.parquet' group by 1"),
        bp=q("select bp_id, count(*) from '{d}/chain.parquet' where bp_id is not null group by 1"),
        op=q("select catalog_op, count(*) from '{d}/chain.parquet' where catalog_op is not null group by 1"),
    )


# ------------------------------------------------------------------ tables
def tables(rep, links):
    side = {}
    for r in rows("hr", "data/hr_tables.csv"):
        side.setdefault(r["table"], {})["hr"] = (f"hr_area={r['hr_area']} ({r['confidence']})", "inferred",
                                                 "data/hr_tables.csv", "hr")
    for r in rows("psa", "data_model/tables.csv"):
        side.setdefault(r["table_id"], {})["psa"] = (f"subdomain={r['subdomain']}; scope={r['scope']}", "inferred",
                                                     "data_model/tables.csv", "psa" if r["scope"] == "psa_core" else None)
    for r in rows("finance", "data_model/tables.csv"):
        owner = {"finance_core": "finance", "psa_owned": "psa"}.get(r["scope"])
        side.setdefault(r["table_id"], {})["finance"] = (f"subdomain={r['subdomain']}; scope={r['scope']}", "inferred",
                                                         "data_model/tables.csv", owner)
    for t in sorted(side):
        s = side[t]
        if len(s) < 2:
            continue

        def status(ka, kb_):
            oa, ob = s[ka][3], s[kb_][3]
            if oa and ob and oa != ob:
                return "conflict"            # both claim it, for different owners
            if (oa == kb_ and not ob) or (ob == ka and not oa):
                return "conflict"            # one names the other as owner, the other does not claim it
            return "overlap"
        rep.pairs("table_area", t, "classification", {k: v[:3] for k, v in s.items()}, links["table"].get(t, 0),
                  status=status)


# ------------------------------------------------------------------ business processes
def bp_aliases():
    out = {}
    with open(REPO / "kb" / "bp_aliases.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["alias_kind"] == "id":
                out.setdefault(r["alias"], r["canonical_bp_id"])
    for r in rows("psa", "bp_aliases.csv"):
        out.setdefault(r["alias_bp_id"], r["canonical_bp_id"])
    return out


BP_FILES = {
    "hr": (("data/business_processes_hr.csv", "bp_id"), ("data/bp_op_links.csv", "bp_id"),
           ("data/web_services_hr.csv", "bp_id"), ("data/crosswalk.csv", "bp_id")),
    "psa": (("business_processes/business_processes.csv", "bp_id"), ("security/bp_security.csv", "bp_id"),
            ("apis/operations.csv", "related_bp_id"), ("psa_chain.csv", "bp_id")),
    "finance": (("business_processes/business_processes.csv", "bp_id"), ("security/bp_security.csv", "bp_id"),
                ("apis/operations.csv", "related_bp_id"), ("finance_chain.csv", "bp_id")),
}


def processes(rep, links):
    alias = bp_aliases()
    canon = lambda b: alias.get(b, b)
    used = defaultdict(dict)             # canonical -> {(kb, raw id): file}
    for kb, files in BP_FILES.items():
        for rel, col in files:
            for r in rows(kb, rel):
                for b in split(r.get(col, "")):
                    if keys.check_format("bp_id", b) is None:
                        used[canon(b)].setdefault((kb, b), rel)
    for c in sorted(used):
        u = used[c]
        if len({raw for _, raw in u}) < 2:
            continue
        # the canonical spelling as one KB uses it, else the first spelling
        ref = next(((k, raw) for k, raw in sorted(u, key=lambda x: (KBS.index(x[0]), x[1])) if raw == c),
                   min(u, key=lambda x: (KBS.index(x[0]), x[1])))
        for k, raw in sorted(u, key=lambda x: (KBS.index(x[0]), x[1])):
            if raw == ref[1]:
                continue
            rep.add("bp_alias", c, "bp_id", (k, raw, "inferred", u[(k, raw)]),
                    (ref[0], ref[1], "inferred", u[ref]), links["bp"].get(c, 0))
    # one bp_id, named as a different process type by two KBs (the name's own id differs)
    names = defaultdict(dict)
    for kb, rel in (("hr", "data/business_processes_hr.csv"), ("psa", "business_processes/business_processes.csv"),
                    ("finance", "business_processes/business_processes.csv")):
        for r in rows(kb, rel):
            if r.get("bp_name"):
                names[canon(r["bp_id"])].setdefault(kb, (r["bp_name"], src(r.get("source", "")), rel))
    for c in sorted(names):
        if len(names[c]) > 1:
            rep.pairs("bp_alias", c, "bp_name", names[c], links["bp"].get(c, 0),
                      differ=lambda x, y: keys.bp_id_from_name(x) != keys.bp_id_from_name(y))
    return canon


# ------------------------------------------------------------------ operations
def operations(rep, links, canon):
    import pandas as pd
    M = pd.read_parquet(DATA / "op_table_map.parquet")
    M = M[M.kb != "catalog"]
    files = {"psa": "apis/op_table_map.csv", "finance": "apis/op_table_map.csv", "hr": "data/bp_op_links.csv"}
    for name, g in sorted(M.groupby("name"), key=lambda x: x[0]):
        by = {k: gg for k, gg in g.groupby("kb")}
        if len(by) < 2:
            continue
        inbound = links["op"].get(name, 0)
        tabs = {k: (SEP.join(sorted(f"{t}:{a}" for t, a in zip(gg.table_name, gg.access))), gg.source.iloc[0], files[k])
                for k, gg in by.items()}
        rep.pairs("op_link", name, "tables", tabs, inbound)
        conf = {k: (gg.confidence.iloc[0], gg.source.iloc[0], files[k]) for k, gg in by.items()}
        rep.pairs("op_link", name, "confidence", conf, inbound)
    # the process each KB says an operation launches
    res = keys.Resolver(data_dir=DATA)
    side = defaultdict(dict)
    for kb in ("psa", "finance"):
        for r in rows(kb, "apis/operations.csv"):
            b = r.get("related_bp_id", "")
            name = res.ops.get(res.op_key(r["op_id"])) if "." in r["op_id"] else None
            if b and name and keys.check_format("bp_id", b) is None:
                side[name][kb] = (canon(b), src(r.get("source")), "apis/operations.csv")
    for r in rows("hr", "data/web_services_hr.csv"):
        if r.get("launches_bp") == "yes" and r.get("bp_id") and r["tool_name"] in res.ops.values():
            side[r["tool_name"]]["hr"] = (canon(r["bp_id"]), "public_api_directory", "data/web_services_hr.csv")
    for name in sorted(side):
        if len(side[name]) > 1:
            rep.pairs("op_link", name, "process", side[name], links["op"].get(name, 0))


# ------------------------------------------------------------------ domains and groups
PLACEHOLDER = "Functional partner role for "


def domains_and_groups(rep, links, canon):
    area, groups = defaultdict(dict), defaultdict(dict)
    for r in rows("hr", "data/security_domains_hr.csv"):
        area[r["domain"]]["hr"] = (r["functional_area"], src(r["source"], "functional_area"), "data/security_domains_hr.csv")
        g = split(r["typical_groups_view"]) + split(r["typical_groups_modify"])
        if g:
            groups[r["domain"]]["hr"] = (set(g), src(r["source"], "groups"), "data/security_domains_hr.csv")
    for r in rows("psa", "security/domains.csv"):
        area[r["domain_id"]]["psa"] = (r["functional_area"], src(r["source"], "functional_area"), "security/domains.csv")
        # 'Functional partner role for <area>' is a placeholder for an unnamed group, not a group name: leave it out
        g = {x for x in split(r["typical_security_groups"]) if not x.startswith(PLACEHOLDER)}
        if g:
            groups[r["domain_id"]]["psa"] = (g, src(r["source"], "groups"), "security/domains.csv")
    for r in rows("finance", "security/domains.csv"):
        if r["functional_area"]:
            area[r["domain_id"]]["finance"] = (r["functional_area"], src(r["source"]), "security/domains.csv")
    # group files: group -> typical domains, read back into domain -> groups where the domain file has none
    gfile = {"hr": "data/security_groups_hr.csv", "psa": "security/security_groups.csv",
             "finance": "security/security_groups.csv"}
    gdom = defaultdict(dict)
    for kb, rel in gfile.items():
        for r in rows(kb, rel):
            doms = split(r.get("typical_domains", ""))
            gdom[r["group_name"]][kb] = (doms, src(r.get("source")), rel, r.get("group_type", ""))
            for d in doms:
                cur = groups[d].get(kb)
                if cur is None or cur[2] == rel:
                    groups[d][kb] = ((cur[0] if cur else set()) | {r["group_name"]}, src(r.get("source")), rel)
    for d in sorted(set(area) | set(groups)):
        inbound = links["domain"].get(d, 0)
        if len(area.get(d, {})) > 1:
            rep.pairs("domain_mapping", d, "functional_area", area[d], inbound)
        if len(groups.get(d, {})) > 1:
            g = {k: (SEP.join(sorted(v[0])), v[1], v[2]) for k, v in groups[d].items()}
            rep.pairs("domain_mapping", d, "groups", g, inbound,
                      differ=lambda x, y: gnorm(x.split(SEP)) != gnorm(y.split(SEP)))
    for name in sorted(gdom):
        s = gdom[name]
        if len(s) < 2:
            continue
        n_doms = len({d for v in s.values() for d in v[0]})
        doms = {k: (SEP.join(v[0]), v[1], v[2]) for k, v in s.items() if v[0]}
        rep.pairs("group_mapping", name, "typical_domains", doms, n_doms,
                  differ=lambda x, y: set(x.split(SEP)) != set(y.split(SEP)))
        kind = {k: (group_kind(v[3]), v[1], v[2]) for k, v in s.items() if group_kind(v[3])}
        rep.pairs("group_mapping", name, "group_kind", kind, n_doms)
    # who initiates each process, where two KBs name it
    init = defaultdict(dict)
    for r in rows("hr", "data/business_processes_hr.csv"):
        if split(r.get("initiating_security_groups")):
            init[canon(r["bp_id"])]["hr"] = (SEP.join(split(r["initiating_security_groups"])), "inferred",
                                            "data/business_processes_hr.csv")
    for kb in ("psa", "finance"):
        for r in rows(kb, "security/bp_security.csv"):
            if split(r.get("initiating_groups")):
                # 'workday_docs; tenant' means the docs name the groups and the tenant confirms them (kb.coverage)
                s_ = src(r.get("source"), "groups")
                if s_ == "tenant" and "doc" in r.get("source", ""):
                    s_ = "workday_docs"
                init[canon(r["bp_id"])][kb] = (SEP.join(split(r["initiating_groups"])), s_, "security/bp_security.csv")
    for b in sorted(init):
        if len(init[b]) > 1:
            rep.pairs("group_mapping", b, "bp_initiators", init[b], links["bp"].get(b, 0),
                      differ=lambda x, y: gnorm(x.split(SEP)) != gnorm(y.split(SEP)))


def group_kind(t):
    t = t.lower()
    for k in ("role", "user", "job", "self", "intersection", "segment", "rule", "integration"):
        if k in t:
            return {"self": "self-service"}.get(k, f"{k}-based")
    return ""


# ------------------------------------------------------------------ output
def build():
    rep, links = Report(), link_counts()
    tables(rep, links)
    canon = processes(rep, links)
    operations(rep, links, canon)
    domains_and_groups(rep, links, canon)
    order = {t: i for i, t in enumerate(TYPES)}
    rep.out.sort(key=lambda r: (order[r["base_type"]], r["key"], r["aspect"], r["kb_a"], r["kb_b"], r["value_a"], r["value_b"]))
    return rep.out


def to_csv(out):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLS, lineterminator="\n")
    w.writeheader()
    w.writerows(out)
    return buf.getvalue()


def to_md(out):
    conflicts = [r for r in out if r["status"] == "conflict"]
    by_type = defaultdict(int)
    for r in conflicts:
        by_type[r["type"]] += 1
    overlap = defaultdict(int)
    for r in out:
        if r["base_type"] == "table_area":
            overlap[(r["kb_a"], r["kb_b"])] += 1
    L = ["# Knowledge base reconciliation (MAP-006)", "",
         "Generated by `python -m kb.reconcile` from the pinned snapshot in `kb/snapshot/`. Do not edit by hand.",
         "Every row is in [`reconcile.csv`](reconcile.csv), with both values, both sources and both files, and an",
         "empty `proposed_resolution` column for a person to fill in.", "",
         "## Tables both knowledge bases list", "",
         "| Pair | Tables in both | Ownership conflicts |", "|---|---:|---:|"]
    for (a, b), n in sorted(overlap.items(), key=lambda x: (KBS.index(x[0][0]), KBS.index(x[0][1]))):
        c = sum(1 for r in conflicts if r["base_type"] == "table_area" and (r["kb_a"], r["kb_b"]) == (a, b))
        L.append(f"| {a} and {b} | {n} | {c} |")
    L += ["", "An ownership conflict is a table both sides claim for a different owner, or one side names the other",
          "as owner and the other does not claim it. The rest are listed as `overlap` so the counts can be checked",
          "with a join.", "", "## Disagreements by type", "", "| Type | Rows |", "|---|---:|"]
    for t in TYPES:
        L.append(f"| {t} | {by_type.get(t, 0)} |")
    L.append(f"| **total** | **{len(conflicts)}** |")
    asp = defaultdict(int)
    for r in conflicts:
        asp[(r["base_type"], r["aspect"])] += 1
    L += ["", "By what differs (tenant_vs_inferred rows counted under their base type):", "",
          "| Base type | Aspect | Rows |", "|---|---|---:|"]
    for (t, a), n in sorted(asp.items(), key=lambda x: (TYPES.index(x[0][0]), x[0][1])):
        L.append(f"| {t} | {a} | {n} |")
    L += ["", "`tenant_vs_inferred` rows are Finance values read from a tenant against an inferred HR or PSA value.",
          "The tenant value is withheld here (SEC-003); it is in the private Finance knowledge base.", "",
          "## Five highest-impact conflicts", "",
          "Ranked by inbound links: foreign keys pointing at a table, tables in a domain, chain rows through a",
          "process or operation, domains a group covers.", "",
          "| # | Type | Key | Aspect | Values | Inbound links |", "|---:|---|---|---|---|---:|"]
    top = sorted(conflicts, key=lambda r: (-int(r["inbound_links"]), r["key"], r["aspect"], r["kb_a"], r["kb_b"]))
    seen, n = set(), 0
    for r in top:
        if (r["key"], r["aspect"]) in seen:
            continue
        seen.add((r["key"], r["aspect"]))
        n += 1
        vals = f"{r['kb_a']}: {r['value_a']}<br>{r['kb_b']}: {r['value_b']}".replace("|", "\\|")
        L.append(f"| {n} | {r['type']} | `{r['key']}` | {r['aspect']} | {vals} | {r['inbound_links']} |")
        if n == 5:
            break
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--report-dir", default=str(REPO / "kb" / "reports"))
    a = ap.parse_args(argv)
    out = build()
    d = Path(a.report_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "reconcile.csv").write_text(to_csv(out), encoding="utf-8")
    (d / "reconcile.md").write_text(to_md(out), encoding="utf-8")
    n = sum(r["status"] == "conflict" for r in out)
    print(f"reconcile: {len(out)} rows, {n} disagreements -> {d}/reconcile.csv, reconcile.md")


if __name__ == "__main__":
    main()
