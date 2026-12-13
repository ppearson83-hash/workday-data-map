"""TH-024: daily tenant snapshot, sealing, change ledger and timeline. Synthetic data only."""
import datetime as dt, gzip, json, os, re, subprocess, sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "timeline"))
import tl_synthetic as synthetic  # noqa: E402
import tl  # noqa: E402

DAILY = json.loads((ROOT / "timeline/requests/daily.json").read_text())
WF = (ROOT / ".github/workflows/tenant-daily.yml").read_text()


def test_prepare_fills_the_window():
    r = tl.prepare(DAILY, dt.datetime(2026, 12, 2, 5, 17, tzinfo=dt.timezone.utc))
    assert r["window"] == {"since": "2026-12-01T03:17:00Z", "until": "2026-12-02T05:17:00Z"}
    text = json.dumps(r["items"])
    assert "{since" not in text and "{until}" not in text
    assert '2026-12-01T03:17:00Z' in next(i["query"] for i in r["items"] if i["name"] == "sign_ons")


def test_every_daily_source_is_classified():
    names = [i["name"] for i in DAILY["items"]]
    assert len(names) == len(set(names))
    for i in DAILY["items"]:
        assert i["mode"] in ("full", "hashed", "events"), i["name"]
        assert i["domain"] and i["feeds"], i["name"]
        assert ("source" in i) != ("query" in i), i["name"]
    people = [i for i in DAILY["items"] if i["domain"] == "people"]
    assert people and all(i["mode"] == "hashed" for i in people)


def test_minimise_hashes_personal_fields_and_drops_unkept():
    row = {"workdayID": "w1", "legalName": "A Person", "email_Primary": "a@b.c", "location": "Site", "salary": 1}
    full = tl.minimise(row, {"mode": "full"})
    assert full["legalName"].startswith("h:") and full["email_Primary"].startswith("h:") and full["salary"].startswith("h:")
    assert full["location"] == "Site"
    org = tl.minimise({"workdayID": "cc1", "allEmployees": [{"descriptor": "Ima Invented", "id": "x"}],
                       "allActiveAndTerminatedWorkers_IncludingSubordinateOrganizations": [{"descriptor": "Ima Invented"}]}, {"mode": "full"})
    assert "Ima" not in json.dumps(org)  # people listed on an organisation row are hashed too
    hashed = tl.minimise(row, {"mode": "hashed", "keep": ["(?i)location"]})
    assert set(hashed) == {"workdayID", "location", "_row"}
    assert tl.minimise({**row, "legalName": "B"}, {"mode": "hashed"})["_row"] != hashed["_row"]


def test_reduce_merges_column_chunks(tmp_path):
    bulk = tmp_path / "raw"; bulk.mkdir()
    parts = []
    for n, rows in enumerate([[{"workdayID": "a", "x": 1}, {"workdayID": "b", "x": 2}], [{"workdayID": "a", "y": 3}]]):
        blob = "".join(json.dumps(r) + "\n" for r in rows).encode()
        with gzip.open(bulk / f"s.{n}.jsonl.gz", "wb") as g:
            g.write(blob)
        parts.append({"file": f"s.{n}.jsonl.gz", "row_count": len(rows)})
    (bulk / "manifest.json").write_text(json.dumps({"items": [{"name": "s", "status": "ok", "parts": parts},
                                                              {"name": "bad", "status": "error", "error": "HTTP 500"}]}))
    m = tl.reduce({"items": [{"name": "s", "domain": "security", "mode": "full"}]}, bulk, tmp_path / "snap")
    assert m["items"][0]["rows"] == 2 and m["items"][1]["status"] == "error"
    assert tl.load(tmp_path / "snap", m["items"][0])["a"] == {"workdayID": "a", "x": 1, "y": 3}
    tl.verify(tmp_path / "snap")


def test_ledger_and_timeline(tmp_path):
    t = synthetic.build(tmp_path, days=7)
    assert len(t["snapshots"]) == 7 and len(t["pairs"]) == 6
    lines = [json.loads(l) for f in sorted((tmp_path / "daily/ledger").iterdir()) for l in f.read_text().splitlines()]
    pol = [l for l in lines if l["source"] == "domain_security_policies"]
    assert [(l["op"], l["key"], l["fields"][0]["field"]) for l in pol] == [("changed", "dp2", "view_OnlySecurityGroups")]
    assert any(l["op"] == "added" and l["source"] == "all_security_groups" for l in lines)
    assert any(l["op"] == "schema" and l["added_fields"] == ["newReleaseField"] for l in lines)
    assert not any(l["source"] == "agent_registrations" and l["op"] == "changed" for l in lines)  # volatile field only
    events = [l for l in lines if l["op"] == "event"]
    assert events and len({l["key"] for l in events}) == len(events)
    people = [l for l in lines if l["source"] == "all_active_employees"]
    assert all(l["label"] == l["key"] for l in people)
    assert "Person" not in json.dumps(lines)  # names never reach the ledger
    # idempotent: a second diff rewrites nothing
    before = {f.name: f.stat().st_mtime_ns for f in (tmp_path / "daily/ledger").iterdir()}
    tl.diff_store(tmp_path)
    assert before == {f.name: f.stat().st_mtime_ns for f in (tmp_path / "daily/ledger").iterdir()}


def test_failed_source_is_not_compared(tmp_path):
    synthetic.build(tmp_path, days=2)
    last = tl.snapshots(tmp_path)[-1]
    m = json.loads((last / "manifest.json").read_text())
    m["items"][0].update(status="error"); m["items"][0].pop("file")
    (last / "manifest.json").write_text(json.dumps(m))
    for f in (tmp_path / "daily/ledger").iterdir():
        f.unlink()
    t = tl.diff_store(tmp_path)
    assert t["pairs"][0]["counts"]["security"]["all_security_groups"] == {"not_compared": 1}


@pytest.mark.skipif(subprocess.run(["which", "openssl"], capture_output=True).returncode, reason="needs openssl")
def test_seal_and_unseal_round_trip(tmp_path):
    key, cert = tmp_path / "k.pem", tmp_path / "c.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert,
                    "-days", "1", "-subj", "/CN=test"], check=True, capture_output=True)
    synthetic.build(tmp_path / "store", days=1)
    src = tl.snapshots(tmp_path / "store")[0]
    snap = tmp_path / "snap"
    subprocess.run(["cp", "-r", src, snap], check=True)
    out = tmp_path / "s.cms"
    subprocess.run([ROOT / "timeline/seal.sh", snap, out], check=True, env={**os.environ, "SEAL_CERT": str(cert)}, capture_output=True)
    assert not snap.exists() and b"Example" not in out.read_bytes()
    m = tl.unseal(out, key, tmp_path / "back")
    assert m == json.loads((src / "manifest.json").read_text())


def _seal(tmp_path, cert, name, files):
    d = tmp_path / name
    d.mkdir()
    for f, data in files.items():
        (d / f).write_bytes(data)
    out = tmp_path / f"{name}.cms"
    r = subprocess.run([ROOT / "timeline/seal.sh", d, out], check=True, env={**os.environ, "SEAL_CERT": str(cert)},
                       capture_output=True, text=True)
    return out, r.stdout


def test_sealed_size_shows_only_a_band(tmp_path):
    """SEC-045: results of different sizes in one band seal to the same size, and the log names the band only."""
    key, cert = tmp_path / "k.pem", tmp_path / "c.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert,
                    "-days", "1", "-subj", "/CN=test"], check=True, capture_output=True)
    small, log_small = _seal(tmp_path, cert, "small", {"a.json": b"{}"})
    rows = os.urandom(40_000)
    big, log_big = _seal(tmp_path, cert, "big", {"a.json": b"{}", "rows.jsonl": rows})
    assert small.stat().st_size == big.stat().st_size
    assert log_small.strip() == log_big.strip() == "sealed, size band 64 KiB"
    assert not re.search(r"\d{4,}", log_big)
    # The next band up, and the padding is gone after unsealing.
    bigger, log = _seal(tmp_path, cert, "bigger", {"rows.jsonl": os.urandom(70_000)})
    assert "256 KiB" in log and bigger.stat().st_size > small.stat().st_size
    tar = tmp_path / "x.tar"
    subprocess.run(["openssl", "cms", "-decrypt", "-binary", "-inform", "DER", "-in", big, "-inkey", key, "-out", tar],
                   check=True, capture_output=True)
    assert tar.stat().st_size == 65536
    dest = tmp_path / "back"
    dest.mkdir()
    subprocess.run(["tar", "-C", dest, "-xf", tar], check=True, capture_output=True)
    assert sorted(p.name for p in dest.iterdir()) == ["a.json", "rows.jsonl"]
    assert (dest / "rows.jsonl").read_bytes() == rows


def test_committed_recipient_is_a_certificate_only():
    pem = (ROOT / "timeline/recipient.pem").read_text()
    assert "BEGIN CERTIFICATE" in pem and "PRIVATE KEY" not in pem


def test_workflows_never_upload_plain_tenant_data():
    assert re.search(r"(?m)^on:\n  schedule:\n(    - cron: .+\n)+  workflow_dispatch:\n", WF)
    assert "pull_request" not in WF and "refs/heads/main" in WF
    for wf in (WF, (ROOT / ".github/workflows/capture.yml").read_text()):
        uploads = re.findall(r"upload-artifact@[0-9a-f]{40}.*?\n(?:.*\n)*?\s+path: (\S+)", wf)
        assert uploads and all(p.endswith(".cms") for p in uploads), uploads
    assert "> /dev/null" in WF  # bulk.py output stays out of the public log


def test_hashed_rows_ignore_volatile_fields():
    item = {"mode": "hashed", "volatile": ["(?i)lastsignon"]}
    a = tl.minimise({"workdayID": "u1", "user": "x", "lastSignOn": "2026-12-01"}, item)
    b = tl.minimise({"workdayID": "u1", "user": "x", "lastSignOn": "2026-12-02"}, item)
    assert a["_row"] == b["_row"]


def test_partial_fields_are_not_compared(tmp_path):
    synthetic.build(tmp_path, days=2)
    last = tl.snapshots(tmp_path)[-1]
    m = json.loads((last / "manifest.json").read_text())
    it = next(i for i in m["items"] if i["name"] == "all_security_groups")
    it["partial_fields"] = ["members"]
    (last / "manifest.json").write_text(json.dumps(m))
    for f in (tmp_path / "daily/ledger").iterdir():
        f.unlink()
    t = tl.diff_store(tmp_path)
    assert "all_security_groups" not in t["pairs"][0]["counts"].get("security", {})


def test_events_after_a_failed_day_are_kept(tmp_path):
    synthetic.build(tmp_path, days=3)
    mid = tl.snapshots(tmp_path)[1]
    m = json.loads((mid / "manifest.json").read_text())
    it = next(i for i in m["items"] if i["name"] == "sign_ons")
    it.update(status="error"); it.pop("file")
    (mid / "manifest.json").write_text(json.dumps(m))
    for f in (tmp_path / "daily/ledger").iterdir():
        f.unlink()
    tl.diff_store(tmp_path)
    last = tl.snapshots(tmp_path)[-1]
    rows = [json.loads(l) for l in (tmp_path / f"daily/ledger/{last.name}.jsonl").read_text().splitlines()]
    ev = [r for r in rows if r["source"] == "sign_ons"]
    assert ev and all(r["op"] == "event" and r["from"] == tl.snapshots(tmp_path)[0].name for r in ev)


def test_ingest_takes_only_main_tenant_daily_runs(tmp_path, monkeypatch):
    repo = "o/r"
    arts = [{"id": 1, "name": "tenant-snapshot-11", "expired": False, "created_at": "2026-12-02T05:20:00Z", "workflow_run": {"id": 11}},
            {"id": 2, "name": "tenant-snapshot-22", "expired": False, "created_at": "2026-12-02T06:00:00Z", "workflow_run": {"id": 22}},
            {"id": 3, "name": "other", "expired": False, "created_at": "2026-12-02T06:00:00Z", "workflow_run": {"id": 33}}]
    good = {"path": ".github/workflows/tenant-daily.yml", "head_branch": "main", "event": "schedule",
            "head_repository": {"full_name": repo}, "repository": {"full_name": repo}}
    runs = {"11": good, "22": {**good, "event": "pull_request", "head_repository": {"full_name": "fork/r"}}}
    calls = []

    def fake_gh(*args, binary=False):
        calls.append(args)
        path = args[-1]
        if "artifacts?" in path:
            return {"artifacts": arts}
        if "/runs/" in path:
            return runs[path.rsplit("/", 1)[1]]
        if path.endswith("/zip"):
            raise RuntimeError("download")  # stop before unsealing; the point is which runs get this far
        return None
    monkeypatch.setattr(tl, "gh", fake_gh)
    out = tl.ingest(tmp_path, tmp_path / "k.pem", repo, keep=False)
    assert any("_run11: not ingested" in o for o in out)
    assert any("run 22: skipped" in o for o in out)
    assert not any("33" in str(c) for c in calls)
    assert not any(c[:2] == ("-X", "DELETE") for c in calls)  # nothing is deleted unless it was ingested


def test_per_account_sources_expand_and_fold(tmp_path):
    req = tl.prepare(DAILY, dt.datetime(2026, 12, 2, 5, 17, tzinfo=dt.timezone.utc))
    assert {i["name"] for i in req["deferred"]} == {"user_activity", "audit_trail"}
    assert not any(i.get("per_account") for i in req["items"])
    raw = tmp_path / "raw"
    a1, a2 = "a" * 32, "b" * 32
    synthetic.write_bulk({"sign_ons": [{"systemAccount1": {"id": a1}}, {"systemAccount1": {"id": a2}}, {"systemAccount1": {"id": a1}},
                                       {"systemAccount1": {"id": "not-an-id"}}]}, raw)
    r2 = tl.expand(req, raw)
    assert len(r2["items"]) == 4 and all("{account_id}" not in i["query"] for i in r2["items"])
    assert any(a2 in i["query"] for i in r2["items"] if i["name"].startswith("user_activity@"))
    raw2 = tmp_path / "raw2"
    synthetic.write_bulk({"user_activity@0": [{"workdayID": "e1", "task": "x"}], "user_activity@1": [{"workdayID": "e2", "task": "y"}]}, raw2)
    m2 = json.loads((raw2 / "manifest.json").read_text())
    m2["items"].append({"name": "audit_trail@0", "status": "error", "error": "HTTP 500"})
    (raw2 / "manifest.json").write_text(json.dumps(m2))
    m = tl.reduce(req, raw, tmp_path / "snap", [raw2])
    ua = next(i for i in m["items"] if i["name"] == "user_activity")
    assert ua["status"] == "ok" and ua["rows"] == 2 and ua["mode"] == "events" and ua["parts_failed"] == 0
    assert next(i for i in m["items"] if i["name"] == "audit_trail")["status"] == "error"
    assert not any("@" in i["name"] for i in m["items"])


def test_partial_and_missing_per_account_sources_are_flagged(tmp_path):
    req = tl.prepare(DAILY, dt.datetime(2026, 12, 2, 5, 17, tzinfo=dt.timezone.utc))
    raw, raw2 = tmp_path / "raw", tmp_path / "raw2"
    synthetic.write_bulk({"sign_ons": [{"systemAccount1": {"id": "a" * 32}}, {"systemAccount1": {"id": 5}}]}, raw)
    r2 = tl.expand(req, raw)
    assert [i["name"] for i in r2["items"]] == ["user_activity@0", "audit_trail@0"] and r2["accounts_truncated"] == 0
    synthetic.write_bulk({"user_activity@0": [{"workdayID": "e1"}], "user_activity@1": []}, raw2)
    m2 = json.loads((raw2 / "manifest.json").read_text())
    m2["items"][1].update(status="skipped"); m2["items"][1].pop("parts")
    (raw2 / "manifest.json").write_text(json.dumps(m2))
    m = tl.reduce(req, raw, tmp_path / "snap", [raw2], {"accounts_truncated": 3})
    by = {i["name"]: i for i in m["items"]}
    assert by["user_activity"]["status"] == "partial" and by["user_activity"]["parts_failed"] == 1
    assert by["user_activity"]["accounts_truncated"] == 3
    assert by["audit_trail"]["status"] == "error" and "not expanded" in by["audit_trail"]["error"]
    tl.verify(tmp_path / "snap")


def test_monthly_sources_run_only_on_their_days():
    early = tl.prepare(DAILY, dt.datetime(2026, 12, 2, 5, 17, tzinfo=dt.timezone.utc))
    mid = tl.prepare(DAILY, dt.datetime(2026, 12, 15, 5, 17, tzinfo=dt.timezone.utc))
    um = [i for i in early["items"] if i["name"] == "usage_metrics"]
    assert um and um[0]["filter"] == 'metricDate = "2026-11-30"'
    assert not any(i["name"] == "usage_metrics" for i in mid["items"])
    raas = next(i for i in mid["items"] if i["name"] == "wql_raas_usage")
    assert raas["filter"] == 'startDate = "2026-12-14", endDate = "2026-12-15"'


def test_hash_fields_ignore_date_relative_fields():
    item = {"mode": "hashed", "hash_fields": ["(?i)^(location|jobProfile)$"]}
    a = tl.minimise({"workdayID": "w", "location": "A", "jobProfile": "P", "age": 40, "daysSinceHire": 100}, item)
    b = tl.minimise({"workdayID": "w", "location": "A", "jobProfile": "P", "age": 41, "daysSinceHire": 101}, item)
    c = tl.minimise({"workdayID": "w", "location": "B", "jobProfile": "P", "age": 41, "daysSinceHire": 101}, item)
    assert a["_row"] == b["_row"] != c["_row"]


# ---------------------------------------------------------------- Tenant Atlas history points (AI-040)
def _atlas_snap(tmp_path):
    snap = tmp_path / "snap"; snap.mkdir()
    items = [
        {"name": "all_security_groups", "status": "ok", "domain": "security", "rows": 984, "fields": ["a", "b"]},
        {"name": "suppliers", "status": "partial", "domain": "finance_setup", "rows": 12},
        {"name": "sign_ons", "status": "ok", "domain": "activity", "rows": 56},
        {"name": "usage_metrics", "status": "error", "domain": "usage", "error": "boom"},
    ]
    (snap / "manifest.json").write_text(json.dumps({"schema": tl.SCHEMA, "captured_at": "2026-12-02T05:40:00Z", "calls": 41, "items": items}))
    return snap


def test_atlas_points_are_counts_only_and_skip_failed_reads(tmp_path):
    p = tl.atlas_points(_atlas_snap(tmp_path), DAILY, "run123")
    assert p["schema"] == "atlas-points/1" and p["run"] == "run123" and p["at"] == "2026-12-02T05:40:00Z"
    vals = {x["metric"]: x["value"] for x in p["points"]}
    assert vals == {"rows:all_security_groups": 984, "fields:all_security_groups": 2, "rows:suppliers": 12, "rows:sign_ons": 56, "capture:api_calls": 41}
    s = {x["metric"]: x for x in p["series"]}
    assert s["rows:all_security_groups"]["wql_source"] == "allSecurityGroups"
    assert s["rows:suppliers"]["wql_source"] == "suppliers1" and s["rows:suppliers"]["wql_filter"] == "dataSourceFilter = defaultFilter"
    assert s["rows:sign_ons"]["wql_source"] is None, "a query source has no single alias to check access against"
    assert s["fields:all_security_groups"]["wql_source"] is None, "a field count is not a row count"
    assert not any("usage_metrics" in m for m in vals), "a failed read is a gap, never a zero"


def test_atlas_points_are_accepted_by_the_worker_check_and_signature(tmp_path):
    import shutil
    if not shutil.which("node"):
        pytest.skip("node not installed")
    pts = tmp_path / "p.json"
    pts.write_text(json.dumps(tl.atlas_points(_atlas_snap(tmp_path), DAILY, "run1")))
    js = ("import { checkPayload } from './mcp/atlas.js'; import { readFileSync } from 'node:fs';"
          "const p = checkPayload(JSON.parse(readFileSync(process.argv[1], 'utf8'))); console.log(p.points.length);")
    out = subprocess.run(["node", "--input-type=module", "-e", js, str(pts)], cwd=ROOT, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "5"


def test_atlas_push_waits_for_the_key_and_the_workflow_never_prints_values(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ATLAS_INGEST_KEY", raising=False)
    pts = tmp_path / "p.json"; pts.write_text("{}")
    tl.main(["atlas-push", str(pts), "--url", "https://example.invalid/atlas/ingest"])
    assert "not set" in capsys.readouterr().out
    step = WF[WF.index("Tenant Atlas history"):]
    step = step[:step.index("- uses:")] if "- uses:" in step else step
    assert "ATLAS_INGEST_KEY: ${{ secrets.ATLAS_INGEST_KEY }}" in step
    assert "atlas-points" in step and "atlas-push" in step and "cat " not in step and "echo $" not in step


# ---------------------------------------------------------------- TH-026: health score per snapshot
import health_fields  # noqa: E402

PACKS = [{"pack": "t", "checks": [
    {"id": "A", "query": "SELECT workdayID FROM allActiveEmployees WHERE onLeave = true AND firstDayOfLeave < \"{{as_of-30d}}\""},
    {"id": "B", "query": "SELECT workdayID FROM allActiveEmployees WHERE primaryHomeAddress is empty"},
    {"id": "C", "query": "SELECT workdayID FROM allActiveEmployees WHERE workAddress_Country = \"{{tenant:country.us}}\""}]}]


def test_pack_fields_name_the_fields_and_the_compared_ones():
    fw = [{"pack": "u", "checks": [{"id": "D", "query": "SELECT workdayID, bankFlag FROM suppliers", "fail_when": {"field": "bankFlag", "op": "eq", "value": True}}]}]
    assert health_fields.pack_fields(fw)["suppliers"]["compared"] == {"bankFlag"}
    d = health_fields.pack_fields(PACKS)["allActiveEmployees"]
    assert d["fields"] == {"workdayID", "onLeave", "firstDayOfLeave", "primaryHomeAddress", "workAddress_Country"}
    assert d["compared"] == {"onLeave", "firstDayOfLeave", "workAddress_Country"}
    assert health_fields.pack_fields()  # the real packs parse


def test_health_fields_are_kept_hashed_when_personal_and_never_diffed(tmp_path):
    item = {"mode": "hashed", "keep": ["(?i)location"]}
    row = {"workdayID": "w1", "onLeave": True, "primaryHomeAddress": "1 Street", "emergencyContacts": "", "x": 1}
    out = tl.minimise(row, item, frozenset({"onLeave", "primaryHomeAddress", "emergencyContacts"}), frozenset({"onLeave"}))
    assert out["onLeave"] is True and out["primaryHomeAddress"].startswith("h:") and out["emergencyContacts"] == ""
    # only a compared, non-personal health field keeps its value; an empty-tested one is a hash
    assert tl.minimise({"workdayID": "w1", "x": "Contact"}, item, frozenset({"x"}))["x"].startswith("h:")
    # outside the health fields nothing changed: an empty personal value is still hashed, so old diffs stay quiet
    assert tl.minimise({"workdayID": "w1", "email": ""}, {"mode": "full"})["email"].startswith("h:")
    assert "x" not in out and out["_row"] == tl.minimise(row, item)["_row"]  # the hash does not move
    old, new = {"w1": dict(out)}, {"w1": dict(out, onLeave=False)}
    assert tl.diff_items(old, new, item, skip={"onLeave"}) == []


def test_snapshot_fields_a_pack_may_read():
    import health_trend
    entry = {"mode": "hashed", "keep": ["(?i)location"], "skipped_fields": ["gone"],
             "fields": ["workdayID", "gone", "location", "onLeave", "workAddress_Country", "primaryHomeAddress", "secret"],
             "health_fields": ["onLeave", "workAddress_Country", "primaryHomeAddress"], "partial_fields": ["location"]}
    entry["health_fields"].append("gone")
    # today's request file is ignored: the snapshot's own mode and keep decide
    got = health_trend.readable_fields(entry, {"mode": "full", "keep": [".*"]}, [], {"onLeave", "workAddress_Country"})
    # location could not be read; a hashed address compared by value would answer wrongly; secret was never kept
    assert got == ["workdayID", "onLeave", "primaryHomeAddress"]


def test_health_moves_link_to_ledger_rows(tmp_path):
    import health_trend
    (tmp_path / "ledger").mkdir()
    (tmp_path / "ledger" / "S2.jsonl").write_text(
        json.dumps({"op": "changed", "source": "all_workday_accounts"}) + "\n" + json.dumps({"op": "not_compared", "source": "x"}) + "\n")
    a = {"snapshot": "S1", "score": 600, "score_runnable": 640, "status": {"H1": "green", "H2": "red"}, "reads": {"H1": ["all_workday_accounts"]}}
    b = {"snapshot": "S2", "score": 603, "score_runnable": 620, "status": {"H1": "red", "H2": "red"}, "reads": {"H1": ["all_workday_accounts"]}}
    m = health_trend.moves([a, b], str(tmp_path))
    assert len(m) == 1 and m[0]["measure"] == "score_runnable" and m[0]["delta"] == -20
    assert m[0]["checks"] == [{"id": "H1", "from": "green", "to": "red"}]
    assert m[0]["ledger_rows"] == {"all_workday_accounts": 1}


def test_health_trend_page_section():
    out = subprocess.run(["node", "--input-type=module", "-e",
        "import {healthBody} from './timeline/render.mjs';"
        "console.log(healthBody({points:[{snapshot:'20261204T0613_r',score:null,band:'Not scored',coverage:0.3,score_runnable:null,"
        "band_runnable:'Not scored',scoring_version:'2.0',catalogue_version:'0.4'}],moves:[]}))"],
        cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert "Tenant Health Score over time" in out and "No snapshot could be scored yet" in out


def test_a_failed_day_is_bridged_for_config_sources(tmp_path):
    synthetic.build(tmp_path, days=3)
    snaps = tl.snapshots(tmp_path)
    m = json.loads((snaps[1] / "manifest.json").read_text())
    for it in m["items"]:
        it["status"], it["error"] = "error", "HTTP Error 503"
    (snaps[1] / "manifest.json").write_text(json.dumps(m))
    for f in (tmp_path / "daily/ledger").iterdir():
        f.unlink()
    t = tl.diff_store(tmp_path)
    last = t["pairs"][-1]
    assert not any("not_compared" in c for d in last["counts"].values() for c in d.values())
    rows = [json.loads(x) for x in (tmp_path / "daily/ledger" / f"{snaps[2].name}.jsonl").read_text().splitlines()]
    assert rows and all(r["from"] == snaps[0].name for r in rows if r["op"] != "event")


def test_events_land_once_across_runs(tmp_path):
    """TH-030: an event a run already landed, read again later (a repeated or wider window), is not a new event."""
    synthetic.build(tmp_path, days=4)
    snaps = tl.snapshots(tmp_path)
    item = lambda s: next(i for i in json.loads((s / "manifest.json").read_text())["items"] if i["name"] == "sign_ons")
    lines = lambda s: [l for l in gzip.open(s / item(s)["file"], "rt").read().splitlines() if l]
    write = lambda s, rows: gzip.open(s / item(s)["file"], "wt").write("".join(x + "\n" for x in rows))
    landed = sorted(set(lines(snaps[1])) - set(lines(snaps[0])))
    assert landed
    write(snaps[2], [x for x in lines(snaps[2]) if x not in landed])  # the next window no longer holds them
    write(snaps[3], lines(snaps[3]) + landed)  # a later run reads them again
    for f in (tmp_path / "daily/ledger").iterdir():
        f.unlink()
    tl.diff_store(tmp_path)
    keys = [json.loads(l)["key"] for s in snaps[1:] for l in (tmp_path / f"daily/ledger/{s.name}.jsonl").read_text().splitlines()
            if json.loads(l)["source"] == "sign_ons"]
    assert keys and len(keys) == len(set(keys))
