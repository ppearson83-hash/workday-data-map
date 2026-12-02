"""The JS twins (health/runner.mjs, health/score.mjs) must give exactly what the Python originals give.
Runs node on every health/fixtures/*.json, on edge-case packs built here, and on the score.py test cases."""
import glob, importlib.util, json, os, shutil, subprocess

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *rel.split("/")))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


hr = _load("health_runner_c", "health/runner.py")
hs = _load("health_score_c", "backlog/health/score.py")
ts = _load("health_score_tests_c", "tests/test_health_score.py")


def node(*args):
    out = subprocess.run([NODE, *args], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def py_run(pack, fx):
    try:
        return hr.run_pack(pack, hr.fixture_call(fx), fx.get("as_of", "2026-12-01"), fx.get("tenant_settings"))
    except Exception as e:  # a crash outside a check's try must crash both
        return {"crash": type(e).__name__}


def js_run(tmp_path, pack, fx):
    p, f = tmp_path / "pack.json", tmp_path / "fx.json"
    p.write_text(json.dumps(pack)); f.write_text(json.dumps(fx))
    out = subprocess.run([NODE, "health/runner.mjs", str(p), str(f)], cwd=ROOT, capture_output=True, text=True, timeout=60)
    if out.returncode:
        return {"crash": out.stderr.strip().splitlines()[-1] if out.stderr.strip() else "?"}
    return json.loads(out.stdout)


@pytest.mark.parametrize("fx_path", sorted(glob.glob(os.path.join(ROOT, "health", "fixtures", "*.json"))))
def test_runner_mjs_matches_runner_py_on_fixtures(fx_path):
    fx = json.load(open(fx_path))
    pack_path = os.path.join(ROOT, "health", "packs", fx["pack"] + ".json")
    assert node("health/runner.mjs", pack_path, fx_path) == py_run(json.load(open(pack_path)), fx)


# rows x rules: every op, Python equality quirks (1 == 1.0 == True), membership on lists/strings/dicts,
# float() and int() parsing, date.fromisoformat formats, and errors (which become status "error" + detail).
ROWS = [{"id": f"r{i}", "v": v} for i, v in enumerate([
    None, "", [], {}, 0, 1, 1.5, True, False, "1", " 2.5 ", "1_000", "1e3", "inf", "nan", "abc", "x1",
    [1, 2], {"a": 1}, "2026-11-30", "20261101", "2026-W40-3", "2026W401", "2026-W40", "2026-11-30T10:00:00Z",
    "2026-13-01", "2026-02-29", "2024-02-29", "2026-11", "0000-01-01", 20261101, "２０２６-11-30", -3, 1e20, 0.1 + 0.2,
    [{"id": "g1", "descriptor": "G"}, {"id": "g2"}], {"id": "g1"}, [{"id": "r3"}, "r3", 3], [{"descriptor": "no id"}]])]
VALUES = {
    "eq": [None, 1, 1.0, True, "1", [1, 2], {"a": 1}, ""],
    "in": [[1, "1", None], "abc1", {"1": 0}, None, 5, [[1, 2]]],
    "gt": [0, "0.5", True, None, "x", "1_0"],
    "older_than_days": [0, 30, "30", 7.9, -60, None, "x"],
    "has_id": ["g1", ["g2", "zz"], {"id": "g1"}, 1, 1.0, True, None, [], "r3"],
    "shares_id_with": ["v", "id", "nope", None],
}


def _rule_cases():
    out = []
    for op in ["empty", "not_empty"]:
        out.append({"field": "v", "op": op})
    for op, vals in [("eq", VALUES["eq"]), ("ne", VALUES["eq"]), ("in", VALUES["in"]), ("not_in", VALUES["in"]),
                     ("gt", VALUES["gt"]), ("lt", VALUES["gt"]), ("older_than_days", VALUES["older_than_days"]),
                     ("has_id", VALUES["has_id"]), ("shares_id_with", VALUES["shares_id_with"])]:
        out += [{"field": "v", "op": op, "value": v} for v in vals]
    out += [{"field": "v", "op": "bogus"}, {"op": "eq"}, {"field": "v"}, {"all": []}, {"any": []},
            {"any": [{"field": "v", "op": "empty"}, {"field": "v", "op": "gt", "value": 1}]}]
    return out


def test_runner_mjs_matches_runner_py_on_edge_cases(tmp_path):
    # one check per (rule, row), so one bad row's error does not hide the others; one node run for all
    checks = [{"id": f"X{i}-{j}", "population": {"tool": "tenant_rest_get", "args": {"p": f"<{row['id']}>"}},
               "fail_when": rule, "metric": "count", "green_max": 0, "amber_max": 0, "evidence_field": "v"}
              for i, rule in enumerate(_rule_cases()) for j, row in enumerate(ROWS)]
    fx = {"as_of": "2026-12-01", "responses": [{"tool": "tenant_rest_get", "match": f"<{r['id']}>", "total": 1, "rows": [r]} for r in ROWS]}
    pack = {"pack": "edge", "checks": checks}
    js, py = js_run(tmp_path, pack, fx), py_run(pack, fx)
    assert "crash" not in py
    for a, b in zip(js["results"], py["results"]):
        assert a == b, a["id"]
    assert len(js["results"]) == len(py["results"])
    assert {r["status"] for r in py["results"]} == {"green", "red", "error"}


def test_runner_mjs_matches_on_evidence_metrics_and_render(tmp_path):
    rows = [{"id": v} for v in ["a", "é", "😀", 7, 2.5, 1e-7, 1e17, True, None, "", 0, [1, "a"], {"k": "v"}]]
    checks = [
        {"id": "E", "population": {"tool": "t", "args": {"q": "all"}}, "fail_when": {"field": "id", "op": "not_empty"},
         "metric": "rate", "green_max": 0, "amber_max": 0.5, "evidence_field": "id"},
        {"id": "R1", "failing": {"tool": "t", "args": {"q": "fail since {{as_of-30d}} to {{as_of}} {{as_of-0d}} {{as_of-1}}", "n": 3}},
         "population": {"tool": "t", "args": {"q": "pop {{as_of-400d}}"}}, "metric": "rate", "green_max": 0.1, "amber_max": 0.2},
        {"id": "R2", "failing": {"tool": "t", "args": {"q": "fail {{as_of-٣d}}"}}, "metric": "count", "green_max": 0, "amber_max": 9},
        {"id": "M", "failing": {"tool": "t", "args": {"q": "third"}}, "population": {"tool": "t", "args": {"q": "three"}},
         "metric": "rate", "green_max": 0.33335, "amber_max": 1},
        {"id": "N", "fail_when": {"field": "id", "op": "empty"}, "metric": "count", "green_max": 0, "amber_max": 0},
        {"id": "U", "failing": {"tool": "missing", "args": {}}, "metric": "count", "green_max": 0, "amber_max": 0},
    ]
    responses = [
        {"tool": "t", "match": "2026-11-01 to 2026-12-01 2026-12-01 {{as_of-1}}", "total": 3, "rows": []},
        {"tool": "t", "match": "pop 2025-10-27", "total": 9, "rows": []},
        {"tool": "t", "match": "fail 2026-11-28", "total": 4, "rows": []},
        {"tool": "t", "match": "third", "total": 1, "rows": []},
        {"tool": "t", "match": "three", "total": 3, "rows": []},
        {"tool": "t", "match": "all", "total": 13, "rows": rows},
    ]
    fx = {"as_of": "2026-12-01", "responses": responses}
    js, py = js_run(tmp_path, {"pack": "e", "checks": checks}, fx), py_run({"pack": "e", "checks": checks}, fx)
    assert js == py
    assert {r["id"]: r["status"] for r in py["results"]} == {"E": "red", "R1": "red", "R2": "amber", "M": "green", "N": "error", "U": "skipped"}
    # a bad as_of breaks render before any call, in both
    assert js_run(tmp_path, {"pack": "e", "checks": checks[1:2]}, dict(fx, as_of="soon"))["crash"]
    assert py_run({"pack": "e", "checks": checks[1:2]}, dict(fx, as_of="soon")) == {"crash": "ValueError"}


def test_runner_mjs_matches_on_joins(tmp_path):
    # join keys of every shape on both sides, each how, rules over merged fields, malformed specs and guards
    vals = [None, "", "1", 1, 1.0, 2.5, True, False, "x", {"id": "1"}, {"id": 1}, {"descriptor": "d"}, {"id": None},
            [{"id": "1"}, {"id": "x"}], [1, "x"], [], [[1]], {"id": [1]}, 1e20, -0.0, "inf"]
    left = [{"id": f"l{i}", "k": v} for i, v in enumerate(vals)] + [{"id": "nok"}]
    right = [{"k": v, "n": i, "flag": i % 3 == 0} for i, v in enumerate(vals)]
    rq = {"tool": "t", "args": {"q": "right"}}
    joins = [dict(on=on, how=how, **extra) for on in (["k", "k"], "k", ["id", "k"]) for how in ("anti", "inner", "left")
             for extra in ({}, {"prefix": "r_"}, {"prefix": ""})]
    joins += [{"on": ["k"]}, {"on": "k", "how": "outer"}, {"on": "k", "prefix": None}, {"on": [1, "k"]}, {"on": "k", "how": None},
              {"on": "k", "max_rows": 3}, {"on": "k", "query": {"tool": "t"}}, {"on": "k", "query": {"tool": "t", "args": {"q": "short"}}},
              {"on": "k", "query": {"tool": "gone", "args": {}}}, {"on": "k", "query": {"tool": "t", "args": {"q": "boom"}}},
              {"on": "k", "query": {"tool": "t", "args": {"q": "odd"}}}, {"on": "k", "query": None}, {"how": "anti"}]
    rules = [None, {"field": "r_flag", "op": "eq", "value": True}, {"field": "n", "op": "gt", "value": 4},
             {"field": "flag", "op": "empty"}]
    checks = []
    for i, j in enumerate(joins):
        for m, rule in enumerate(rules):
            c = {"id": f"J{i}-{m}", "population": {"tool": "t", "args": {"q": "left"}}, "join": dict({"query": rq}, **j),
                 "metric": "rate" if m % 2 else "count", "green_max": 0, "amber_max": 3, "evidence_field": "id"}
            if rule is not None:
                c["fail_when"] = rule
            checks.append(c)
    checks += [{"id": "JF", "failing": rq, "join": {"query": rq, "on": "k"}, "metric": "count", "green_max": 0, "amber_max": 0},
               {"id": "JS", "population": {"tool": "t", "args": {"q": "left"}}, "join": "k", "metric": "count", "green_max": 0, "amber_max": 0}]
    responses = [{"tool": "t", "match": "left", "total": len(left), "rows": left},
                 {"tool": "t", "match": "right", "total": len(right), "rows": right},
                 {"tool": "t", "match": "short", "total": 99, "rows": right},
                 {"tool": "t", "match": "boom", "error": "HTTP 500"},
                 {"tool": "t", "match": "odd", "total": 2, "rows": [{"k": "1"}, ["not", "a", "row"]]}]
    fx = {"as_of": "2026-12-01", "responses": responses}
    pack = {"pack": "j", "checks": checks}
    js, py = js_run(tmp_path, pack, fx), py_run(pack, fx)
    assert "crash" not in py
    for a, b in zip(js["results"], py["results"]):
        assert a == b, a["id"]
    assert len(js["results"]) == len(py["results"])
    assert {r["status"] for r in py["results"]} == {"green", "amber", "red", "error", "skipped"}
    assert {r.get("detail") for r in py["results"]} >= {"ValueError", "JoinTruncated", "RuntimeError", "AttributeError"}


def _score_cases():
    CAT, snap, G = ts.CAT, ts.snap, ts.ALL_GREEN
    real = json.load(open(os.path.join(ROOT, "backlog", "health", "checks.json")))["checks"]
    ids = [c["id"] for c in real]
    statuses = ["green", "amber", "red", "error", "skipped"]
    real_snaps = [{"run_id": f"x{k}", "results": {cid: {"status": statuses[(i * 7 + k * 3) % 5]} for i, cid in enumerate(ids)}}
                  for k in range(4)]
    s = lambda i: snap(f"r{i}", C1="green", C2="green", D1="red", D2="green", I1="green")
    cases = [
        ("score", [CAT, G]),
        ("score", [CAT, snap("r", C1="red", C2="red", D1="red", D2="red", I1="red")]),
        ("score", [CAT, snap("r", C1="red", C2="green", D1="green", D2="green", I1="green")]),
        ("score", [CAT, snap("r", D2="green")]),
        ("score", [CAT, snap("r", C1="green", C2="green", D1="green", D2="error", I1="green")]),
        ("score", [CAT, s(0)]), ("score", [CAT, s(2), [s(0), s(1)]]),
        ("explain", [CAT, snap("r1", C1="green", C2="red", D1="amber", D2="green", I1="red"),
                     snap("r2", C1="green", C2="red", D1="green", D2="green", I1="green")]),
        ("score", [CAT, snap("r", C1="green", C2="red", D1="red", D2="red", I1="green")]),
        ("score", [real, {"results": {i: {"status": "green"} for i in ids}}]),
        ("score", [CAT, snap("r", C1="green", C2="red", D1="amber", D2="green", I1="error")]),
        ("score", [[c for c in CAT if c["pillar"] == "data"], snap("r", D1="green", D2="green")]),
        ("score", [[{"id": "X", "pillar": "Data", "severity": 3}], snap("r", X="green")]),
        ("explain", [CAT, snap("a", C1="error"), G]),
        ("explain", [CAT, snap("b", C1="red", C2="green", D1="green", D2="green", I1="green"), G]),
        ("score", [[{"id": "X", "pillar": "data", "severity": 3.7}], snap("r", X="green")]),
        ("score", [CAT, snap("r", C1="GREEN")]),
        ("score", [[{"id": "X", "pillar": "data", "severity": True}], snap("r", X="green")]),
        ("explain", [CAT, G, snap("c", C1="red", C2="red", D1="red", D2="amber", I1="error"), [G, G]]),
    ]
    for k in range(1, 4):
        cases.append(("score", [real, real_snaps[k], real_snaps[:k]]))
        cases.append(("explain", [real, real_snaps[k - 1], real_snaps[k], real_snaps[:k - 1]]))
    # TH-001: versioned catalogue, a config other than health/scoring.json, run records and restatement
    full = json.load(open(os.path.join(ROOT, "backlog", "health", "checks.json")))
    cfg = json.loads(json.dumps(hs.load_config()))
    cfg.update(scoring_version="9.9", min_coverage=0.3, pillar_weights={"integration": 0.5, "data": 0.3, "config": 0.2})
    cfg["status_credit"]["amber"] = 0.3
    cfg["caps"] = {"severity": 4, "red": [{"at_least": 2, "cap": 610.5}], "not_tested": [{"at_least": 5, "cap": 700}]}
    params = {"materiality": {"overall": 1e6, "per_company": {"B": 2, "A": 1.5}}, "currency": "USD", "set_by": "cfo", "set_at": "2026-12-01"}
    other = dict(params, materiality={"overall": 5})
    for k in range(4):
        cases.append(("score", [full, real_snaps[k], real_snaps[:k], cfg]))
        cases.append(("run_record", [full, real_snaps[k], params, real_snaps[:k]]))
    cases.append(("explain", [full, real_snaps[0], real_snaps[1], [], cfg]))
    rec0, rec1 = hs.run_record(full, real_snaps[0], params), hs.run_record(full, real_snaps[1], other)
    cases += [
        ("restate", [rec0, dict(full, catalogue_version="next", checks=full["checks"][5:]), other, [], cfg, "2026-12-02T00:00:00Z"]),
        ("explain_runs", [full, rec0, rec1]),
        ("explain_runs", [full, hs.restate(rec0, full, other), rec1]),
        ("run_record", [real, real_snaps[0], params]),
        ("run_record", [full, real_snaps[0], dict(params, currency="usd")]),
        ("score", [CAT, G, [], dict(cfg, bands=[])]),
        ("score", [CAT, G, [], dict(cfg, repeat={"after": 0, "multiplier": 1})]),
    ]
    return cases


def test_score_mjs_matches_score_py(tmp_path):
    cases = _score_cases()
    want = []
    for fn, args in cases:
        try:
            want.append(getattr(hs, fn)(*args))
        except ValueError as e:
            want.append({"error": type(e).__name__})
    p = tmp_path / "cases.json"
    p.write_text(json.dumps([{"fn": fn, "args": args} for fn, args in cases]))
    got = node("health/score.mjs", "--cases", str(p))
    want = json.loads(json.dumps(want))  # tuples -> lists, as the JS side sees them
    for i, (g, w) in enumerate(zip(got, want)):
        assert g == w, (i, cases[i][0])
    assert len(got) == len(want)


def test_runner_mjs_matches_on_a_population_read_in_part(tmp_path):
    # a fail_when check that read fewer rows than the population has is an error in both runners, never a count of
    # the part it saw; a failing-query check only counts, so its total may exceed the evidence rows it was handed
    rows = [{"id": f"r{i}", "v": None if i % 2 else 1} for i in range(5)]
    pop = lambda q: {"tool": "t", "args": {"q": q}}
    base = {"fail_when": {"field": "v", "op": "empty"}, "metric": "count", "green_max": 0, "amber_max": 9, "evidence_field": "id"}
    checks = [dict(base, id="WHOLE", population=pop("whole")), dict(base, id="SHORT", population=pop("short")),
              dict(base, id="CUT", population=pop("whole"), max_rows=3), dict(base, id="FEWER", population=pop("fewer")),
              dict(base, id="FLOAT", population=pop("float")), dict(base, id="TEXT", population=pop("text")),
              dict(base, id="NONE", population=pop("none")), dict(base, id="BOOL", population=pop("bool")),
              {"id": "COUNT", "failing": pop("short"), "population": pop("short"), "metric": "rate", "green_max": 0, "amber_max": 0.5},
              {"id": "JOIN", "population": pop("short"), "join": {"query": pop("whole"), "on": "id", "how": "anti"},
               "metric": "count", "green_max": 0, "amber_max": 0}]
    fx = {"as_of": "2026-12-01", "responses": [
        {"tool": "t", "match": "whole", "total": 5, "rows": rows}, {"tool": "t", "match": "short", "total": 6, "rows": rows},
        {"tool": "t", "match": "fewer", "total": 4, "rows": rows}, {"tool": "t", "match": "float", "total": 5.5, "rows": rows},
        {"tool": "t", "match": "text", "total": "9", "rows": rows}, {"tool": "t", "match": "none", "total": None, "rows": rows},
        {"tool": "t", "match": "bool", "total": True, "rows": []}]}
    js, py = js_run(tmp_path, {"pack": "p", "checks": checks}, fx), py_run({"pack": "p", "checks": checks}, fx)
    assert js == py
    got = {r["id"]: (r["status"], r.get("detail")) for r in py["results"]}
    assert got["WHOLE"] == ("amber", None) and got["FEWER"] == ("amber", None) and got["COUNT"] == ("red", None)
    for cid in ("SHORT", "CUT", "FLOAT", "JOIN"):
        assert got[cid] == ("error", "PopulationTruncated"), cid
    assert all(r["failing"] is None and r["evidence"] == [] for r in py["results"] if r.get("detail") == "PopulationTruncated")
