"""TH-020: one tenant access layer. Shared read-only rules, reads only through the pull gate, one signed record per
pull, no other path to a tenant from the health runner, and no secret in the repository or a record."""
import glob, json, os, re, sys, urllib.parse
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "health"))
from tenant_access import access  # noqa: E402
import capture  # noqa: E402
import extract  # noqa: E402
import synthetic_pull  # noqa: E402
import pull_gate as gatemod  # noqa: E402  (on the path through tenant.access)
import pull_record as recordmod  # noqa: E402
import pull_scan as scanmod  # noqa: E402

CASES = json.loads((ROOT / "tenant_access" / "read_rule_cases.json").read_text())
HOST, TENANT = "wd2-impl-services1.workday.com", "acme_dev"
KEY = "k" * 40
TOKEN = "tok-" + "Q7x9" * 8  # an access token value the run must never write down
SOURCES = ["wql:allActiveEmployees", "wql:allTerminatedEmployees", "wql:allWorkdayAccounts"]


@pytest.fixture(scope="module", autouse=True)
def _restore_sockets():
    import socket
    saved = {k: getattr(socket, k) for k in ("socket", "create_connection", "getaddrinfo")}
    yield
    for k, v in saved.items():
        setattr(socket, k, v)


@pytest.mark.parametrize("tool,args", [c[:2] for c in CASES["allowed"]])
def test_shared_rules_allow_reads(tool, args):
    access.check_read(tool, args)


@pytest.mark.parametrize("tool,args,why", CASES["refused"])
def test_shared_rules_refuse_writes_and_tricks(tool, args, why):
    with pytest.raises(access.Refused):
        access.check_read(tool, args)


def test_a_write_is_refused_for_each_kind_of_call():
    kinds = {c[0] for c in CASES["refused"] if "write" in c[2]}
    assert {"tenant_wql_query", "tenant_rest_get", "tenant_soap_get", "tenant_run_report"} <= kinds


def test_the_js_rules_module_is_generated_from_the_json():
    assert access.main(["check"]) == 0


# ---------------------------------------------------------------- a pull through the gate, with a fake tenant
class FakeTenant:
    """Answers WQL from the synthetic pull (capture's bulk replay evaluates the WHERE), and the token call."""

    def __init__(self, bulk_store):
        self.call, self.sent = capture.bulk_call(bulk_store), []

    def __call__(self, method, url, body=None, headers=None):
        self.sent.append((method, urllib.parse.urlsplit(url).path))
        u = urllib.parse.urlsplit(url)
        if u.path.endswith("/token"):
            return {"access_token": TOKEN}
        q = urllib.parse.parse_qs(u.query)
        ans = self.call("tenant_wql_query", {"query": q["query"][0]})
        if ans is None:
            raise RuntimeError("not in the fake tenant")
        off, lim = int(q["offset"][0]), int(q["limit"][0])
        return {"total": ans["total"], "data": ans["rows"][off:off + lim]}


def config():
    return {"run_id": "th020-test", "packs": ["health:test"], "tenant": {"host": HOST, "name": TENANT},
            "runner": {"role": "Assessor", "organisation": "Example Org", "integration_user": "ISU_Health"},
            "notice": {"notice_sha256": "b" * 64}, "store": {"held_at": "private", "delete_by": "2027-01-31"}}


PLAN = {"packs": ["health:test"], "fields": [], "tables": ["worker", "workday_account"], "sources": SOURCES,
        "plan_sha256": "a" * 64}


def covers(source):
    if source not in SOURCES:
        raise access.Refused(f"{source}: not in this test plan")
    return ["workday_account"] if source.endswith("Accounts") else ["worker"]


@pytest.fixture()
def tenant(tmp_path):
    out = tmp_path / "syn"
    doc = synthetic_pull.write(str(out))
    extract.to_store(str(out / "extract"), doc, str(tmp_path / "bulk"), "2026-12-01T06:00:00Z")
    return FakeTenant(str(tmp_path / "bulk"))


def open_test_reader(tenant, scan, monkeypatch):
    monkeypatch.setattr(gatemod, "open_pull", lambda cfg, cred, granted, transport, key, scan_paths, **kw:
                        gatemod.Gate(cfg, PLAN, cred, transport, key, scan_paths, log=lambda line: None))
    cred = gatemod.Credential(HOST, TENANT, client_id="client", client_secret="s" * 24, refresh_token="r" * 24)
    return access.open_reader(config(), cred, None, tenant, KEY, scan, covers_for=covers)


def test_reads_go_through_the_gate_and_are_recorded(tenant, tmp_path, monkeypatch):
    (tmp_path / "store").mkdir()
    g, read = open_test_reader(tenant, [str(tmp_path / "store")], monkeypatch)
    with g:
        a = read("tenant_wql_query", {"query": "SELECT workdayID FROM allTerminatedEmployees WHERE hasWorkdayAccount = true", "limit": 1})
        b = read("tenant_wql_query", {"query": "SELECT workdayID FROM allTerminatedEmployees", "limit": 3})
        nxt = read("tenant_wql_query", {"query": "SELECT workdayID FROM allTerminatedEmployees", "limit": 3, "cursor": b["next_cursor"]})
        with pytest.raises(access.Refused):
            read("tenant_wql_query", {"query": "SELECT workdayID FROM allJournalLines"})
        with pytest.raises(access.Refused):
            read("tenant_soap_get", {"service": "Human_Resources", "operation": "Put_Worker"})
    assert a["total"] == 1 and b["total"] == 10 and len(b["rows"]) == 3 and nxt["rows"][0] != b["rows"][0]
    assert {m for m, _ in tenant.sent} <= {"GET", "POST"}
    assert [p for m, p in tenant.sent if m == "POST"] == [f"/ccx/oauth2/{TENANT}/token"]
    rec = g.record
    assert rec["status"] == "complete" and rec["tenant"] == {"host": HOST, "name": TENANT}
    assert [o["source"] for o in rec["objects"]] == ["wql:allTerminatedEmployees"] * 2  # one object per query read
    assert [o["rows"] for o in rec["objects"]] == [1, 10]
    assert recordmod.verify(rec, KEY)
    assert TOKEN not in json.dumps(rec) and "s" * 24 not in json.dumps(rec)


def test_a_pull_with_no_named_tenant_is_refused(tenant, tmp_path):
    cfg = config()
    cfg["tenant"]["name"] = ""
    cred = gatemod.Credential(HOST, "", access_token=TOKEN)
    with pytest.raises(gatemod.PullRefused):
        access.open_reader(cfg, cred, None, tenant, KEY, [str(tmp_path)], covers_for=covers)
    assert tenant.sent == []


def test_a_token_written_to_the_store_stops_the_record(tenant, tmp_path, monkeypatch):
    store = tmp_path / "store"
    store.mkdir()
    g, read = open_test_reader(tenant, [str(store)], monkeypatch)
    with pytest.raises(gatemod.PullRefused):
        with g:
            read("tenant_wql_query", {"query": "SELECT workdayID FROM allTerminatedEmployees"})
            (store / "leak.txt").write_text(TOKEN)
    assert g.record is None


def test_the_health_run_scores_through_the_access_layer(tenant, tmp_path, monkeypatch):
    import live
    import pull_gate
    monkeypatch.setattr(pull_gate, "open_pull", lambda cfg, cred, granted, transport, key, scan_paths, **kw:
                        pull_gate.Gate(cfg, PLAN, cred, transport, key, scan_paths, now=kw.get("now"), log=kw.get("log")))
    cred = gatemod.Credential(HOST, TENANT, client_id="client", client_secret="s" * 24, refresh_token="r" * 24)
    store = tmp_path / "store"
    record, paths, refused = live.run(config(), cred, None, tenant, KEY, str(store), str(tmp_path / "run.log"),
                                      synthetic_pull.AS_OF, covers_for=covers)
    res = json.load(open(paths["json"]))["snapshot"]["results"]
    failing = {k: r["failing"] for k, r in res.items() if r["status"] not in ("skipped", "error") and r.get("failing")}
    assert failing == synthetic_pull.PLANTED
    assert not [k for k, r in res.items() if r["status"] == "error"]
    assert refused and all(r["tool"] in access.READ_TOOLS for r in refused)  # other sources: not read, so skipped
    assert record["status"] == "complete" and recordmod.verify(record, KEY)
    assert json.load(open(store / "pull_records" / "th020-test.json")) == record
    assert not scanmod.scan([str(store), str(tmp_path / "run.log")], known=cred.secrets())


def test_live_refuses_a_store_in_this_repository(tenant, tmp_path):
    import live
    cred = gatemod.Credential(HOST, TENANT, access_token=TOKEN)
    with pytest.raises(ValueError):
        live.run(config(), cred, None, tenant, KEY, str(ROOT / "tmp-store"), str(tmp_path / "log"), "2026-12-01")
    assert tenant.sent == [] and not (ROOT / "tmp-store").exists()


# ---------------------------------------------------------------- no other path to a tenant, no secret in the repo
NETWORK = re.compile(r"\burllib\.request\b|\bhttp\.client\b|\bimport requests\b|\burlopen\(|create_connection\(|"
                     r"socket\.socket\(|\bhttpx\b|\baiohttp\b")
JS_NETWORK = re.compile(r"\bfetch\(|XMLHttpRequest|node:https?\b|from 'https?'|require\('https?'\)")
# The health page's browser code calls this server's own /health routes (same origin), never a tenant. HB is the
# same-origin /t/<connection> prefix of a connection's health page (CONN-003), or ''.
JS_ALLOWED = {"health/page.mjs": re.compile(r"fetch\((path|(HB \+ )?'/health/[a-z]+')")}


def test_the_health_runner_has_no_other_path_to_a_tenant():
    bad = []
    for f in sorted(glob.glob(str(ROOT / "health" / "*.py"))):
        for n, line in enumerate(Path(f).read_text().splitlines(), 1):
            if NETWORK.search(line):
                bad.append(f"{os.path.relpath(f, ROOT)}:{n}: {line.strip()}")
    for f in sorted(glob.glob(str(ROOT / "health" / "*.mjs"))):
        rel = os.path.relpath(f, ROOT)
        for n, line in enumerate(Path(f).read_text().splitlines(), 1):
            if JS_NETWORK.search(line) and not (rel in JS_ALLOWED and JS_ALLOWED[rel].search(line)):
                bad.append(f"{rel}:{n}: {line.strip()}")
    assert not bad, "health code may reach a tenant only through tenant_access/access.py or mcp/live.js:\n" + "\n".join(bad)
    # the Worker's health runs use the live MCP's read tools, which check the shared rules
    srv = (ROOT / "health" / "server.mjs").read_text()
    assert "healthReadTool" in srv and "from '../mcp/live.js'" in srv
    assert "from '../tenant_access/rules.mjs'" in (ROOT / "mcp" / "live.js").read_text()


def test_no_credential_shape_in_the_access_layer_or_the_health_code():
    hits = scanmod.scan([str(ROOT / "tenant_access"), str(ROOT / "health")])
    assert not hits, hits


def test_rest_paging_without_a_total_reads_every_page():
    pages = [[{"id": i} for i in range(100)], [{"id": i} for i in range(100, 150)]]

    class G:
        config = {"tenant": {"host": HOST, "name": TENANT}}

        def request(self, method, url, body=None, headers=None):
            off = int(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["offset"][0])
            return {"data": pages[off // 100] if off // 100 < len(pages) else []}

        def read(self, source, covers, fetch):
            return fetch(self)

    class S:
        def headers(self, gate, extra=None):
            return {}
    r = access.Reader(G(), S(), lambda s: ["worker"])
    got = r("tenant_rest_get", {"service": "common", "version": "v1", "resource": "workers"})
    assert got["total"] == 150


def test_health_covers_follow_the_real_plan():
    import pull_plan as planmod
    plan = planmod.build_plan(["health:access_change"])
    covers = access.health_covers(plan)
    src = access.source_of("tenant_wql_query", {"query": "SELECT workdayID FROM allTerminatedEmployees WHERE hasWorkdayAccount = true"})
    assert src in plan["sources"] and covers(src) and set(covers(src)) <= set(plan["tables"])
    with pytest.raises(access.Refused):
        covers("wql:allJournalLines")
