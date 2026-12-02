"""TH-034: a tenant's own ids and names are never in a health pack. Packs say {{tenant:<key>}}; the run fills them from a
private setting, and a check whose setting is missing or unsafe is skipped, never red. Python and JS must agree.
Every value here is invented."""
import glob, importlib.util, json, os, re, shutil, subprocess

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
NODE = shutil.which("node")


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *rel.split("/")))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


hr = _load("health_runner_ts", "health/runner.py")
cap = _load("health_capture_ts", "health/capture.py")

CHECK = {"id": "HC-X-001", "title": "t {{tenant:a.b}}", "notes": "kept {{tenant:a.b}}", "metric": "count",
         "green_max": 0, "amber_max": 1,
         "population": {"tool": "tenant_wql", "args": {"query": "SELECT x FROM s WHERE t in ({{tenant:a.b}}) AND d > '{{as_of-7d}}'"}},
         "fail_when": {"field": "x", "op": "has_id", "value": ["{{tenant:c_d}}"]}}
PACK = {"pack": "t", "checks": [CHECK]}
ROWS = [{"x": [{"id": "inv-cd"}]}, {"x": [{"id": "other"}]}]


def _call(seen):
    def call(tool, args):
        seen.append(args["query"])
        return {"total": len(ROWS), "rows": ROWS, "next_cursor": None}
    return call


def test_keys_ignore_descriptive_fields():
    assert hr.tenant_keys(CHECK) == ["a.b", "c_d"]
    assert hr.tenant_keys({"id": "x", "notes": "{{tenant:z}}", "population": {"args": {}}}) == []


def test_filled_from_settings():
    seen = []
    r = hr.run_check(CHECK, _call(seen), "2026-12-01", {"a.b": "inv-ab", "c_d": "inv-cd"})
    assert (r["status"], r["failing"]) == ("amber", 1)
    assert seen == ["SELECT x FROM s WHERE t in (inv-ab) AND d > '2026-11-24'"]


@pytest.mark.parametrize("settings", [None, {}, {"a.b": "inv-ab"}, {"a.b": "inv-ab", "c_d": ""},
                                      {"a.b": "x') OR 1=1 --", "c_d": "inv-cd"}, {"a.b": "inv-ab", "c_d": 5},
                                      {"a.b": "inv\nab", "c_d": "inv-cd"}, {"a.b": "inv-ab\n", "c_d": "inv-cd"},
                                      {"a.b": "invé", "c_d": "inv-cd"}, {"a.b": "x" * 121, "c_d": "inv-cd"},
                                      {"a.b": ".", "c_d": "inv-cd"}, {"a.b": "inv-ab", "c_d": ".."}])
def test_missing_or_unsafe_is_skipped_without_a_call(settings):
    seen = []
    r = hr.run_check(CHECK, _call(seen), "2026-12-01", settings)
    assert r["status"] == "skipped" and r["detail"].startswith("needs tenant setting ")
    assert seen == []


WID = re.compile(r"(?i)(?<![0-9a-f])(?:[0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?![0-9a-f])")


def test_the_guard_finds_ids_in_any_form():
    for s in ["x " + "ab" * 16, "AB" * 16, '"' + "0" * 32 + '"', "12345678-90ab-cdef-1234-567890ABCDEF", "{{" + "f" * 32 + "}}"]:
        assert WID.search(s), s
    for s in ["a" * 31, "a" * 64, "z" + "a" * 31]:
        assert not WID.search(s), s


def test_no_health_file_holds_a_tenant_id():
    """A Workday id (32 hex, or a dashed UUID, any case) in health/ is a tenant's own value: packs, fixtures, code and
    docs alike (delivered ids too stay out: they are read once per tenant). Hashes are longer, so they do not match."""
    for p in glob.glob(os.path.join(ROOT, "health/**/*"), recursive=True):
        if os.path.isfile(p):
            with open(p, errors="ignore") as f:
                assert not WID.search(f.read()), p


def test_every_pack_setting_has_a_fixture_value():
    for p in glob.glob(os.path.join(ROOT, "health/packs/*.json")):
        pack = json.load(open(p))
        need = {k for c in pack["checks"] for k in hr.tenant_keys(c)}
        if not need:
            continue
        fx = os.path.join(ROOT, "health/fixtures", os.path.basename(p))
        if os.path.exists(fx):
            assert need <= set(json.load(open(fx)).get("tenant_settings", {})), p


def test_settings_file(tmp_path, monkeypatch):
    monkeypatch.delenv("HEALTH_TENANT_SETTINGS_FILE", raising=False)
    assert cap.tenant_settings(str(tmp_path)) == {}
    (tmp_path / "tenant_settings.json").write_text(json.dumps({"about": "x", "settings": {"a.b": "inv-ab", "n": 3}}))
    assert cap.tenant_settings(str(tmp_path)) == {"a.b": "inv-ab"}
    other = tmp_path / "elsewhere.json"
    other.write_text(json.dumps({"c_d": "inv-cd"}))
    monkeypatch.setenv("HEALTH_TENANT_SETTINGS_FILE", str(other))
    assert cap.tenant_settings(str(tmp_path / "none")) == {"c_d": "inv-cd"}
    for bad in ({"settings": ["x"]}, ["x"], {"settings": "x"}):  # a malformed file means no settings, never a crash
        other.write_text(json.dumps(bad))
        assert cap.tenant_settings(str(tmp_path / "none")) == {}


def test_query_hash_follows_the_filled_queries():
    snap = _load("health_snapshot_ts", "health/snapshot.py")
    a, b = {"a.b": "inv-ab", "c_d": "inv-cd"}, {"a.b": "inv-other", "c_d": "inv-cd"}
    h = lambda s: snap.pack_query_hash(CHECK, "2026-12-01", s)
    assert h(a) == h(dict(a)) != h(b)
    literal = json.loads(json.dumps(CHECK).replace("{{tenant:a.b}}", "inv-ab").replace("{{tenant:c_d}}", "inv-cd"))
    literal["title"], literal["notes"] = CHECK["title"], CHECK["notes"]
    assert h(a) == snap.pack_query_hash(literal, "2026-12-01")  # the same hash as the ids written into the pack
    assert h(None) == h({"a.b": "inv-ab"})  # not runnable: the template


def test_pull_plan_reads_the_filled_source():
    plan = _load("pull_plan_ts", "security/pull_gate/pull_plan.py")
    keys = {"report.integration_messages": "Inv_Report", "report_owner.integration_messages": "inv-owner"}
    hc = {c["id"]: c for cs in plan.load_health(settings=keys).values() for c in cs}
    assert hc["HC-I-019"]["sources"] == ["report:Inv_Report"] and plan.valid_source("report:Inv_Report")
    hc = {c["id"]: c for cs in plan.load_health(settings={}).values() for c in cs}
    assert not any(plan.valid_source(s) for s in hc["HC-I-019"]["sources"])  # a missing setting is never read


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize("settings", [{"a.b": "inv-ab", "c_d": "inv-cd"}, None, {"a.b": "x') OR 1=1", "c_d": "inv-cd"},
                                      {"a.b": "inv-ab\n", "c_d": "inv-cd"}, {"a.b": "inv-ab", "c_d": "x" * 121},
                                      {"a.b": "inv-ab", "c_d": "\u0661"}, {"a.b": "constructor", "c_d": "inv-cd"},
                                      {"a.b": "..", "c_d": "inv-cd"}, {"a.b": "a..b", "c_d": "."}, {"a.b": "...", "c_d": ".x"}])
def test_js_agrees(tmp_path, settings):
    fx = {"as_of": "2026-12-01", "responses": [{"tool": "tenant_wql", "match": "", "total": 2, "rows": ROWS}]}
    if settings is not None:
        fx["tenant_settings"] = settings
    (tmp_path / "p.json").write_text(json.dumps(PACK)); (tmp_path / "f.json").write_text(json.dumps(fx))
    out = subprocess.run([NODE, "health/runner.mjs", str(tmp_path / "p.json"), str(tmp_path / "f.json")], cwd=ROOT,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == hr.run_pack(PACK, hr.fixture_call(fx), "2026-12-01", settings)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_worker_secret_parsing():
    js = ("import { tenantSettings as t } from './health/server.mjs';"
          "console.log(JSON.stringify([t({}), t({HEALTH_TENANT_SETTINGS: 'nope'}), t({HEALTH_TENANT_SETTINGS: '[1]'}),"
          "t({HEALTH_TENANT_SETTINGS: '{\"a.b\":\"inv-ab\"}'}), t({HEALTH_TENANT_SETTINGS: '{\"settings\":{\"c_d\":\"inv-cd\"}}'}),"
          "t({HEALTH_TENANT_SETTINGS: '{\"settings\":[\"x\"]}'})]))")
    out = subprocess.run([NODE, "--input-type=module", "-e", js], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == [None, None, None, {"a.b": "inv-ab"}, {"c_d": "inv-cd"}, None]


def test_live_run_lends_the_store_settings_to_the_pull_plan(tmp_path, monkeypatch):
    import sys
    sys.path.insert(0, os.path.join(ROOT, "health"))
    live = _load("health_live_ts", "health/live.py")
    monkeypatch.delenv("HEALTH_TENANT_SETTINGS_FILE", raising=False)
    with live.store_settings(str(tmp_path)):  # no file: nothing set
        assert "HEALTH_TENANT_SETTINGS_FILE" not in os.environ
    (tmp_path / "tenant_settings.json").write_text("{}")
    with live.store_settings(str(tmp_path)):
        assert os.environ["HEALTH_TENANT_SETTINGS_FILE"] == str(tmp_path / "tenant_settings.json")
    assert "HEALTH_TENANT_SETTINGS_FILE" not in os.environ
    monkeypatch.setenv("HEALTH_TENANT_SETTINGS_FILE", "/elsewhere.json")
    with live.store_settings(str(tmp_path)):  # a file named by the caller wins
        assert os.environ["HEALTH_TENANT_SETTINGS_FILE"] == "/elsewhere.json"
