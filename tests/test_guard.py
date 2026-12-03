"""ASM-026: a differencing guard across runs and scenarios of one snapshot."""
import json, pathlib, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
for p in ("assessment/guard", "assessment/scenarios", "assessment"):
    sys.path.insert(0, str(ROOT / p))
import guard  # noqa: E402
import scenario, engine, synthetic  # noqa: E402

ROWS, _ = synthetic.build()


def _row(i, **k):
    base = dict(id=f"X{i}", manager=None, org="O", mlevel=8, profile="P", family="F1", is_manager=0, grade="G1",
                grade_profile="GP", compa_ratio=1.0, penetration=0.5, base_pay=50000, fte=1, gender="M",
                hire_date="2019-01-01", location="L", rating=3)
    base.update(k)
    return base


FP = "a" * 64


@pytest.fixture
def log(tmp_path):
    return guard.QueryLog(tmp_path / "store", FP)


def test_the_log_is_private_and_holds_hashes_only(tmp_path, log):
    log.record("t", {}, {"f": {"X1", "X2"}}, set())
    text = (log.dir / guard.LOG).read_text()
    assert "X1" not in text and "X2" not in text
    assert oct((log.dir / guard.LOG).stat().st_mode & 0o777) == "0o600"
    with pytest.raises(guard.GuardError):
        guard.QueryLog(ROOT / "assessment" / "guard_test_store", FP)
    for pub in ("public", "Public"):
        with pytest.raises(guard.GuardError):
            guard.QueryLog(tmp_path / pub / "x", FP)


def test_screen_holds_a_group_that_moved_by_fewer_than_k(log):
    log.record("t", {}, {"f": {f"X{i}" for i in range(10)}}, set())
    assert log.screen({"f": {f"X{i}" for i in range(11)}}) == {"f"}       # one more person
    assert log.screen({"f": {f"X{i}" for i in range(10)}}) == set()       # the same people
    assert log.screen({"f": {f"X{i}" for i in range(15)}}) == set()       # five more
    assert log.screen({"g": {f"X{i}" for i in range(11)}}) == set()       # another family
    reopened = guard.QueryLog(log.dir.parents[1], FP)
    assert reopened.screen({"f": {f"X{i}" for i in range(9)}}) == {"f"}


def _floor_rows():
    """Six people below 0.90 in one grade; one more sits between 0.90 and 0.95."""
    rows = [_row(i, compa_ratio=0.8, base_pay=40000 + 1000 * i) for i in range(6)]
    rows.append(_row(50, compa_ratio=0.92, base_pay=53274))
    rows += [_row(100 + i, compa_ratio=1.0) for i in range(20)]
    return rows


def test_a_stepped_floor_cannot_isolate_one_persons_pay(log):
    rows = _floor_rows()
    a = scenario.pay_range(rows, 0.90, 1.10, guard=log)
    assert a["budget"]["cost_to_floor"] > 0
    b = scenario.pay_range(rows, 0.95, 1.10, guard=log)  # the 0.92 person joins: one more than before
    assert "cost_to_floor" not in b["budget"]
    g1 = next(d for d in b["by_grade"] if d["grade"] == "G1")
    assert g1["cost_to_floor"] is None and g1["below_floor"] is None
    assert any("already published" in e["reason"] for e in b["suppression_log"])
    again = scenario.pay_range(rows, 0.90, 1.10, guard=log)  # an identical rerun is unaffected
    assert again["budget"]["cost_to_floor"] == a["budget"]["cost_to_floor"]
    unguarded = scenario.pay_range(rows, 0.95, 1.10)
    assert unguarded["budget"]["cost_to_floor"] > a["budget"]["cost_to_floor"]  # without the guard it would show


def test_a_stepped_target_span_cannot_reveal_one_team(log):
    s = {t: scenario.span(ROWS, t, guard=log) for t in (5, 6, 7, 8, 9, 10)}
    plain = {t: scenario.span(ROWS, t) for t in s}
    held = [t for t in s if s[t]["scenario_finding"].get("metric") is None and plain[t]["scenario_finding"].get("metric") is not None]
    assert held, "some step moves the count by fewer than 5 managers and must be held"
    published = {}
    for t in s:
        m = s[t]["scenario_finding"].get("metric")
        if m is not None:
            published[t] = round(m * s[t]["scenario_finding"]["population"])
    counts = sorted(published.values())
    assert all(b - a == 0 or b - a >= engine.MIN_COHORT for a, b in zip(counts, counts[1:]))


def test_a_stepped_target_gap_cannot_isolate_a_category_change(log):
    rows = []
    for g, (nf, low) in (("GA", (8, 5)), ("GB", (8, 7))):
        for i in range(16):
            f = i < nf
            rows.append(_row(f"{g}{i}", grade=g, gender="F" if f else "M",
                             base_pay=(45000 + 400 * i) if f and i < low else 50000))
    outs = [scenario.remediation(rows, gp, guard=log) for gp in (0.0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06)]
    gb = lambda o: next(c for c in o["by_category"] if c["category"].startswith("GB"))
    assert gb(scenario.remediation(rows, 0.06))["cost"] is not None  # unguarded: 5 women, after 7 the step before
    assert gb(outs[-1])["cost"] is None and gb(outs[-1])["women_raised"] is None
    seen = []
    for o in outs:
        if o.get("women_raised") is not None:
            seen.append(o["women_raised"])
    for a, b in zip(seen, seen[1:]):
        assert a == b or abs(a - b) >= engine.MIN_COHORT


def test_the_cli_always_guards_and_binds_the_log_to_the_snapshot(tmp_path, capsys):
    path = tmp_path / "x.tsv"
    rows = _floor_rows()
    with open(path, "w") as f:
        f.write("\t".join(engine.SCHEMA) + "\n")
        for r in engine.normalise(rows):
            f.write("\t".join("" if r.get(k) is None else str(r[k]) for k in engine.SCHEMA) + "\n")
    store = tmp_path / "store"
    scenario.main([str(path), "range", "0.9", "1.1", "--format", "json", "--guard-store", str(store)])
    first = json.loads(capsys.readouterr().out)
    scenario.main([str(path), "range", "0.95", "1.1", "--format", "json", "--guard-store", str(store)])
    second = json.loads(capsys.readouterr().out)
    assert "cost_to_floor" in first["budget"] and "cost_to_floor" not in second["budget"]
    with pytest.raises(SystemExit):
        scenario.main([str(path), "range", "0.9", "1.1", "--guard-store", str(ROOT / "x_store")])


def test_a_log_belongs_to_one_snapshot(tmp_path):
    fp = guard.fingerprint(_floor_rows())
    assert fp == guard.fingerprint(list(reversed(_floor_rows())))
    log = guard.QueryLog(tmp_path / "s", fp)
    (log.dir / guard.HEADER).write_text(json.dumps({"fingerprint": "b" * 64}))
    with pytest.raises(guard.GuardError, match="another snapshot"):
        guard.QueryLog(tmp_path / "s", fp)
    with pytest.raises(guard.GuardError):
        guard.QueryLog(tmp_path / "s", "not-a-hash")


def test_a_damaged_or_open_salt_is_refused(tmp_path):
    log = guard.QueryLog(tmp_path / "s", FP)
    salt = log.dir / guard.SALT
    salt.write_text("")
    with pytest.raises(guard.GuardError, match="damaged"):
        guard.QueryLog(tmp_path / "s", FP)
    salt.write_text("c" * 64)
    salt.chmod(0o644)
    with pytest.raises(guard.GuardError, match="0600"):
        guard.QueryLog(tmp_path / "s", FP)


def test_concurrent_first_opens_share_one_whole_salt(tmp_path):
    import threading
    salts, errors = [], []
    def go():
        try:
            salts.append(guard.QueryLog(tmp_path / "s", FP)._salt)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    ts = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors and len(set(salts)) == 1 and len(salts[0]) == 64


def test_two_log_objects_screen_against_each_others_records(tmp_path):
    rows = _floor_rows()
    a, b = guard.QueryLog(tmp_path / "s", FP), guard.QueryLog(tmp_path / "s", FP)  # b opened before a records
    assert "cost_to_floor" in scenario.pay_range(rows, 0.90, 1.10, guard=a)["budget"]
    assert "cost_to_floor" not in scenario.pay_range(rows, 0.95, 1.10, guard=b)["budget"]


def test_a_held_figure_cannot_be_rebuilt_from_its_row_or_the_share(log):
    rows = _floor_rows() + [_row(200 + i, compa_ratio=1.3) for i in range(12)]
    scenario.pay_range(rows, 0.90, 1.10, guard=log)
    b = scenario.pay_range(rows, 0.95, 1.15, guard=log)
    g1 = next(d for d in b["by_grade"] if d["grade"] == "G1")
    assert g1["below_floor"] is None and g1["above_ceiling"] is None and g1["cost_to_floor"] is None
    assert b["scenario_finding"].get("metric") is None  # outside = sum of below and above over grades


def test_span_rows_and_share_hold_together(log):
    for t in (5, 6, 7, 8, 9, 10):
        s = scenario.span(ROWS, t, guard=log)
        # a row the guard holds loses every figure, its average too (ASM-030 small-count holds keep the average)
        held = [d for d in s["by_layer"] if d["avg_line_span"] is None]
        for d in held:
            assert all(d[c] is None for c in ("below_on_line_span", "lifted_by_project_span", "below_target", "reports_short_of_target"))
        if held:
            assert s["scenario_finding"].get("metric") is None


def test_numeric_grades_are_guarded(log):
    rows = [dict(r, grade=4) for r in _floor_rows()]
    scenario.pay_range(rows, 0.90, 1.10, guard=log)
    b = scenario.pay_range(rows, 0.95, 1.10, guard=log)
    assert "cost_to_floor" not in b["budget"]


def test_a_change_in_a_suppressed_group_holds_the_share(log):
    """G8 and G9 hold 3 people each, so the engine hides their rows; one G8 person sits at 0.92. Moving the floor and
    ceiling together moves G1 by 6 and the hidden grades by 1: the share must be held."""
    rows = [_row(i, compa_ratio=0.8) for i in range(6)] + [_row(10 + i, compa_ratio=1.3) for i in range(6)]
    rows += [_row(20 + i, compa_ratio=1.12) for i in range(6)] + [_row(30 + i, compa_ratio=1.0) for i in range(20)]
    rows += [_row(40, grade="G8", compa_ratio=0.92), _row(41, grade="G8"), _row(42, grade="G8")]
    rows += [_row(50 + i, grade="G9") for i in range(3)]
    a = scenario.pay_range(rows, 0.90, 1.10, guard=log)
    assert a["scenario_finding"].get("metric") is not None
    b = scenario.pay_range(rows, 0.95, 1.15, guard=log)
    assert b["scenario_finding"].get("metric") is None
    assert scenario.pay_range(rows, 0.95, 1.15)["scenario_finding"].get("metric") is not None  # unguarded it shows
