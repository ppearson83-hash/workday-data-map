#!/usr/bin/env python3
"""Record and replay live tenant reads (TH-018). Stdlib only.

Every read the health runner (or anyone) makes is a `call(tool, args)`. A capture store keeps one JSON file per call,
keyed by a hash of the tool name and the exact args, so a later run with no tenant connection gets the same answers.

Store layout (private, never in the repo or on the public site; SEC-003):
  <store>/calls/<key>.json   {"key", "tool", "args", "captured_at", "query_hash", "total", "returned",
                              "next_cursor", "row_count", "rows": [untrusted_record, ...], "purpose": [...]}

  <store>/bulk/<run>/        capture/bulk.py output: manifest.json and <name>.<n>.jsonl.gz parts

A pack query that is a plain `SELECT fields FROM source [WHERE ...]` and has no recorded call is answered from a bulk
read of the same source and filter when its parts hold every field asked for. A small WHERE (`is empty`, `=`, `<`...,
joined by AND or by OR) is evaluated on a bulk read that had none (bulk_call, parse_where).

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
    now = captured_at or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rec = {"key": k, "tool": tool, "args": args,
           # first save of this call; last_captured_at is the latest save, so a re-save is never hidden by the first
           "captured_at": (old or {}).get("captured_at") or now, "last_captured_at": now,
           "query_hash": query_hash(tool, args), "total": envelope.get("total"), "returned": returned,
           "next_cursor": envelope.get("next_cursor"), "row_count": len(rows), "purpose": purposes, "rows": rows}
    # sticky: once a re-save brought other rows, a later re-save with the same rows does not clear it
    if old and (old.get("rows") != rows or old.get("recaptured_differs")):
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
    """A bulk source fits the query but cannot be trusted (differs from its manifest, incomplete, parts do not line up,
    or a WHERE test that cannot be evaluated on its values)."""


_TOKEN = re.compile(r"""\s*("[^"]*"|'[^']*'|[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?|<=|>=|!=|\S)""")
_FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUM = re.compile(r"-?\d+(?:\.\d+)?")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_MOMENT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,9})?)?(Z|[+-]\d{2}:\d{2})")
_TZ_SPAN = datetime.timedelta(hours=14)  # widest offset from UTC: a moment this close to a day's edge has no certain date
_OPS = ("=", "!=", "<", "<=", ">", ">=")


def _tokens(text):
    """Words, numbers, symbols and quoted strings. White space counts for nothing outside quotes and is kept inside."""
    return tuple(_TOKEN.findall(text))


def parse_select(query):
    """(fields, source, where) of a plain `SELECT a, b FROM source [WHERE ...]`, source and where as token tuples.
    None for anything else (aggregates, aliases, GROUP BY, ORDER BY), so only a column list is ever answered from bulk."""
    t = _tokens(query) if isinstance(query, str) else ()
    up = [x.upper() for x in t]
    if not t or up[0] != "SELECT" or up.count("FROM") != 1 or "GROUP" in up or "ORDER" in up or "LIMIT" in up:
        return None
    f = up.index("FROM")
    cols = t[1:f]
    fields = list(cols[0::2])
    if not fields or len(cols) % 2 == 0 or any(c != "," for c in cols[1::2]) or not all(_FIELD.fullmatch(x) for x in fields):
        return None
    rest, depth, cut = t[f + 1:], 0, None
    for i, x in enumerate(rest):  # the WHERE of the query, not a word inside a data source filter's brackets
        depth += (x == "(") - (x == ")")
        if depth == 0 and x.upper() == "WHERE":
            cut = i
            break
    source, where = (rest, ()) if cut is None else (rest[:cut], rest[cut + 1:])
    return (fields, source, where) if source else None


def parse_where(where):
    """The small WHERE the bulk fallback can evaluate itself: tests joined by AND only or by OR only, each
    `field is empty`, `field is not empty` or `field <op> literal` (= != < <= > >=; literal true, false, a number or a
    quoted string). Returns (joiner, [(field, op, literal)]), or None when the text is anything more."""
    tests, joiner, t = [], None, list(where)
    while t:
        if not _FIELD.fullmatch(t[0]):
            return None
        field, low = t.pop(0), [x.lower() for x in t[:3]]
        if low[:2] == ["is", "empty"]:
            tests.append((field, "empty", None)); del t[:2]
        elif low[:3] == ["is", "not", "empty"]:
            tests.append((field, "not_empty", None)); del t[:3]
        elif len(t) >= 2 and t[0] in _OPS:
            op, raw = t.pop(0), t.pop(0)
            if raw == "-" and t:
                raw += t.pop(0)
            if raw.lower() in ("true", "false"):
                lit = raw.lower() == "true"
            elif _NUM.fullmatch(raw):
                lit = float(raw)
            elif len(raw) >= 2 and raw[0] in "\"'" and raw[-1] == raw[0]:
                lit = raw[1:-1]
            else:
                return None
            tests.append((field, op, lit))
        else:
            return None
        if t:
            j = t.pop(0).upper()
            if j not in ("AND", "OR") or (joiner and j != joiner) or not t:
                return None
            joiner = j
    return (joiner or "AND", tests) if tests else None


def _test(row, field, op, lit):
    """One WHERE test on a bulk row. Raises BulkUnusable where WQL's own reading of the value is not certain."""
    v = row.get(field)
    empty = v is None or v == "" or v == []
    if op in ("empty", "not_empty"):
        return empty == (op == "empty")
    if empty:
        return False  # a comparison with no value holds for no row
    if isinstance(lit, bool):
        if not isinstance(v, bool) or op not in ("=", "!="):
            raise BulkUnusable(f"{field}: not a true/false value")
        return (v == lit) == (op == "=")
    if isinstance(lit, float):
        if isinstance(v, bool) or not (isinstance(v, (int, float)) or (isinstance(v, str) and _NUM.fullmatch(v))):
            raise BulkUnusable(f"{field}: not a number")
        a, b = float(v), lit
    else:
        if not isinstance(v, str):
            raise BulkUnusable(f"{field}: not a text value (an instance is filtered by its id, which is not supported)")
        if op not in ("=", "!=") and _MOMENT.fullmatch(v) and _DATE.fullmatch(lit):
            return _moment_vs_date(field, v, op, lit)
        if op not in ("=", "!=") and not (_DATE.fullmatch(v) and _DATE.fullmatch(lit)):
            raise BulkUnusable(f"{field}: only dates and numbers can be ordered")
        a, b = v, lit
    return {"=": a == b, "!=": a != b, "<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op]


def _moment_vs_date(field, v, op, lit):
    """A date-time value (with its offset) ordered against a date literal. WQL reads the moment in the tenant's time
    zone, which the bulk row does not carry, so the test is answered only when every offset (UTC-14 to UTC+14) gives the
    same date relation; a moment within 14 hours of the literal day's edges raises BulkUnusable."""
    try:
        m = datetime.datetime.fromisoformat(v.replace("Z", "+00:00")).astimezone(datetime.timezone.utc).replace(tzinfo=None)
        day = datetime.datetime.fromisoformat(lit)
    except ValueError:
        raise BulkUnusable(f"{field}: {v!r} or {lit!r} is not a real date") from None
    if m < day - _TZ_SPAN:
        rel = -1
    elif m >= day + datetime.timedelta(days=1) + _TZ_SPAN:
        rel = 1
    else:
        raise BulkUnusable(f"{field}: a date-time too close to {lit} to know its date without the tenant's time zone")
    return {"<": rel < 0, "<=": rel <= 0, ">": rel > 0, ">=": rel >= 0}[op]


def _newness(it):
    return (str(it.get("captured_at") or ""), it["run"])


def bulk_sources(store):
    """Usable bulk items by name: status ok with at least one part. For a name read more than once, the read with the
    newest captured_at wins (then the later run folder)."""
    best = {}
    for m in sorted(glob.glob(os.path.join(store, "bulk", "*", "manifest.json"))):
        with open(m) as f:
            items = json.load(f).get("items", [])
        for it in items:
            if it.get("status") == "ok" and it.get("parts"):
                it = dict(it, run=os.path.basename(os.path.dirname(m)), dir=os.path.dirname(m))
                if it["name"] not in best or _newness(it) >= _newness(best[it["name"]]):
                    best[it["name"]] = it
    return best


def bulk_call(store):
    """A `call` that answers a plain WQL column select from the bulk reads, or returns None when none fits.

    A bulk item is a set of parts, each `SELECT workdayID, <some fields> FROM <source and filter> [WHERE ...]`. A
    query fits an item when, white space outside quotes aside, either the text after FROM is the same, or the source
    is the same, the item was read with no WHERE, and the query's WHERE is one parse_where can evaluate on the rows.
    The item's parts must hold every field selected or tested. Fields from different parts are put together by
    workdayID, which then has to be unique and the same set in each part. Of several items that fit, the newest read
    answers. `limit` and `cursor` page the answer as the live tool does; `total` is always the whole count."""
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

    def fit(it, fields, source, where):
        """(part of each field, WHERE to evaluate or None) when the item can answer the query, else None."""
        exact, plain = {}, {}
        for part in it["parts"]:
            ps = parse_select(part.get("query"))
            if ps and ps[1] == source:
                for f in ps[0]:
                    if ps[2] == where:
                        exact.setdefault(f, part)
                    if not ps[2]:
                        plain.setdefault(f, part)
        if exact and all(f in exact for f in fields):
            return exact, None
        cond = parse_where(where) if where else None
        if cond and all(f in plain for f in [*fields, *(t[0] for t in cond[1])]):
            return plain, cond
        return None

    def call(tool, args):
        sel = parse_select(args.get("query")) if tool == "tenant_wql_query" else None
        if sel is None:
            return None
        fields, source, where = sel
        if state["sources"] is None:
            state["sources"] = bulk_sources(store)
        fits = [(_newness(it), name, it, got) for name, it in state["sources"].items()
                for got in [fit(it, fields, source, where)] if got]
        if not fits:
            return None
        _, name, it, (part_of, cond) = max(fits, key=lambda x: x[:2])
        need = []
        for f in [*fields, *(t[0] for t in (cond[1] if cond else []))]:
            if f != "workdayID" and part_of[f] not in need:
                need.append(part_of[f])
        sets = [part_rows(it, p) for p in need or [part_of["workdayID"]]]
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
        if cond:
            hit = any if cond[0] == "OR" else all
            merged = [r for r in merged if hit([_test(r, *t) for t in cond[1]])]
        rows = [{f: r[f] for f in fields if f in r} for r in merged]
        cur, lim = args.get("cursor"), args.get("limit")
        m = re.fullmatch(r"bulk:(\d+)", cur) if isinstance(cur, str) else None
        if cur is not None and not m:
            return None  # not a cursor this call gave out
        start = int(m.group(1)) if m else 0
        end = start + lim if isinstance(lim, int) and not isinstance(lim, bool) and lim > 0 else len(rows)
        page = rows[start:end]
        return {"total": len(rows), "rows": page, "next_cursor": f"bulk:{end}" if end < len(rows) else None,
                "source": {"file": f"bulk/{it['run']}/{name}", "captured_at": it.get("captured_at"), "rows": len(page)}}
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
        return {"total": ans["total"], "rows": ans["rows"], "next_cursor": ans["next_cursor"]}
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


SETTINGS_FILE = "tenant_settings.json"


def tenant_settings(store=None):
    """The tenant's own ids and names the packs refer to as {{tenant:<key>}} (TH-034): <store>/tenant_settings.json,
    else the file HEALTH_TENANT_SETTINGS_FILE names. Private, like the store: never in the repository. {} when none."""
    for p in ([os.path.join(store, SETTINGS_FILE)] if store else []) + [os.environ.get("HEALTH_TENANT_SETTINGS_FILE") or ""]:
        if p and os.path.isfile(p):
            with open(p) as f:
                d = json.load(f)
            d = d.get("settings", d) if isinstance(d, dict) else {}
            return {k: v for k, v in d.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(d, dict) else {}
    return {}


def plan(store, as_of):
    missing = {}
    call = store_call(store, missing, bulk=False)  # a bulk read answers a replay, but the live call is still to record
    settings = tenant_settings(store)
    for pk in packs():
        runner.run_pack(pk, call, as_of, settings)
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
    settings = tenant_settings(store)
    results, pack_of = {}, {}
    for pk in packs():
        for r in runner.run_pack(pk, call, as_of, settings)["results"]:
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
        if not a.out_dir:  # every new snapshot in the store also gets its area agents' findings (health/areas.py)
            import areas
            done = areas.run_store(a.store)
            print(f"area findings: {', '.join(map(str, done)) or 'none new'}", file=sys.stderr)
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
