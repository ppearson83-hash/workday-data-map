"""AI-029: the owner decision pack matches the area files and fails on missing fields."""
import copy, glob, json, os, re, sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
import decision_pack as dp  # noqa: E402

ROOT = dp.ROOT


def test_one_pack_entry_per_open_question():
    n = sum(len(json.load(open(f)).get("open_questions_for_owner", []))
            for f in glob.glob(os.path.join(ROOT, "backlog", "areas", "*.json")))
    rows, _ = dp.build()
    assert len(rows) == n and n > 0


def test_every_blocked_id_resolves_and_counts_reproduce():
    items = {i["id"]: i for i in json.load(open(os.path.join(ROOT, "backlog.json")))["items"]}
    rows, _ = dp.build()
    for r in rows:
        assert set(r["all"]) <= set(items)
        # independent recount: walk depends_on forwards from every open item
        def reaches(i, seen=None):
            seen = seen or set()
            if i in r["direct"]:
                return True
            for d in items[i].get("depends_on", []):
                for dep in re.findall(r"\b[A-Z]{2,4}-\d{3}\b", d):
                    # a done item is not blocked, so a chain does not pass through it
                    if dep in items and items[dep].get("status") != "done" and dep not in seen:
                        seen.add(dep)
                        if reaches(dep, seen):
                            return True
            return False
        expect = {i for i, it in items.items() if it.get("status") != "done" and reaches(i)}
        assert set(r["all"]) == expect, r["key"]
    counts = [len(r["all"]) for r in rows]
    assert counts == sorted(counts, reverse=True)


@pytest.mark.parametrize("field", ["default", "default_on", "reverse_cost"])
def test_missing_field_fails(monkeypatch, field):
    items, qs, meta = dp.load()
    bad = copy.deepcopy(meta)
    bad["open"][qs[0]["key"]].pop(field)
    monkeypatch.setattr(dp, "load", lambda: (items, qs, bad))
    with pytest.raises(SystemExit, match=f"missing {field}"):
        dp.build()


def test_taken_by_default_needs_an_earlier_pack(monkeypatch):
    items, qs, meta = dp.load()
    bad = copy.deepcopy(meta)
    bad["taken"].append({"key": "zz#never-shown", "what": "x", "on": "2026-12-01", "how": "default", "where": "x"})
    monkeypatch.setattr(dp, "load", lambda: (items, qs, bad))
    with pytest.raises(SystemExit, match="never shown in an earlier committed PACK.md"):
        dp.build()


def test_each_decision_fits_in_six_lines():
    text = open(dp.OUT).read().split("## Open", 1)[1].split("## Already taken", 1)[0]
    for block in [b for b in text.strip().split("\n\n") if b.strip()]:
        assert len(block.splitlines()) <= 6, block[:80]
