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
        got = {r["id"]: r for r in hr.run_pack(pack, hr.fixture_call(fx), fx["as_of"], fx.get("tenant_settings"))["results"]}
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
            if "join" in c:  # a join works on population rows; fail_when is optional
                assert "failing" not in c and "population" in c, (p, c["id"])
            else:
                assert ("failing" in c) != ("fail_when" in c), (p, c["id"])
            for q in (c.get("population"), c.get("failing"), c.get("join", {}).get("query")):
                if q:
                    assert q["tool"] in READ_TOOLS, (p, c["id"], q["tool"])
            assert c["metric"] in ("count", "rate") and c["green_max"] <= c["amber_max"]


def test_evidence_is_hashed():
    fx = json.load(open(os.path.join(ROOT, "health", "fixtures", "example.json")))
    pack = json.load(open(os.path.join(ROOT, "health", "packs", "example.json")))
    r = hr.run_pack(pack, hr.fixture_call(fx), fx["as_of"], fx.get("tenant_settings"))["results"][0]
    assert r["evidence"] and all(len(e) == 16 and e not in ("a1", "a2") for e in r["evidence"])


def _join_run(join, rows, right, fail_when=None, right_total=None, **extra):
    chk = {"id": "J", "population": {"tool": "tenant_rest_get", "args": {"path": "/left"}},
           "join": dict({"query": {"tool": "tenant_wql_query", "args": {"query": "right"}}}, **join),
           "metric": "count", "green_max": 0, "amber_max": 0, "evidence_field": "id", **extra}
    if fail_when is not None:
        chk["fail_when"] = fail_when
    fx = {"responses": [{"tool": "tenant_rest_get", "match": "/left", "total": len(rows), "rows": rows},
                        {"tool": "tenant_wql_query", "match": "right", "total": len(right) if right_total is None else right_total, "rows": right}]}
    seen = []
    call = hr.fixture_call(fx)
    res = hr.run_check(chk, lambda t, a: (seen.append((t, a)), call(t, a))[1], "2026-12-01")
    return res, seen


def _ids(res, *ids):
    return sorted(hr.hashlib.sha256(i.encode()).hexdigest()[:16] for i in ids) == res["evidence"]


def test_join_anti_matches_instances_by_id_and_lists_by_any_id():
    rows = [{"id": "a", "w": {"descriptor": "x", "id": "1"}}, {"id": "b", "w": {"descriptor": "y", "id": "2"}},
            {"id": "c", "w": [{"id": "9"}, {"id": "3"}]}, {"id": "d", "w": None}, {"id": "e", "w": 1}, {"id": "f", "w": True}]
    right = [{"k": [{"id": "1"}, {"id": "5"}]}, {"k": {"id": "3", "descriptor": "other text"}}, {"k": "1.0"}, {"k": True}]
    res, seen = _join_run({"on": ["w", "k"], "how": "anti"}, rows, right)
    assert res["failing"] == 4 and res["population"] == 6 and res["status"] == "red"
    assert _ids(res, "b", "d", "e", "f")  # "1" (string) never matches 1 (number); null and booleans match nothing
    assert [t for t, _ in seen] == ["tenant_rest_get", "tenant_wql_query"]


def test_join_inner_and_left_merge_prefixed_fields_and_any_match_fails():
    rows = [{"id": "a", "u": {"id": "1"}}, {"id": "b", "u": {"id": "2"}}, {"id": "c", "u": {"id": "3"}}]
    right = [{"u": {"id": "1"}, "flag": False}, {"u": {"id": "1"}, "flag": True}, {"u": {"id": "2"}, "flag": False}]
    rule = {"field": "r_flag", "op": "eq", "value": True}
    inner, _ = _join_run({"on": "u", "how": "inner", "prefix": "r_"}, rows, right, rule, metric="rate", amber_max=1)
    assert inner["failing"] == 1 and inner["population"] == 3 and inner["metric"] == 0.3333 and _ids(inner, "a")
    every, _ = _join_run({"on": "u", "prefix": "r_"}, rows, right)  # default inner, no fail_when: every matched row fails
    assert every["failing"] == 2 and _ids(every, "a", "b")
    left, _ = _join_run({"on": "u", "how": "left", "prefix": "r_"}, rows, right, {"field": "r_flag", "op": "ne", "value": False})
    assert left["failing"] == 2 and _ids(left, "a", "c")  # a via its second match, c unmatched (no r_flag)


def test_join_errors_skips_and_guards():
    rows, right = [{"id": "a", "u": "1"}], [{"u": "1"}, {"u": "2"}]
    assert _join_run({"on": "u", "how": "anti"}, rows, right, right_total=5)[0]["detail"] == "JoinTruncated"
    assert _join_run({"on": "u", "how": "anti", "max_rows": 1}, rows, right)[0]["detail"] == "JoinTruncated"
    assert _join_run({"on": "u", "how": "anti"}, rows, right)[0]["status"] == "green"
    for bad in ({"on": ["u"]}, {"on": "u", "how": "outer"}, {"on": "u", "prefix": 1}, {"on": [1, 2]}, {"on": "u", "query": {"tool": "t"}}):
        assert _join_run(bad, rows, right)[0]["detail"] == "ValueError", bad
    both = _join_run({"on": "u"}, rows, right, failing={"tool": "tenant_wql_query", "args": {"query": "right"}})
    assert both[0]["detail"] == "ValueError" and both[1] == []
    unavailable = hr.run_check({"id": "J", "population": {"tool": "tenant_rest_get", "args": {"path": "/l"}},
                                "join": {"query": {"tool": "tenant_soap_get", "args": {}}, "on": "u", "how": "anti"},
                                "metric": "count", "green_max": 0, "amber_max": 0},
                               hr.fixture_call({"responses": [{"tool": "tenant_rest_get", "match": "/l", "total": 0, "rows": []}]}), "2026-12-01")
    assert unavailable["status"] == "skipped"


def test_join_query_args_are_rendered():
    _, seen = _join_run({"on": "u", "query": {"tool": "tenant_wql_query", "args": {"query": "right since {{as_of-30d}}"}}}, [], [])
    assert seen[1][1]["query"] == "right since 2026-11-01"


def test_render_fills_nested_report_params():
    out = hr.render({"owner": "o", "params": {"From": "{{as_of-30d}}", "To": "{{as_of}}", "n": 3}}, "2026-12-01")
    assert out == {"owner": "o", "params": {"From": "2026-11-01", "To": "2026-12-01", "n": 3}}
