"""Plan and apply one package (TB-004, TB-005). Stdlib only.

For each step of the package that is ready (method api):
  1. read the step's CSV through its template: clean rows and rejected rows with reasons
  2. read what the tenant holds for that object (every page of the Get_ operation)
  3. plan each row: create (key not in the tenant), update (some owned field differs), same (nothing to send), or
     blocked (would lose data the template does not own, or the write budget is spent)
  4. build each request and check it against Workday's own schema (schemas/<operation>.xsd); a request that fails is
     blocked, never sent
  5. apply only: send each create or update once (never retried), then read that record back and compare every owned
     field with the plan. A record that does not match is reported as a failed verification and the step stops.
Every write appends a hash-chained line to ledger.jsonl (no record values, only keys, hashes and outcomes).
A second run of the same file plans nothing but 'same' and writes nothing.

Request: {"command": "plan"|"apply", "tenant", "apply"?, "package", "steps"?: [...], "max_writes"?: 25,
          "allow_contact_replace"?: false}
"""
import datetime, hashlib, importlib, json, os
import xml.etree.ElementTree as ET
from . import template as T
from .client import fault, write_ops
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
    xsd = Validator(open(os.path.join(HERE, "schemas", f"{step['operation']}.xsd")).read())
    out = []
    for r in rows:
        v = r["values"]; key = v[tmpl["key"]]
        want = adapter.desired(v)
        have = existing.get(key)
        item = {"line": r["line"], "key": key, "warnings": []}
        for c in tmpl["columns"]:   # a reference value the tenant has never shown us may not exist there
            val = v.get(c["name"])
            if c.get("ref") and val and seen.get(c["ref"]) and val not in seen[c["ref"]]:
                item["warnings"].append(f"{c['label']} {val} is not used by any {tmpl['object']} in the tenant yet; Workday rejects it if it does not exist")
        if have is None:
            item["action"] = "create"
        else:
            d = diff(want, {k: have.get(k) for k in want})
            item["action"] = "update" if d else "same"
            if d:
                item["changes"] = d
            if d and have.get("_unowned_contact") and not opts.get("allow_contact_replace"):
                item["action"] = "blocked"
                item["reason"] = (f"Put_Location replaces Contact_Data, and this location also has {have['_unowned_contact']} "
                                  "that the template does not carry. Rerun with allow_contact_replace to accept losing them.")
        if item["action"] in ("create", "update"):
            body = adapter.build(v, add_only=item["action"] == "create")
            errs = xsd.validate(ET.fromstring(f'<x xmlns:wd="{WD}">{body}</x>')[0])
            if errs:
                item["action"], item["reason"] = "blocked", "request fails Workday's schema: " + "; ".join(errs[:5])
            item["request"] = body
            item["want"] = want
        out.append(item)
    return out


def run(client, req, out, apply=False):
    os.makedirs(out, exist_ok=True)
    pkg = package(req["package"])
    ops = write_ops()
    ledger = Ledger(os.path.join(out, "ledger.jsonl"))
    budget = int(req.get("max_writes", 25))
    report = {"command": "apply" if apply else "plan", "package": pkg["id"], "started": now(), "steps": []}
    ok = True
    for step in pkg["steps"]:
        if req.get("steps") and step["id"] not in req["steps"]:
            continue
        srep = {"step": step["id"], "method": step["method"], "status": step["status"]}
        report["steps"].append(srep)
        if step["method"] != "api" or step["status"] != "ready":
            srep["result"] = "skipped: not an api step that is ready"; continue
        if step["operation"] not in ops:
            srep["result"] = "refused: operation not on ops.json"; ok = False; continue
        tmpl = T.load(step["template"])
        adapter = importlib.import_module(f".objects.{tmpl['object']}", __package__)
        rows, rejects = T.read(tmpl, open(os.path.join(HERE, req.get("data", {}).get(step["id"], step["demo"]))).read())
        svc = step["operation"].split(".")[0]
        existing, seen = read_all(client, svc, adapter)
        items = plan_step(step, rows, existing, seen, adapter, tmpl, req)
        srep.update(rows=len(rows), rejected=rejects, tenant_records_before=len(existing))
        for it in items:
            if it["action"] in ("create", "update") and apply:
                if budget <= 0:
                    it["action"], it["reason"] = "blocked", "write budget for this run is spent (max_writes)"; continue
                budget -= 1
                rsha = hashlib.sha256(it["request"].encode()).hexdigest()
                ledger.add(event="sending", operation=step["operation"], key=it["key"], action=it["action"], request_sha256=rsha)
                status, body = client.soap(svc, it["request"])
                f = fault(body) if status != 200 else None
                wid = None
                if status == 200:
                    x = ET.fromstring(body).find(f".//{{{WD}}}ID")
                    wid = x.text if x is not None else None
                it["sent"] = {"status": status, "fault": f}
                ledger.add(event="sent" if status == 200 else "failed", operation=step["operation"], key=it["key"],
                           request_sha256=rsha, outcome=status, workday_ref=wid)
                if status != 200:
                    ok = False; continue
                back, _ = read_all(client, svc, adapter, ids=[it["key"]])   # read back every write
                got = back.get(it["key"]) or {}
                mism = diff(it["want"], {k: got.get(k) for k in it["want"]})
                it["verified"] = not mism
                if mism:
                    it["readback_mismatch"] = mism; ok = False
                ledger.add(event="verified" if not mism else "verify_failed", operation=step["operation"], key=it["key"],
                           fields_checked=len(it["want"]), mismatched=sorted(mism))
        srep["items"] = [{k: v for k, v in it.items() if k not in ("request",)} for it in items]
        srep["counts"] = {a: sum(1 for i in items if i["action"] == a) for a in ("create", "update", "same", "blocked")}
        if apply:
            srep["counts"]["verified"] = sum(1 for i in items if i.get("verified"))
        # requests go next to the plan so a person can read exactly what would be (or was) sent
        with open(os.path.join(out, f"{step['id']}.requests.xml"), "w") as fh:
            fh.write("\n".join(i["request"] for i in items if "request" in i))
        print(json.dumps({"step": step["id"], **srep["counts"], "rejected": len(rejects)}))
        if any(i["action"] == "blocked" for i in items):
            ok = False
    report["finished"], report["calls"], report["ok"] = now(), client.calls, ok
    json.dump(report, open(os.path.join(out, "report.json"), "w"), indent=1, default=sorted)
    return 0 if ok else 1
