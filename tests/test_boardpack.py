"""ASM-010: maturity score per pack and a board pack generated only from findings."""
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "assessment"), str(ROOT / "assessment" / "boardpack"), str(ROOT / "assessment" / "teamsheets")]
import engine, synthetic  # noqa: E402
import pack  # noqa: E402
import price  # noqa: E402
import sheets  # noqa: E402

PEOPLE = json.load(open(ROOT / "assessment" / "packs" / "people.json"))


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    rows = synthetic.build()[0]
    results = engine.run_pack(PEOPLE, rows, "2026-12-01", salt="fixed")
    out = tmp_path_factory.mktemp("sheets")
    sheets.run(rows, out, "2026-12-01", "2026-12-03")
    return results, rows, out


@pytest.fixture(scope="module")
def doc(setup):
    return pack.build(*setup, today="2026-12-03")


def test_blocked_until_every_team_sheet_is_issued(setup, tmp_path):
    results, rows, out = setup
    with pytest.raises(pack.BoardPackBlocked, match="issued on 2026-12-03"):
        pack.build(results, rows, out, today="2026-12-02")
    with pytest.raises(pack.BoardPackBlocked, match="no team sheets"):
        pack.build(results, rows, tmp_path, today="2026-12-03")


def test_each_score_lists_the_findings_behind_it(doc, setup):
    ids = {r["id"] for r in setup[0]["results"]}
    for p in doc["packs"]:
        assert p["findings"] and {f["id"] for f in p["findings"]} <= ids
        assert p["score"] is None or 0 <= p["score"] <= 4
        if p["counts"]["red"]:
            assert p["score"] <= 2


def test_score_rule():
    g, a, r, n = ({"status": s} for s in ("green", "amber", "red", "not_assessable"))
    assert pack.score([g, g, g])[0] == 4
    assert pack.score([g, g, a])[0] == 3
    assert pack.score([g, g, g, g, g, r])[0] == 2       # floor(3.33) capped at 2 by the red
    assert pack.score([r, r])[0] == 0
    assert pack.score([g, n, n])[0] is None             # fewer than half assessable


def test_every_statement_rests_on_findings(doc):
    shown = {f["id"] for f in doc["findings"]} | {f["id"] for p in doc["packs"] for f in p["findings"]}
    for text, ids in pack.lines(doc):
        assert ids and set(ids) <= shown, text
    for s in doc["signals"]:
        assert s["id"] in shown


def test_money_is_ranges_with_basis_and_excluded_listed(doc):
    for f in doc["findings"]:
        if f["price"]:
            assert f["price"]["low"] <= f["price"]["high"] and f["price"]["basis"] and f["price"]["rule"]
        else:
            assert f["not_priced"]
    ex = [f for f in doc["findings"] if f["price"] and not f["price"]["in_total"]]
    assert ex and {e["id"] for e in doc["excluded"]} == {f["id"] for f in ex}
    md = pack.markdown(doc)
    assert "left out of those figures" in md and "Left out of the headline" in md


def test_partly_supported_findings_are_marked(doc):
    marked = [f for f in doc["findings"] if f["support_mark"]]
    assert marked
    assert all("Partly supported" in pack.markdown(doc) for _ in marked)
    support = pack.map_support(ROOT / "data")
    if support:
        for f in doc["findings"]:
            ref = next(r["catalogue_ref"] for r in PEOPLE["checks"] if r["id"] == f["id"])
            assert bool(f["support_mark"]) == (support.get(ref, ("?",))[0] != "supported")


def test_names_no_person(doc, setup):
    rows = setup[1]
    text = json.dumps(doc) + pack.markdown(doc) + pack.html_page(doc)
    for r in rows:
        assert not re.search(rf"\b{re.escape(r['id'])}\b", text)
    orgs = {r["org"] for r in rows}
    assert not any(re.search(rf"\b{re.escape(o)}\b", text) for o in orgs)   # no detail rows


def test_rerun_gives_the_same_pack(setup):
    results, rows, out = setup
    a = pack.build(results, rows, out, today="2026-12-03")
    results2 = engine.run_pack(PEOPLE, synthetic.build()[0], "2026-12-01", salt="other")
    b = pack.build(results2, rows, out, today="2026-12-03")
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_small_groups_are_not_published(doc):
    by = {f["id"]: f for f in doc["findings"]}
    assert by["ASM-ORG-02"]["metric"] == f"fewer than {engine.MIN_COHORT}"
    for f in doc["findings"]:
        assert not re.fullmatch(r"[1-4]", f["metric"]), f


def test_sheets_from_another_extract_are_refused(setup, tmp_path):
    results, rows, out = setup
    other = [dict(r) for r in rows]
    boss = next(r for r in other if r["manager"])
    new = dict(boss, id="NEWMGR", is_manager=1, combined_span=None)
    other.append(new)
    other.append(dict(boss, id="NEWREP", manager="NEWMGR", combined_span=None))
    other = [r for r in other if r["id"] not in (other[0]["id"], other[1]["id"])]
    with pytest.raises(pack.BoardPackBlocked, match="different extract"):
        pack.build(results, other, out, today="2026-12-03")


def test_staying_and_fixing_are_never_added(doc):
    md = pack.markdown(doc)
    for f in doc["findings"]:
        if f["price"]:
            p = f["price"]
            assert p["low"] == p["staying_low"] + p["fixing_low"]
            if p["staying_high"] and p["fixing_high"]:
                assert price.fmt(p["high"], doc["currency"]) not in md
    assert "today" not in doc                       # rerun on another day gives the same JSON


def test_every_line_has_findings_even_when_nothing_is_red(setup):
    results, rows, out = setup
    import copy
    res = copy.deepcopy(results)
    for r in res["results"]:
        r["status"] = "green" if r["status"] in ("red", "amber") else r["status"]
    d = pack.build(res, rows, out, today="2026-12-03")
    assert all(ids for _, ids in pack.lines(d))


def test_cli_refuses_a_future_today(setup, tmp_path):
    with pytest.raises(SystemExit, match="after the real date"):
        pack.main(["r.json", "x.tsv", str(tmp_path), "--today", "2999-01-01"])


def test_project_span_and_attribution_in_the_pack(doc):
    by = {f["id"]: f for f in doc["findings"]}
    side = " ".join(by["ASM-ORG-02"]["fair"])
    assert "project" in side and not re.search(r": [1-4](\D|$)", side)     # counts under 5 are hidden here too
    dq = " ".join(by["ASM-DQ-01"]["fair"])
    assert "Employee As Self" in dq and "inferred" in dq


def test_every_finding_says_why_who_and_what(doc):
    """ASM-024: each finding carries why it matters, who can fix it and what to do, in markdown and HTML."""
    assert doc["findings"]
    for f in doc["findings"]:
        assert f["why"] and f["todo"] and f["owner"] and f["owner"] != pack.NO_OWNER, f["id"]
    md, page = pack.markdown(doc), pack.html_page(doc)
    assert md.count("- Who can fix: ") == len(doc["findings"])
    assert page.count("<b>Who can fix</b>") == len(doc["findings"])


def test_every_people_check_has_an_owner_that_is_a_role():
    ids = {c["id"] for c in PEOPLE["checks"]}
    assert set(pack.OWNERS) == ids
    for cid, o in pack.OWNERS.items():
        assert o["accountable"].strip(), cid
        if o.get("map_key"):
            assert o["map_key"] in sheets.ROLES, (cid, o["map_key"])
        assert not re.search(r"@|\bW\d{4,}\b", o["accountable"]), cid


def test_owner_line_marks_inferred_groups():
    assert "inferred from the map" in pack.who_can_fix("ASM-ORG-01")
    assert "Reorganization" in pack.who_can_fix("ASM-ORG-01")
    assert "confirm them in the tenant" in pack.who_can_fix("ASM-RW-03")
    assert pack.who_can_fix("ASM-NOPE") == pack.NO_OWNER
