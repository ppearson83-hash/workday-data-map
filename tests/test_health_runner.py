import glob, importlib.util, json, os

ROOT = os.path.join(os.path.dirname(__file__), "..")
spec = importlib.util.spec_from_file_location("health_runner", os.path.join(ROOT, "health", "runner.py"))
hr = importlib.util.module_from_spec(spec); spec.loader.exec_module(hr)
CAT = {c["id"]: c for c in json.load(open(os.path.join(ROOT, "backlog", "health", "checks.json")))["checks"]}
READ_TOOLS = {"tenant_wql_query", "tenant_soap_get", "tenant_rest_get", "tenant_run_report"}


def test_every_fixture_gives_its_expected_results():
    for fx_path in glob.glob(os.path.join(ROOT, "health", "fixtures", "*.json")):
        fx = json.load(open(fx_path))
        pack = json.load(open(os.path.join(ROOT, "health", "packs", fx["pack"] + ".json")))
        got = {r["id"]: r for r in hr.run_pack(pack, hr.fixture_call(fx), fx["as_of"])["results"]}
        for cid, want in fx["expected"].items():
            for k, v in want.items():
                assert got[cid][k] == v, (fx_path, cid, k, got[cid])


def test_packs_use_catalogue_ids_and_read_tools_only():
    for p in glob.glob(os.path.join(ROOT, "health", "packs", "*.json")):
        pack = json.load(open(p))
        ids = [c["id"] for c in pack["checks"]]
        assert len(ids) == len(set(ids)), p
        for c in pack["checks"]:
            assert c["id"] in CAT, (p, c["id"])
            assert ("failing" in c) != ("fail_when" in c), (p, c["id"])
            for q in (c.get("population"), c.get("failing")):
                if q:
                    assert q["tool"] in READ_TOOLS, (p, c["id"], q["tool"])
            assert c["metric"] in ("count", "rate") and c["green_max"] <= c["amber_max"]


def test_evidence_is_hashed():
    fx = json.load(open(os.path.join(ROOT, "health", "fixtures", "example.json")))
    pack = json.load(open(os.path.join(ROOT, "health", "packs", "example.json")))
    r = hr.run_pack(pack, hr.fixture_call(fx), fx["as_of"])["results"][0]
    assert r["evidence"] and all(len(e) == 16 and e not in ("a1", "a2") for e in r["evidence"])
