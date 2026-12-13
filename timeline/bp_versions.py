#!/usr/bin/env python3
"""Business process definition versions and stale process maps (TH-028).

Reads the change ledger (tl.py diff) for business_process_definitions and, for every definition that changed,
writes a step-level diff and flags the L4 map of its process (and that map's L5 steps) as stale, with the old and
new definition side by side. Runs from `tl.py diff`, so a changed definition flags its map in the same daily run.

    python3 timeline/bp_versions.py <store>     # <store>/daily/process_maps.json and process_maps.md

Output stays in the private store (SEC-003): definitions are tenant configuration. Map ids come from the public
process model (data/process_model.json); a process the model does not hold is listed under `unmatched`.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "business_process_definitions"
KINDS = [  # first match wins: what changed, in the words a process owner uses
    ("step", re.compile(r"(?i)step")),
    ("condition", re.compile(r"(?i)condition|rule|criteria")),
    ("group", re.compile(r"(?i)securitygroup|group|role|approv")),
    ("initiation", re.compile(r"(?i)initiat")),
    ("due date", re.compile(r"(?i)due")),
    ("notification", re.compile(r"(?i)notif")),
]


def _norm(s):
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def _descr(v):
    if isinstance(v, dict):
        return v.get("descriptor") or v.get("id")
    return v


def _refs(v):
    """A list of Workday references as {id: descriptor}; anything else as one value."""
    if isinstance(v, list) and all(isinstance(x, dict) for x in v):
        return {str(x.get("id") or x.get("descriptor")): x.get("descriptor") or x.get("id") for x in v}
    return None


def _step_name(descr, definition):
    d = str(descr or "")
    if definition and d.startswith(str(definition)):  # "Hire (Default Definition) step b - Approval" -> "step b - Approval"
        d = d[len(str(definition)):].strip()
    return d


def kind(field):
    return next((k for k, p in KINDS if p.search(field)), "other")


def field_change(f, definition):
    old, new = _refs(f["old"]), _refs(f["new"])
    out = {"field": f["field"], "kind": kind(f["field"])}
    if old is not None or new is not None:
        old, new = old or {}, new or {}
        name = (lambda d: _step_name(d, definition)) if out["kind"] == "step" else (lambda d: d)
        out["added"] = sorted(name(new[k]) for k in new.keys() - old.keys())
        out["removed"] = sorted(name(old[k]) for k in old.keys() - new.keys())
        out["renamed"] = sorted([name(old[k]), name(new[k])] for k in old.keys() & new.keys() if old[k] != new[k])
        out["old"] = [name(old[k]) for k in old]
        out["new"] = [name(new[k]) for k in new]
    else:
        out["old"], out["new"] = _descr(f["old"]), _descr(f["new"])
    return out


def model_index(model):
    by_name = {}
    for bp in model.get("bps", []):
        entry = {"l4": bp["id"], "l2": bp.get("l2"), "l1": bp.get("l1"), "name": bp.get("name"),
                 "l5": [s["id"] for s in bp.get("steps", []) if isinstance(s, dict) and s.get("id")]}
        by_name[_norm(bp.get("name"))] = entry
        by_name.setdefault(_norm(bp["id"]), entry)
    return by_name


class _Rows:
    """The definition rows of a snapshot, read once, so a ledger line can name its definition and process type."""
    def __init__(self, store):
        self.store, self.cache = Path(store), {}

    def get(self, snap, key):
        if snap not in self.cache:
            import tl
            d = self.store / "daily" / "snapshots" / snap
            try:
                m = json.loads((d / "manifest.json").read_text())
                it = next(i for i in m["items"] if i["name"] == SOURCE)
                self.cache[snap] = tl.load(d, it)
            except (OSError, StopIteration, ValueError):
                self.cache[snap] = {}
        return self.cache[snap].get(key) or {}


def _names(row, x):
    """(definition, process type) of a ledger line, from the snapshot row; the ledger label as a fallback."""
    definition = _descr(row.get("businessProcessDefinition")) or row.get("displayID") or x.get("label")
    bp_type = _descr(row.get("businessProcessType"))
    for f in x.get("fields", []):
        if f["field"] == "businessProcessType":
            bp_type = _descr(f["new"]) or _descr(f["old"])
    if not bp_type:
        bp_type = re.sub(r"\s*\(.*\)\s*$", "", str(definition or "")).strip()
    return definition, bp_type


def ledger_rows(store):
    d = Path(store) / "daily" / "ledger"
    for lf in sorted(d.glob("*.jsonl")) if d.exists() else []:
        for line in lf.read_text().splitlines():
            x = json.loads(line)
            if x.get("source") == SOURCE:
                yield x


def build(store, model=None):
    model = model if model is not None else json.loads((ROOT / "data" / "process_model.json").read_text())
    index = model_index(model)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    rows = _Rows(store)
    versions, stale, unmatched = [], {}, []
    for x in ledger_rows(store):
        if x["op"] not in ("added", "removed", "changed"):
            continue
        row = rows.get(x["from"] if x["op"] == "removed" else x["to"], x.get("key"))
        definition, bp_type = _names(row, x)
        changes = [field_change(f, definition) for f in x.get("fields", [])] if x["op"] == "changed" else []
        v = {"definition": definition, "key": x.get("key"), "process": bp_type, "op": x["op"], "from": x["from"],
             "to": x["to"], "at": x["at"], "changes": changes,
             "summary": sorted({c["kind"] for c in changes}) or [x["op"]]}
        versions.append(v)
        m = index.get(_norm(bp_type))
        if not m:
            unmatched.append({"process": bp_type, "definition": definition, "at": x["at"]})
            continue
        s = stale.setdefault(m["l4"], {"map": m["l4"], "name": m["name"], "l1": m["l1"], "l2": m["l2"],
                                       "l5": m["l5"], "since": x["at"], "latest": x["at"], "snapshot": x["to"], "changes": []})
        s["since"] = min(s["since"], x["at"])
        if x["at"] >= s["latest"]:
            s["latest"], s["snapshot"] = x["at"], x["to"]
        s["changes"].append({k: v[k] for k in ("definition", "op", "at", "summary")})
    out = {"schema": "process-map-versions/1", "versions": versions,
           "stale_maps": sorted(stale.values(), key=lambda s: s["since"]), "unmatched": unmatched}
    daily = Path(store) / "daily"
    daily.mkdir(parents=True, exist_ok=True)
    (daily / "process_maps.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    (daily / "process_maps.md").write_text(markdown(out))
    return out


def _cell(v):
    if isinstance(v, list):
        return "<br>".join(str(x) for x in v) or "(none)"
    return "(empty)" if v in (None, "") else str(v)


def markdown(out):
    lines = ["# Process maps out of date", ""]
    if not out["stale_maps"]:
        lines += ["No business process definition changed since the first snapshot.", ""]
    for s in out["stale_maps"]:
        lines += [f"- **{s['name']}** (L4 map `{s['map']}`, {len(s['l5'])} L5 steps) stale since {s['since']}: "
                  + "; ".join(f"{c['definition']} ({', '.join(c['summary'])})" for c in s["changes"])]
    lines.append("")
    for v in out["versions"]:
        if not v["changes"]:
            lines += [f"## {v['definition']}: {v['op']} on {v['at']}", ""]
            continue
        lines += [f"## {v['definition']}: changed on {v['at']}", "", "| What | Field | Before | After |", "|---|---|---|---|"]
        for c in v["changes"]:
            lines.append(f"| {c['kind']} | {c['field']} | {_cell(c['old'])} | {_cell(c['new'])} |")
        lines.append("")
    if out["unmatched"]:
        lines += ["## Not in the process model", ""] + [f"- {u['process']} ({u['definition']})" for u in out["unmatched"]]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("store")
    a = ap.parse_args(argv)
    out = build(a.store)
    print(f"{len(out['versions'])} definition changes, {len(out['stale_maps'])} stale maps")
    return 0


if __name__ == "__main__":
    sys.exit(main())
