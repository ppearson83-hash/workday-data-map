"""TB-014: the poster sends only known fields from this run's ledger, prints status and counts only, and never fails
the run. No network: a fake opener stands in for GitHub's token endpoint and the Worker."""
import io, json, os, sys
import urllib.error

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from tb import ledger_post as P   # noqa: E402


class Resp(io.BytesIO):
    def __init__(self, obj, status=200):
        super().__init__(json.dumps(obj).encode()); self.status = status
    def __enter__(self): return self
    def __exit__(self, *a): return False


def setup(tmp_path, monkeypatch, n=3, req=None):
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", "https://token.example/x?a=1")
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "rt")
    summary = tmp_path / "summary.md"; monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    out = tmp_path / "out"; out.mkdir()
    with open(out / "ledger.jsonl", "w") as fh:
        for i in range(n):
            fh.write(json.dumps({"event": "sent", "operation": "Human_Resources.Put_Location", "key": f"TB_L{i}", "outcome": 200,
                                 "hash": f"{i:064x}", "prev_hash": "x", "secret_value": "Jane Example"}) + "\n")
    r = tmp_path / "req.json"
    r.write_text(json.dumps(req or {"command": "apply", "apply": True, "tenant": "7caff83d6888", "package": "foundation"}))
    return str(r), str(out), summary


def opener_for(calls, status=200):
    def opener(rq, timeout=0):
        calls.append(rq)
        if "token.example" in rq.full_url:
            assert rq.full_url.endswith("&audience=tenant-atlas-tb-ledger")
            return Resp({"value": "oidc"})
        if status != 200:
            raise urllib.error.HTTPError(rq.full_url, status, "x", {}, io.BytesIO(b'{"error":"tenant_mismatch"}'))
        body = json.loads(rq.data)
        return Resp({"ok": True, "appended": len(body["lines"]), "skipped": 0})
    return opener


def test_posts_known_fields_in_chunks_with_tier(tmp_path, monkeypatch, capsys):
    req, out, summary = setup(tmp_path, monkeypatch, n=450)
    calls = []
    assert P.run(req, out, opener_for(calls)) == 0
    posts = [json.loads(c.data) for c in calls if "token.example" not in c.full_url]
    assert [len(p["lines"]) for p in posts] == [200, 200, 50]
    assert all(p["tenant"] == "7caff83d6888" for p in posts)
    line = posts[0]["lines"][0]
    assert set(line) <= set(P.FIELDS) | {"tier"} and line["tier"] == "rule_completed" and "secret_value" not in line
    assert calls[1].headers["Authorization"] == "Bearer oidc"
    printed = capsys.readouterr().out
    assert printed.strip() == "ledger: recorded (450 appended, 0 already there)" and "TB_L" not in printed
    assert "recorded" in summary.read_text()


def test_a_failed_post_warns_and_never_fails_the_run(tmp_path, monkeypatch, capsys):
    req, out, summary = setup(tmp_path, monkeypatch)
    assert P.run(req, out, opener_for([], status=409)) == 0
    printed = capsys.readouterr().out
    assert "::warning title=Tenant Build ledger::ledger not recorded (HTTP 409)" in printed
    assert "tenant_mismatch" not in printed and "TB_L" not in printed
    assert "ledger not recorded" in summary.read_text()


def test_no_token_permission_is_reported_not_raised(tmp_path, monkeypatch, capsys):
    req, out, summary = setup(tmp_path, monkeypatch)
    monkeypatch.delenv("ACTIONS_ID_TOKEN_REQUEST_URL")
    assert P.run(req, out, opener_for([])) == 0
    assert "ledger not recorded (RuntimeError)" in capsys.readouterr().out


def test_plans_and_empty_runs_post_nothing(tmp_path, monkeypatch, capsys):
    calls = []
    req, out, _ = setup(tmp_path, monkeypatch, req={"command": "plan", "tenant": "7caff83d6888", "package": "foundation"})
    assert P.run(req, out, opener_for(calls)) == 0 and calls == []
    (tmp_path / "b").mkdir()
    req, out2, _ = setup(tmp_path / "b", monkeypatch, n=0)
    assert P.run(req, out2, opener_for(calls)) == 0 and calls == []


def test_a_cut_short_ledger_warns_and_never_fails(tmp_path, monkeypatch, capsys):
    req, out, summary = setup(tmp_path, monkeypatch)
    with open(os.path.join(out, "ledger.jsonl"), "a") as fh:
        fh.write('{"event": "sen')
    assert P.run(req, out, opener_for([])) == 0
    assert "ledger not recorded (JSONDecodeError)" in capsys.readouterr().out and "ledger not recorded" in summary.read_text()


def test_lines_the_worker_ignores_are_reported(tmp_path, monkeypatch, capsys):
    req, out, summary = setup(tmp_path, monkeypatch)
    def opener(rq, timeout=0):
        if "token.example" in rq.full_url:
            return Resp({"value": "oidc"})
        return Resp({"ok": True, "appended": 2, "skipped": 0, "ignored": 1})
    assert P.run(req, out, opener) == 0
    printed = capsys.readouterr().out
    assert "::warning title=Tenant Build ledger::1 ledger lines not recorded" in printed and "1 not recorded" in summary.read_text()
