#!/usr/bin/env python3
"""Append-only, hash-chained evidence ledger for Tenant Health snapshots (TH-011).

The store is a SQLite file in the private snapshot store, never in this repository (SEC-003). It has three
tables in the SCORE.md shape: runs, results and scores. Each run row carries the hash of its results, the hash
of its score and the hash of the previous run, so changing any stored result, evidence hash or score breaks the
chain from that run on. The database refuses UPDATE and DELETE on all three tables.

Evidence itself is not stored: each result keeps only the SHA-256 of its evidence and sources (TH-017 keeps the
evidence to ids, counts and hashes in the first place).

    python3 health/ledger.py append <db> <snapshot.json> [...]   # in run order
    python3 health/ledger.py verify <db> [--head SHA]             # "ok N runs" or the first broken run id

`append` prints each run's hash: keep the last one outside the store (the run log, the auditor's copy). Anyone
holding the file could drop the triggers and rebuild the whole chain; `--head` with a hash kept elsewhere, or
ledger_verify.py `--head`, catches that.
    python3 health/ledger.py export <db> <out.json> [--from D] [--to D]
    python3 health/ledger_verify.py <out.json>                    # stdlib only, any machine
"""

import argparse
import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ledger_verify import (GENESIS, RESULT_FIELDS, SCORE_FIELDS, results_sha256, run_sha256,  # noqa: E402
                           score_sha256, sha256, verify_runs)

REPO = Path(__file__).resolve().parents[1]
TABLES = ("runs", "results", "scores")

# Numeric columns have no declared type, so SQLite keeps each value exactly as hashed (0 stays 0, not 0.0).
SCHEMA = """
create table if not exists runs (
  seq integer primary key, run_id text not null unique, as_of text not null, appended_at text not null,
  results_sha256 text not null, score_sha256 text not null, prev_sha256 text not null, run_sha256 text not null);
create table if not exists results (
  run_id text not null references runs(run_id), check_id text not null, status text not null,
  metric, population, failing, evidence_sha256 text not null,
  primary key (run_id, check_id));
create table if not exists scores (
  run_id text primary key references runs(run_id), score, band text, cap,
  coverage text, catalogue_version text, scoring_version text);
"""


class LedgerError(Exception):
    pass


def _refuse_public(path):
    """The ledger is tenant data: refuse this repository and any folder with a .git above it (as snapshot.write)."""
    d = Path(path).resolve().parent
    if d == REPO or REPO in d.parents or any((p / ".git").exists() for p in (d, *d.parents)):
        raise LedgerError("the ledger lives in the private snapshot store, not in a repository (SEC-003)")


def connect(path):
    _refuse_public(path)
    db = sqlite3.connect(str(path))
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    for t in TABLES:
        for op in ("update", "delete"):
            db.execute(f"create trigger if not exists {t}_no_{op} before {op} on {t} "
                       f"begin select raise(abort, 'ledger is append-only: {op} on {t} refused'); end")
    return db


def _result_row(check_id, r):
    evidence = {"evidence": r.get("evidence", []), "sources": r.get("sources", []),
                "evidence_count": r.get("evidence_count"), "evidence_sha256": r.get("evidence_sha256")}
    return {"check_id": check_id, "status": r.get("status"), "metric": r.get("metric"),
            "population": r.get("population"), "failing": r.get("failing"), "evidence_sha256": sha256(evidence)}


def _score_row(score):
    cov = score.get("coverage")
    return {"score": score.get("score"), "band": score.get("band"), "cap": score.get("cap"),
            "coverage": json.dumps(cov, sort_keys=True) if cov is not None else None,
            "catalogue_version": score.get("catalogue_version"), "scoring_version": score.get("scoring_version")}


def append(db, document, now=None):
    snap, score = document["snapshot"], document.get("score") or {}
    run_id, as_of = snap["run_id"], snap.get("as_of") or snap.get("extracted_at") or ""
    rows = [_result_row(cid, r) for cid, r in sorted(snap["results"].items())]
    srow = _score_row(score)
    head = db.execute("select seq, run_sha256 from runs order by seq desc limit 1").fetchone()
    seq, prev = (head["seq"] + 1, head["run_sha256"]) if head else (1, GENESIS)
    run = {"seq": seq, "run_id": run_id, "as_of": as_of, "results_sha256": results_sha256(rows),
           "score_sha256": score_sha256(srow), "prev_sha256": prev}
    run["run_sha256"] = run_sha256(prev, run)
    stamp = now or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with db:
        db.execute("insert into runs values (:seq,:run_id,:as_of,:at,:results_sha256,:score_sha256,"
                   ":prev_sha256,:run_sha256)", {**run, "at": stamp})
        db.executemany(f"insert into results (run_id,{','.join(RESULT_FIELDS)}) values "
                       f"(:run_id,{','.join(':' + f for f in RESULT_FIELDS)})", [{**r, "run_id": run_id} for r in rows])
        db.execute(f"insert into scores (run_id,{','.join(SCORE_FIELDS)}) values "
                   f"(:run_id,{','.join(':' + f for f in SCORE_FIELDS)})", {**srow, "run_id": run_id})
    return run


def _dump(db, since=None, until=None):
    """Runs in append order. A date range picks the contiguous run of rows from the first run dated in it to the
    last, so a backfilled run with an older as-of never breaks the chain; its anchor is the first run's link."""
    runs = [dict(r) for r in db.execute("select * from runs order by seq")]
    anchor = GENESIS
    if since or until:
        inside = [i for i, r in enumerate(runs) if (not since or r["as_of"][:10] >= since)
                  and (not until or r["as_of"][:10] <= until)]
        runs = runs[inside[0]:inside[-1] + 1] if inside else []
        anchor = runs[0]["prev_sha256"] if runs else GENESIS
    ids = {r["run_id"] for r in runs}
    results = [dict(r) for r in db.execute("select * from results order by run_id, check_id") if r["run_id"] in ids]
    scores = [dict(r) for r in db.execute("select * from scores order by run_id") if r["run_id"] in ids]
    return runs, results, scores, anchor


def verify(db):
    runs, results, scores, anchor = _dump(db)
    return verify_runs(runs, results, scores, anchor)


def export(db, since=None, until=None):
    runs, results, scores, anchor = _dump(db, since, until)
    ok, broken, message = verify_runs(runs, results, scores, anchor)
    if not ok:
        raise LedgerError(f"refusing to export a broken chain: {message}")
    return {"kind": "tenant-health-ledger-export", "from": since, "to": until, "runs": runs, "results": results,
            "scores": scores, "chain": {"anchor_sha256": anchor, "head_sha256": runs[-1]["run_sha256"] if runs else anchor,
                                        "verify": "python3 ledger_verify.py <this file>"}}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("append"); a.add_argument("db"); a.add_argument("snapshots", nargs="+", type=Path)
    v = sub.add_parser("verify"); v.add_argument("db")
    v.add_argument("--head", help="the last run hash recorded outside the store (from append or an earlier export)")
    e = sub.add_parser("export"); e.add_argument("db"); e.add_argument("out", type=Path)
    e.add_argument("--from", dest="since"); e.add_argument("--to", dest="until")
    args = ap.parse_args(argv)
    try:
        db = connect(args.db)
        if args.cmd == "append":
            for p in args.snapshots:
                run = append(db, json.loads(p.read_text(encoding="utf-8")))
                print(f"{run['run_id']} {run['run_sha256']}")
        elif args.cmd == "verify":
            ok, _, message = verify(db)
            head = db.execute("select run_sha256 from runs order by seq desc limit 1").fetchone()
            if ok and args.head and args.head not in [r[0] for r in db.execute("select run_sha256 from runs")]:
                ok, message = False, "the recorded head is not in this ledger: the chain was rebuilt"
            elif ok and head:
                message += f", head {head[0]}"
            print(message if ok else f"broken: {message}")
            return 0 if ok else 1
        else:
            _refuse_public(args.out)
            args.out.write_text(json.dumps(export(db, args.since, args.until), indent=1, sort_keys=True), encoding="utf-8")
            print(f"wrote {args.out}")
    except (LedgerError, sqlite3.DatabaseError, KeyError, ValueError) as err:
        print(f"ledger: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
