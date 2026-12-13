#!/usr/bin/env python3
"""Finance setup drift for the integration engine's value maps and the Dynamics reconciliation (TH-029).

Companies, cost centers, ledger accounts, currencies and suppliers change in Workday after the value maps and the
Business Central load were built. From the daily snapshots and the change ledger this writes:

- `value_map_delta`: for each value map given, every reference id in the newest snapshot that the map does not
  cover (`unmapped`, with the day it first appeared in the ledger) and every mapped id Workday no longer has
  (`orphaned`). The engine check fails on any unmapped id.
- `reconciliation`: one row per snapshot date and source with the Workday row count, the Business Central count
  for that date when a counts file gives one, and the difference.
- `changes_per_day`: added, removed and changed rows per finance source per snapshot, from the ledger.

    python3 timeline/finance_drift.py <store> [--value-map FILE ...] [--bc-counts FILE] [--check]

A value map file (kept in the private store, never committed: a customer's codes are configuration) is
    {"name": "cost_center", "source": "cost_centers", "key": "effectivePrimaryReferenceID", "values": {"32100": "CC-32100"}}
The Business Central counts file, written by the migration's reconcile step, is
    {"2026-12-12": {"companies": 4, "cost_centers": 35}, ...}
Output: <store>/daily/finance_drift.json. `--check` exits 1 when any map has an unmapped id.
"""
import argparse
import json
import sys
from pathlib import Path

DOMAIN = "finance_setup"
DEFAULT_KEY = {"suppliers": "supplierID"}  # the rest use the Workday reference id
REF_KEY = "effectivePrimaryReferenceID"


def _snapshots(store):
    d = Path(store) / "daily" / "snapshots"
    return sorted(p for p in d.iterdir() if p.is_dir() and not p.name.endswith(".part")) if d.exists() else []


def _manifest(snap):
    return json.loads((snap / "manifest.json").read_text())


sys.path.insert(0, str(Path(__file__).resolve().parent))
_CACHE = {}


def _rows(snap, name):
    """A source's rows in one snapshot, or None when the snapshot is gone, lacks the source or it failed."""
    import tl
    key = (str(snap), name)
    if key not in _CACHE:
        try:
            it = next((i for i in _manifest(snap)["items"] if i["name"] == name), None)
            ok = it and it.get("status") in ("ok", "partial")
            _CACHE[key] = list(tl.load(snap, it).values()) if ok else None
        except (OSError, ValueError, SystemExit):
            _CACHE[key] = None
    return _CACHE[key]


def newest_with(snaps, source):
    """Hourly runs hold only event sources: compare a map with the newest snapshot that read its source."""
    for snap in reversed(snaps):
        try:
            it = next((i for i in _manifest(snap)["items"] if i["name"] == source), None)
        except OSError:
            continue
        if it and it.get("status") in ("ok", "partial"):
            return snap
    return None


def _ledger(store):
    d = Path(store) / "daily" / "ledger"
    for lf in sorted(d.glob("*.jsonl")) if d.exists() else []:
        for line in lf.read_text().splitlines():
            x = json.loads(line)
            if x.get("domain") == DOMAIN:
                yield x


def first_seen(store, source, key_field, wanted, rows_now):
    """{reference id: day it was first added} for the ids in `wanted`, from the ledger's added rows. The ledger row
    carries the Workday key; the reference id comes from the newest rows, else from the snapshot it was added in
    (skipped when retention removed that snapshot)."""
    by_key = {str(r.get("workdayID") or r.get("id")): str(r.get(key_field)) for r in rows_now}
    seen = {}
    store = Path(store)
    for x in _ledger(store):
        if x["source"] != source or x["op"] != "added":
            continue
        ref = by_key.get(str(x["key"]))
        if ref is None:
            for r in _rows(store / "daily" / "snapshots" / x["to"], source) or []:
                if str(r.get("workdayID") or r.get("id")) == str(x["key"]):
                    ref = str(r.get(key_field))
        if ref in wanted:
            seen.setdefault(ref, x["at"][:10])
    return seen


def value_map_delta(store, vmap, snaps):
    source = vmap["source"]
    key = vmap.get("key") or DEFAULT_KEY.get(source, REF_KEY)
    snap = newest_with(snaps, source)
    rows = _rows(snap, source) if snap else None
    if rows is None:
        return {"name": vmap["name"], "source": source, "status": "not_compared",
                "why": "no snapshot read this source"}
    have = {str(r[key]) for r in rows if r.get(key) not in (None, "")}
    mapped = {str(k) for k in vmap.get("values", {})}
    unmapped = sorted(have - mapped)
    seen = first_seen(store, source, key, set(unmapped), rows) if unmapped else {}
    return {"name": vmap["name"], "source": source, "key": key, "snapshot": snap.name, "status": "red" if unmapped else "green",
            "unmapped": [{"id": u, "new_since": seen.get(u)} for u in unmapped],
            "orphaned": sorted(mapped - have), "mapped": len(have & mapped), "in_workday": len(have)}


def reconciliation(store, bc_counts):
    out = []
    for snap in _snapshots(store):
        m = _manifest(snap)
        if m.get("frequency", "daily") != "daily":
            continue
        day = m["captured_at"][:10]
        bc = (bc_counts or {}).get(day, {})
        for it in m["items"]:
            if it.get("domain") != DOMAIN:
                continue
            wd = it.get("rows") if it.get("status") in ("ok", "partial") else None
            b = bc.get(it["name"])
            out.append({"date": day, "snapshot": snap.name, "source": it["name"], "workday": wd, "business_central": b,
                        "difference": (wd - b) if isinstance(wd, int) and isinstance(b, int) else None,
                        "status": "not_compared" if wd is None or b is None else ("green" if wd == b else "red")})
    return out


def changes_per_day(store):
    out = {}
    for x in _ledger(store):
        c = out.setdefault(x["to"], {}).setdefault(x["source"], {})
        c[x["op"]] = c.get(x["op"], 0) + 1
    return out


def build(store, value_maps=(), bc_counts=None):
    _CACHE.clear()
    snaps = _snapshots(store)
    out = {"schema": "finance-drift/1", "value_map_delta": [], "reconciliation": reconciliation(store, bc_counts),
           "changes_per_day": changes_per_day(store)}
    if snaps:
        out["value_map_delta"] = [value_map_delta(store, vm, snaps) for vm in value_maps]
    daily = Path(store) / "daily"
    daily.mkdir(parents=True, exist_ok=True)
    (daily / "finance_drift.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    return out


def load_value_maps(store, files=()):
    """Files given, else every <store>/value_maps/*.json."""
    paths = [Path(f) for f in files] or sorted((Path(store) / "value_maps").glob("*.json"))
    return [json.loads(p.read_text()) for p in paths]


def load_bc_counts(store, path=None):
    p = Path(path) if path else Path(store) / "migration" / "bc_counts.json"
    return json.loads(p.read_text()) if p.exists() else None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("store")
    ap.add_argument("--value-map", action="append", default=[])
    ap.add_argument("--bc-counts")
    ap.add_argument("--check", action="store_true", help="exit 1 when a value map misses a Workday id")
    a = ap.parse_args(argv)
    out = build(a.store, load_value_maps(a.store, a.value_map), load_bc_counts(a.store, a.bc_counts))
    red = [d for d in out["value_map_delta"] if d["status"] == "red"]
    for d in out["value_map_delta"]:  # counts and map names only: ids stay in the file
        print(f"{d['name']}: {d['status']}" + (f", {len(d['unmapped'])} unmapped" if d.get("unmapped") else ""))
    rec = [r for r in out["reconciliation"] if r["status"] == "red"]
    print(f"reconciliation: {len(out['reconciliation'])} rows, {len(rec)} differences")
    return 1 if a.check and red else 0


if __name__ == "__main__":
    sys.exit(main())
