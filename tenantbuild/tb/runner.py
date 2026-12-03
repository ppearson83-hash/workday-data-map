"""Plan and apply one package (TB-004, TB-005). Stdlib only.

For each step of the package that is ready (method api):
  1. read the step's CSV through its template: clean rows and rejected rows with reasons
  2. read what the tenant holds for that object (every page of the Get_ operation)
  3. plan each row: create (key not in the tenant), update (some owned field differs), same (nothing to send), or
     blocked (would lose data the template does not own, or the write budget is spent)
  4. build each request and check it against Workday's own schema (fetched at run time, tb/schemas.py); a request that fails, or can't be checked, is
     blocked, never sent
  5. apply only: send each create or update once (never retried), then read that record back and compare every owned
     field with the plan. A record that does not match is reported as a failed verification and the step stops.
Every write appends a hash-chained line to ledger.jsonl (no record values, only keys, hashes and outcomes).
A second run of the same file plans nothing but 'same' and writes nothing.
An apply also reads every record of the package's objects before the first write and after the last (TB-010,
tb/beforeafter.py): capture_before.json, capture_after.json and before_after.json in the sealed output, and counts
per object under report.json's before_after. Its page reads count against max_reads; when they would pass it, or
with "before_after": false, the comparison is skipped and the apply runs as before.

Request: {"command": "plan"|"apply", "tenant", "apply"?, "package", "steps"?: [...], "max_writes"?: 25,
          "data"?: {step: demo/... | inputs/<name>.csv.cms}, "batch"?: {"size": 200, "number": 1},
          "allow_unowned_replace"?: false, "expect_loaded"?: false, "max_reads"?: 200, "before_after"?: true}
An eib step that is ready is only read, never written, under either command: see verify_eib_step.
"""
import datetime, hashlib, importlib, json, os
import xml.etree.ElementTree as ET
from . import beforeafter, template as T
from .client import auto_complete_allowed, fault, write_ops
from .schemas import SchemaUnavailable, load as schema_text
from .xsd import Validator

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WD = "urn:com.workday/bsvc"


def catalogue():
    return json.load(open(os.path.join(HERE, "packages", "catalogue.json")))


def package(pid):
    for p in catalogue()["packages"]:
        if p["id"] == pid:
            return p
    raise KeyError(f"no package {pid}")


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Ledger:
    """Append-only, hash-chained run ledger (SEC-025 shape, local to the run)."""

    def __init__(self, path):
        self.path, self.prev = path, "genesis"

    def add(self, **rec):
        rec = {"recorded_at": now(), **rec, "prev_hash": self.prev}
        rec["hash"] = hashlib.sha256((self.prev + "\n" + json.dumps(rec, sort_keys=True)).encode()).hexdigest()
        self.prev = rec["hash"]
        with open(self.path, "a") as f:
            f.write(json.dumps(rec, sort_keys=True) + "\n")


def read_all(client, svc, adapter, ids=None):
    recs, seen, page, pages = {}, {}, 1, 1
    while page <= pages:
        status, body = client.soap(svc, adapter.read_body(ids=ids, page=page))
        if status != 200:
            raise RuntimeError(f"read failed: {fault(body)}")
        r, pages, s = adapter.parse(body)
        recs.update(r)
        for k, v in s.items():
            seen.setdefault(k, set()).update(v)
        page += 1
    return recs, seen


def diff(want, have):
    return {k: {"from": have.get(k), "to": v} for k, v in want.items() if have.get(k) != v}


def plan_step(step, rows, existing, seen, adapter, tmpl, opts):
    svc, op = step["operation"].split(".")
    try:   # no schema, no write: a request that can't be checked is blocked, never sent (TB-012)
        xsd, no_schema = Validator(schema_text(step["operation"])), None
    except SchemaUnavailable as e:
        xsd, no_schema = None, str(e)
    out = []
    for r in rows:
        v = r["values"]; key = T.row_key(tmpl, v)
        want = adapter.desired(v)
        have = existing.get(key)
        item = {"line": r["line"], "key": key, "warnings": []}
        for c in tmpl["columns"]:   # a reference value the tenant has never shown us may not exist there
            vals = v.get(c["name"])
            for val in (vals if isinstance(vals, list) else [vals]):
                if c.get("ref") and val and seen.get(c["ref"]) and val not in seen[c["ref"]]:
                    item["warnings"].append(f"{c['label']} {val} is not used by any {tmpl['object']} in the tenant yet; "
                                            "Workday rejects it if it does not exist (fine when an earlier step of this run creates it)")
        if have is None:
            item["action"] = "create"
        else:
            ro = getattr(adapter, "READBACK_ONLY", ())   # checked on read-back, never a reason to write (TB-007)
            d = diff({k: x for k, x in want.items() if k not in ro}, {k: have.get(k) for k in want if k not in ro})
            for k in ro:
                if k in have and have[k] != want[k]:
                    item["warnings"].append(f"in the tenant {k} is {have[k]}, not {want[k]}; Tenant Build does not change it")
            item["action"] = "update" if d else "same"
            if d:
                item["changes"] = d
            why = d and getattr(adapter, "refuse_update", None) and adapter.refuse_update(key, have, want, opts)
            if why:   # an update the adapter never sends (TB-007: a reorganisation stays with people)
                item["action"], item["reason"] = "blocked", why
            if item["action"] == "update" and have.get("_unowned") and not opts.get("allow_unowned_replace"):
                item["action"] = "blocked"
                item["reason"] = (f"An update sends the whole record, and this {tmpl['object']} also holds {sorted(have['_unowned'])} "
                                  "that the template does not carry, so they would be cleared. Rerun with allow_unowned_replace "
                                  "to accept losing them.")
        if item["action"] in ("create", "update") and opts.get("_draft") and key not in (opts.get("confirm_drafts") or []):
            # a draft write opens a business process people must finish; until they do, a rerun can't see it and would
            # open a second one, so each draft is sent only when the request names it (after checking nothing is pending)
            item["action"] = "blocked"
            item["reason"] = ("this write opens a business process that waits on people (Auto_Complete false). Check "
                              "nothing is already in progress for this key in Workday, then rerun with its key in "
                              "confirm_drafts.")
        if item["action"] in ("create", "update"):
            body = adapter.build(v, add_only=item["action"] == "create")
            if opts.get("_auto_complete"):   # R-SETUP-002: demo tenant only, checked again by the client
                body = body.replace("<wd:Auto_Complete>false</wd:Auto_Complete>", "<wd:Auto_Complete>true</wd:Auto_Complete>", 1)
            errs = xsd.validate(ET.fromstring(f'<x xmlns:wd="{WD}">{body}</x>')[0]) if xsd else None
            if no_schema:
                item["action"], item["reason"] = "blocked", "Workday's schema is not available to check the request: " + no_schema
            elif errs:
                item["action"], item["reason"] = "blocked", "request fails Workday's schema: " + "; ".join(errs[:5])
            item["request"] = body
            item["want"] = want
        out.append(item)
    return out


def verify_eib_step(client, req, step, srep):
    """Read-back for an eib step (TB-008). Tenant Build never sends these writes: a person loads the EIB file, and this
    reads each row's record (one key per call, at most max_reads) and reports it as landed, differs or missing.
    Missing is the normal answer before the file is loaded, so it fails the run only with expect_loaded."""
    try:
        tmpl = T.load(step["template"])
        adapter = importlib.import_module(f".objects.{tmpl['object']}", __package__)
        rows, rejects = T.read(tmpl, read_data(req.get("data", {}).get(step["id"], step["demo"])))
    except Exception as e:
        srep["result"] = f"error: {type(e).__name__}: {e}"[:500]
        print(json.dumps({"step": step["id"], "result": "error"})); return False
    svc = step["operation"].split(".")[0] if not tmpl.get("read") else tmpl["read"].split(".")[0]
    limit = int(req.get("max_reads", 200))
    items = []
    for r in rows:
        key = T.row_key(tmpl, r["values"])
        item = {"line": r["line"], "key": key}
        if limit <= 0:
            item["result"] = "not_read"; items.append(item); continue
        limit -= 1
        try:   # a read that times out marks its row, not the whole run
            status, body = client.soap(svc, adapter.read_body(ids=[key], as_of=adapter.as_of(r["values"])))
        except Exception as e:
            item.update(result="read_error", error=f"{type(e).__name__}: {e}"[:300]); items.append(item); continue
        if status != 200:
            f = fault(body) or ""
            item["result"] = "missing" if "not a valid ID value" in f else "read_error"
            if item["result"] == "read_error":
                item["error"] = f[:300]
        else:
            got = adapter.parse(body)[0].get(key)
            want = adapter.desired(r["values"])
            mism = adapter.compare(want, got) if got else None
            item["result"] = "missing" if got is None else "differs" if mism else "landed"
            if mism:
                item["differences"] = mism
        items.append(item)
    srep.update(rows=len(rows), rejected=rejects, items=items,
                counts={k: sum(1 for i in items if i["result"] == k) for k in ("landed", "differs", "missing", "read_error", "not_read")})
    print(json.dumps({"step": step["id"], "result": "see the sealed report"} if sealed_input(req, step)
                     else {"step": step["id"], **srep["counts"], "rejected": len(rejects)}))
    bad = srep["counts"]["read_error"] or srep["counts"]["not_read"] or rejects
    if req.get("expect_loaded"):
        bad = bad or srep["counts"]["differs"] or srep["counts"]["missing"]
    return not bad


def rule_version(rule_id):
    """The version of an autonomy rule in security/autonomy/rules.csv, logged on each completion it allows."""
    import csv
    path = os.path.join(os.path.dirname(HERE), "security", "autonomy", "rules.csv")
    for r in csv.DictReader(open(path)):
        if r["rule_id"] == rule_id:
            return r["version"]
    raise KeyError(f"rule {rule_id} is not in rules.csv")


def batch(rows, spec):
    """TB-011: a large file loads over several runs. {"size": N, "number": k} keeps the k-th slice of N rows, taken
    after parents are ordered first, so a parent always lands in an earlier or the same batch. Without it, every row."""
    if not spec:
        return rows, None
    size, number = spec.get("size"), spec.get("number")
    if not (isinstance(size, int) and 1 <= size <= 1000 and isinstance(number, int) and number >= 1):
        raise ValueError("batch needs size 1 to 1000 and number 1 or more")
    of = max(1, -(-len(rows) // size))
    if number > of:
        raise ValueError(f"batch {number} is past the last batch ({of})")
    return rows[(number - 1) * size:number * size], {"size": size, "number": number, "of": of}


def sealed_input(req, step):
    return str(req.get("data", {}).get(step["id"], "")).endswith(".csv.cms")


def read_data(rel):
    """A step's rows: fictional demo/ files, a person's own local/ files, or a sealed customer file in inputs/
    (TB-011), opened in memory with TB_INPUT_KEY. See tb/inputs.py."""
    from . import inputs
    return inputs.read(rel, HERE)


def run(client, req, out, apply=False):
    os.makedirs(out, exist_ok=True)
    pkg = package(req["package"])
    ops = write_ops()
    ledger = Ledger(os.path.join(out, "ledger.jsonl"))
    budget = int(req.get("max_writes", 25))
    report = {"command": "apply" if apply else "plan", "package": pkg["id"], "started": now(), "steps": []}
    ok = False
    ba = {}   # TB-010: before and after captures, apply only; a failure is recorded, never changes ok or a write
    try:
        if apply:
            beforeafter.record(out, client, req, pkg, "before", ba)
        ok = _steps(client, req, out, apply, pkg, ops, ledger, budget, report)
    finally:   # report.json is written even when a step raises, so the sealed output says what happened
        if apply:
            doc = beforeafter.record(out, client, req, pkg, "after", ba, report) if "before" in ba else None
            report["before_after"] = ({"objects": {o: {k: (len(v) if isinstance(v, list) else v) for k, v in d.items()}
                                                   for o, d in doc["objects"].items()}, "clean": doc["clean"],
                                       "file": "before_after.json"} if doc else {"error": ba.get("error", "not captured")})
        report["finished"], report["calls"], report["ok"] = now(), client.calls, bool(ok) and "aborted" not in report
        json.dump(report, open(os.path.join(out, "report.json"), "w"), indent=1, default=sorted)
    return 0 if report["ok"] else 1


def _steps(client, req, out, apply, pkg, ops, ledger, budget, report):
    ok = True
    report["aborted"] = True
    for step in pkg["steps"]:
        if req.get("steps") and step["id"] not in req["steps"]:
            continue
        srep = {"step": step["id"], "method": step["method"], "status": step["status"]}
        report["steps"].append(srep)
        if step["method"] == "eib" and step["status"] == "ready":
            if not verify_eib_step(client, req, step, srep):
                ok = False
            continue
        if step["method"] != "api" or step["status"] != "ready":
            srep["result"] = "skipped: not an api step that is ready"; continue
        if step["operation"] not in ops:
            srep["result"] = "refused: operation not on ops.json"; ok = False; continue
        try:
            tmpl = T.load(step["template"])
            adapter = importlib.import_module(f".objects.{tmpl['object']}", __package__)
            rows, rejects = T.read(tmpl, read_data(req.get("data", {}).get(step["id"], step["demo"])))
            for col, val in (step.get("fixed") or {}).items():   # e.g. one organisation type per step
                bad = [r for r in rows if r["values"].get(col) != val]
                rows = [r for r in rows if r not in bad]
                rejects = sorted(rejects + [{"line": r["line"], "key": T.row_key(tmpl, r["values"]),
                                             "errors": [f"{col}: this step loads only {val}, not {r['values'].get(col)}"]} for r in bad],
                                 key=lambda x: x.get("line", 0))
            svc = step["operation"].split(".")[0]
            existing, seen = read_all(client, svc, adapter)
            if hasattr(adapter, "arrange"):   # parent first; a row whose parent can't exist is rejected with the reason
                rows, more = adapter.arrange(rows, existing, {r.get("key") for r in rejects})
                rejects = sorted(rejects + more, key=lambda x: x.get("line", 0))
            rows, srep["batch"] = batch(rows, req.get("batch"))
            auto = auto_complete_allowed(step["operation"], req.get("tenant"))
            draft = ops[step["operation"]].get("tier") == "draft_only" and not auto
            items = plan_step(step, rows, existing, seen, adapter, tmpl, {**req, "_auto_complete": auto, "_draft": draft})
            srep["auto_complete"] = auto
            rule = {"rule": ops[step["operation"]].get("rule"), "rule_version": rule_version(ops[step["operation"]].get("rule")),
                    "auto_complete": True} if auto else {}
        except Exception as e:   # recorded in the sealed report; the public log only gets the step and "error"
            srep["result"] = f"error: {type(e).__name__}: {e}"[:500]; ok = False
            print(json.dumps({"step": step["id"], "result": "error"})); continue
        srep.update(rows=len(rows), rejected=rejects, tenant_records_before=len(existing))
        if rejects:
            ok = False
        stopped = None
        for it in items:
            if it["action"] in ("create", "update") and apply:
                if stopped:
                    it["action"], it["reason"] = "not_sent", f"the step stopped after {stopped}"; continue
                if budget <= 0:
                    it["action"], it["reason"] = "blocked", "write budget for this run is spent (max_writes)"; continue
                budget -= 1
                rsha = hashlib.sha256(it["request"].encode()).hexdigest()
                ledger.add(event="sending", operation=step["operation"], key=it["key"], action=it["action"], request_sha256=rsha, **rule)
                try:
                    status, body = client.soap(svc, it["request"])
                except Exception as e:   # a timeout may or may not have written: stop, and let the next run re-read
                    status, body = "error", str(e).encode()
                f = (fault(body) if status != "error" else body.decode()[:300]) if status != 200 else None
                wid = None
                if status == 200:
                    x = ET.fromstring(body).find(f".//{{{WD}}}ID")
                    wid = x.text if x is not None else None
                it["sent"] = {"status": status, "fault": f}
                ledger.add(event="sent" if status == 200 else "failed", operation=step["operation"], key=it["key"],
                           request_sha256=rsha, outcome=status, workday_ref=wid, **rule)
                if status != 200:
                    ok = False; stopped = f"{it['key']} failed"; continue
                try:
                    back, _ = read_all(client, svc, adapter, ids=[it["key"]])   # read back every write
                except Exception as e:
                    back = {}; it["readback_error"] = f"{type(e).__name__}: {e}"[:300]
                got = back.get(it["key"])
                absent = "not a valid ID value" in it.get("readback_error", "") or "readback_error" not in it
                pending = got is None if it["action"] == "create" else bool(got) and bool(diff(it["want"], {k: got.get(k) for k in it["want"]}))
                if draft and absent and pending:
                    # a draft write opens a business process (Auto_Complete false): the change shows only once people
                    # finish its steps, so "not there yet" is the expected answer, not a failed write
                    it["awaiting_process"], it["workday_event"] = True, wid
                    ledger.add(event="awaiting_process", operation=step["operation"], key=it["key"], workday_ref=wid)
                    continue
                got = got or {}
                mism = diff(it["want"], {k: got.get(k) for k in it["want"]})
                it["verified"] = not mism
                if mism:
                    it["readback_mismatch"] = mism; ok = False; stopped = f"{it['key']} did not verify"
                ledger.add(event="verified" if not mism else "verify_failed", operation=step["operation"], key=it["key"], **rule,
                           fields_checked=len(it["want"]), mismatched=sorted(mism))
        srep["items"] = [{k: v for k, v in it.items() if k not in ("request",)} for it in items]
        srep["counts"] = {a: sum(1 for i in items if i["action"] == a) for a in ("create", "update", "same", "blocked", "not_sent")}
        if apply:
            srep["counts"]["verified"] = sum(1 for i in items if i.get("verified"))
            srep["counts"]["awaiting_process"] = sum(1 for i in items if i.get("awaiting_process"))
        # requests go next to the plan so a person can read exactly what would be (or was) sent
        with open(os.path.join(out, f"{step['id']}.requests.xml"), "w") as fh:
            fh.write("\n".join(i["request"] for i in items if "request" in i))
        if sealed_input(req, step):   # a customer's counts are tenant facts: the public log says only how it went
            print(json.dumps({"step": step["id"], "result": "ok" if not rejects and all(
                i["action"] != "blocked" for i in items) else "see the sealed report"}))
        else:
            print(json.dumps({"step": step["id"], **srep["counts"], "rejected": len(rejects)}))
        if any(i["action"] == "blocked" for i in items):
            ok = False
    del report["aborted"]
    return ok
