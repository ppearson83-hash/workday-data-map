#!/usr/bin/env python3
"""Run the health packs against a tenant through the one tenant access layer (TH-020). Stdlib only.

Every tenant call goes through `tenant_access/access.py`: the shared read-only rules, then security's pull gate (SEC-020),
which pins the one named tenant, checks every request and signs the pull record. Each answer is kept in the private
capture store as a recorded call (`capture.py put`), so the scored snapshot and the area findings are built from the
store by the same replay as every other run, and the run can be scored again offline.

    export WDPULL_CLIENT_ID=... WDPULL_CLIENT_SECRET=... WDPULL_REFRESH_TOKEN=...   # or WDPULL_ACCESS_TOKEN
    export WDPULL_RECORD_KEY=...                                                    # the customer's record key
    python3 health/live.py run run.json granted.csv <store> --log <log file> [--as-of D] [--run-id R]

run.json is the pull gate's run file (security/pull_gate/RUNBOOK.md) with health packs in `packs` (`health:<pack>`,
SEC-033). A check whose reads the plan does not cover is not read: it is `skipped` in the snapshot, never red. The
signed pull record goes to <store>/pull_records/<run id>.json.
"""
import argparse, contextlib, datetime, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
import capture  # noqa: E402
import extract  # noqa: E402
import snapshot  # noqa: E402
from tenant_access import access  # noqa: E402


def recording(store, reader, captured_at):
    """A runner `call` that reads through the access layer and keeps each answer in the store. A read the plan or the
    rules refuse is not recorded, so the replay marks its check skipped ("not in the store")."""
    import pull_gate as gatemod
    refused = []

    def call(tool, args):
        try:
            ans = reader(tool, args)
        except (access.Refused, gatemod.PullRefused) as e:
            refused.append({"tool": tool, "reason": str(e)[:300]})
            raise capture.NotRecorded(f"{tool}: refused by the access layer") from None
        env = {"rows": [{"untrusted_record": r} for r in ans["rows"]], "total": ans["total"],
               "returned": len(ans["rows"]), "next_cursor": ans["next_cursor"]}
        capture.put(store, tool, args, env, purpose="health-live", captured_at=captured_at)
        return ans
    return call, refused


@contextlib.contextmanager
def store_settings(store):
    """For the run, the pull plan (security/pull_gate/pull_plan.py load_health) reads the same tenant settings as the
    runner: <store>/tenant_settings.json, unless HEALTH_TENANT_SETTINGS_FILE already names a file."""
    path, before = os.path.join(store, capture.SETTINGS_FILE), os.environ.get("HEALTH_TENANT_SETTINGS_FILE")
    if before or not os.path.isfile(path):
        yield
        return
    os.environ["HEALTH_TENANT_SETTINGS_FILE"] = path
    try:
        yield
    finally:
        os.environ.pop("HEALTH_TENANT_SETTINGS_FILE", None)


def run(config, credential, granted, transport, record_key, store, log_path, as_of, run_id=None, covers_for=None, now=None, today=None):
    """Read every pack check through one gated pull, then score the store. Returns (record, snapshot paths, refused)."""
    extract._guard(store)
    os.makedirs(store, exist_ok=True)
    now = now or (lambda: datetime.datetime.now(datetime.timezone.utc))
    at = now().strftime("%Y-%m-%dT%H:%M:%SZ")
    with store_settings(store), open(log_path, "a", encoding="utf-8") as lf:
        os.chmod(log_path, 0o600)

        def log(line):
            lf.write(line + "\n")
            lf.flush()
        g, reader = access.open_reader(config, credential, granted, transport, record_key, [store, log_path],
                                       as_of=at if as_of >= at[:10] else f"{as_of}T23:59:59Z",  # SOAP reads as of the run date
                                       covers_for=covers_for, today=today, now=now, log=log)
        call, refused = recording(store, reader, at)
        try:
            settings = capture.tenant_settings(store)
            with g:
                for pk in capture.packs():
                    for chk in pk["checks"]:
                        capture.runner.run_check(chk, call, as_of, settings)  # errors stay in the check; the store is what counts
        finally:
            if g.record:
                d = os.path.join(store, "pull_records")
                os.makedirs(d, exist_ok=True)
                p = os.path.join(d, f"{g.record['run_id']}.json")
                with open(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                    json.dump(g.record, f, indent=1, sort_keys=True)
    paths = snapshot.write(snapshot.build(store, as_of, run_id or g.config["run_id"]), os.path.join(store, "snapshots"))
    import areas
    areas.run_store(store)
    return g.record, paths, refused


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("config"); p.add_argument("granted"); p.add_argument("store")
    p.add_argument("--log", required=True); p.add_argument("--as-of"); p.add_argument("--run-id")
    a = ap.parse_args(argv)
    import connector
    import pull_gate as gatemod
    key = os.environ.get("WDPULL_RECORD_KEY")
    if not key:
        raise SystemExit("WDPULL_RECORD_KEY is required: the customer's key that signs the pull record")
    as_of = a.as_of or datetime.date.today().isoformat()
    record, paths, refused = run(a.config, gatemod.Credential.from_env(), a.granted, connector.HttpTransport(), key,
                                 a.store, a.log, as_of, a.run_id)
    print(json.dumps({"record": record["status"], "objects": len(record["objects"]), "refused": len(refused), **paths}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
