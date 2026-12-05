#!/usr/bin/env python3
"""Tenant Health Score per daily snapshot, and its trend (TH-026). Stdlib only.

  python3 timeline/health_trend.py <store>

Each daily snapshot (<store>/daily/snapshots/<stamp>/) is turned into a capture store the health runner can read
(a temporary bulk/<stamp>/manifest.json whose parts link to the snapshot's own files), then
scored with health/snapshot.py exactly as `capture.py score` does. Every snapshot is rescored on every run with the
code checked out now, so the whole trend is under one scoring version (restated). Writes
<store>/daily/health_trend.json: one point per snapshot, and for every move of MOVE points or more, the checks that
changed status and the ledger rows (count per source) from the sources those checks read.

Private: the store holds tenant data; only statuses, scores and counts go into the trend (SEC-003).
"""
import glob, gzip, hashlib, json, os, re, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "health"))
sys.path.insert(0, HERE)
from health_fields import pack_fields  # noqa: E402
from tl import PII, KEY_FIELDS  # noqa: E402
MOVE = 5


def request_items(path=os.path.join(HERE, "requests", "daily.json")):
    with open(path) as f:
        return {it["name"]: it for it in json.load(f)["items"]}


def _present_fields(path):
    keys, n = [], 0
    seen = set()
    with gzip.open(path, "rb") as f:
        blob = f.read()
    for line in blob.decode("utf-8").splitlines():
        if not line:
            continue
        n += 1
        for k in json.loads(line):
            if k not in seen:
                seen.add(k); keys.append(k)
    return keys, n, hashlib.sha256(blob).hexdigest()


def settings_store(store):
    """The newest dated capture store with the tenant's settings (TH-034 tenant_settings.json): the ids and names packs
    fill in. Settings are tenant setup, not daily data, so the latest file serves every snapshot."""
    got = sorted(glob.glob(os.path.join(store, "2*", "tenant_settings.json")))
    return os.path.dirname(got[-1]) if got else None


def readable_fields(entry, item, present, compared):
    """The fields a pack may read from this snapshot of a source. With the source's field list (newer snapshots):
    every field the snapshot kept, so a field absent from a row is empty, as in WQL. Without it: the fields the rows
    hold. Never a field the run could not read, and never a hashed personal field a pack compares by value."""
    mode = entry.get("mode", item.get("mode"))
    if entry.get("fields") and (mode != "hashed" or "health_fields" in entry):
        keep = [re.compile(x) for x in entry.get("keep", [])]  # the snapshot's own record, never today's request file
        hf = set(entry.get("health_fields", []))
        got = [f for f in entry["fields"] if f in KEY_FIELDS or mode != "hashed" or f in hf or any(x.search(f) for x in keep)]
    else:
        got = list(present)
    # a compared health field keeps its value unless personal (tl.minimise), so only a personal one is a hash here
    bad = set(entry.get("partial_fields", [])) | set(entry.get("skipped_fields", [])) | {f for f in compared if PII.search(f)}
    return ["workdayID"] + sorted(f for f in set(got) if f != "workdayID" and not f.startswith("_") and f not in bad)


def adapt(snap_dir, out_store, req=None, settings_from=None, packs=None):
    """A bulk-shaped capture store for one daily snapshot. Only whole-source reads (a `source`, no query, no window)
    whose rows carry workdayID become parts, each listing only fields a pack can trust (readable_fields), so a pack
    never reads a field the snapshot hashed away or dropped. Returns the number of sources made readable."""
    req = req or request_items()
    packs = pack_fields() if packs is None else packs
    stamp = os.path.basename(snap_dir.rstrip("/"))
    bulk = os.path.join(out_store, "bulk", stamp)
    os.makedirs(bulk, exist_ok=True)
    with open(os.path.join(snap_dir, "manifest.json")) as f:
        man = json.load(f)
    items = []
    for it in man.get("items", []):
        r = req.get(it["name"], {})
        src = r.get("source")
        if (it.get("status") != "ok" or not src or r.get("query") or r.get("where") or r.get("filter")
                or r.get("mode") == "events" or not it.get("file")):
            continue
        path = os.path.join(snap_dir, it["file"])
        fields, n, sha = _present_fields(path)
        if n and "workdayID" not in fields:
            continue
        fields = readable_fields(it, r, fields, packs.get(src, {}).get("compared", set()))
        link = os.path.join(bulk, it["file"])
        if os.path.lexists(link):
            os.remove(link)
        os.symlink(os.path.abspath(path), link)
        items.append({"name": it["name"], "captured_at": it.get("captured_at"), "status": "ok", "kind": "wql_all_fields",
                      "source": src, "parts": [{"file": it["file"], "sha256": sha, "total": n,
                                                "query": f"SELECT {', '.join(fields)} FROM {src}"}]})
    with open(os.path.join(bulk, "manifest.json"), "w") as f:
        json.dump({"read_only": "daily snapshot (timeline)", "items": items}, f, indent=1)
    if settings_from:
        with open(os.path.join(settings_from, "tenant_settings.json")) as f, open(os.path.join(out_store, "tenant_settings.json"), "w") as g:
            g.write(f.read())
    return len(items)


def _as_of(stamp):
    return f"{stamp[0:4]}-{stamp[4:6]}-{stamp[6:8]}"


def score_all(store):
    import snapshot
    daily = os.path.join(store, "daily")
    req = request_items()
    points, sett, pf = [], settings_store(store), pack_fields()
    for snap_dir in sorted(glob.glob(os.path.join(daily, "snapshots", "*", "manifest.json"))):
        snap_dir = os.path.dirname(snap_dir)
        if snap_dir.endswith(".part"):
            continue
        stamp = os.path.basename(snap_dir)
        with tempfile.TemporaryDirectory(prefix="tl-health-") as hs:  # local disk: the private store may not take links
            n = adapt(snap_dir, hs, req, sett, pf)
            doc = snapshot.build(hs, _as_of(stamp), run_id=stamp, salt=hashlib.sha256(stamp.encode()).hexdigest())
        s = doc["score"]; sr = doc["score_runnable"]
        res = doc["snapshot"]["results"]
        points.append({"snapshot": stamp, "as_of": _as_of(stamp), "sources_readable": n,
                       "scoring_version": doc["snapshot"]["scoring_version"],
                       "catalogue_version": doc["snapshot"]["catalogue_version"],
                       "score": s.get("score"), "band": s.get("band"), "coverage": s.get("coverage"),
                       "score_runnable": sr.get("score"), "band_runnable": sr.get("band"),
                       "status": {cid: r["status"] for cid, r in sorted(res.items())},
                       "reads": {cid: sorted({src["file"].split("/")[-1] for src in r.get("sources", []) if src.get("file")})
                                for cid, r in res.items() if r.get("sources")}})
    return points


def ledger_counts(daily, to):
    out = {}
    p = os.path.join(daily, "ledger", f"{to}.jsonl")
    if os.path.exists(p):
        with open(p) as f:
            for line in f:
                r = json.loads(line)
                if r.get("op") in ("added", "removed", "changed", "event"):
                    out[r["source"]] = out.get(r["source"], 0) + 1
    return out


def moves(points, daily, threshold=MOVE):
    out = []
    for a, b in zip(points, points[1:]):
        for key in ("score", "score_runnable"):
            if a[key] is None or b[key] is None or abs(b[key] - a[key]) < threshold:
                continue
            checks = sorted(c for c in set(a["status"]) | set(b["status"]) if a["status"].get(c) != b["status"].get(c))
            srcs = sorted({s for c in checks for s in b["reads"].get(c, []) + a["reads"].get(c, [])})
            led = ledger_counts(daily, b["snapshot"])
            ran = lambda p: {c for c, st in p["status"].items() if st in ("green", "amber", "red")}
            out.append({"from": a["snapshot"], "to": b["snapshot"], "measure": key, "delta": b[key] - a[key],
                        "coverage_changed": ran(a) != ran(b),
                        "checks": [{"id": c, "from": a["status"].get(c), "to": b["status"].get(c)} for c in checks],
                        "ledger": f"ledger/{b['snapshot']}.jsonl",
                        "ledger_rows": {s: led[s] for s in srcs if s in led}})
    return out


def main(argv):
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[2].strip()); return 2
    store = argv[1]
    daily = os.path.join(store, "daily")
    pts = score_all(store)
    doc = {"points": [{k: v for k, v in p.items() if k not in ("status", "reads")} | {"checks": p["status"]} for p in pts],
           "moves": moves(pts, daily), "threshold": MOVE}
    with open(os.path.join(daily, "health_trend.json"), "w") as f:
        json.dump(doc, f, indent=1)
    for p in pts:
        print(p["snapshot"], p["sources_readable"], "sources", "score", p["score"], "runnable", p["score_runnable"])
    print(len(doc["moves"]), "moves of", MOVE, "points or more")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
