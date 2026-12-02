#!/usr/bin/env python3
"""Record and replay live tenant reads (TH-018). Stdlib only.

Every read the health runner (or anyone) makes is a `call(tool, args)`. A capture store keeps one JSON file per call,
keyed by a hash of the tool name and the exact args, so a later run with no tenant connection gets the same answers.

Store layout (private, never in the repo or on the public site; SEC-003):
  <store>/calls/<key>.json   {"key", "tool", "args", "captured_at", "query_hash", "total", "returned",
                              "next_cursor", "row_count", "rows": [untrusted_record, ...], "purpose": [...]}

  <store>/bulk/<run>/        capture/bulk.py output: manifest.json and <name>.<n>.jsonl.gz parts

A pack query that is a plain `SELECT fields FROM source [WHERE ...]` and has no recorded call is answered from a bulk
read of the same source and filter when its parts hold every field asked for (bulk_call).

Commands:
  put     <store> <tool> <args.json|-> <response.json> [--purpose P]   save one live tool response (the MCP envelope)
  plan    <store> [--as-of D]        calls the packs would make that are not recorded yet (JSON list on stdout)
  replay  <store> [--as-of D] [--no-network] [--out F]   run every pack from the store and score all catalogue checks
  score   <store> [--as-of D] [--no-network] [--run-id R] [--out-dir D]   the scored snapshot (TH-003, snapshot.py):
                                     packs, the delivered audits in <store>/native_audits, and a reason for every
                                     check that did not run. Writes <run id>.json and .md to <store>/snapshots.
  verify  <store>                    read-only proof: every recorded call is a read tool (and Get_ for SOAP)
  index   <store> [--out F]          one line per recorded call: tool, key, total, rows, time, purpose
"""
import argparse, datetime, glob, gzip, hashlib, json, os, re, socket, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "backlog", "health"))
import runner  # noqa: E402

# Same list as HEALTH_READ_TOOLS in mcp/live.js plus the metadata reads; anything else is a write or not allowed.
READ_TOOLS = ("tenant_wql_query", "tenant_soap_get", "tenant_rest_get", "tenant_run_report",
              "tenant_wql_data_sources", "tenant_wql_fields", "tenant_info")
DEFAULT_AS_OF = "2026-12-01"


class NotRecorded(Exception):
    """The call is not in the store. Gives status 'error' in a replay, never a guess."""


def key(tool, args):
    blob = json.dumps({"tool": tool, "args": args}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


def query_hash(tool, args):
    """Hash of the query alone (no paging args), so the pages of one query share it."""
    a = {k: v for k, v in args.items() if k not in ("limit", "cursor", "count")}
    return key(tool, a)[:16]


def check_read(tool, args):
    if tool not in READ_TOOLS:
        raise ValueError(f"{tool} is not a read tool")
    if tool == "tenant_soap_get" and not str(args.get("operation", "")).startswith("Get_"):
        raise ValueError("tenant_soap_get must be a Get_ operation")
    if tool == "tenant_wql_query":
        q = str(args.get("query", "")).strip()
        if not q.lower().startswith("select ") or ";" in q:
            raise ValueError("WQL must be one SELECT statement")


def _path(store, k):
    return os.path.join(store, "calls", k + ".json")


def put(store, tool, args, envelope, purpose=None, captured_at=None):
    check_read(tool, args)
    if not isinstance(envelope, dict) or not isinstance(envelope.get("rows"), list):
        raise ValueError("response must be the tool's JSON envelope with a rows list")
    rows = [r.get("untrusted_record", {}) if isinstance(r, dict) else {} for r in envelope["rows"]]
    returned = envelope.get("returned", len(rows))
    if returned != len(rows):
        raise ValueError(f"envelope says returned={returned} but has {len(rows)} rows (copy is incomplete)")
    k = key(tool, args)
    os.makedirs(os.path.join(store, "calls"), exist_ok=True)
    old = load(store, k)
    purposes = sorted(set((old or {}).get("purpose", [])) | ({purpose} if purpose else set()))
    rec = {"key": k, "tool": tool, "args": args,
           "captured_at": captured_at or (old or {}).get("captured_at")
           or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "query_hash": query_hash(tool, args), "total": envelope.get("total"), "returned": returned,
           "next_cursor": envelope.get("next_cursor"), "row_count": len(rows), "purpose": purposes, "rows": rows}
    if old and old.get("rows") != rows:
        rec["recaptured_differs"] = True
    with open(_path(store, k), "w") as f:
        json.dump(rec, f, sort_keys=True, ensure_ascii=False)
    return rec


def load(store, k):
    try:
        with open(_path(store, k)) as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def records(store):
    for p in sorted(glob.glob(os.path.join(store, "calls", "*.json"))):
        with open(p) as f:
            yield json.load(f)


class BulkUnusable(Exception):
    """A bulk source fits the query but cannot be trusted (differs from its manifest, incomplete, parts do not line up)."""


_SELECT = re.compile(r"^\s*SELECT\s+(.+?)\s+FROM\s+(.+?)\s*$", re.I | re.S)
_FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def parse_select(query):
    """(fields, rest) of a plain `SELECT a, b FROM rest`, with the white space taken out of `rest`. None for anything
    else (aggregates, aliases), so only a column list can ever be answered from a bulk read."""
    m = _SELECT.match(query) if isinstance(query, str) else None
    if not m:
        return None
    fields = [f.strip() for f in m.group(1).split(",")]
    if not all(_FIELD.fullmatch(f) for f in fields):
        return None
    return fields, re.sub(r"\s+", "", m.group(2))


def bulk_sources(store):
    """Usable bulk items by name: status ok with at least one part. The latest run that has one wins."""
    best = {}
    for m in sorted(glob.glob(os.path.join(store, "bulk", "*", "manifest.json"))):
        with open(m) as f:
            items = json.load(f).get("items", [])
        for it in items:
            if it.get("status") == "ok" and it.get("parts"):
                best[it["name"]] = dict(it, run=os.path.basename(os.path.dirname(m)), dir=os.path.dirname(m))
    return best


def bulk_call(store):
    """A `call` that answers a plain WQL column select from the bulk reads, or returns None when none fits.

    A bulk item is a set of parts, each `SELECT workdayID, <some fields> FROM <source, filter, where>`. A query fits
    when its text after FROM equals a part's (white space aside) and the item's parts hold every field it asks for.
    Fields from different parts are put together by workdayID, which then has to be unique and the same set in each
    part. The answer is the whole row set in one page: `limit` is not applied, the runner reads to the end anyway."""
    state = {"sources": None, "rows": {}}

    def part_rows(it, part):
        path = os.path.join(it["dir"], part["file"])
        if path not in state["rows"]:
            with gzip.open(path, "rb") as f:
                blob = f.read()
            if hashlib.sha256(blob).hexdigest() != part.get("sha256"):
                raise BulkUnusable(f"{part['file']} does not match its manifest hash")
            rows = [json.loads(line) for line in blob.decode("utf-8").splitlines() if line]
            if part.get("total") != len(rows):
                raise BulkUnusable(f"{part['file']} is not the whole row set")
            state["rows"][path] = rows
        return state["rows"][path]

    def call(tool, args):
        sel = parse_select(args.get("query")) if tool == "tenant_wql_query" else None
        if sel is None or args.get("cursor"):
            return None
        fields, rest = sel
        if state["sources"] is None:
            state["sources"] = bulk_sources(store)
        for name, it in sorted(state["sources"].items()):
            where = {}  # field -> the first part of this item that has it and reads the same source, filter and where
            for part in it["parts"]:
                ps = parse_select(part.get("query"))
                if ps and ps[1] == rest:
                    for f in ps[0]:
                        where.setdefault(f, part)
            if not where or any(f not in where for f in fields):
                continue
            need = []
            for f in fields:
                if f != "workdayID" and where[f] not in need:
                    need.append(where[f])
            sets = [part_rows(it, p) for p in need or [where["workdayID"]]]
            if len(sets) == 1:
                merged = sets[0]
            else:
                by_id = []
                for rows in sets:
                    d = {r.get("workdayID"): r for r in rows}
                    if None in d or len(d) != len(rows):
                        raise BulkUnusable(f"{name}: no unique workdayID to put the parts together")
                    by_id.append(d)
                if any(set(d) != set(by_id[0]) for d in by_id[1:]):
                    raise BulkUnusable(f"{name}: the parts hold different rows")
                merged = [{k: v for d in by_id for k, v in d[r["workdayID"]].items()} for r in sets[0]]
            rows = [{f: r[f] for f in fields if f in r} for r in merged]
            return {"total": len(rows), "rows": rows, "next_cursor": None,
                    "source": {"file": f"bulk/{it['run']}/{name}", "captured_at": it.get("captured_at"), "rows": len(rows)}}
        return None
    return call


def store_call(store, missing=None, used=None, bulk=True):
    """A runner `call` that answers from the store: the recorded call when there is one, else a bulk read of the same
    source (bulk_call). Misses go to `missing` (a dict) and raise NotRecorded. `used` (a list) gets one
    {"file", "captured_at", "rows"} per answer, so a result can say where it came from."""
    from_bulk = bulk_call(store) if bulk else None

    def call(tool, args):
        k = key(tool, args)
        rec = load(store, k)
        if rec is not None:
            if used is not None:
                used.append({"file": f"calls/{k}.json", "captured_at": rec["captured_at"], "rows": rec["row_count"]})
            return {"total": rec["total"], "rows": rec["rows"], "next_cursor": rec.get("next_cursor")}
        ans = from_bulk(tool, args) if from_bulk else None
        if ans is None:
            if missing is not None:
                missing[k] = {"key": k, "tool": tool, "args": args}
            raise NotRecorded(f"{tool} {k}")
        if used is not None:
            used.append(ans["source"])
        return {"total": ans["total"], "rows": ans["rows"], "next_cursor": None}
    return call


def packs():
    out = []
    for p in sorted(glob.glob(os.path.join(HERE, "packs", "*.json"))):
        if os.path.basename(p) == "example.json":
            continue
        with open(p) as f:
            out.append(json.load(f))
    return out


def catalogue():
    with open(os.path.join(ROOT, "backlog", "health", "checks.json")) as f:
        return json.load(f)["checks"]


def plan(store, as_of):
    missing = {}
    call = store_call(store, missing)
    for pk in packs():
        runner.run_pack(pk, call, as_of)
    return sorted(missing.values(), key=lambda m: m["key"])


def _no_network():
    def refuse(*a, **k):
        raise OSError("network disabled for replay")
    socket.socket = refuse  # type: ignore[assignment]
    socket.create_connection = refuse  # type: ignore[assignment]
    socket.getaddrinfo = refuse  # type: ignore[assignment]


def replay(store, as_of, reasons=None):
    """Run every pack from the store, then give every catalogue check a status. Deterministic: no clock reads."""
    import score as scoring
    call = store_call(store)
    results, pack_of = {}, {}
    for pk in packs():
        for r in runner.run_pack(pk, call, as_of)["results"]:
            results[r["id"]] = r
            pack_of[r["id"]] = pk["pack"]
    reasons = reasons or {}
    out = {}
    for c in catalogue():
        r = results.get(c["id"])
        if r is None:
            out[c["id"]] = {"status": "skipped", "detail": reasons.get(c["id"], "no runnable pack query")}
        else:
            out[c["id"]] = dict({k: v for k, v in r.items() if k != "id"}, pack=pack_of[c["id"]])
    times = sorted(rec["captured_at"] for rec in records(store))
    snap = {"run_id": f"replay-{as_of}", "extracted_at": times[-1] if times else None, "as_of": as_of,
            "mode": "replay", "results": out}
    snap["score"] = scoring.score(catalogue(), snap)
    return snap


def verify(store):
    bad, n = [], 0
    for rec in records(store):
        n += 1
        try:
            check_read(rec["tool"], rec["args"])
        except ValueError as e:
            bad.append({"key": rec["key"], "tool": rec["tool"], "why": str(e)})
        if key(rec["tool"], rec["args"]) != rec["key"]:
            bad.append({"key": rec["key"], "why": "key does not match tool+args"})
        if rec["row_count"] != len(rec["rows"]):
            bad.append({"key": rec["key"], "why": "row_count does not match rows"})
    return {"calls": n, "violations": bad}


def index(store):
    return [{"key": r["key"], "tool": r["tool"], "query_hash": r["query_hash"], "total": r["total"],
             "rows": r["row_count"], "next_cursor": bool(r.get("next_cursor")), "captured_at": r["captured_at"],
             "purpose": r.get("purpose", []),
             "what": r["args"].get("query") or "/".join(str(r["args"].get(x, "")) for x in ("service", "operation", "resource", "owner", "report") if r["args"].get(x))}
            for r in records(store)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("put"); p.add_argument("store"); p.add_argument("tool"); p.add_argument("args")
    p.add_argument("response"); p.add_argument("--purpose")
    for name in ("plan", "replay", "score"):
        p = sub.add_parser(name); p.add_argument("store"); p.add_argument("--as-of", default=DEFAULT_AS_OF)
        if name == "replay":
            p.add_argument("--no-network", action="store_true"); p.add_argument("--out")
            p.add_argument("--reasons", help="JSON {check_id: why it has no capture}")
        if name == "score":
            p.add_argument("--no-network", action="store_true"); p.add_argument("--run-id")
            p.add_argument("--out-dir", help="default <store>/snapshots; refused inside this repository")
    for name in ("verify", "index"):
        p = sub.add_parser(name); p.add_argument("store"); p.add_argument("--out")
    a = ap.parse_args(argv)
    if a.cmd == "put":
        args = json.load(sys.stdin) if a.args == "-" else json.loads(a.args) if a.args.lstrip().startswith("{") \
            else json.load(open(a.args))
        with open(a.response) as f:
            env = json.load(f)
        rec = put(a.store, a.tool, args, env, a.purpose)
        print(json.dumps({k: rec[k] for k in ("key", "total", "returned", "next_cursor")}))
        return 0
    if a.cmd == "plan":
        json.dump(plan(a.store, a.as_of), sys.stdout, indent=1)
        return 0
    if a.cmd == "score":
        if a.no_network:
            _no_network()
        import snapshot
        paths = snapshot.write(snapshot.build(a.store, a.as_of, a.run_id), a.out_dir or os.path.join(a.store, "snapshots"))
        print(json.dumps(paths))  # file names only: the numbers stay in the private files
        return 0
    if a.cmd == "replay":
        if a.no_network:
            _no_network()
        reasons = json.load(open(a.reasons)) if a.reasons else None
        snap = replay(a.store, a.as_of, reasons)
        text = json.dumps(snap, indent=1, sort_keys=True)
        if a.out:
            open(a.out, "w").write(text + "\n")
        else:
            print(text)
        return 0
    res = verify(a.store) if a.cmd == "verify" else index(a.store)
    text = json.dumps(res, indent=1)
    open(a.out, "w").write(text + "\n") if a.out else print(text)
    return 1 if a.cmd == "verify" and res["violations"] else 0


if __name__ == "__main__":
    sys.exit(main())
