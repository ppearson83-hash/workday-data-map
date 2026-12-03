#!/usr/bin/env python3
"""TH-010: the data quality and configuration integrity pack. Stdlib only.

The pack (pack.json) adds no rule of its own. Each health check in it is run by the engine that already owns it:

- `assessment`: rules of the ASM-002 engine (assessment/packs/*.json), run by assessment/engine.py on the people
  extract and its extra tables. HC-D-019 is ASM-DQ-02 and ASM-DQ-03 (catalogue DQ-01), HC-D-020 is ASM-DQ-01 of the
  people pack (DQ-02) with ASM-DQ-04 (DQ-04), HC-C-023 is ASM-CFG-01 and ASM-CFG-02 (PLT-02). A rule whose tables
  (its `needs`) were not supplied or are empty, or that finds nothing in scope (population 0), is skipped, never
  green.
- `native_audit`: Workday's delivered audits through the NativeAudit importer (TH-002), with only the config entry
  of assessment/controls/native_audits.json. Each finding carries the setup object of its report.
- `catalogue`: a catalogue check no pack runs yet, reused as it is: its status comes from `pack_results`, else it is
  skipped. The staff-side pack (health/staffside, TH-022) reuses HC-D-016 this way.
- `health_pack`: a runner check of a health pack (health/packs), read through `call` like any pack run, or taken
  from the statuses of a run already scored (`pack_results`).

A check's status is its worst rule: red if any rule is red, else error, withheld or skipped if any rule could not
give a status, else amber or green. Every check carries the catalogue's why it matters and next step, and the ASM-006
setup object (kb/library/assessment/setup_objects.csv) its findings are about, where one exists.

    python3 health/dataconfig/pack_run.py extract.tsv extra.json [--audits DIR] [--as-of D] > results.json

Results hold statuses, counts and setup object ids. Native audit findings are kept in their stored form (object
ids and keyed hashes, never Workday's text). A run on a tenant's data is tenant data: keep it in the private store.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(ROOT / "assessment"), str(ROOT / "health")]
import engine  # noqa: E402  (assessment/engine.py, ASM-002)
import runner  # noqa: E402  (health/runner.py)
from controls import native_audit as na  # noqa: E402  (TH-002)

PACK = json.loads((HERE / "pack.json").read_text())
ENGINE_PACKS = ROOT / "assessment" / "packs"
HEALTH_PACKS = ROOT / "health" / "packs"
CATALOGUE = {c["id"]: c for c in json.loads((ROOT / "backlog/health/checks.json").read_text())["checks"]}
AUDITS = json.loads((ROOT / "assessment/controls/native_audits.json").read_text())
STATUS_ORDER = ("red", "error", "not_assessable", "skipped", "amber", "green")


def engine_pack(name: str) -> dict:
    return json.loads((ENGINE_PACKS / f"{name}.json").read_text())


def rule(ref) -> dict:
    """The engine rule a pack line names: (engine pack, check id). The rule itself, never a copy."""
    name, cid = ref
    return next(c for c in engine_pack(name)["checks"] if c["id"] == cid)


def health_check(pack: str, cid: str) -> dict:
    return next(c for c in json.loads((HEALTH_PACKS / f"{pack}.json").read_text())["checks"] if c["id"] == cid)


def worst(statuses: list[str]) -> str:
    return min(statuses, key=STATUS_ORDER.index) if statuses else "skipped"


def _run_rules(entry: dict, rows, extra, as_of, salt) -> list[dict]:
    out, by_pack = [], {}
    for ref in entry["rules"]:
        by_pack.setdefault(ref[0], []).append(rule(ref))
    for name, checks in by_pack.items():
        ready = [c for c in checks if all((extra or {}).get(t) for t in c.get("needs", []))]  # absent or empty: skipped
        got = {}
        if ready:
            meta = {k: v for k, v in engine_pack(name).items() if k != "checks"}
            got = {r["id"]: r for r in engine.run_pack(dict(meta, checks=ready), rows, as_of, salt=salt, extra=extra)["results"]}
        for c in checks:
            r = got.get(c["id"])
            if r is None:
                missing = [t for t in c.get("needs", []) if not (extra or {}).get(t)]
                out.append({"id": c["id"], "title": c["title"], "status": "skipped", "metric": None, "population": None,
                            "reason": "not in the extract or empty: " + ", ".join(missing), "green_max": c["green_max"],
                            "amber_max": c["amber_max"], "detail": []})
                continue
            out.append({k: r.get(k) for k in ("id", "title", "status", "metric", "population", "green_max", "amber_max",
                                                "detail", "suppressed_groups", "note", "unit") if r.get(k) is not None or k in ("metric", "population")})
            if not r.get("population") and r.get("note") is None:  # nothing in scope: no evidence either way
                out[-1].update(status="skipped", reason="nothing in scope to check")
            elif r["status"] == "not_assessable":
                out[-1]["reason"] = r.get("note") or "withheld by the privacy guard"
    order = [ref[1] for ref in entry["rules"]]
    return sorted(out, key=lambda r: order.index(r["id"]))


def _run_audit(entry: dict, export_dir, call, audit_rows, salt) -> dict:
    audit = next(e for e in AUDITS["checks"] if e["id"] == entry["id"])
    res = na.run_check(audit, na.catalogue()[entry["id"]], AUDITS, export_dir, call, (audit_rows or {}).get(entry["id"]), salt)
    return na.stored(res)


def _run_pack_check(entry: dict, call, pack_results, as_of, settings) -> dict:
    chk = health_check(entry["pack"], entry["id"])
    if call is not None:
        r = runner.run_check(chk, call, as_of, settings)
        return {k: r.get(k) for k in ("status", "metric", "population", "failing", "detail") if r.get(k) is not None}
    got = (pack_results or {}).get(entry["id"])
    if got:
        return {k: got[k] for k in ("status", "detail") if k in got}
    return {"status": "skipped", "detail": f"needs a run of the {entry['pack']} pack"}


def load_pack(path) -> dict:
    return json.loads(Path(path).read_text())


def run(rows=None, extra=None, as_of="2026-12-01", export_dir=None, call=None, audit_rows=None, pack_results=None,
        settings=None, salt=None, pack=None) -> dict:
    """Every check of the pack. rows: the people extract; extra: {table: rows} (engine.EXTRA); export_dir, call and
    audit_rows feed the delivered audits as native_audit.run_check takes them; pack_results: {check id: {status,
    detail?}} of a pack run already scored, for health_pack checks when no call is given."""
    pack = pack or PACK
    results = []
    for entry in pack["checks"]:
        cat = CATALOGUE[entry["id"]]
        res = {"id": entry["id"], "title": cat["title"], "pillar": cat["pillar"], "domain": cat["domain"],
               "severity": cat["severity"], "source": entry["source"], "why_it_matters": cat.get("why_it_matters") or cat["risk"],
               "next_step": cat.get("next_step") or cat["fix_hint"], "threshold": cat["threshold"],
               "setup_object": entry.get("setup_object")}
        if entry["source"] == "assessment":
            res["rules"] = _run_rules(entry, rows or [], extra, as_of, salt)
            res["status"] = worst([r["status"] for r in res["rules"]])
            why = [f"{r['id']}: {r['reason']}" for r in res["rules"] if r.get("reason")]
            if why and res["status"] != "red":
                res["reason"] = "; ".join(why)
        elif entry["source"] == "native_audit":
            res["audit"] = _run_audit(entry, export_dir, call, audit_rows, salt)
            res["status"], res["metric"] = res["audit"]["status"], res["audit"].get("metric")
            if res["audit"].get("reason"):
                res["reason"] = res["audit"]["reason"]
        elif entry["source"] == "catalogue":  # a check no pack runs yet, reused as it is: a status scored elsewhere
            got = (pack_results or {}).get(entry["id"]) or {"status": "skipped", "detail": "no pack runs this check yet"}
            if got.get("status") not in ("green", "amber", "red", "error", "skipped"):
                raise ValueError(f"{entry['id']}: status from pack_results must be a health status, not {got.get('status')!r}")
            res["status"] = got["status"]
            if got.get("detail"):
                res["reason"] = got["detail"]
        elif entry["source"] == "health_pack":
            got = _run_pack_check(entry, call, pack_results, as_of, settings)
            chk = health_check(entry["pack"], entry["id"])
            res["bands"] = {"green_max": chk["green_max"], "amber_max": chk["amber_max"]}
            res.update({k: v for k, v in got.items() if k != "detail"})
            if got.get("detail"):
                res["reason"] = got["detail"]
        else:
            raise ValueError(f"{entry['id']}: unknown source {entry['source']!r}")
        results.append(res)
    return {"pack": pack["pack"], "as_of": as_of, "version": pack["version"], "results": results}


def health_results(res: dict) -> dict:
    """{check id: {status, detail?}} for the health score. A withheld rule is not tested (skipped), never red."""
    out = {}
    for r in res["results"]:
        st = "skipped" if r["status"] == "not_assessable" else r["status"]
        detail = "Withheld" if r["status"] == "not_assessable" else ("ReportUnreadable" if r["source"] == "native_audit"
                                                                    and st == "error" else None)
        out[r["id"]] = {"status": st, **({"detail": detail} if detail else {})}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("extract", help="people extract (TSV, assessment/README.md)")
    ap.add_argument("extra", help="JSON {table: rows} of the extra tables (engine.EXTRA)")
    ap.add_argument("--audits", help="folder of delivered audit exports")
    ap.add_argument("--as-of", default="2026-12-01")
    ap.add_argument("--pack", help="joined pack to run (default: this folder's pack.json; health/staffside/pack.json for TH-022)")
    a = ap.parse_args(argv)
    res = run(engine.read_tsv(a.extract), json.loads(Path(a.extra).read_text()), a.as_of, export_dir=a.audits,
              pack=load_pack(a.pack) if a.pack else None)
    json.dump(res, sys.stdout, indent=1)


if __name__ == "__main__":
    main()
