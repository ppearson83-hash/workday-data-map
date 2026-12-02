"""TB-013: the menu's order against the tenant's build sequence. Synthetic inputs only: the real ones are private."""
import gzip, json, os
from tb import sequence as Q
from tb.runner import catalogue


def cat(packages, exceptions=()):
    return {"packages": [{"id": pid, "depends_on": deps, "steps": [{"id": s, "implementation_types": t} for s, t in steps]}
                         for pid, deps, steps in packages], "sequence_exceptions": list(exceptions)}


def write_capture(d, types):
    """types: {name: (precedes, preceded_by)}. Like the capture tool, each part holds workdayID plus a slice of the
    fields, so the name and the precedence fields sit in different parts and only a join on workdayID links them."""
    names = list(types)
    p0 = [{"workdayID": f"w{i}", "instance1": {"descriptor": n}} for i, n in enumerate(names)]
    p1 = [{"workdayID": f"w{i}", "precedesImplementationType": [{"descriptor": x} for x in types[n][0]],
           "typeIsPrecededBy": [{"descriptor": x} for x in types[n][1]]} for i, n in enumerate(names)][::-1]
    for i, part in enumerate((p0, p1)):
        with gzip.open(os.path.join(d, f"tb013_implementation_types.{i}.jsonl.gz"), "wt") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in part))
    return str(d)


def write_suite(path, rows):
    path.write_text("suite,component\n" + "".join(f"{s},{c}\n" for s, c in rows))
    return str(path)


TWO = [("a", [], [("x", ["X"]), ("y", ["Y"])])]


def test_split_parts_are_joined_and_both_directions_read(tmp_path):
    edges, known = Q.load_types(write_capture(tmp_path, {"X": (["Y"], []), "Y": ([], []), "Z": ([], ["X"])}))
    assert edges["X"] == {"Y", "Z"} and known == {"X", "Y", "Z"}


def test_hard_rule_broken_within_a_package():
    rep = Q.check(cat([("a", [], [("y", ["Y"]), ("x", ["X"])])]), {"X": {"Y"}}, {"X", "Y"})
    assert rep["hard_broken"] == [{"first": "a.x", "then": "a.y", "rule": "precedes (API)"}] and not rep["ok"]


def test_hard_rule_is_transitive_and_follows_package_dependencies():
    c = cat([("b", ["a"], [("x", ["X"])]), ("a", [], [("y", ["Y"])])])
    rep = Q.check(c, {"X": {"M"}, "M": {"Y"}}, {"X", "Y", "M"})
    assert rep["hard_broken"] == [{"first": "b.x", "then": "a.y", "rule": "precedes (API)"}]


def test_hard_rule_between_unrelated_packages_needs_a_dependency():
    c = cat([("a", [], [("x", ["X"])]), ("b", [], [("y", ["Y"])])])
    rep = Q.check(c, {"X": {"Y"}}, {"X", "Y"})
    assert rep["hard_unordered"] == [{"first": "a.x", "then": "b.y"}] and not rep["ok"]
    assert Q.check(cat([("a", [], [("x", ["X"])]), ("b", ["a"], [("y", ["Y"])])]), {"X": {"Y"}}, {"X", "Y"})["ok"]


def test_a_loop_binds_neither_way_and_is_reported():
    rep = Q.check(cat([("a", [], [("y", ["Y"]), ("x", ["X"])])]), {"X": {"Y"}, "Y": {"X"}}, {"X", "Y"})
    assert rep["ok"] and not rep["hard_broken"] and rep["loops"][0]["steps"] == ["a.x", "a.y"]
    # a loop through a type no step names is reported too, never dropped silently
    rep = Q.check(cat([("a", [], [("y", ["Y"]), ("x", ["X"])])]), {"X": {"Y"}, "Y": {"P"}, "P": {"X"}}, {"X", "Y", "P"})
    assert rep["loops"] and not rep["hard_broken"]


def test_a_pair_breaking_a_hard_rule_is_not_also_a_suite_difference(tmp_path):
    s = Q.load_suites(write_suite(tmp_path / "s.csv", [("S1", "Y"), ("S1", "X")]))
    rep = Q.check(cat(TWO, [{"before": "a.x", "after": "a.y", "why": "w"}]), {"Y": {"X"}}, {"X", "Y"}, s)
    assert rep["hard_broken"] and not rep["explained"] and not rep["suite_differs"]


def test_suite_order_counts_only_when_every_suite_disagrees(tmp_path):
    one = Q.load_suites(write_suite(tmp_path / "s.csv", [("S1", "Y"), ("S1", "X")]))
    assert Q.check(cat(TWO), {}, {"X", "Y"}, one)["suite_differs"] == [{"menu_first": "a.x", "workday_first": "a.y"}]
    both = Q.load_suites(write_suite(tmp_path / "t.csv", [("S1", "Y"), ("S1", "X"), ("S2", "X"), ("S2", "Y")]))
    assert Q.check(cat(TWO), {}, {"X", "Y"}, both)["ok"]


def test_a_hard_rule_overrides_the_suite(tmp_path):
    s = Q.load_suites(write_suite(tmp_path / "s.csv", [("S1", "Y"), ("S1", "X")]))
    assert Q.check(cat(TWO), {"X": {"Y"}}, {"X", "Y"}, s)["ok"]


def test_exceptions_explain_and_go_stale(tmp_path):
    s = Q.load_suites(write_suite(tmp_path / "s.csv", [("S1", "Y"), ("S1", "X")]))
    ok = Q.check(cat(TWO, [{"before": "a.x", "after": "a.y", "why": "w"}]), {}, {"X", "Y"}, s)
    assert ok["ok"] and ok["explained"] == [{"menu_first": "a.x", "workday_first": "a.y"}]
    s2 = Q.load_suites(write_suite(tmp_path / "t.csv", [("S1", "X"), ("S1", "Y")]))
    stale = Q.check(cat(TWO, [{"before": "a.x", "after": "a.y", "why": "w"}]), {}, {"X", "Y"}, s2)
    assert stale["stale_exceptions"] == ["a.x before a.y"] and not stale["ok"]
    # a suite file that holds neither type cannot speak to the exception: unchecked, not stale
    s3 = Q.load_suites(write_suite(tmp_path / "u.csv", [("S1", "Q")]))
    none = Q.check(cat(TWO, [{"before": "a.x", "after": "a.y", "why": "w"}]), {}, {"X", "Y", "Q"}, s3)
    assert none["ok"] and none["unchecked_exceptions"] == ["a.x before a.y"] and not none["stale_exceptions"]


def test_end_of_life_suffix_is_ignored_and_unknown_types_reported(tmp_path):
    edges, known = Q.load_types(write_capture(tmp_path, {"Job Families  (End of Life - v42.1)": ([], []), "X": ([], [])}))
    assert "Job Families" in known
    rep = Q.check(cat([("a", [], [("f", ["Job Families"]), ("z", ["Nope"])])]), edges, known)
    assert rep["unknown_types"] == [{"step": "a.z", "type": "Nope"}] and rep["ok"]


def test_cli_writes_a_names_only_report(tmp_path, monkeypatch):
    d = tmp_path / "cap"; d.mkdir()
    write_capture(d, {"X": (["Y"], []), "Y": ([], [])})
    monkeypatch.setattr(Q, "catalogue", lambda: cat(TWO))
    out = tmp_path / "r.json"
    assert Q.main(["seq", "--types", str(d), "--out", str(out)]) == 0
    rep = json.loads(out.read_text())
    assert rep["ok"] and set(rep) >= {"hard_broken", "suite_differs", "loops"}
    assert "X" not in json.dumps({k: v for k, v in rep.items() if k != "unknown_types"})   # step ids, not type rows
    assert Q.main(["seq"]) == 2 and Q.main(["seq", "--types"]) == 2 and Q.main(["seq", "--suite", str(d), "--types"]) == 2


def test_catalogue_names_types_for_every_step_and_exceptions_are_real():
    c = catalogue()
    ids = {f'{p["id"]}.{s["id"]}' for p in c["packages"] for s in p["steps"]}
    for p in c["packages"]:
        for s in p["steps"]:
            assert isinstance(s["implementation_types"], list)
            # only steps that load no object of their own may name none
            assert s["implementation_types"] or s["id"] in ("activate_policies", "engine_builds"), s["id"]
    for e in c["sequence_exceptions"]:
        assert {e["before"], e["after"]} <= ids and len(e["why"]) > 20
    # the precedence rules the API work itself depends on (no tenant rows: the read and write requests name them)
    api = {"Fiscal Schedules": {"Company Organizations"}, "Locations": {"Supervisory Organizations"},
           "Job Families": {"Job Family Groups"}, "User-Based Security Groups": {"Domain Security Policies", "Business Process Definitions"},
           "Time Off Types": {"Time Off Plans"}, "Supervisory Organizations": {"Hire Employees"},
           "Job Profiles": {"Hire Employees"}, "Create Positions": {"Hire Employees"}}
    rep = Q.check(c, api)
    assert rep["ok"], rep
    # and the check bites: the same rules on a reversed foundation fail
    rev = json.loads(json.dumps(c)); f = next(p for p in rev["packages"] if p["id"] == "foundation"); f["steps"].reverse()
    assert Q.check(rev, api)["hard_broken"]


def test_foundation_follows_workday_where_the_api_allows():
    steps = [s["id"] for s in next(p for p in catalogue()["packages"] if p["id"] == "foundation")["steps"]]
    assert steps.index("fiscal_schedule") < steps.index("companies")   # hard rule: companies name a fiscal schedule
    assert steps.index("locations") < steps.index("supervisory_orgs")  # supervisory orgs name a primary location
    assert steps[-1] == "supervisory_orgs"
