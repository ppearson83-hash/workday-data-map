"""AI-029: tests for the owner decision pack (backlog/tools/decision_pack.py)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import decision_pack as dp  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def test_pack_is_up_to_date():
    assert dp.main(["--check"]) == 0, "run python3 backlog/tools/decision_pack.py"


def test_one_decision_per_owner_question():
    total = sum(len(json.loads(f.read_text()).get("open_questions_for_owner", [])) for f in (ROOT / "backlog/areas").glob("*.json"))
    pack = dp.build()
    assert pack["counts"]["questions"] == total
    # Every open question has a decision, and every decision still open for the owner is an open question.
    assert sum(1 for d in pack["decisions"] if any(d["question"] == q for f in (ROOT / "backlog/areas").glob("*.json") for q in json.loads(f.read_text()).get("open_questions_for_owner", []))) == total
    assert pack["counts"]["needs_owner"] <= total


def test_reordering_and_removing_taken_questions_keeps_the_pack(monkeypatch, tmp_path):
    areas = tmp_path / "areas"
    areas.mkdir()
    reg = json.loads(dp.REGISTER.read_text())["decisions"]
    for f in (ROOT / "backlog/areas").glob("*.json"):
        a = json.loads(f.read_text())
        qs = a.get("open_questions_for_owner", [])
        keep = [q for q in qs if not any(e["status"] == "taken" and q.startswith(e["starts"]) for k, e in reg.items() if k.startswith(f.stem + "#"))]
        a["open_questions_for_owner"] = list(reversed(keep))
        (areas / f.name).write_text(json.dumps(a))
    monkeypatch.setattr(dp, "AREAS", areas)
    pack = dp.build()
    assert pack["counts"]["questions"] == pack["counts"]["needs_owner"]
    assert pack["counts"]["needs_owner"] + pack["counts"]["taken"] == len(reg)


def test_fails_when_an_open_decision_loses_its_question(monkeypatch, tmp_path):
    reg = json.loads(dp.REGISTER.read_text())["decisions"]
    key = next((k for k, e in reg.items() if e["status"] == "owner"), None)
    if key is None:
        pytest.skip("no open owner decisions left")
    _with_register(monkeypatch, tmp_path, lambda d: d[key].update(starts="Something else entirely"))
    with pytest.raises(dp.PackError, match=f"{key}, which is open and is no longer a question"):
        dp.build()


def test_every_blocked_id_resolves_in_backlog_json():
    known = {it["id"] for it in json.loads((ROOT / "backlog.json").read_text())["items"]}
    for d in dp.build()["decisions"]:
        assert set(d["blocks"]) <= known, d["key"]


def test_counts_reproduce_from_the_area_files():
    """Independent breadth-first walk over depends_on, no shared code with the generator."""
    items = {}
    for f in (ROOT / "backlog/areas").glob("*.json"):
        for it in json.loads(f.read_text())["items"]:
            items[it["id"]] = it
    for d in dp.build()["decisions"][:3]:
        named = {i for i in __import__("re").findall(r"\b[A-Z]{2,4}-\d{3}\b", d["question"]) if i in items}
        reach, frontier = set(), {i for i in set(d["direct"]) | named if items[i]["status"] != "done"}
        while frontier:
            reach |= frontier
            live = {i for i in frontier if items[i]["status"] != "done"}
            frontier = {k for k, v in items.items() if v["status"] != "done" and set(v.get("depends_on") or []) & live} - reach
        assert sorted(i for i in reach if items[i]["status"] != "done") == d["blocks"], d["key"]


def test_ranked_by_items_blocked_within_each_group():
    pack = dp.build()
    for status in ("owner", "taken"):
        counts = [d["blocks_count"] for d in pack["decisions"] if d["status"] == status]
        assert counts == sorted(counts, reverse=True)


def test_each_decision_fits_in_six_lines():
    md = (ROOT / "backlog/decisions/PACK.md").read_text()
    for section in md.split("\n### ")[1:]:
        body = section.split("\n\n")[0].splitlines()
        assert len(body) <= dp.MAX_LINES, body[0]


def _with_register(monkeypatch, tmp_path, mutate):
    reg = json.loads(dp.REGISTER.read_text())
    mutate(reg["decisions"])
    p = tmp_path / "register.json"
    p.write_text(json.dumps(reg))
    monkeypatch.setattr(dp, "REGISTER", p)


@pytest.mark.parametrize("field", ["default", "take_by", "reverse"])
def test_fails_on_a_missing_default_date_or_cost(monkeypatch, tmp_path, field):
    _with_register(monkeypatch, tmp_path, lambda d: d["hr#1"].pop(field))
    with pytest.raises(dp.PackError, match=f"hr#1: missing {field}"):
        dp.build()


def test_fails_when_a_question_has_no_entry(monkeypatch, tmp_path):
    # Drop an entry whose question is still in an area file (taken questions leave the area files).
    reg = json.loads(dp.REGISTER.read_text())["decisions"]
    asked = [(f.stem, q) for f in dp.AREAS.glob("*.json") for q in json.loads(f.read_text()).get("open_questions_for_owner", [])]
    key = next((k for k, e in reg.items() for area, q in asked if k.startswith(area + "#") and q.startswith(e["starts"])), None)
    if key is None:
        pytest.skip("no owner questions left in the area files")
    _with_register(monkeypatch, tmp_path, lambda d: d.pop(key))
    with pytest.raises(dp.PackError, match="0 register entries match"):
        dp.build()


def test_taken_by_default_needs_an_earlier_pack_showing_its_date(monkeypatch, tmp_path):
    def flip(d):
        d["hr#1"].update(taken_by="default")
    _with_register(monkeypatch, tmp_path, flip)
    monkeypatch.setattr(dp, "previous_pack", lambda: {})
    with pytest.raises(dp.PackError, match="hr#1: taken by default"):
        dp.build()
    # An older committed pack showed it open; the newest one (after the flip) shows it taken. Still valid.
    monkeypatch.setattr(dp, "previous_pack", lambda: {"hr#1": [{"status": "taken", "take_by": "2026-12-02"}, {"status": "owner", "take_by": "2026-12-02"}]})
    dp.build()


def test_nothing_is_counted_through_a_finished_item():
    items, _ = dp.load_items()
    rev = dp.dependents(items)
    done = next(i for i, it in items.items() if it["status"] == "done" and rev.get(i))
    assert dp.blocked_by([done], items, rev) == []


def test_fails_on_a_missing_record(monkeypatch, tmp_path):
    _with_register(monkeypatch, tmp_path, lambda d: d["hr#1"].update(record="NOPE.md"))
    with pytest.raises(dp.PackError, match="NOPE.md does not exist"):
        dp.build()


def test_earlier_records_name_roles_not_people():
    for r in dp.build()["earlier"]:
        assert r["taken_by"] in ("owner", "standing approval")
