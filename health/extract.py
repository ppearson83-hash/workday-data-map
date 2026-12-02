#!/usr/bin/env python3
"""Score the health catalogue from a tenant pull of the read-only connector (TH-004). Stdlib only.

The connector (assessment/connector, ASM-004) pulls a consenting tenant through security's gate and leaves one JSONL
file per complete read, beside the read list (`reads.json`) it was pulled with. This turns that extract into the
private capture store layout (one bulk item per WQL read), so the same pack rules (health/packs, health/runner.py)
score it through the same offline replay as the demo capture. There is no second rule engine: a pull answers exactly
the queries a bulk read would answer, and nothing else.

  python3 health/extract.py import <extract dir> <reads.json> <store> [--captured-at T]   # writes <store>/bulk/<run>/
  python3 health/extract.py score  <extract dir> <reads.json> <store> [--as-of D] [--run-id R]
        # --as-of defaults to the day the pull finished, --run-id to pull-<that moment>; an existing run is refused
        # import, then the scored snapshot (<store>/snapshots) and the area agents' findings (<store>/findings)

- A WQL read becomes a bulk item named after its source, with its query and every row. A read whose query has no
  field list, a report or SOAP read, a skipped read and a read with no extract file are left out and listed in the
  import result with the reason. A check whose query no imported read answers is `skipped` ("not in the store"); a
  query that fails, or a WHERE the replay cannot read for certain, is `error`. Neither is ever red.
- The store is tenant data: it must be outside every git checkout (the snapshot store's rule), so `import` refuses
  one. Rows are copied as they are; nothing is added to them.
"""
import argparse, datetime, gzip, hashlib, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import capture  # noqa: E402
import snapshot  # noqa: E402

RUN = "pull"


def extract_name(source):
    """The connector's file name for a read (connector._obj_dir): sanitised source, then 8 hex of its hash."""
    tag = hashlib.sha256(source.encode()).hexdigest()[:8]
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", source)[:80] + "-" + tag + ".jsonl"


def item_name(source):
    return re.sub(r"[^a-z0-9]+", "_", source.split(":", 1)[1].lower()).strip("_")


def _guard(store):
    if snapshot.in_a_repository(store) or os.path.realpath(store).startswith(os.path.realpath(capture.ROOT) + os.sep):
        raise ValueError(f"{store}: a tenant pull is tenant data; use a store outside every git checkout")


def to_store(extract_dir, reads, store, captured_at, run=RUN):
    """Write the WQL reads of a connector extract as bulk items of <store>/bulk/<run>. Returns {imported, left_out}."""
    _guard(store)
    out = os.path.join(store, "bulk", run)
    os.makedirs(out, exist_ok=True)
    items, left = [], []
    for r in reads["reads"]:
        s = r["source"]
        why = None
        if r.get("skip"):
            why = f"skipped by the read list: {r['skip']}"
        elif not s.startswith("wql:"):
            why = "only WQL reads answer pack queries"
        elif not capture.parse_select(r.get("query") or ""):
            why = "the query is not a plain SELECT field list FROM source"
        path = os.path.join(extract_dir, extract_name(s))
        if why is None and not os.path.exists(path):
            why = "no extract file: the read did not complete"
        if why:
            left.append({"source": s, "reason": why})
            continue
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
        blob = "".join(json.dumps(x, sort_keys=True) + "\n" for x in rows).encode()
        name = item_name(s)
        fn = f"{name}.0.jsonl.gz"
        with gzip.GzipFile(os.path.join(out, fn), "wb", mtime=0) as g:
            g.write(blob)
        sha = hashlib.sha256(blob).hexdigest()  # of the rows, as capture.bulk_call checks it
        items.append({"name": name, "kind": "wql", "captured_at": captured_at, "query": r["query"], "status": "ok",
                      "parts": [{"file": fn, "query": r["query"], "total": len(rows), "row_count": len(rows),
                                 "query_hash": capture.query_hash("tenant_wql_query", {"query": r["query"]}), "sha256": sha}]})
    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump({"read_only": "connector pull through the gate (ASM-004)", "items": items}, f, indent=1, sort_keys=True)
    return {"imported": [i["name"] for i in items], "left_out": left}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("import", "score"):
        p = sub.add_parser(name)
        p.add_argument("extract"); p.add_argument("reads"); p.add_argument("store")
        p.add_argument("--captured-at", help="when the pull finished (default: the extract folder's time)")
        if name == "score":
            p.add_argument("--as-of", help="the day the rules are run for (default: the day the pull finished)")
            p.add_argument("--run-id", help="the snapshot's name (default: pull-<when the pull finished>)")
    a = ap.parse_args(argv)
    with open(a.reads) as f:
        reads = json.load(f)
    at = a.captured_at or datetime.datetime.fromtimestamp(os.path.getmtime(a.extract), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    res = to_store(a.extract, reads, a.store, at)
    print(json.dumps(res, indent=1))  # source names and reasons only
    if a.cmd == "score":
        capture._no_network()
        as_of = a.as_of or at[:10]  # never a fixed date: "in the future" and "N days ago" are about the pull
        run_id = a.run_id or "pull-" + re.sub(r"[^0-9TZ]", "", at)
        if os.path.exists(os.path.join(a.store, "snapshots", run_id + ".json")):
            raise SystemExit(f"snapshot {run_id} exists already; give another --run-id")
        paths = snapshot.write(snapshot.build(a.store, as_of, run_id), os.path.join(a.store, "snapshots"))
        import areas
        areas.run_store(a.store)
        print(json.dumps(paths))
    return 0


if __name__ == "__main__":
    sys.exit(main())
