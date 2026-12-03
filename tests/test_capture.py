"""TH-018: record/replay store, read-only proof, offline replay, and that captures can never be published."""
import json, os, socket, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "health"))
import capture  # noqa: E402

AS_OF = "2026-12-01"


def env(rows, total=None, cursor=None):
    return {"total": len(rows) if total is None else total, "returned": len(rows), "next_cursor": cursor,
            "rows": [{"id": str(i), "untrusted_record": r} for i, r in enumerate(rows)]}


def invent_settings(store):
    """Invented values for every {{tenant:<key>}} the packs use (TH-034): a real store has the tenant's own."""
    keys = {k for pk in capture.packs() for c in pk["checks"] for k in capture.runner.tenant_keys(c)}
    os.makedirs(store, exist_ok=True)
    with open(os.path.join(store, capture.SETTINGS_FILE), "w") as f:
        json.dump({"settings": {k: "inv-" + k.replace("_", "-") for k in sorted(keys)}}, f)


def fill(store):
    """Answer every planned call with a synthetic row set until the plan is empty (pagination converges)."""
    for _ in range(5):
        todo = capture.plan(store, AS_OF)
        if not todo:
            return
        for m in todo:
            # a count call (limit 1) may say 3; a row read gives its whole row set, or a join would refuse it (JoinTruncated)
            capture.put(store, m["tool"], m["args"], env([{"workdayID": "w1", "validTo": "2026-12-20"}], total=3 if m["args"].get("limit") == 1 else None),
                        captured_at="2026-12-01T00:00:00Z")
    raise AssertionError("plan did not converge")


def test_key_is_stable_and_args_sensitive():
    a = capture.key("tenant_wql_query", {"query": "SELECT a FROM b", "limit": 1})
    assert a == capture.key("tenant_wql_query", {"limit": 1, "query": "SELECT a FROM b"})
    assert a != capture.key("tenant_wql_query", {"query": "SELECT a FROM b", "limit": 2})


def test_put_refuses_writes_and_short_copies(tmp_path):
    for tool, args in [("tenant_soap_call", {}), ("tenant_rest_write", {}),
                       ("tenant_soap_get", {"service": "Staffing", "operation": "Put_Location"}),
                       ("tenant_wql_query", {"query": "DELETE FROM x"})]:
        try:
            capture.put(str(tmp_path), tool, args, env([]))
            raise AssertionError(f"{tool} accepted")
        except ValueError:
            pass
    bad = env([{"a": 1}]); bad["returned"] = 2
    try:
        capture.put(str(tmp_path), "tenant_wql_query", {"query": "SELECT a FROM b"}, bad)
        raise AssertionError("short copy accepted")
    except ValueError:
        pass


def test_replay_covers_all_checks_offline_and_is_deterministic(tmp_path):
    store = str(tmp_path)
    invent_settings(store)
    fill(store)
    assert capture.verify(store)["violations"] == []
    out = []
    for _ in range(2):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "health", "capture.py"), "replay", store,
                            "--as-of", AS_OF, "--no-network"], capture_output=True, text=True, check=True)
        out.append(r.stdout)
    assert out[0] == out[1]
    snap = json.loads(out[0])
    ids = {c["id"] for c in capture.catalogue()}
    assert set(snap["results"]) == ids and len(ids) == 144
    ran = [v for v in snap["results"].values() if "pack" in v]
    assert ran and all(v["status"] in ("green", "amber", "red") for v in ran), [v for v in ran if v["status"] == "error"]
    assert snap["score"]["coverage"] is not None


def test_missing_call_is_error_not_guess(tmp_path):
    invent_settings(str(tmp_path))
    snap = capture.replay(str(tmp_path), AS_OF)
    ran = [v for v in snap["results"].values() if "pack" in v]
    assert ran and all(v["status"] == "error" for v in ran)


def test_no_network_flag_blocks_sockets():
    code = ("import sys; sys.path.insert(0, %r); import capture; capture._no_network(); import socket\n"
            "try:\n socket.create_connection(('example.com', 443))\nexcept OSError: print('blocked')") % os.path.join(ROOT, "health")
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "blocked"


def test_captures_are_outside_the_publish_allow_list():
    pub = json.load(open(os.path.join(ROOT, "pipeline", "publish.json")))
    text = json.dumps(pub)
    for forbidden in ("capture", "tenant-captures", "calls/", "bulk/"):
        assert forbidden not in text.replace("health/capture", ""), forbidden
    assert "health/capture.py" not in text
    gi = open(os.path.join(ROOT, ".gitignore")).read()
    assert "tenant-captures/" in gi
