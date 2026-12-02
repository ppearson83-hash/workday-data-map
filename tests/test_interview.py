"""ASM-014: a ten-question interview for what the data cannot show; answers skip checks and reorder findings."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "assessment"), str(ROOT / "assessment" / "interview"), str(ROOT / "assessment" / "snapshots"),
                str(ROOT / "assessment" / "boardpack"), str(ROOT / "assessment" / "teamsheets")]
import engine, synthetic, report  # noqa: E402
import interview  # noqa: E402
import store  # noqa: E402

PACK = json.load(open(ROOT / "assessment" / "packs" / "people.json"))
QS = interview.load()


def run(answers=None):
    return engine.run_pack(PACK, synthetic.build()[0], "2026-12-01", salt="fixed", answers=answers)


def test_ten_questions_every_option_explained_and_every_target_real():
    assert len(QS["questions"]) == 10 and len({q["id"] for q in QS["questions"]}) == 10
    targets = {c["id"] for c in PACK["checks"]} | {c["pack"] for c in PACK["checks"]}
    for q in QS["questions"]:
        assert q["text"].endswith("?") and len(q["options"]) >= 2
        for o in q["options"]:
            assert o["label"] and o["why"]
            assert set(o.get("weights", {})) | set(o.get("skip", [])) <= targets, (q["id"], o["value"])
            assert all(w > 0 for w in o.get("weights", {}).values())


def test_an_answer_changes_the_ranking_but_never_a_status():
    plain, ans = run(), run({"Q02": "bad_reports", "Q10": "no", "Q03": "yes"})
    assert [(r["id"], r["status"], r["metric"]) for r in plain["results"]] == \
           [(r["id"], r["status"], r["metric"]) for r in ans["results"]]
    before = [r["id"] for r in interview.rank(plain)]
    after = [r["id"] for r in interview.rank(ans)]
    assert before != after and sorted(before) == sorted(after)
    # data quality is amber (1); weighted 2 x 1.5 (pack) x 1.5 (check) = 4.5 it outranks the unweighted reds (3)
    assert after.index("ASM-DQ-01") < before.index("ASM-DQ-01")
    assert "ASM-DQ-01" in [r["id"] for r in report.top_findings(ans)]
    assert "ASM-DQ-01" not in [r["id"] for r in report.top_findings(plain)]
    assert "ranked by severity and the interview answers" in report.render(ans)


def test_skipped_checks_are_listed_not_silently_dropped():
    r = run({"Q07": "no", "Q05": "no"})
    ids = {x["id"] for x in r["results"]}
    assert not ids & {"ASM-PE-01", "ASM-PE-02", "ASM-PE-03", "ASM-RW-05"}
    assert set(r["interview"]["skipped"]) == {"ASM-PE-01", "ASM-PE-02", "ASM-PE-03", "ASM-RW-05"}
    assert all("Q07" in w or "Q05" in w for w in r["interview"]["skipped"].values())
    md = report.render(r)
    assert "Skipped ASM-PE-02: Q07" in md and "Skipped ASM-RW-05: Q05" in md


@pytest.mark.parametrize("bad,match", [({"Q99": "x"}, "unknown"), ({"Q01": "world_domination"}, "not one of")])
def test_bad_answers_are_refused(bad, match):
    with pytest.raises(ValueError, match=match):
        run(bad)


def test_answers_are_stored_with_the_snapshot(tmp_path, monkeypatch):
    monkeypatch.setenv("WDMAP_TODAY", "2026-12-02")
    answers = {"Q01": "cost", "Q03": "yes"}
    res = run(answers)
    assert res["interview"]["answers"] == answers and res["interview"]["version"] == QS["version"]
    (tmp_path / "answers.json").write_text(json.dumps(answers))
    (tmp_path / "results.json").write_text(json.dumps(res))
    r = store.root(str(tmp_path / "private"))
    sid = store.put(r, "acme people", [tmp_path / "answers.json", tmp_path / "results.json"], freeze_now=True)["id"]
    stored = json.loads(store.read(r, sid, "answers.json"))
    again = run(stored)
    assert again["interview"]["digest"] == json.loads(store.read(r, sid, "results.json"))["interview"]["digest"]
    assert [x["id"] for x in interview.rank(again)] == [x["id"] for x in interview.rank(res)]


def test_board_pack_follows_the_ranking(tmp_path):
    import pack, sheets
    rows = synthetic.build()[0]
    sheets.run(rows, tmp_path, "2026-12-01", "2026-12-02")
    res = run({"Q02": "bad_reports", "Q10": "no", "Q03": "yes", "Q07": "no"})
    doc = pack.build(res, rows, tmp_path, today="2026-12-02")
    assert [f["id"] for f in doc["findings"]] == [r["id"] for r in interview.rank(res)]
    pe = next(p for p in doc["packs"] if p["pack"] == "pay_equity")
    assert pe["level"] == "Skipped by the interview" and pe["skipped"]
    md = pack.markdown(doc)
    assert "## Interview" in md and "Skipped ASM-PE-01" in md
    for text, ids in pack.lines(doc):
        assert ids


def test_ask_on_the_terminal():
    import io
    replies = iter(["2", "", "9", "1"] + [""] * 8)
    out = interview.ask(inp=lambda _: next(replies), out=io.StringIO())
    assert out == {"Q01": "cost", "Q03": "yes"}


def test_skipping_a_check_never_changes_a_maturity_score(tmp_path):
    import pack, sheets
    rows = synthetic.build()[0]
    sheets.run(rows, tmp_path, "2026-12-01", "2026-12-02")
    doc = pack.build(run({"Q05": "no", "Q07": "no"}), rows, tmp_path, today="2026-12-02")
    rw = next(p for p in doc["packs"] if p["pack"] == "reward")
    assert rw["score"] is None and "skipped by the interview" in rw["level"]
    assert "4 more skipped by the interview" in pack.lines(doc)[0][0]
    page = pack.html_page(doc)
    assert "Skipped ASM-PE-01" in page and "Skipped ASM-RW-05" in page


def test_no_change_answers_keep_the_default_order(tmp_path):
    import pack, sheets
    rows = synthetic.build()[0]
    sheets.run(rows, tmp_path, "2026-12-01", "2026-12-02")
    a = pack.build(run(), rows, tmp_path, today="2026-12-02")
    b = pack.build(run({"Q01": "stability", "Q04": "no"}), rows, tmp_path, today="2026-12-02")
    assert [f["id"] for f in a["findings"]] == [f["id"] for f in b["findings"]]


def test_weights_are_capped_and_project_weights_need_no_project_span():
    every = {"Q02": "bad_reports", "Q03": "yes", "Q08": "yes", "Q09": "risk", "Q10": "no", "Q06": "mostly_projects"}
    iv = run(every)["interview"]
    assert max(iv["weights"].values()) <= interview.MAX_WEIGHT
    assert "ASM-ORG-01" not in iv["weights"]                # the synthetic extract carries project span
    rows = [{k: v for k, v in r.items() if k not in ("project_span", "combined_span")} for r in synthetic.build()[0]]
    iv2 = engine.run_pack(PACK, rows, "2026-12-01", salt="fixed", answers=every)["interview"]
    assert iv2["weights"]["ASM-ORG-01"] == 0.5 and iv2["digest"] != iv["digest"]


def test_ask_writes_only_json_to_stdout(capsys):
    replies = iter(["7", "2"] + [""] * 9)
    import builtins
    orig = builtins.input
    builtins.input = lambda prompt="": next(replies)
    try:
        ans = interview.ask()
    finally:
        builtins.input = orig
    out, err = capsys.readouterr()
    assert out == "" and "Pick a number" in err and ans == {"Q01": "cost"}
