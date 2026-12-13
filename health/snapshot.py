#!/usr/bin/env python3
"""The scored Tenant Health snapshot of a capture store, with no tenant connection (TH-003). Stdlib only.

usage: python3 health/capture.py score <store> [--as-of D] [--no-network] [--run-id R] [--out-dir D]

Every catalogue check gets one result:
- a pack check (health/packs) runs from the store: recorded calls first, then bulk reads (capture.store_call);
- a NativeAudit check whose delivered report was exported to <store>/native_audits runs through the TH-002 importer
  (assessment/controls/native_audit.py). Where both exist, the audit itself wins over the pack's stand-in query and
  the other result is kept under `alternate`;
- any other check is `skipped` with the reason from <store>/capture_list.json. Nothing is guessed.

The score is the SCORE.md score over the whole catalogue, so a check that did not run lowers coverage, a severity-5
check that did not run caps the score, and under the minimum coverage the run is "Not scored". `score_runnable` is
the same snapshot scored the way the /health page does it: over the checks a pack or an exported audit could run.

Output (tenant data: private store only, never this repository; SEC-003):
  <out>/<run id>.json  {"snapshot": {run_id, extracted_at, as_of, scoring_version, catalogue_version, parameter_set,
                        packs, mode, results}, "score", "score_runnable", "moved", "trend"}: `snapshot` is a /health
                        history entry and the file has the keys of the page's "Download snapshot JSON".
  <out>/<run id>.md    the same in words: score or "Not scored", coverage, caps, every check, what was not tested.
A result holds statuses, counts, rates, hashed ids and file names. It never holds a row of the store.
"""
import glob, hashlib, json, os, re, secrets, sys

import capture

ROOT = capture.ROOT
RESULT_KEYS = {"status", "detail", "metric", "population", "failing", "evidence", "evidence_count", "evidence_sha256",
               "pack", "title", "sources",
               "rule_type", "threshold", "counts", "reports", "findings", "reason", "alternate", "query_hash"}
NATIVE_PACK = os.path.join(ROOT, "assessment", "controls", "native_audits.json")
NO_QUERY = "no runnable pack query"
NOT_IN_STORE = "not in the store: no recorded call and no bulk read answers this check's query"
SALT_ENV = "NATIVE_AUDIT_SALT"
PEOPLE_DOMAINS = ("hr_compliance", "payroll")  # findings that are lists of people become HR owner cases


def _native():
    sys.path.insert(0, os.path.join(ROOT, "assessment"))
    from controls import native_audit
    return native_audit


def catalogue_doc():
    with open(os.path.join(ROOT, "backlog", "health", "checks.json")) as f:
        return json.load(f)


def _salt(store):
    """The store's own key for the audit findings' hashes: the same store gives the same snapshot, and the hashes
    mean nothing outside it. Made on first use and kept in the private store. A caller that must not write to the
    store (a test, a read-only mount) passes `salt` to build() or sets NATIVE_AUDIT_SALT."""
    if os.environ.get(SALT_ENV):
        return os.environ[SALT_ENV]
    path = os.path.join(store, "native_audit_salt")
    try:
        with open(path) as f:
            return f.read().strip()
    except FileNotFoundError:
        salt = secrets.token_hex(16)
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(salt + "\n")
        return salt


def pack_query_hash(chk, as_of, settings=None):
    """One hash of every query a pack check sends (population, failing, join), with the run date filled in, and every rule field (fail_when, metric, thresholds, the join's on and how,
    max_rows, evidence_field): the same catalogue version and run date give the same hash, so two runs show they asked the same thing.
    Tenant settings are filled in first (TH-034), so two tenants' runs differ when their queries do; with a setting
    missing the check is not run and its template is hashed."""
    try:
        chk = capture.runner.fill_tenant(chk, settings) if capture.runner.tenant_keys(chk) else chk
    except KeyError:
        pass
    qs = [chk[k] for k in ("population", "failing") if k in chk] + ([chk["join"]["query"]] if "join" in chk else [])
    rule = {k: v for k, v in chk.items() if k not in ("id", "title", "notes", "population", "failing", "join")}
    if "join" in chk:  # how the two answers are joined (on, how, prefix, ...), its query is in queries
        rule["join"] = {k: v for k, v in chk["join"].items() if k != "query"}
    body = {"queries": [[q["tool"], capture.runner.render(q["args"], as_of)] for q in qs], "rule": rule}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]


def run_packs(store, as_of):
    """{check id: runner result + pack, title, sources} for every pack check, and the packs' header rows."""
    results, meta = {}, []
    settings = capture.tenant_settings(store)
    for pk in capture.packs():
        meta.append({"pack": pk["pack"], "title": pk.get("title") or pk["pack"], "checks": len(pk["checks"])})
        for chk in pk["checks"]:
            if chk["id"] in results:  # a repeated id keeps its first pack, as the page does
                continue
            used = []
            r = capture.runner.run_check(chk, capture.store_call(store, used=used), as_of, settings)
            if r["status"] == "error" and r.get("detail") == "NotRecorded":
                # nothing in the store answers the query: not tested for want of a source, never an invented result
                r = dict(r, status="skipped", detail=NOT_IN_STORE)
            files = {}
            for u in used:  # one line per store file, however many pages or queries read it
                f = files.setdefault(u["file"], {"file": u["file"], "captured_at": u["captured_at"], "rows": 0})
                f["rows"] += u["rows"]
            results[chk["id"]] = dict({k: v for k, v in r.items() if k != "id"}, pack=pk["pack"],
                                      title=chk.get("title") or chk["id"], sources=list(files.values()),
                                      query_hash=pack_query_hash(chk, as_of, settings))
    return results, meta


def run_native(store, salt=None):
    """{check id: stored NativeAudit record + pack, sources} for the checks with at least one exported report."""
    d = os.path.join(store, "native_audits")
    if not os.path.isdir(d):
        return {}, None
    na = _native()
    with open(NATIVE_PACK) as f:
        pack = json.load(f)
    files = {}
    for p in sorted(glob.glob(os.path.join(d, "*"))):
        stem, ext = os.path.splitext(os.path.basename(p))
        if ext in (".csv", ".json"):
            files.setdefault(stem[len("tenant_"):] if stem.startswith("tenant_") else stem, os.path.basename(p))
    out = {}
    entries = {e["id"]: e for e in pack["checks"]}
    for r in na.run_pack(pack, export_dir=d, salt=salt or _salt(store))["results"]:
        if not any(rep["source"] for rep in r["reports"]):
            continue  # none of its reports is in the store: not run, the capture list says why
        rec = na.stored(r)  # allow-listed keys and value shapes only: no report text
        used = [{"file": "native_audits/" + files[x["file"]], "captured_at": None, "rows": rep["rows"]}
                for x, rep in zip(entries[r["id"]]["reports"], r["reports"]) if rep["source"] and x["file"] in files]
        out[r["id"]] = dict({k: v for k, v in rec.items() if k != "id"}, pack=pack["pack"], title=r["title"], sources=used)
    return out, {"pack": pack["pack"], "title": pack.get("title") or pack["pack"], "checks": len(out)}


def reasons(store):
    """{check id: why it has no result}, from the capture list in the store (capture/capture_list.py)."""
    try:
        with open(os.path.join(store, "capture_list.json")) as f:
            rows = json.load(f)["checks"]
    except (FileNotFoundError, KeyError, json.JSONDecodeError):
        return {}
    usable, out = capture.bulk_sources(store), {}
    for c in rows:
        raw = [r["name"] for r in c.get("raw_sources", [])]
        if c.get("status") == "captured" and raw:
            good = [n for n in raw if n in usable]
            out[c["id"]] = (f"raw data captured ({', '.join(good)}) but no pack query evaluates it yet" if good else
                            f"raw read of {', '.join(raw)} holds no rows it could select: the source needs a prompt or filter")
        elif c.get("status") != "captured":
            out[c["id"]] = f"{c.get('status')}: {c.get('reason')}"
    return out


def _point(snap, sc):
    """One trend point, as /health/score returns it."""
    return {"run_id": snap["run_id"], "extracted_at": snap["extracted_at"], "score": sc["score"], "uncapped": sc["uncapped"],
            "cap": sc["cap"], "coverage": sc["coverage"], "band": sc["band"],
            "pillars": {k: v["score"] for k, v in sc["pillars"].items()}, "restated": False}


def build(store, as_of=capture.DEFAULT_AS_OF, run_id=None, salt=None):
    """The snapshot document. Deterministic for a given store: no clock reads. `salt` keys the audit findings'
    hashes; without it the store's own key is used (and made on first use)."""
    import score as scoring
    cat = catalogue_doc()
    packed, packs = run_packs(store, as_of)
    native, native_meta = run_native(store, salt)
    why = reasons(store)
    results = {}
    for c in cat["checks"]:
        cid = c["id"]
        p, n = packed.get(cid), native.get(cid)
        if p and n:  # the delivered audit wins over a pack's stand-in query when it gives a status
            first, second = (n, p) if n["status"] in ("green", "amber", "red") or p["status"] in ("error", "skipped") else (p, n)
            results[cid] = dict(first, alternate={k: second.get(k) for k in ("pack", "status", "metric", "detail") if second.get(k) is not None})
        elif p or n:
            results[cid] = p or n
        else:
            results[cid] = {"status": "skipped", "detail": why.get(cid, NO_QUERY)}
    for cid, r in results.items():
        extra = set(r) - RESULT_KEYS
        if extra:
            raise ValueError(f"{cid}: result may not hold {sorted(extra)}")
    times = sorted(s["captured_at"] for r in results.values() for s in r.get("sources", []) if s.get("captured_at"))
    cfg_version = scoring.load_config()["scoring_version"]
    snap = {"run_id": run_id or f"offline-{as_of}", "extracted_at": times[-1] if times else None, "as_of": as_of,
            "scoring_version": cfg_version, "catalogue_version": cat["catalogue_version"], "parameter_set": None,
            "packs": packs + ([native_meta] if native_meta else []), "mode": "offline", "results": results}
    full = scoring.score(cat, snap)
    ran = set(packed) | set(native)
    scoped = scoring.score({"catalogue_version": cat["catalogue_version"], "checks": [c for c in cat["checks"] if c["id"] in ran]}, snap)
    top = scoring.load_config()["caps"]["severity"]
    scoped["catalogue_reach"] = {"runnable": len(ran), "total": len(cat["checks"]),
                                 "top_severity_not_runnable": [c["id"] for c in cat["checks"] if c["severity"] == top and c["id"] not in ran]}
    return {"snapshot": snap, "score": full, "score_runnable": scoped, "moved": None, "trend": [_point(snap, full)]}


def _pct(x):
    return "n/a" if x is None else f"{round(100 * x)}%"


def _num(x):
    return "" if x is None else str(x)


def _people_line(results):
    import people_compliance
    return people_compliance.assessed(results)


def markdown(doc):
    """The private summary. Catalogue titles, statuses and counts only."""
    snap, s, sr = doc["snapshot"], doc["score"], doc["score_runnable"]
    cat = {c["id"]: c for c in catalogue_doc()["checks"]}
    res = snap["results"]
    n = {st: sum(1 for r in res.values() if r["status"] == st) for st in ("green", "amber", "red", "error", "skipped")}
    head = "Not scored" if s["score"] is None else f"{s['score']} ({s['band']})"
    out = [f"# Tenant Health snapshot {snap['run_id']}", "",
           "Private: tenant data. Keep it in the private store; never commit or publish it (SEC-003).", "",
           f"As of {snap['as_of']}, from captures taken up to {snap['extracted_at']}, replayed with no tenant connection. "
           f"Catalogue {snap['catalogue_version']}, scoring {snap['scoring_version']}.", "",
           "## Score", "",
           f"- **Whole catalogue ({len(res)} checks): {head}**, coverage {_pct(s['coverage'])}"
           + (f", uncapped {s['uncapped']}, cap {s['cap']}" if s["score"] is not None else "")
           + (". Under the minimum coverage a run is not scored (SCORE.md)." if s["score"] is None else "."),
           f"- Checks that could run ({sr['catalogue_reach']['runnable']} of {sr['catalogue_reach']['total']}, the /health page's scope): "
           + ("Not scored" if sr["score"] is None else f"{sr['score']} ({sr['band']})") + f", coverage {_pct(sr['coverage'])}"
           + (f", uncapped {sr['uncapped']}" if sr["uncapped"] is not None else "") + (f", cap {sr['cap']}" if sr["cap"] else "") + ".",
           f"- Results: {n['green']} green, {n['amber']} amber, {n['red']} red, {n['error']} error, {n['skipped']} skipped.",
           f"- Severity-5 checks red (cap the score): {', '.join(s['capped_by']) or 'none'}.",
           f"- Severity-5 checks not tested (cap the score): {', '.join(s['not_tested_cap_by']) or 'none'}.",
           f"- Costing the most points: {', '.join(s['reason_codes']) or 'none'}.",
           f"- {s['not_run']['line']}",
           f"- {_people_line(res).capitalize()} (TH-019: right to work, work authorisation, data subject requests, retention, contract end dates).", "",
           s["disclaimer"], "",
           "## Pillars", "", "| Pillar | Score (whole catalogue) | Coverage | Score (could run) | Coverage |", "|---|---|---|---|---|"]
    for p, v in s["pillars"].items():
        w = sr["pillars"].get(p, {})
        out.append(f"| {p} | {_num(v.get('score')) or 'not scored'} | {_pct(v.get('coverage'))} | {_num(w.get('score')) or 'not scored'} | {_pct(w.get('coverage'))} |")
    out += ["", "## Frameworks", "", "| Framework | Checks | Tested | Passed | Amber | Failed | Not tested |", "|---|---|---|---|---|---|---|"]
    out += [f"| {f['framework']} | {f['checks']} | {f['tested']} | {f['passed']} | {f['amber']} | {f['failed']} | {f['not_tested']} |" for f in s["frameworks"]]
    out += ["", "## Checks that ran", "", "| Check | Sev | Status | Metric | Failing | Population | From |", "|---|---|---|---|---|---|---|"]
    for cid, r in res.items():
        if r["status"] == "skipped":
            continue
        src = ", ".join(sorted({x["file"].split("/")[0] for x in r.get("sources", [])})) or "-"
        if r.get("rule_type") == "NativeAudit":
            c = r.get("counts")
            metric = "unreadable" if c is None else f"{c['Critical']} Critical, {c['Warning']} Warning, {c['Information']} Information"
        else:
            metric = _num(r.get("metric"))
        alt = f" (also {r['alternate']['pack']}: {r['alternate']['status']})" if r.get("alternate") else ""
        status = r["status"] + (f" ({r['detail']})" if r.get("detail") else "")
        out.append(f"| {cid} {cat[cid]['title']} | {cat[cid]['severity']} | {status}{alt} | {metric} | {_num(r.get('failing'))} | {_num(r.get('population'))} | {r['pack']}: {src} |")
    out += ["", "## Not tested", "", "| Check | Sev | Caps | Why |", "|---|---|---|---|"]
    out += [f"| {x['check']} {cat[x['check']]['title']} | {x['severity']} | {'yes' if x['caps'] else ''} | {x['reason']} |" for x in s["not_tested"]]
    return "\n".join(out) + "\n"


def in_a_repository(path):
    """True when the folder, or any folder above it, holds a `.git` (a checkout, a worktree or a submodule)."""
    d = os.path.realpath(path)
    while True:
        if os.path.lexists(os.path.join(d, ".git")):
            return True
        up = os.path.dirname(d)
        if up == d:
            return False
        d = up


def write(doc, out_dir, today=None):
    """Write <run id>.json and <run id>.md. Refuses a folder inside this or any other repository: a snapshot is
    tenant data and must not be one `git add` away from a commit."""
    out = os.path.abspath(out_dir)
    if os.path.commonpath([os.path.realpath(out), os.path.realpath(ROOT)]) == os.path.realpath(ROOT) or in_a_repository(out):
        raise ValueError("a snapshot is tenant data: write it to the private store, not into a repository")
    run_id = doc["snapshot"]["run_id"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}", run_id):
        raise ValueError("run id must be letters, digits, dot, dash or underscore")
    os.makedirs(out, exist_ok=True)
    # TH-017: id lists go to the restricted level of the store this folder belongs to; the file keeps count + hash
    import evidence
    people = {c["id"] for c in catalogue_doc()["checks"] if c["domain"] in PEOPLE_DOMAINS}
    store = os.path.dirname(out) if os.path.basename(out) == "snapshots" else out
    evidence.restrict(doc, store, today=today, people_checks=people)  # retention counts from the write day
    paths = {"json": os.path.join(out, run_id + ".json"), "md": os.path.join(out, run_id + ".md")}
    with open(paths["json"], "w") as f:
        f.write(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    with open(paths["md"], "w") as f:
        f.write(markdown(doc))
    return paths
