#!/usr/bin/env python3
"""ASM-024: team sheets first, then the board pack, on a real pull, inside the private store.

    python3 assessment/connector/run_board.py sheets <store_dir> --issue-on 2026-12-02
    python3 assessment/connector/run_board.py pack <store_dir> --today 2026-12-02

<store_dir> is one pull after run_local.py: it reads shaped/people.tsv and results/people.json, and
annotations.json when the store holds one. Everything it writes stays under <store_dir>, owner-only:

    sheets/                      one team sheet per manager, leadership.json and issued.json (teamsheets/sheets.py)
    boardpack/pack.md, .html     the board pack (boardpack/pack.py), refused until every sheet was issued, for the
                                 same snapshot and the same team annotations

The store must be outside every git work tree and public/ folder (run_local.private_dir). It makes no network request
and prints file names and, when refused, the gate's reason (at most a date), never a count or a value from the
tenant. The sheets record a hash of the extract and the findings they were cut from (sheets/binding.json), and the
pack is refused when either has changed since.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ASM = HERE.parent
sys.path[:0] = [str(HERE), str(ASM), str(ASM / "teamsheets"), str(ASM / "boardpack")]
import engine  # noqa: E402
import pack  # noqa: E402
import run_local  # noqa: E402
import sheets  # noqa: E402

Refused = run_local.Refused


def _inputs(store):
    tsv, res = store / "shaped" / "people.tsv", store / "results" / "people.json"
    for p in (tsv, res):
        if not p.is_file():
            raise Refused(f"{p.relative_to(store)} is missing: run assessment/connector/run_local.py on the store first")
    ann = store / "annotations.json"
    return (engine.read_tsv(tsv), json.loads(res.read_text(encoding="utf-8")),
            json.loads(ann.read_text(encoding="utf-8")) if ann.is_file() else None)


def _lock_down(path):
    """Owner-only: folders 0700, files 0600."""
    for root, dirs, files in os.walk(path):
        os.chmod(root, 0o700)
        for f in files:
            os.chmod(Path(root) / f, 0o600)


def _real_date(day, flag):
    try:
        d = dt.date.fromisoformat(day)
    except (TypeError, ValueError):
        raise Refused(f"{flag} must be a date as YYYY-MM-DD") from None
    if d > dt.date.today():
        raise Refused(f"{flag} {day} is after the real date")
    return d.isoformat()


def _binding(store):
    """What the sheets were cut from: the shaped extract and the findings. The pack must be built from the same two."""
    return {rel: hashlib.sha256((store / rel).read_bytes()).hexdigest()
            for rel in ("shaped/people.tsv", "results/people.json")}


def issue_sheets(store_dir, issue_on):
    store = run_local.private_dir(store_dir)
    issue_on = _real_date(issue_on, "--issue-on")
    rows, results, anns = _inputs(store)
    if issue_on < results["as_of"]:
        raise Refused("--issue-on is before the snapshot the findings are for")
    try:
        digest = engine.annotations_digest(engine.load_annotations(anns, rows, results["as_of"]))
    except ValueError:
        raise Refused("annotations.json is not valid for this extract (check it with engine.load_annotations)") from None
    if digest != results.get("annotations_digest"):
        raise Refused("annotations.json is not the one the findings were run with: rerun run_local.py on the store first")
    shutil.rmtree(store / "sheets" / "sheets", ignore_errors=True)   # no stale sheet for a manager who has gone
    sheets.run(rows, store / "sheets", results["as_of"], issue_on, anns)
    run_local._write(store / "sheets" / "binding.json", json.dumps(_binding(store), indent=1) + "\n")
    _lock_down(store / "sheets")
    return ["sheets/leadership.json", "sheets/issued.json", "sheets/binding.json", "sheets/sheets/"]


def board_pack(store_dir, today, currency="GBP"):
    store = run_local.private_dir(store_dir)
    today = _real_date(today, "--today")
    rows, results, _ = _inputs(store)
    b = store / "sheets" / "binding.json"
    if (store / "sheets" / "issued.json").is_file() and (
            not b.is_file() or json.loads(b.read_text(encoding="utf-8")) != _binding(store)):
        raise Refused("board pack not generated: the extract or the findings changed after the team sheets were issued; "
                      "issue the sheets again")
    try:
        doc = pack.build(results, rows, store / "sheets", today, currency=currency)
    except pack.BoardPackBlocked as e:
        raise Refused(f"board pack not generated: {e}") from None
    out = store / "boardpack"
    for name, text in (("pack.md", pack.markdown(doc)), ("pack.html", pack.html_page(doc))):
        run_local._write(out / name, text)
    _lock_down(out)
    return ["boardpack/pack.md", "boardpack/pack.html"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sheets")
    s.add_argument("store"), s.add_argument("--issue-on", required=True)
    p = sub.add_parser("pack")
    p.add_argument("store"), p.add_argument("--today", required=True), p.add_argument("--currency", default="GBP")
    a = ap.parse_args(argv)
    try:
        written = (issue_sheets(a.store, a.issue_on) if a.cmd == "sheets" else board_pack(a.store, a.today, a.currency))
    except Refused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 1
    for w in written:
        print(f"wrote {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
