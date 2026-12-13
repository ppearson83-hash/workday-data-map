#!/usr/bin/env python3
"""Verify a Tenant Health evidence ledger export (TH-011) with the Python standard library only.

Copy this one file and the export to any machine and run:

    python3 ledger_verify.py export.json

It recomputes every run's results hash, score hash and chain hash from the rows in the export and prints
"ok <n> runs" or the first run id whose rows or link do not match. health/ledger.py uses the same functions,
so the store and the auditor check one implementation.
"""

import hashlib
import json
import sys

GENESIS = "0" * 64
RESULT_FIELDS = ("check_id", "status", "metric", "population", "failing", "evidence_sha256")
SCORE_FIELDS = ("score", "band", "cap", "coverage", "catalogue_version", "scoring_version")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=True)


def sha256(value):
    return hashlib.sha256(canonical(value).encode("ascii")).hexdigest()


def results_sha256(rows):
    """Hash of a run's result rows, independent of row order."""
    picked = sorted(([r.get(f) for f in RESULT_FIELDS] for r in rows), key=lambda r: r[0])
    return sha256(picked)


def score_sha256(score):
    return sha256([score.get(f) for f in SCORE_FIELDS])


def run_sha256(prev, run):
    return sha256({"prev": prev, "run_id": run["run_id"], "as_of": run["as_of"], "seq": run["seq"],
                   "results_sha256": run["results_sha256"], "score_sha256": run["score_sha256"]})


def verify_runs(runs, results, scores, anchor=GENESIS):
    """Return (ok, first broken run id or None, message). runs are in append order."""
    by_run, score_by = {}, {s["run_id"]: s for s in scores}
    for r in results:
        by_run.setdefault(r["run_id"], []).append(r)
    prev = anchor
    for run in runs:
        rid = run["run_id"]
        if run["prev_sha256"] != prev:
            return False, rid, f"{rid}: link to the previous run does not match"
        if results_sha256(by_run.get(rid, [])) != run["results_sha256"]:
            return False, rid, f"{rid}: results or evidence hashes changed"
        if rid not in score_by or score_sha256(score_by[rid]) != run["score_sha256"]:
            return False, rid, f"{rid}: score changed"
        if run_sha256(prev, run) != run["run_sha256"]:
            return False, rid, f"{rid}: run hash does not match"
        prev = run["run_sha256"]
    return True, None, f"ok {len(runs)} runs"


def verify_export(doc):
    runs = sorted(doc["runs"], key=lambda r: r["seq"])
    ok, broken, message = verify_runs(runs, doc["results"], doc["scores"], doc["chain"]["anchor_sha256"])
    if ok and runs and runs[-1]["run_sha256"] != doc["chain"]["head_sha256"]:
        return False, runs[-1]["run_id"], "chain head does not match the last run"
    return ok, broken, message


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    head = None
    if len(argv) == 3 and argv[1] == "--head":
        argv, head = argv[:1], argv[2]
    if len(argv) != 1:
        print("usage: ledger_verify.py <export.json> [--head <sha256 kept elsewhere>]", file=sys.stderr)
        return 2
    with open(argv[0], encoding="utf-8") as fh:
        doc = json.load(fh)
    ok, _, message = verify_export(doc)
    if ok and head and head not in [r["run_sha256"] for r in doc["runs"]] + [doc["chain"]["anchor_sha256"]]:
        ok, message = False, "the head kept elsewhere is not in this export: the chain was rebuilt"
    print(message if ok else f"broken: {message}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
