"""AI-023: tests for the backlog validator, the persona ledger and the generated status files."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import validate as v  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def copy(tmp_path):
    """A copy of the backlog sources the validator reads."""
    for d in ("backlog/areas", "backlog/wishlists"):
        shutil.copytree(ROOT / d, tmp_path / d)
    (tmp_path / "backlog/tools").mkdir(parents=True)
    shutil.copy(ROOT / "backlog/tools/validate_known.json", tmp_path / "backlog/tools/validate_known.json")
    if (ROOT / "backlog/ledger_reasons.json").exists():
        shutil.copy(ROOT / "backlog/ledger_reasons.json", tmp_path / "backlog/ledger_reasons.json")
    return tmp_path


def edit(root, area, fn):
    p = root / "backlog/areas" / f"{area}.json"
    a = json.loads(p.read_text())
    fn(a["items"])
    p.write_text(json.dumps(a))


def test_repository_backlog_is_valid():
    r = v.check()
    assert r["errors"] == [] and r["stale_known"] == [], r["errors"] + r["stale_known"]


def test_copy_is_valid(copy):
    assert v.check(str(copy))["errors"] == []


def test_broken_schema_fails(copy):
    edit(copy, "ai-platform", lambda items: items[0].pop("priority"))
    assert any("missing priority" in e for e in v.check(str(copy))["errors"])


def test_duplicate_ids_fail_and_skipped_ids_warn(copy):
    def dup(items):
        items.append(dict(items[0]))
    edit(copy, "fabric", dup)
    assert any(e.startswith("duplicate item id") for e in v.check(str(copy))["errors"])

    def skip(items):
        top = max(int(i["id"][4:]) for i in items if i["id"].startswith("FAB-"))
        items.append(dict(items[0], id=f"FAB-{top + 2:03d}", title="a new row"))
    edit(copy, "fabric", lambda items: items.pop())   # undo the duplicate
    edit(copy, "fabric", skip)
    r = v.check(str(copy))
    assert not any(e.startswith("skipped") for e in r["errors"]), r["errors"]
    assert any(w.startswith("skipped item id FAB-") for w in r["warnings"]), r["warnings"]


def test_dangling_depends_on_and_reacts_to_fail(copy):
    edit(copy, "hr", lambda items: items[0]["depends_on"].append("HR-999"))
    p = copy / "backlog/wishlists/caio.iter3.json"
    w = json.loads(p.read_text())
    w[0]["reacts_to"] = "AI-001, AI-998, BP-04"   # BP-04 is another catalogue's id and is ignored
    p.write_text(json.dumps(w))
    errs = v.check(str(copy))["errors"]
    assert any("depends_on names HR-999" in e for e in errs)
    assert any("reacts_to names AI-998" in e for e in errs)
    assert not any("BP-04" in e for e in errs)


def test_more_than_three_open_p0_in_an_area_fails(copy):
    def p0(items):
        for i in items[:4]:
            i["priority"], i["status"] = "P0", "proposed"
    edit(copy, "usage", p0)
    assert any("open P0 items" in e for e in v.check(str(copy))["errors"])


def test_exception_needs_a_follow_up(copy):
    def exc(items):
        items[0]["exceptions"] = [{"criterion": items[0]["acceptance_criteria"][0]}]
    edit(copy, "connections", exc)
    assert any("exception without a follow-up" in e for e in v.check(str(copy))["errors"])
    edit(copy, "connections", lambda items: items[0]["exceptions"][0].update(follow_up="CONN-002"))
    assert v.check(str(copy))["errors"] == []


def test_seeded_near_duplicate_wish_is_flagged(copy):
    item = json.loads((copy / "backlog/areas/usage.json").read_text())["items"][0]
    p = copy / "backlog/wishlists/cio.iter3.json"
    w = json.loads(p.read_text())
    top = max(int(x["id"].split("-")[1]) for f in (copy / "backlog/wishlists").glob("cio*.json") for x in json.loads(f.read_text()))
    w.append(dict(w[0], id=f"CIO-{top + 1:02d}", title=item["title"] + ".", reacts_to=""))
    p.write_text(json.dumps(w))
    # the new wish is taken by nobody, so it also needs a reason
    (copy / "backlog/ledger_reasons.json").write_text(json.dumps({"not_taken": {f"CIO-{top + 1:02d}": "Same as an existing item."}}))
    r = v.check(str(copy))
    assert r["errors"] == []
    assert any(f"has the same title as item {item['id']}" in x for x in r["warnings"])


def test_untaken_wish_needs_a_reason(copy):
    p = copy / "backlog/wishlists/cio.iter3.json"
    w = json.loads(p.read_text())
    top = max(int(x["id"].split("-")[1]) for f in (copy / "backlog/wishlists").glob("cio*.json") for x in json.loads(f.read_text()))
    w.append(dict(w[0], id=f"CIO-{top + 1:02d}", title="something nobody asked for before", reacts_to=""))
    p.write_text(json.dumps(w))
    assert any("no item takes this wish" in e for e in v.check(str(copy))["errors"])


def test_ledger_covers_every_wish():
    ledger = json.loads((ROOT / "backlog/ledger.json").read_text())
    rows = [r for rows in ledger["personas"].values() for r in rows]
    wishes = [w for f in (ROOT / "backlog/wishlists").glob("*.json") for w in json.loads(f.read_text())]
    assert len(rows) == len(wishes) == ledger["wishes"]
    assert {r["wish"] for r in rows} == {w["id"] for w in wishes}
    assert all(r["reason"] for r in rows) and all(r["reason"].startswith("Taken into") for r in rows if r["items"])
    for persona, rs in ledger["personas"].items():
        files = list((ROOT / "backlog/wishlists").glob(f"{persona}.*json"))
        assert len(rs) == sum(len(json.loads(f.read_text())) for f in files), persona


def test_status_files_agree_with_backlog_json():
    """status.json is written by the same command from the same area files as backlog.json: same iteration, same
    item statuses, every item once."""
    b = json.loads((ROOT / "backlog.json").read_text())
    s = json.loads((ROOT / "backlog/status/status.json").read_text())
    assert s["iteration"] == b["iteration"]
    assert {i["id"]: i.get("status", "proposed") for i in s["items"]} == {i["id"]: i.get("status", "proposed") for i in b["items"]}
    assert len(s["items"]) == len(b["items"])
    assert all(isinstance(i["acceptance_criteria"], list) for i in s["items"])


def test_editing_an_area_file_shows_as_drift(tmp_path):
    """Change one status in a copy of the repository's backlog and rerun: backlog.json and status.json both change."""
    for d in ("backlog",):
        shutil.copytree(ROOT / d, tmp_path / d, ignore=shutil.ignore_patterns("__pycache__"))
    for f in ("backlog.json", "BACKLOG.md"):
        shutil.copy(ROOT / f, tmp_path / f)
    p = tmp_path / "backlog/areas/usage.json"
    a = json.loads(p.read_text())
    target = next(i for i in a["items"] if i["status"] != "parked")
    target["status"] = "parked"
    p.write_text(json.dumps(a))
    date = json.loads((ROOT / "backlog.json").read_text())["generated"]
    shutil.copy(ROOT / "backlog/build_backlog.py", tmp_path / "backlog/build_backlog.py")
    r = subprocess.run([sys.executable, str(tmp_path / "backlog/build_backlog.py")], capture_output=True, text=True,
                       env={"BACKLOG_DATE": date, "PATH": "/usr/bin:/bin"}, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    b = {i["id"]: i["status"] for i in json.loads((tmp_path / "backlog.json").read_text())["items"]}
    s = {i["id"]: i["status"] for i in json.loads((tmp_path / "backlog/status/status.json").read_text())["items"]}
    assert b[target["id"]] == s[target["id"]] == "parked"


KNOWN_CAP = 1   # lower this when you remove an entry from validate_known.json; never raise it


def test_known_list_only_shrinks():
    known = json.loads((ROOT / "backlog/tools/validate_known.json").read_text())["known"]
    assert len(known) <= KNOWN_CAP, "validate_known.json grew: fix the new finding instead of listing it"
    assert all(k.get("reason") for k in known)


def test_exception_on_an_open_item_fails(copy):
    def exc(items):
        it = items[-1]
        it["status"] = "in_progress"   # make one open: every fabric row may be done
        it["exceptions"] = [{"criterion": "x", "follow_up": items[0]["id"]}]
    edit(copy, "fabric", exc)
    assert any("records exceptions but is not done" in e for e in v.check(str(copy))["errors"])


def test_malformed_input_is_reported_not_raised(copy):
    edit(copy, "fabric", lambda items: items.append("not an object"))
    p = copy / "backlog/wishlists/caio.iter3.json"
    w = json.loads(p.read_text()); w.append({"title": "no id"}); w.append(7); p.write_text(json.dumps(w))
    errs = v.check(str(copy))["errors"]
    assert any("an item is not an object" in e for e in errs)
    assert any("a wish is not an object" in e for e in errs)
    assert any("id missing" in e for e in errs)
