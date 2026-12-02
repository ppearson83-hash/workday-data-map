"""ASM-024: the private runner issues team sheets first, then builds the board pack, inside the store only."""
import csv
import re
import json
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "assessment"), str(ROOT / "assessment" / "connector")]
import engine, synthetic  # noqa: E402
import run_board  # noqa: E402

PEOPLE = json.load(open(ROOT / "assessment" / "packs" / "people.json"))


@pytest.fixture
def store(tmp_path):
    rows = synthetic.build()[0]
    cols = list(rows[0])
    (tmp_path / "shaped").mkdir()
    with open(tmp_path / "shaped" / "people.tsv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, cols, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows({c: "" if r[c] is None else r[c] for c in cols} for r in rows)
    res = engine.run_pack(PEOPLE, engine.read_tsv(tmp_path / "shaped" / "people.tsv"), "2026-12-01", salt="fixed")
    (tmp_path / "results").mkdir()
    (tmp_path / "results" / "people.json").write_text(json.dumps(res))
    return tmp_path


def test_pack_refused_before_sheets_then_built(store):
    with pytest.raises(run_board.Refused, match="no team sheets"):
        run_board.board_pack(store, "2026-12-02")
    run_board.issue_sheets(store, "2026-12-02")
    written = run_board.board_pack(store, "2026-12-02")
    assert written == ["boardpack/pack.md", "boardpack/pack.html"]
    md = (store / "boardpack" / "pack.md").read_text()
    assert md.count("- Who can fix: ") == md.count("- Why it matters: ") == md.count("- What to do: ") > 0
    for p in [store / "boardpack", *(store / "boardpack").iterdir(), store / "sheets" / "issued.json"]:
        assert stat.S_IMODE(p.stat().st_mode) & 0o077 == 0, p


def test_refuses_a_future_date_and_a_store_in_the_repo(store):
    with pytest.raises(run_board.Refused, match="after the real date"):
        run_board.board_pack(store, "2999-01-01")
    with pytest.raises(run_board.Refused):
        run_board.issue_sheets(ROOT / "assessment", "2026-12-02")


def test_missing_results_are_refused(tmp_path):
    with pytest.raises(run_board.Refused, match="run_local.py"):
        run_board.board_pack(tmp_path, "2026-12-02")


def _annotate(store):
    (store / "annotations.json").write_text(json.dumps(json.load(open(ROOT / "assessment" / "sample" / "annotations.json"))))


def test_annotations_are_refused_before_any_sheet_when_findings_lack_them(store):
    _annotate(store)
    with pytest.raises(run_board.Refused, match="rerun run_local.py"):
        run_board.issue_sheets(store, "2026-12-02")
    assert not (store / "sheets").exists()


def test_annotated_findings_and_sheets_make_a_pack(store):
    _annotate(store)
    anns = json.loads((store / "annotations.json").read_text())
    res = engine.run_pack(PEOPLE, engine.read_tsv(store / "shaped" / "people.tsv"), "2026-12-01", salt="fixed", annotations=anns)
    (store / "results" / "people.json").write_text(json.dumps(res))
    run_board.issue_sheets(store, "2026-12-02")
    assert run_board.board_pack(store, "2026-12-02")


def test_changed_extract_after_issue_is_refused(store):
    run_board.issue_sheets(store, "2026-12-02")
    tsv = store / "shaped" / "people.tsv"
    tsv.write_text(tsv.read_text() + "")  # unchanged: still builds
    assert run_board.board_pack(store, "2026-12-02")
    res = json.loads((store / "results" / "people.json").read_text())
    res["library_version"] = "changed"
    (store / "results" / "people.json").write_text(json.dumps(res))
    with pytest.raises(run_board.Refused, match="changed after the team sheets"):
        run_board.board_pack(store, "2026-12-02")


def test_bad_dates_are_refused(store):
    with pytest.raises(run_board.Refused, match="YYYY-MM-DD"):
        run_board.issue_sheets(store, "2/12/2026")
    with pytest.raises(run_board.Refused, match="before the snapshot"):
        run_board.issue_sheets(store, "2026-11-30")


def test_main_prints_no_counts(store, capsys):
    assert run_board.main(["pack", str(store), "--today", "2026-12-02"]) == 1
    assert run_board.main(["sheets", str(store), "--issue-on", "2026-12-02"]) == 0
    assert run_board.main(["pack", str(store), "--today", "2026-12-02"]) == 0
    out = capsys.readouterr()
    assert not re.search(r"\d", re.sub(r"\d{4}-\d{2}-\d{2}", "", out.out + out.err))
    for p in (store / "sheets").rglob("*"):
        assert stat.S_IMODE(p.stat().st_mode) & 0o077 == 0, p


def test_sample_pack_is_current(tmp_path):
    """The published sample is rebuilt from the synthetic tenant with the sample annotations and answers."""
    sys.path.insert(0, str(ROOT / "assessment" / "boardpack"))
    sys.path.insert(0, str(ROOT / "assessment" / "teamsheets"))
    import pack, sheets  # noqa: E401
    A = ROOT / "assessment" / "sample"
    rows = synthetic.build()[0]
    anns, ans = json.load(open(A / "annotations.json")), json.load(open(A / "answers.json"))
    res = engine.run_pack(PEOPLE, rows, "2026-12-01", annotations=anns, answers=ans)
    sheets.run(rows, tmp_path, "2026-12-01", "2026-12-02", anns)
    d = pack.build(res, rows, tmp_path, "2026-12-02")
    S = ROOT / "assessment" / "boardpack" / "sample"
    assert pack.markdown(d) == (S / "pack.md").read_text()
    assert pack.html_page(d) == (S / "pack.html").read_text()
