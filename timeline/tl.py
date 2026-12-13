#!/usr/bin/env python3
"""Tenant timeline (TH-024): daily snapshots of tenant data and configuration, a change ledger, and a summary
that every other module reads. Stdlib only, so it runs in GitHub Actions without installs.

  prepare  <template.json> <out.json> [--now ISO] [--frequency daily|hourly] [--connection c_... --pin tp_...]
                                                      fill {since} {until} {since_date}; hourly keeps only hourly sources;
                                                      with a connection and its tenant pin the reads go through the broker
  reduce   <template.json> <bulk_out> <snap_dir>      bulk.py output -> one sorted, minimised file per source
  unseal   <sealed.cms> <key.pem> <snap_dir>          decrypt a sealed snapshot (see seal.sh) and verify it
  ingest   <store> --key <key.pem> [--keep]           pull new tenant-daily artifacts into <store>/daily/snapshots
  diff     <store>                                    ledger for every new pair of snapshots, timeline.json, process
                                                      maps (bp_versions.py) and finance drift (finance_drift.py)
  store    <store> [--today D]                        retention, then weekly-base deltas (TH-031)
  atlas-points <snap_dir> <template.json> <out.json> [--run ID]   counts per source for the Tenant Atlas history (AI-040)
  atlas-push   <points.json> --url URL [--oidc]        POST them, signed with ATLAS_INGEST_KEY from the environment, or
                                                      (--oidc, the broker job: no secret) with a GitHub OIDC token

Privacy: snapshots only ever exist in the private store (SEC-003). Inside the store they are still minimised:
fields that look personal are replaced by a short hash, and 'hashed' sources keep only a row hash plus named
non-personal fields, so a change is seen without keeping the values.
"""
from __future__ import annotations

import argparse, datetime as dt, gzip, hashlib, json, os, re, shutil, subprocess, sys, tarfile, tempfile, zipfile
from pathlib import Path

SCHEMA = "wdmap-timeline/1"
# Field aliases that hold personal data. Their values are replaced by "h:<hash>" in every mode.
PII = re.compile(r"(?i)(^|_)(legal|preferred|first|last|middle|full|given|family)?_?name$|e_?mail|phone|address|birth|"
                 r"national_?id|ssn|social_?security|passport|bank|iban|routing|account_?number|salary|base_?pay|"
                 r"compensation|gender|ethnic|race|marital|disability|religio|sexual|medical|home_|"
                 r"employees|workers")  # lists of people on organisation rows (allEmployees on a cost center) carry names
GLOBAL_VOLATILE = re.compile(r"(?i)^(as_?of|current_?date|today|run_?time|currentOMSVersion)$")  # OMS version: Workday's weekly service update, on every row
KEY_FIELDS = ("workdayID", "id")
FREQUENCIES = ("daily", "hourly")


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def iso(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def h(v) -> str:
    return "h:" + hashlib.sha256(json.dumps(v, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


# ---------------------------------------------------------------- prepare
CONNECTION = re.compile(r"c_[a-f0-9]{12}")
PIN = re.compile(r"tp_[A-Za-z0-9_-]{22}")


def broker_fields(connection: str | None, pin: str | None) -> dict:
    """CONN-002 step 3: the connection and tenant pin that send this run's reads through the read broker (both, or
    neither). They are public values: the pin is a keyed hash, never the tenant name."""
    if not connection and not pin:
        return {}
    if not (connection and pin and CONNECTION.fullmatch(connection) and PIN.fullmatch(pin)):
        raise SystemExit("a broker run needs both --connection (c_ and 12 hex) and --pin (tp_ and 22 characters)")
    return {"connection": connection, "pin": pin}


def prepare(template: dict, now: dt.datetime, frequency: str = "daily", broker: dict | None = None) -> dict:
    """The run's request. A daily run reads every source; an hourly run (TH-031) only the sources marked
    `"frequency": "hourly"`, over a shorter window (`hourly_window_hours`, 2 by default, so hourly runs overlap)."""
    if frequency not in FREQUENCIES:
        raise SystemExit(f"frequency must be one of {FREQUENCIES}")
    hours = template.get("hourly_window_hours", 2) if frequency == "hourly" else template.get("window_hours", 26)
    since = now - dt.timedelta(hours=hours)
    month_end = now.date().replace(day=1) - dt.timedelta(days=1)
    subs = {"{since}": iso(since), "{until}": iso(now), "{since_date}": since.strftime("%Y-%m-%d"),
            "{until_date}": now.strftime("%Y-%m-%d"), "{prev_month_end}": month_end.isoformat()}
    out = json.loads(json.dumps(template))
    out["frequency"] = frequency
    if frequency == "hourly":
        out["items"] = [it for it in out["items"] if it.get("frequency") == "hourly"]
    # monthly sources carry days_of_month: they are read only on those days
    out["items"] = [it for it in out["items"] if now.day in it.get("days_of_month", range(1, 32))]
    # per-account sources need account ids from this run's sign-ons, so they wait for `expand` after the first pass
    out["deferred"] = [it for it in out["items"] if it.get("per_account")]
    out["items"] = [it for it in out["items"] if not it.get("per_account")]
    for it in out["items"] + out["deferred"]:
        for k in ("query", "where", "filter"):
            if k in it:
                for a, b in subs.items():
                    it[k] = it[k].replace(a, b)
    out["window"] = {"since": subs["{since}"], "until": subs["{until}"]}
    out.update(broker or {})
    return out


# ---------------------------------------------------------------- expand (second pass, per account)
MAX_ACCOUNTS = 300


def accounts_from(bulk: Path, source: str = "sign_ons", field: str = "systemAccount1") -> list[str]:
    m = json.loads((bulk / "manifest.json").read_text())
    ids = set()
    for rec in m["items"]:
        if rec["name"] == source and rec.get("status") == "ok":
            for p in rec.get("parts", []):
                with gzip.open(bulk / p["file"], "rt", encoding="utf-8") as f:
                    for r in map(json.loads, f):
                        v = r.get(field)
                        if isinstance(v, dict) and isinstance(v.get("id"), str) and re.fullmatch(r"[0-9a-f]{32}", v["id"]):
                            ids.add(v["id"])
    return sorted(ids)


def expand(request: dict, bulk: Path) -> dict:
    found = accounts_from(bulk)
    accts = found[:MAX_ACCOUNTS]
    items = []
    for n, a in enumerate(accts):  # interleave sources per account, so a spent budget cuts both evenly
        for it in request.get("deferred", []):
            if "query" in it:
                items.append({**{k: v for k, v in it.items() if k != "per_account"}, "name": f"{it['name']}@{n}",
                              "query": it["query"].replace("{account_id}", a)})
    # The second pass reads the same way as the first: through the broker when the first did.
    return {"items": items, "window": request.get("window"), "accounts": len(accts),
            "accounts_truncated": len(found) - len(accts),
            **broker_fields(request.get("connection"), request.get("pin"))}


# ---------------------------------------------------------------- reduce
def _key(row: dict):
    for k in KEY_FIELDS:
        if row.get(k):
            return str(row[k])
    return h(row)[2:]


EMPTY = (None, "", [], {})


def minimise(row: dict, item: dict, health: frozenset = frozenset(), compared: frozenset = frozenset()) -> dict:
    """`health` are the fields the health packs read from this hashed source (health_fields.py), kept so the snapshot
    can be scored, and left out of the diff. Only a field a pack compares by value (`compared`) and that is not
    personal keeps its value; any other health field is hashed with an empty value left empty, enough to answer
    `is empty`."""
    mode = item.get("mode", "full")
    keep = [re.compile(p) for p in item.get("keep", [])]
    out = {}
    for f, v in row.items():
        if f in KEY_FIELDS:
            out[f] = v
        elif mode == "hashed" and f not in health and not any(p.search(f) for p in keep):
            continue
        elif f in health and (PII.search(f) or f not in compared):
            out[f] = v if v in EMPTY else h(v)
        elif PII.search(f):
            out[f] = h(v)
        else:
            out[f] = v
    if mode == "hashed":  # volatile fields stay out of the hash, or every sign-in would read as a change
        vol = [re.compile(p) for p in item.get("volatile", [])] + [GLOBAL_VOLATILE]
        # hash_fields limits the hash to stable fields: worker rows carry thousands of date-relative fields (age,
        # days since, hours in the last 12 months) that change every day without anything happening
        hf = [re.compile(p) for p in item.get("hash_fields", [])]
        out["_row"] = h({f: v for f, v in row.items() if f not in KEY_FIELDS and not any(p.search(f) for p in vol)
                         and (not hf or any(p.search(f) for p in hf))})
    return out


def reduce(template: dict, bulk: Path, snap: Path, more: list[Path] = (), expanded: dict | None = None) -> dict:
    bm = json.loads((bulk / "manifest.json").read_text())
    by_name = {it["name"]: it for it in template["items"] + template.get("deferred", [])}
    snap.mkdir(parents=True, exist_ok=True)
    deferred = {it["name"] for it in template.get("deferred", [])}
    groups: dict[str, list] = {}  # "user_activity@3" (one account) folds into "user_activity"
    for d in [bulk, *more]:
        if (d / "manifest.json").exists():
            for rec in json.loads((d / "manifest.json").read_text())["items"]:
                base = rec["name"].rsplit("@", 1)[0]
                groups.setdefault(base if base in deferred and d != bulk else rec["name"], []).append((d, rec))
    for name in sorted(deferred - groups.keys()):  # never read (no sign-ons, expand failed): say so, never drop it
        groups[name] = [(bulk, {"name": name, "status": "error", "error": "not expanded: no accounts or second pass did not run"})]
    items = []
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from health_fields import pack_fields
        hp = pack_fields()
    except Exception as e:  # never lose a snapshot over the health extra; it is only not scorable then
        print(f"health fields: {type(e).__name__}", file=sys.stderr)
        hp = {}
    for name, recs in groups.items():
        oks = [r for _, r in recs if r.get("status") == "ok"]
        failed = len(recs) - len(oks)
        status = ("partial" if failed else "ok") if oks else recs[0][1].get("status")
        rec = {"name": name, "status": status, "captured_at": recs[0][1].get("captured_at"),
               "error": None if oks else recs[0][1].get("error"),
               "field_errors": {k: v for _, r in recs for k, v in (r.get("field_errors") or {}).items()}}
        item = by_name.get(name, {"mode": "full"})
        hd = hp.get(item.get("source") or "") or {}
        kp = [re.compile(x) for x in item.get("keep", [])]
        health = (frozenset(f for f in hd.get("fields", ()) if not any(x.search(f) for x in kp))  # a kept field stays in the diff
                  if item.get("mode") == "hashed" and not item.get("query") else frozenset())
        compared = frozenset(hd.get("compared", ()))
        rows: dict[str, dict] = {}
        for d, r0 in recs:
            for p in r0.get("parts", []):  # all-field reads come back in column chunks that share workdayID
                with gzip.open(d / p["file"], "rt", encoding="utf-8") as f:
                    for line in f:
                        r = json.loads(line)
                        rows.setdefault(_key(r), {}).update(r)
        blob = "".join(json.dumps(minimise(rows[k], item, health, compared), sort_keys=True, ensure_ascii=False) + "\n"
                       for k in sorted(rows)).encode()
        entry = {"name": rec["name"], "status": rec.get("status"), "captured_at": rec.get("captured_at"),
                 "domain": item.get("domain", "other"), "mode": item.get("mode", "full"), "feeds": item.get("feeds", []),
                 "volatile": item.get("volatile", [])}
        if health:  # kept for the health score only: never diffed (health_trend.py, TH-026)
            entry["health_fields"] = sorted(health)
            entry["keep"] = item.get("keep", [])  # what this snapshot kept, whatever the request file says later
        skipped = sorted({f for _, r in recs for f in (r.get("skipped_fields") or [])})
        if skipped:  # in the field list but never read: never readable from this snapshot
            entry["skipped_fields"] = skipped
        if name in deferred:
            entry["parts_failed"] = failed  # account reads that failed or were skipped this run
            entry["accounts_truncated"] = (expanded or {}).get("accounts_truncated", 0)
        if rec.get("field_errors"):  # fields this run could not read: never compared, or every row looks changed
            entry["partial_fields"] = sorted(rec["field_errors"])
        if rec.get("status") in ("ok", "partial"):
            fn = f"{rec['name']}.jsonl.gz"
            with open(snap / fn, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as g:
                g.write(blob)
            entry.update(file=fn, rows=len(rows), sha256=hashlib.sha256(blob).hexdigest())
        else:
            entry["error"] = (rec.get("error") or "")[:300]
        fields = bulk / f"{rec['name']}.fields.json"
        if fields.exists():  # the data source's field list, so schema drift (a Workday release) shows too
            entry["fields"] = sorted(f.get("alias") for f in json.loads(fields.read_text()) if f.get("alias"))
        items.append(entry)
    m = {"schema": SCHEMA, "captured_at": iso(now_utc()), "window": template.get("window"),
         "frequency": template.get("frequency", "daily"),
         "read_only": bm.get("read_only"), "calls": bm.get("calls"), "items": items}
    (snap / "manifest.json").write_text(json.dumps(m, indent=1))
    return m


# ---------------------------------------------------------------- unseal / verify
def verify(snap: Path) -> dict:
    m = json.loads((snap / "manifest.json").read_text())
    if m.get("schema") != SCHEMA:
        raise SystemExit(f"{snap}: not a timeline snapshot")
    for it in m["items"]:
        if it.get("file"):
            data = blob(snap, it)
            if hashlib.sha256(data).hexdigest() != it["sha256"] or data.count(b"\n") != it["rows"]:
                raise SystemExit(f"{snap}: {it['file']} does not match its manifest")
    return m


def unseal(sealed: Path, key: Path, dest: Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        tar = Path(tmp) / "snap.tar"
        subprocess.run(["openssl", "cms", "-decrypt", "-binary", "-inform", "DER", "-in", str(sealed),
                        "-inkey", str(key), "-out", str(tar)], check=True)
        part = dest.with_name(dest.name + ".part")
        shutil.rmtree(part, ignore_errors=True)
        part.mkdir(parents=True)
        with tarfile.open(tar) as t:
            for mem in t.getmembers():  # flat archive of regular files only
                if not mem.isfile() or "/" in mem.name.strip("./") or mem.name.startswith(".."):
                    raise SystemExit(f"unexpected entry in sealed snapshot: {mem.name}")
                (part / Path(mem.name).name).write_bytes(t.extractfile(mem).read())
        m = verify(part)
        os.chmod(part, 0o700)
        part.rename(dest)
        return m


# ---------------------------------------------------------------- ingest (GitHub artifacts -> store)
def gh(*args, binary=False):
    r = subprocess.run(["gh", "api", *args], check=True, capture_output=True)
    return r.stdout if binary else json.loads(r.stdout or b"null")


def ingest(store: Path, key: Path, repo: str, keep: bool) -> list[str]:
    snaps = store / "daily" / "snapshots"
    snaps.mkdir(parents=True, exist_ok=True)
    have = {p.name.split("_run")[-1] for p in snaps.iterdir() if "_run" in p.name}
    got = []
    arts, page = [], 1
    while True:  # the API's name filter is exact, and each artifact carries its run id, so list and match the prefix
        batch = gh(f"repos/{repo}/actions/artifacts?per_page=100&page={page}")["artifacts"]
        arts += [a for a in batch if a["name"].startswith("tenant-snapshot-")]
        if len(batch) < 100:
            break
        page += 1
    for a in sorted(arts, key=lambda a: a["created_at"]):
        run = str(a["workflow_run"]["id"])
        if a["expired"] or run in have:
            continue
        if not trusted_run(gh(f"repos/{repo}/actions/runs/{run}"), repo):
            # the certificate is public, so anyone's workflow (a fork's pull request too) could upload a sealed file
            got.append(f"run {run}: skipped, not a tenant-daily run on main of {repo}")
            continue
        stamp = a["created_at"].replace("-", "").replace(":", "")[:13]  # 20261202T0517
        try:
            with tempfile.TemporaryDirectory() as tmp:
                z = Path(tmp) / "a.zip"
                z.write_bytes(gh(f"repos/{repo}/actions/artifacts/{a['id']}/zip", binary=True))
                zipfile.ZipFile(z).extract("snapshot.cms", tmp)
                m = unseal(Path(tmp) / "snapshot.cms", key, snaps / f"{stamp}_run{run}")
        except (Exception, SystemExit) as e:  # one bad artifact must not hold back the newer ones
            shutil.rmtree(snaps / f"{stamp}_run{run}.part", ignore_errors=True)
            got.append(f"{stamp}_run{run}: not ingested ({type(e).__name__}); artifact kept")
            continue
        got.append(f"{stamp}_run{run}: {sum(i['status'] == 'ok' for i in m['items'])}/{len(m['items'])} sources")
        if not keep:
            gh("-X", "DELETE", f"repos/{repo}/actions/artifacts/{a['id']}")
    return got


def trusted_run(r: dict, repo: str) -> bool:
    return (r.get("path") == ".github/workflows/tenant-daily.yml" and r.get("head_branch") == "main"
            and r.get("event") in ("schedule", "workflow_dispatch")
            and (r.get("head_repository") or {}).get("full_name") == repo and (r.get("repository") or {}).get("full_name") == repo)


# ---------------------------------------------------------------- diff
def blob(snap: Path, item: dict) -> bytes:
    """A source's rows as written by reduce, whether kept whole or as a delta against its week's base (TH-031)."""
    path = snap / item["file"]
    if path.exists():
        return gzip.open(path).read()
    if not item.get("delta"):
        raise FileNotFoundError(path)
    return _from_delta(snap, item)


def _from_delta(snap: Path, item: dict) -> bytes:
    d = item["delta"]
    base = snap.parent / d["base"]
    bm = json.loads((base / "manifest.json").read_text())
    base_lines = blob(base, next(i for i in bm["items"] if i["name"] == item["name"])).split(b"\n")
    with gzip.open(snap / d["file"], "rt", encoding="utf-8") as f:
        ops = json.load(f)
    out = b"\n".join(base_lines[x] if isinstance(x, int) else x.encode("utf-8") for x in ops)
    if hashlib.sha256(out).hexdigest() != item["sha256"]:
        raise SystemExit(f"{snap.name}: {item['name']} does not rebuild from its delta")
    return out


def load(snap: Path, item: dict) -> dict[str, dict]:
    if not item.get("file"):
        return {}
    return {_key(r): r for r in map(json.loads, filter(None, blob(snap, item).decode("utf-8").split("\n")))}


# ---------------------------------------------------------------- storage: weekly bases, deltas, retention (TH-031)
def _week(name: str) -> tuple:
    d = dt.datetime.strptime(name[:8], "%Y%m%d").date()
    return tuple(d.isocalendar()[:2])


def compact(store: Path, min_saving: float = 0.5) -> dict:
    """Store each source of a snapshot as a line delta against the same source in its ISO week's first daily snapshot
    (the base, kept whole) when that saves at least `min_saving` of the file. Readers go through blob()/load(), so
    nothing else changes. Returns {"sources": n compacted, "saved": bytes}."""
    snaps = snapshots(store)
    bases: dict = {}
    done = saved = 0
    for s in snaps:
        m = json.loads((s / "manifest.json").read_text())
        wk = _week(s.name)
        if wk not in bases and m.get("frequency", "daily") == "daily" and not any(it.get("delta") for it in m["items"]):
            bases[wk] = (s, m)
            continue
        base = bases.get(wk)
        if not base or base[0] == s:
            continue
        bitems = {it["name"]: it for it in base[1]["items"]}
        changed = False
        for it in m["items"]:
            b = bitems.get(it["name"])
            path = s / it["file"] if it.get("file") else None
            if (it.get("delta") or it.get("delta_checked") or not b or not b.get("file") or b.get("delta")
                    or not path or not path.exists()):
                continue
            it["delta_checked"] = True  # tried once: a source that did not save enough is not re-read every run
            changed = True
            mine = gzip.open(path).read()
            index = {}
            for i, line in enumerate(blob(base[0], b).split(b"\n")):
                index.setdefault(line, i)
            ops = [index.get(line, line.decode("utf-8")) for line in mine.split(b"\n")]
            raw = json.dumps(ops, separators=(",", ":")).encode()
            packed = gzip.compress(raw, mtime=0)
            if len(packed) > (1 - min_saving) * path.stat().st_size:
                continue
            dfile = it["file"] + ".delta.json.gz"
            (s / dfile).write_bytes(packed)
            it["delta"] = {"base": base[0].name, "file": dfile}
            try:
                ok = _from_delta(s, it) == mine  # from the delta alone: never drop a file that does not rebuild
            except SystemExit:
                ok = False
            if not ok:
                (s / dfile).unlink(); it.pop("delta")
                continue
            saved += path.stat().st_size - len(packed)
            path.unlink()
            done += 1
            changed = True
        if changed:
            (s / "manifest.json").write_text(json.dumps(m, indent=1))
    return {"sources": done, "saved": saved}


def retain(store: Path, today: dt.date | None = None, daily_days: int = 90, hourly_days: int = 14) -> list[str]:
    """Keep every daily snapshot for `daily_days`, then the first of each ISO week (a delta base); hourly snapshots
    for `hourly_days`. The change ledger is never pruned. Returns the snapshot names removed."""
    today = today or now_utc().date()
    gone = []
    kept_weeks = set()
    snaps = snapshots(store)
    manifests = {s.name: json.loads((s / "manifest.json").read_text()) for s in snaps}
    keep_base = {it["delta"]["base"] for m in manifests.values() for it in m["items"] if it.get("delta")}
    for s in snaps:
        m = manifests[s.name]
        day = dt.datetime.strptime(s.name[:8], "%Y%m%d").date()
        age = (today - day).days
        if s.name in keep_base:  # a snapshot another one is stored against is never removed before it
            if m.get("frequency", "daily") == "daily":
                kept_weeks.add(_week(s.name))
            continue
        if m.get("frequency", "daily") == "hourly":
            if age > hourly_days:
                shutil.rmtree(s); gone.append(s.name)
            continue
        wk = _week(s.name)
        first = wk not in kept_weeks
        kept_weeks.add(wk)
        if age > daily_days and not first:
            shutil.rmtree(s); gone.append(s.name)
    return gone


def label(row: dict, item: dict | None = None) -> str:
    if (item or {}).get("mode") == "hashed":  # people-like sources: the key only, never a descriptor
        return _key(row)
    for f, v in sorted(row.items()):
        if isinstance(v, dict) and v.get("descriptor") and not PII.search(f):
            return str(v["descriptor"])[:120]
    return _key(row)


def diff_items(old: dict, new: dict, item: dict, skip: set = frozenset(), seen: set = frozenset()) -> list[dict]:
    vol = [re.compile(p) for p in item.get("volatile", [])] + [GLOBAL_VOLATILE]
    out = []
    if item.get("mode") == "events":  # windows overlap (26 hours a day): an event already in any earlier ledger is not repeated
        return [{"op": "event", "key": k, "label": label(new[k], item), "row": new[k]}
                for k in sorted(new.keys() - old.keys() - seen)]
    for k in sorted(new.keys() - old.keys()):
        out.append({"op": "added", "key": k, "label": label(new[k], item)})
    for k in sorted(old.keys() - new.keys()):
        out.append({"op": "removed", "key": k, "label": label(old[k], item)})
    for k in sorted(old.keys() & new.keys()):
        a, b = old[k], new[k]
        fields = [f for f in sorted(a.keys() | b.keys()) if f not in skip and a.get(f) != b.get(f) and not any(p.search(f) for p in vol)]
        if fields:
            out.append({"op": "changed", "key": k, "label": label(b, item),
                        "fields": [{"field": f, "old": a.get(f), "new": b.get(f)} for f in fields]})
    return out


def snapshots(store: Path) -> list[Path]:
    d = store / "daily" / "snapshots"
    return sorted(p for p in d.iterdir() if p.is_dir() and not p.name.endswith(".part")) if d.exists() else []


def diff_store(store: Path) -> dict:
    snaps = snapshots(store)
    ledger = store / "daily" / "ledger"
    ledger.mkdir(parents=True, exist_ok=True)
    timeline = {"schema": SCHEMA, "built_at": iso(now_utc()), "snapshots": [], "pairs": []}
    prev_m = None
    last_ok: dict = {}  # source -> (snapshot, manifest item) of its newest successful capture so far
    seen: dict = {}  # events source -> keys already written as events by an earlier ledger (TH-030: no duplicates)
    for i, s in enumerate(snaps):
        m = json.loads((s / "manifest.json").read_text())
        timeline["snapshots"].append({"id": s.name, "captured_at": m["captured_at"], "window": m.get("window"),
                                      "frequency": m.get("frequency", "daily"),
                                      "sources": {it["name"]: {"status": it["status"], "rows": it.get("rows"),
                                                               "domain": it["domain"]} for it in m["items"]}})
        if i == 0:
            prev_m = m
            last_ok.update({it["name"]: (s, it) for it in m["items"] if it["status"] in ("ok", "partial")})
            continue
        prev = snaps[i - 1]
        lf = ledger / f"{s.name}.jsonl"
        if not lf.exists():
            pm = {it["name"]: it for it in prev_m["items"]}
            lines = []
            for it in m["items"]:
                p, base_snap = pm.get(it["name"]), prev
                if it["name"] in last_ok and (it.get("mode") == "events" or not p or p["status"] not in ("ok", "partial")):
                    # compare with the last good capture: events are append-only, so a failed day loses nothing; and a
                    # source that failed yesterday (a Workday outage) is compared with the day before, not skipped
                    base_snap, p = last_ok[it["name"]]
                base = {"from": base_snap.name, "to": s.name, "at": m["captured_at"], "source": it["name"], "domain": it["domain"]}
                if it["status"] == "partial":  # some account reads failed: flag the gap, and keep what was read
                    lines.append({**base, "op": "not_compared", "why": f"{it.get('parts_failed')} account reads failed in this snapshot"})
                    if it.get("mode") != "events":
                        continue
                if not p or p["status"] not in ("ok", "partial") or it["status"] not in ("ok", "partial"):  # never guess
                    lines.append({**base, "op": "not_compared", "why": "source missing or failed in one of the two snapshots"})
                    continue
                skip = (set(p.get("partial_fields", [])) | set(it.get("partial_fields", []))
                        | set(p.get("health_fields", [])) | set(it.get("health_fields", [])))
                for c in diff_items(load(base_snap, p), load(s, it), it, skip, seen.get(it["name"], set())):
                    lines.append({**base, **c})
                if p.get("fields") and it.get("fields") and p["fields"] != it["fields"]:
                    lines.append({**base, "op": "schema", "added_fields": sorted(set(it["fields"]) - set(p["fields"])),
                                  "removed_fields": sorted(set(p["fields"]) - set(it["fields"]))})
            tmp = lf.with_suffix(".part")
            tmp.write_text("".join(json.dumps(x, sort_keys=True, ensure_ascii=False) + "\n" for x in lines))
            tmp.rename(lf)
        counts: dict = {}
        top = []
        for x in map(json.loads, lf.read_text().splitlines()):
            if x["op"] == "event":
                seen.setdefault(x["source"], set()).add(x["key"])
            c = counts.setdefault(x["domain"], {}).setdefault(x["source"], {})
            c[x["op"]] = c.get(x["op"], 0) + 1
            if x["op"] in ("added", "removed", "changed", "schema") and len(top) < 200:
                top.append({k: x.get(k) for k in ("source", "domain", "op", "key", "label", "added_fields", "removed_fields")}
                           | ({"fields": [f["field"] for f in x["fields"]]} if x.get("fields") else {}))
        timeline["pairs"].append({"from": prev.name, "to": s.name, "at": m["captured_at"], "counts": counts, "changes": top,
                                  "frequency": m.get("frequency", "daily")})
        prev_m = m
        last_ok.update({it["name"]: (s, it) for it in m["items"] if it["status"] in ("ok", "partial")})
    (store / "daily" / "timeline.json").write_text(json.dumps(timeline, indent=1, ensure_ascii=False))
    return timeline


# ---------------------------------------------------------------- Tenant Atlas history (AI-040)
ATLAS_SCHEMA = "atlas-points/1"
_FIXED_FILTER = re.compile(r"^[A-Za-z0-9_ =]{1,120}$")


def atlas_points(snap: Path, template: dict, run: str | None = None) -> dict:
    """Counts only (rows and fields per source) from a reduced snapshot's manifest: no record, no value, no name.
    The Tenant Atlas keeps them as daily series (mcp/ATLAS.md). wql_source is given only for sources read by a fixed
    alias, so the Atlas can check a person's own access with one row before showing them a series."""
    m = json.loads((snap / "manifest.json").read_text())
    by_name = {it["name"]: it for it in template.get("items", [])}
    series, points = [], []
    for it in m["items"]:
        if it.get("status") not in ("ok", "partial") or not isinstance(it.get("rows"), int):
            continue  # a failed read is a gap, never a zero
        t = by_name.get(it["name"], {})
        flt = t.get("filter")
        # only a whole data source read by a fixed alias can be checked against a person's own row count: not a query,
        # not a windowed read (where) and not an events source, whose count is per window
        fixed = (bool(t.get("source")) and not t.get("query") and not t.get("where") and t.get("mode") != "events"
                 and (not flt or bool(_FIXED_FILTER.match(flt))))
        base = {"label": it["name"].replace("_", " ").capitalize(), "domain": it.get("domain", "other"),
                "wql_source": t.get("source") if fixed else None, "wql_filter": flt if fixed and flt else None}
        series.append({"metric": f"rows:{it['name']}", "unit": "rows", **base})
        points.append({"metric": f"rows:{it['name']}", "value": it["rows"]})
        if it.get("fields"):
            series.append({"metric": f"fields:{it['name']}", "unit": "fields", **base, "label": base["label"] + " (fields)",
                           "wql_source": None, "wql_filter": None})  # a field count is not a row count: owner role only
            points.append({"metric": f"fields:{it['name']}", "value": len(it["fields"])})
    if isinstance(m.get("calls"), int):
        series.append({"metric": "capture:api_calls", "unit": "calls", "label": "API calls used by the daily snapshot", "domain": "usage"})
        points.append({"metric": "capture:api_calls", "value": m["calls"]})
    at = m.get("captured_at") or iso(now_utc())
    return {"schema": ATLAS_SCHEMA, "run": run or ("snap_" + re.sub(r"[^0-9A-Za-z]", "", at)), "at": at, "series": series, "points": points}


ATLAS_AUDIENCE = "workday-data-map-atlas"


def oidc_token(audience: str, env=None, opener=None) -> str:
    """A GitHub Actions OIDC token for `audience`, held in memory only (the job needs id-token: write)."""
    import urllib.request
    env = os.environ if env is None else env
    url, bearer = env.get("ACTIONS_ID_TOKEN_REQUEST_URL"), env.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not url or not bearer:
        raise SystemExit("no GitHub OIDC token: the job needs permissions id-token: write")
    rq = urllib.request.Request(url + ("&" if "?" in url else "?") + "audience=" + audience,
                                headers={"Authorization": "bearer " + bearer, "Accept": "application/json"})
    try:
        return json.load((opener or urllib.request.urlopen)(rq, timeout=30))["value"]
    except Exception:  # noqa: BLE001 - the reason may hold the request URL
        raise SystemExit("GitHub OIDC token request failed") from None


def atlas_push(points: dict, url: str, key: str | None = None, oidc: str | None = None, opener=None) -> dict:
    import hmac, urllib.request
    body = json.dumps(points, separators=(",", ":")).encode()
    if oidc:   # CONN-002 step 3: the tenant-read job holds no secret, so it proves who it is with its OIDC token
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + oidc}
    else:
        t = str(int(now_utc().timestamp()))
        sig = hmac.new(key.encode(), t.encode() + b"." + body, hashlib.sha256).hexdigest()
        headers = {"Content-Type": "application/json", "X-Atlas-Signature": f"t={t},v1={sig}"}
    rq = urllib.request.Request(url, data=body, method="POST", headers=headers)
    if opener:
        return json.loads(opener(rq, timeout=30).read() or b"{}")
    with urllib.request.urlopen(rq, timeout=30) as r:
        return json.loads(r.read() or b"{}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare"); p.add_argument("template"); p.add_argument("out"); p.add_argument("--now")
    p.add_argument("--frequency", default="daily", choices=FREQUENCIES)
    p.add_argument("--connection"); p.add_argument("--pin")
    p = sub.add_parser("reduce"); p.add_argument("template"); p.add_argument("bulk"); p.add_argument("snap")
    p.add_argument("--more", nargs="*", default=[]); p.add_argument("--expanded")
    p = sub.add_parser("expand"); p.add_argument("request"); p.add_argument("bulk"); p.add_argument("out")
    p = sub.add_parser("unseal"); p.add_argument("sealed"); p.add_argument("key"); p.add_argument("dest")
    p = sub.add_parser("ingest"); p.add_argument("store"); p.add_argument("--key", required=True)
    p.add_argument("--repo", default=os.environ.get("REPO", "ppearson83-hash/workday-data-map")); p.add_argument("--keep", action="store_true")
    p = sub.add_parser("diff"); p.add_argument("store")
    p = sub.add_parser("store"); p.add_argument("store"); p.add_argument("--today")
    p = sub.add_parser("atlas-points"); p.add_argument("snap"); p.add_argument("template"); p.add_argument("out"); p.add_argument("--run")
    p = sub.add_parser("atlas-push"); p.add_argument("points"); p.add_argument("--url", required=True)
    p.add_argument("--oidc", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "prepare":
        now = dt.datetime.fromisoformat(a.now.replace("Z", "+00:00")) if a.now else now_utc()
        Path(a.out).write_text(json.dumps(prepare(json.loads(Path(a.template).read_text()), now, a.frequency,
                                                  broker_fields(a.connection, a.pin)), indent=1))
    elif a.cmd == "reduce":
        m = reduce(json.loads(Path(a.template).read_text()), Path(a.bulk), Path(a.snap), [Path(x) for x in a.more],
                   json.loads(Path(a.expanded).read_text()) if a.expanded and Path(a.expanded).exists() else None)
        for it in m["items"]:  # the Actions log is public: names and status only
            print(f"{it['name']}: {it['status']}")
    elif a.cmd == "expand":
        r = expand(json.loads(Path(a.request).read_text()), Path(a.bulk))
        Path(a.out).write_text(json.dumps(r, indent=1))  # no count printed: the log is public
    elif a.cmd == "unseal":
        m = unseal(Path(a.sealed), Path(a.key), Path(a.dest))
        print(f"{a.dest}: {sum(i['status'] == 'ok' for i in m['items'])}/{len(m['items'])} sources ok")
    elif a.cmd == "ingest":
        for line in ingest(Path(a.store), Path(a.key), a.repo, a.keep) or ["nothing new"]:
            print(line)
    elif a.cmd == "diff":
        t = diff_store(Path(a.store))
        print(f"{len(t['snapshots'])} snapshots, {len(t['pairs'])} compared pairs")
        import bp_versions, finance_drift  # TH-028, TH-029: read the ledger just written, in the same daily run
        pm = bp_versions.build(a.store)
        print(f"process maps: {len(pm['stale_maps'])} stale")
        fd = finance_drift.build(a.store, finance_drift.load_value_maps(a.store), finance_drift.load_bc_counts(a.store))
        print(f"finance drift: {sum(d['status'] == 'red' for d in fd['value_map_delta'])} value maps with unmapped ids")
    elif a.cmd == "store":  # TH-031: compact to weekly bases + deltas, then apply retention
        today = dt.date.fromisoformat(a.today) if a.today else None
        gone = retain(Path(a.store), today)
        c = compact(Path(a.store))
        print(f"removed {len(gone)} snapshots past retention; {c['sources']} sources stored as deltas, {c['saved'] // 1_000_000} MB saved")
    elif a.cmd == "atlas-points":
        pts = atlas_points(Path(a.snap), json.loads(Path(a.template).read_text()), a.run)
        Path(a.out).write_text(json.dumps(pts))
        print(f"{len(pts['points'])} points")  # the Actions log is public: how many, never the values
    elif a.cmd == "atlas-push" and a.oidc:
        r = atlas_push(json.loads(Path(a.points).read_text()), a.url, oidc=oidc_token(ATLAS_AUDIENCE))
        print(f"history: stored {r.get('stored')} points{' (already sent)' if r.get('duplicate') else ''}")
    elif a.cmd == "atlas-push":
        key = os.environ.get("ATLAS_INGEST_KEY", "")
        if len(key) < 32:
            print("ATLAS_INGEST_KEY is not set: history not sent")
            return
        r = atlas_push(json.loads(Path(a.points).read_text()), a.url, key)
        print(f"history: stored {r.get('stored')} points{' (already sent)' if r.get('duplicate') else ''}")


if __name__ == "__main__":
    main()
