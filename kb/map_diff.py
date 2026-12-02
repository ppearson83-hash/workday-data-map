"""Diff two builds of the map and list the knowledge base rows a release breaks (MAP-014, first slice).

    python3 -m kb.map_diff --new <data dir> [--old data] --out <dir>

Compares the old build (default: the committed data/) with a new one, for example a pipeline run on a new
Workday catalog export or API list, and writes two files to --out:

  map_diff.json   machine-readable: added, removed, renamed and changed tables, columns, operations and domains,
                  and every KB row that cites a removed or renamed id
  map_diff.md     the same, as a pull request body

Ids follow the KB contract (kb/kb-contract.md): table_id, column_ref (<table>.<column>), op_id
(<Service>.<Operation>, matched case-insensitively) and domain_id. KB rows are found through each KB's
kb_manifest.json key columns, for the snapshots (hr, psa, finance) and the libraries (assessment, integration).

Renames: a removed and an added id are paired as one rename when they are one-to-one and clearly the same thing:
operations in the same service with similar names, tables with similar names whose column sets mostly match,
columns in the same table with the same type and similar names, domains with similar names that secure mostly the
same tables. Anything less certain stays a removal plus an addition. Columns of a renamed table are not listed again;
KB rows citing them are listed as renamed, with the new <table>.<column>.

Changes that only follow from an addition, removal or rename (a column's ref_tables losing a removed table, an
operation's tables list following a renamed table) are not reported again as changes.

The command reads only. It refuses an --out inside data/ or kb/, and writes nothing else.
"""
import argparse
import difflib
import json
import sys
from pathlib import Path

from kb import libraries, snapshot
from kb.gen_manifest import load_records
from kb.keys import REPO, TYPED_PREFIX, slug
from kb.validate import split_values

KINDS = ("tables", "columns", "operations", "domains")
# The attributes compared for a "changed" entry, per kind. Reference-valued ones are sets of ids of another kind.
ATTRS = {
    "tables": {"business_object": None, "pk": None, "domains": "domains"},
    "columns": {"data_type": None, "key": None, "ref_tables": "tables", "column_domains": "domains"},
    "operations": {"read_only": None, "verb": None, "tables": "tables"},
    "domains": {"secures": "tables"},
}
RENAME_RATIO = 0.8        # name similarity for operations and columns
RENAME_OVERLAP = 0.8      # column-set overlap for tables, secured-table overlap for domains
TABLE_NAME_RATIO = 0.6    # tables must also have similar names: many share the same three columns
MD_LIMIT = 50             # rows per section in the markdown; the JSON has them all


def _service(segment: str) -> str:
    """The op_id service part: the catalog segment with runs of spaces or punctuation as one underscore."""
    import re
    return re.sub(r"[^A-Za-z0-9]+", "_", segment).strip("_")


def _set(v):
    if v is None:
        return []
    return sorted(set(v)) if isinstance(v, (list, tuple)) else v


def load_build(data_dir) -> dict:
    """{kind: {id: attrs}} for one build of data/."""
    import pyarrow.parquet as pq
    d = Path(data_dir)
    read = lambda name, cols: pq.read_table(d / f"{name}.parquet", columns=cols).to_pylist()
    out = {k: {} for k in KINDS}
    for r in read("tables", ["table_name", "business_object", "pk", "domains"]):
        out["tables"][r["table_name"]] = {"business_object": r["business_object"], "pk": r["pk"], "domains": _set(r["domains"])}
    for r in read("columns", ["table_name", "column_name", "data_type", "key", "ref_tables", "column_domains"]):
        out["columns"][f"{r['table_name']}.{r['column_name']}"] = {
            "data_type": r["data_type"], "key": r["key"], "ref_tables": _set(r["ref_tables"]), "column_domains": _set(r["column_domains"])}
    for r in read("apis", ["name", "segment", "read_only", "verb", "tables"]):
        seg = slug(r["segment"])
        op = r["name"][len(seg) + 1:] if r["name"].startswith(seg + "_") else r["name"]
        out["operations"][f"{_service(r['segment'])}.{op}"] = {"read_only": r["read_only"], "verb": r["verb"], "tables": _set(r["tables"])}
    secures = {}
    for r in read("domains", ["domain", "table_name"]):
        secures.setdefault(r["domain"], set())
        if r["table_name"]:
            secures[r["domain"]].add(r["table_name"])
    out["domains"] = {k: {"secures": sorted(v)} for k, v in secures.items()}
    return out


def _op_key(op_id: str) -> str:
    service, op = op_id.split(".", 1)
    return f"{slug(service)}.{op.lower()}"


def _parent(kind, id_):
    return id_.split(".", 1)[0] if kind in ("operations", "columns") else ""


def _leaf(kind, id_):
    return id_.split(".", 1)[1] if kind in ("operations", "columns") else id_


def _pair_renames(kind, removed, added, old, new, renamed_tables):
    """One-to-one (old id, new id) pairs among removed and added ids that are clearly the same thing."""
    cands = []
    for a in removed:
        for b in added:
            if kind == "tables":
                ca = {c.split(".", 1)[1] for c in old["columns"] if c.startswith(a + ".")}
                cb = {c.split(".", 1)[1] for c in new["columns"] if c.startswith(b + ".")}
                score = len(ca & cb) / len(ca | cb) if ca | cb else 0
                if score >= RENAME_OVERLAP and difflib.SequenceMatcher(None, a, b).ratio() >= TABLE_NAME_RATIO:
                    cands.append((score, a, b))
                continue
            if kind == "domains":
                sa = {renamed_tables.get(t, t) for t in old[kind][a]["secures"]}
                sb = set(new[kind][b]["secures"])
                overlap = len(sa & sb) / len(sa | sb) if sa | sb else 0
                if overlap >= RENAME_OVERLAP and difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() >= RENAME_RATIO:
                    cands.append((overlap, a, b))
                continue
            pa, pb = _parent(kind, a), _parent(kind, b)
            if kind == "columns":
                pa = renamed_tables.get(pa, pa)
                if old[kind][a]["data_type"] != new[kind][b]["data_type"]:
                    continue
            if kind == "operations":
                pa, pb = slug(pa), slug(pb)
            if pa != pb:
                continue
            score = difflib.SequenceMatcher(None, _leaf(kind, a).lower(), _leaf(kind, b).lower()).ratio()
            if score >= RENAME_RATIO:
                cands.append((score, a, b))
    # Keep a pair only when each side has exactly one candidate: anything ambiguous stays a removal plus an addition.
    na, nb = {}, {}
    for _, a, b in cands:
        na[a] = na.get(a, 0) + 1
        nb[b] = nb.get(b, 0) + 1
    return {a: b for _, a, b in sorted(cands) if na[a] == 1 and nb[b] == 1}


def diff_builds(old: dict, new: dict) -> dict:
    res = {}
    renames = {}
    for kind in KINDS:     # tables first, so column renames can follow a table rename
        o, n = old[kind], new[kind]
        if kind == "operations":
            ok, nk = {_op_key(k): k for k in o}, {_op_key(k): k for k in n}
            removed = sorted(ok[k] for k in ok.keys() - nk.keys())
            added = sorted(nk[k] for k in nk.keys() - ok.keys())
            same = [(ok[k], nk[k]) for k in sorted(ok.keys() & nk.keys())]
        else:
            removed, added = sorted(o.keys() - n.keys()), sorted(n.keys() - o.keys())
            same = [(k, k) for k in sorted(o.keys() & n.keys())]
        # Columns of a removed or renamed table go with the table, not into the column list.
        if kind == "columns":
            gone = set(res["tables"]["removed"])
            new_tables = set(res["tables"]["added"])
            rt = renames["tables"]
            moved = {c: f"{rt[c.split('.', 1)[0]]}.{c.split('.', 1)[1]}" for c in removed
                     if c.split(".", 1)[0] in rt and f"{rt[c.split('.', 1)[0]]}.{c.split('.', 1)[1]}" in n}
            same += sorted(moved.items())
            removed = [c for c in removed if c.split(".", 1)[0] not in gone and c not in moved]
            added = [c for c in added if c.split(".", 1)[0] not in new_tables and c not in moved.values()]
        pairs = _pair_renames(kind, removed, added, old, new, renames.get("tables", {}))
        renames[kind] = {**pairs, **({k: v for k, v in same if k != v} if kind == "columns" else {})}
        res[kind] = {
            "added": [b for b in added if b not in pairs.values()],
            "removed": [a for a in removed if a not in pairs],
            "renamed": [{"from": a, "to": b} for a, b in sorted(pairs.items())],
            "changed": [],
        }
        same += sorted(pairs.items())
        res[kind]["_same"] = same
    # Changed attributes, ignoring differences that only follow from an addition, removal or rename.
    for kind in KINDS:
        for a, b in res[kind].pop("_same"):
            ch = {}
            for attr, ref in ATTRS[kind].items():
                va, vb = old[kind][a][attr], new[kind][b][attr]
                if ref:
                    r = res[ref]
                    rn = {x["from"]: x["to"] for x in r["renamed"]}
                    va = sorted({rn.get(x, x) for x in va} - set(r["removed"]))
                    vb = sorted(set(vb) - set(r["added"]))
                    if va != vb:
                        ch[attr] = {"lost": sorted(set(va) - set(vb)), "gained": sorted(set(vb) - set(va))}
                elif va != vb:
                    ch[attr] = {"from": va, "to": vb}
            if ch:
                res[kind]["changed"].append({"id": b, **({"was": a} if a != b else {}), "changes": ch})
    return res


# ---------- KB rows that cite a removed or renamed id ----------
KB_KINDS = {"table_id": "tables", "column_ref": "columns", "op_id": "operations", "domain_id": "domains"}


def _kb_targets():
    for kb in snapshot.KBS:
        yield kb, snapshot.kb_dir(kb), snapshot.manifest(kb)
    for lib in libraries.LIBRARIES:
        d = libraries.kb_dir(lib)
        m = d / "kb_manifest.json"
        if m.exists():
            yield lib, d, json.loads(m.read_text())


def stale_rows(diff: dict, targets=None) -> list:
    """Every KB row whose key columns cite an id the diff removed or renamed."""
    gone = {}
    for kind in KINDS:
        for x in diff[kind]["removed"]:
            gone[(kind, _op_key(x) if kind == "operations" else x)] = ("removed", x, None)
        for x in diff[kind]["renamed"]:
            gone[(kind, _op_key(x["from"]) if kind == "operations" else x["from"])] = ("renamed", x["from"], x["to"])
    # A column of a removed table is gone too; a column of a renamed table now lives under the new table name.
    gone_tables = {x: None for x in diff["tables"]["removed"]}
    gone_tables.update({x["from"]: x["to"] for x in diff["tables"]["renamed"]})
    out = []
    for kb, d, man in (targets if targets is not None else _kb_targets()):
        for f in man.get("files", []):
            keys = [k for k in f.get("keys", []) if k.get("kind") in KB_KINDS or k.get("kind") == "typed_ref"]
            if not keys:
                continue
            path = Path(d) / f["path"]
            if not path.exists():
                continue
            records, _ = load_records(path, f.get("format"), f.get("records_path"))
            for i, r in enumerate(records or []):
                hits = []
                for k in keys:
                    sep = k.get("separator") if k.get("multi") else None
                    for val, _ in split_values(r.get(k["column"]), sep):
                        kind = k["kind"]
                        if kind == "typed_ref":
                            pre, _, rest = val.partition(":")
                            kind, val = TYPED_PREFIX.get(pre), rest
                            if kind not in KB_KINDS:
                                continue
                        kk = KB_KINDS[kind]
                        look = _op_key(val) if kk == "operations" and "." in val else val
                        g = gone.get((kk, look))
                        if not g and kk == "columns" and "." in val and val.split(".", 1)[0] in gone_tables:
                            t, col = val.split(".", 1)
                            g = ("renamed", val, f"{gone_tables[t]}.{col}") if gone_tables[t] else ("removed", val, None)
                        if g:
                            hits.append({"column": k["column"], "kind": kind, "value": val, "status": g[0], **({"now": g[2]} if g[2] else {})})
                if hits:
                    pk = f.get("primary_key") or []
                    # The row's primary key, or its record number (1 = first record) when the file declares none.
                    key = {c: r.get(c) for c in pk} if pk and all(c in r for c in pk) else {"record": i + 1}
                    out.append({"kb": kb, "file": f["path"], "key": key, "refs": hits})
    return sorted(out, key=lambda x: (x["kb"], x["file"], json.dumps(x["key"], sort_keys=True, default=str)))


# ---------- output ----------
def summary_counts(diff):
    return {k: {s: len(diff[k][s]) for s in ("added", "removed", "renamed", "changed")} for k in KINDS}


def to_markdown(rep: dict) -> str:
    c, L = rep["counts"], []
    L += ["## Map changes between two builds", "",
          f"Old build: `{rep['old']}`. New build: `{rep['new']}`.", ""]
    total = sum(sum(v.values()) for v in c.values())
    stale = rep["stale_kb_rows"]
    if not total:
        L += ["**Nothing changed.** The two builds have the same tables, columns, operations and domains.", ""]
    else:
        L += [f"**{total} changes, {len(stale)} knowledge base rows to fix.** "
              "A removed or renamed id breaks every KB row that cites it: those rows give wrong answers until they are updated "
              "(the list is below). Additions need no fix but may be worth mapping.", ""]
    L += ["| | Added | Removed | Renamed | Changed |", "|---|---|---|---|---|"]
    L += [f"| {k.capitalize()} | {v['added']} | {v['removed']} | {v['renamed']} | {v['changed']} |" for k, v in c.items()]
    L.append("")

    cell = lambda x: str(x).replace("|", "\\|").replace("\n", " ")

    def lst(title, items, fmt):
        if not items:
            return
        L.append(f"### {title}")
        L.extend(f"- {fmt(x)}" for x in items[:MD_LIMIT])
        if len(items) > MD_LIMIT:
            L.append(f"- and {len(items) - MD_LIMIT} more (see map_diff.json)")
        L.append("")

    L.append("## Knowledge base rows to fix")
    L.append("")
    if not stale:
        L += ["None. No KB row cites a removed or renamed id.", ""]
    else:
        L += ["| KB | File | Row | Cites | Now |", "|---|---|---|---|---|"]
        for s in stale[:MD_LIMIT]:
            key = cell(", ".join(f"{k}={v}" for k, v in s["key"].items()))
            for h in s["refs"]:
                now = f"renamed to `{cell(h['now'])}`" if h["status"] == "renamed" else "removed"
                L.append(f"| {s['kb']} | `{s['file']}` | {key} | `{cell(h['value'])}` ({h['column']}) | {now} |")
        if len(stale) > MD_LIMIT:
            L.append(f"\nand {len(stale) - MD_LIMIT} more rows (see map_diff.json)")
        L.append("")
    for k in KINDS:
        d = rep["diff"][k]
        lst(f"{k.capitalize()} removed", d["removed"], lambda x: f"`{x}`")
        lst(f"{k.capitalize()} renamed", d["renamed"], lambda x: f"`{x['from']}` → `{x['to']}`")
        lst(f"{k.capitalize()} added", d["added"], lambda x: f"`{x}`")
        lst(f"{k.capitalize()} changed", d["changed"], lambda x: f"`{x['id']}`: " + "; ".join(
            f"{a} {json.dumps(v, default=str)}" for a, v in x["changes"].items()))
    return "\n".join(L).rstrip() + "\n"


def _show(p) -> str:
    p = Path(p).resolve()
    return str(p.relative_to(REPO)) if p == REPO or REPO in p.parents else p.name


def run(old_dir, new_dir, targets=None) -> dict:
    diff = diff_builds(load_build(old_dir), load_build(new_dir))
    return {"old": _show(old_dir), "new": _show(new_dir), "counts": summary_counts(diff), "diff": diff,
            "stale_kb_rows": stale_rows(diff, targets)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--old", default=str(REPO / "data"), help="the old build's data folder (default: the committed data/)")
    ap.add_argument("--new", required=True, help="the new build's data folder")
    ap.add_argument("--out", required=True, help="folder for map_diff.json and map_diff.md (not inside data/ or kb/)")
    a = ap.parse_args(argv)
    out = Path(a.out).resolve()
    for protected in (REPO / "data", REPO / "kb"):
        p = str(protected.resolve()).lower()
        if str(out).lower() == p or str(out).lower().startswith(p + "/"):   # lower(): case-insensitive file systems
            ap.error(f"--out must not be inside {protected.relative_to(REPO)}/: the diff never writes to data or knowledge bases")
    for name in ("map_diff.json", "map_diff.md"):
        if (out / name).is_symlink():
            ap.error(f"{out / name} is a link; give an --out folder without one")
    rep = run(a.old, a.new)
    out.mkdir(parents=True, exist_ok=True)
    (out / "map_diff.json").write_text(json.dumps(rep, indent=1, sort_keys=True, default=str) + "\n")
    (out / "map_diff.md").write_text(to_markdown(rep))
    c = rep["counts"]
    print(f"map diff: " + ", ".join(f"{k} +{v['added']} -{v['removed']} ~{v['renamed']} Δ{v['changed']}" for k, v in c.items())
          + f"; {len(rep['stale_kb_rows'])} KB rows to fix -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
