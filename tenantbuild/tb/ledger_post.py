"""TB-014: append this run's ledger to the site's write ledger (SEC-025), from the tenant-build workflow on main only.

  python3 -m tb.ledger_post <request.json> <out dir>

Reads <out dir>/ledger.jsonl, which this job's own Run step wrote. Never a file handed over by the triggering run: stage 1
runs a branch's code, so anything it hands over could be a forged ledger. Posts the lines in chunks of 200 to the
Worker's POST /api/tb-ledger with this job's GitHub Actions OIDC token (audience tenant-atlas-tb-ledger; no secret).
The Worker maps each line to a write record and keeps only known fields; the run ledger holds keys, hashes and outcomes,
never a field value. The job log is public (SEC-003), so this prints the HTTP status and counts only, never a key or a
record. A failure never changes the run's result: it exits 0, prints a warning annotation and says "ledger not
recorded" in the run summary so a missing audit can be seen.
"""
import json, os, sys, urllib.error, urllib.request

URL = os.environ.get("TB_LEDGER_URL", "https://workday-data-map.wdmap.workers.dev/api/tb-ledger")
AUDIENCE = "tenant-atlas-tb-ledger"
CHUNK = 200
FIELDS = ("recorded_at", "event", "operation", "key", "action", "request_sha256", "outcome", "workday_ref", "rule",
          "mismatched", "hash")
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def tiers():
    return {o["operation"]: o.get("tier") for o in json.load(open(os.path.join(HERE, "ops.json")))["operations"]}


def lines(path):
    t = tiers()
    out = []
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            r = json.loads(raw)
            x = {k: r[k] for k in FIELDS if k in r}
            x["tier"] = t.get(r.get("operation"))
            out.append(x)
    return out


def oidc_token(opener=urllib.request.urlopen):
    url, tok = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"), os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not url or not tok:
        raise RuntimeError("no OIDC token (id-token: write missing)")
    rq = urllib.request.Request(f"{url}&audience={AUDIENCE}", headers={"Authorization": f"bearer {tok}"})
    with opener(rq, timeout=30) as r:
        return json.load(r)["value"]


def post(chunk, tenant, token, opener=urllib.request.urlopen):
    rq = urllib.request.Request(URL, method="POST", data=json.dumps({"tenant": tenant, "lines": chunk}).encode(),
                                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with opener(rq, timeout=60) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, {}


def summary(text):
    p = os.environ.get("GITHUB_STEP_SUMMARY")
    if p:
        with open(p, "a") as fh:
            fh.write(text + "\n")


def run(req_path, out_dir, opener=urllib.request.urlopen):
    try:
        return _run(req_path, out_dir, opener)
    except Exception as e:   # e.g. a ledger line cut short by a timeout: warn, never fail the run
        return _not_recorded(type(e).__name__)


def _not_recorded(why):
    print(f"::warning title=Tenant Build ledger::ledger not recorded ({why})")
    summary(f"**Write ledger: ledger not recorded** ({why}). This run's writes are only in its sealed result.")
    return 0


def _run(req_path, out_dir, opener):
    req = json.load(open(req_path))
    path = os.path.join(out_dir, "ledger.jsonl")
    if not (req.get("command") == "apply" and req.get("apply") is True and os.path.isfile(path)):
        print("ledger: nothing to record (not an apply, or no writes)"); return 0
    todo = lines(path)
    if not todo:
        print("ledger: nothing to record"); return 0
    appended = skipped = ignored = 0
    try:
        token = oidc_token(opener)
        for i in range(0, len(todo), CHUNK):
            status, body = post(todo[i:i + CHUNK], req.get("tenant"), token, opener)
            if status != 200:
                raise RuntimeError(f"HTTP {status}")
            appended += int(body.get("appended", 0)); skipped += int(body.get("skipped", 0))
            ignored += int(body.get("ignored", 0))
    except Exception as e:   # the status alone: an exception text could carry a URL or a body
        why = str(e) if str(e).startswith("HTTP ") else type(e).__name__
        done = f"; {appended} appended before it stopped" if appended else ""
        return _not_recorded(why + done)
    msg = f"{appended} appended, {skipped} already there"
    if ignored:   # lines the Worker would not take: the ledger is incomplete, so say so loudly
        print(f"::warning title=Tenant Build ledger::{ignored} ledger lines not recorded")
        msg += f", **{ignored} not recorded**"
    print(f"ledger: recorded ({msg.replace('**', '')})")
    summary(f"Write ledger: recorded ({msg}).")
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1], sys.argv[2]) if len(sys.argv) == 3 else 2)
