"""ASM-021: span and data-quality findings made fair: project span beside line span, team annotations that are
always listed, and missing data attributed to the role that can edit it."""
import copy
import csv
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "assessment"), str(ROOT / "assessment" / "teamsheets"), str(ROOT / "assessment" / "attribution")]
import engine, synthetic, report, report_html  # noqa: E402
import sheets  # noqa: E402
import build as attribution  # noqa: E402

PACK = json.load(open(ROOT / "assessment" / "packs" / "people.json"))
PLANTED = "W0092"   # synthetic manager of one who also manages customer projects with 14 members
ANN = {"team": PLANTED, "kind": "player_coach", "reason": "Leads delivery on four customer projects as well as the team",
       "author": "HR Partner", "date": "2026-11-20"}


def run(rows=None, anns=None):
    return engine.run_pack(PACK, rows or synthetic.build()[0], "2026-12-01", salt="fixed", annotations=anns)


def res(r, i):
    return next(x for x in r["results"] if x["id"] == i)


def test_planted_manager_has_more_project_than_line_span():
    w = {r["id"]: r for r in engine.derive(engine.normalise(synthetic.build()[0]))}[PLANTED]
    assert (w["span"], w["project_span"], w["combined_span"]) == (1, 14, 15)


def test_narrow_span_findings_show_project_span_beside_line_span():
    r = run()
    o2 = res(r, "ASM-ORG-02")
    assert o2["status"] == "red"
    side = {b["measure"]: b["value"] for b in o2["beside"]}
    assert side["managers of one on line span"] == o2["metric"] == 3
    assert side["of these, also leading a project team"] == 1
    for i in ("ASM-ORG-01", "ASM-ORG-05"):
        assert res(r, i)["beside"]
    md = report.render(r)
    sec = md.split("Managers of one")[1].split("###")[0]
    assert "project span" in sec.lower() and "of these, also leading a project team: fewer than 5" in sec
    assert "also leading a project team: fewer than 5" in md.split("## Key insights")[1].split("## Scorecard")[0]
    ev = {e["project_span"] for e in o2["evidence_detail"]}          # restricted: each hashed manager with both spans
    assert ev == {0, 14} and all(e["span"] == 1 and e["worker"] in o2["evidence"] for e in o2["evidence_detail"])
    assert "also leading a project team" in report_html.render(r)


def test_team_sheet_shows_both_numbers_for_the_planted_manager(tmp_path):
    lead, _ = sheets.run(synthetic.build()[0], tmp_path, "2026-12-01", "2026-12-02")
    m = next(x for x in lead["managers"] if x["manager"] == PLANTED)
    org = next(x for x in m["lines"] if x["check"] == "ORG-01")
    assert org["values"]["own_span"] == 1 and org["values"]["own_project_span"] == 14
    assert "lead 14 people on customer projects" in org["found"]


def test_without_project_data_the_finding_says_so():
    rows = [{k: v for k, v in r.items() if k != "project_span"} for r in synthetic.build()[0]]
    o2 = res(run(rows), "ASM-ORG-02")
    assert "beside" not in o2 and "no project span" in o2["beside_note"]
    assert "no project span" in report.render(run(rows))


def test_annotation_appears_next_to_its_finding_and_never_changes_it(tmp_path):
    plain, ann = run(), run(anns=[ANN])
    for a, b in zip(plain["results"], ann["results"]):
        assert (a["metric"], a["status"]) == (b["metric"], b["status"])
    o2 = res(ann, "ASM-ORG-02")
    assert o2["annotated"] == 1 and o2["annotations"][0]["reason"] == ANN["reason"]
    assert o2["annotations"][0]["team"] != PLANTED                 # restricted: hashed, never the id
    assert ann["annotated_teams"][0]["findings"] == ["ASM-ORG-01", "ASM-ORG-02"]
    md = report.render(ann)
    assert "Annotated player-coach by HR Partner on 2026-11-20" in md and "Still counted above" in md
    assert "## Annotated teams" in md and "1 team(s) carry an annotation" in md
    lead, _ = sheets.run(synthetic.build()[0], tmp_path, "2026-12-01", "2026-12-02", [ANN])
    m = next(x for x in lead["managers"] if x["manager"] == PLANTED)
    assert next(x for x in m["lines"] if x["check"] == "ORG-01")["annotation"]["author"] == "HR Partner"
    assert "Annotation (player-coach, by HR Partner" in (tmp_path / "sheets" / f"{PLANTED}.md").read_text()


def test_unmatched_annotations_are_still_listed():
    other = dict(ANN, team="W0001", kind="task_based", reason="Executive team is reviewed every year")
    r = run(anns=[ANN, other])
    assert len(r["annotated_teams"]) == 2
    assert [a["findings"] for a in r["annotated_teams"] if a["kind"] == "task_based"] == [[]]
    assert "matches no current finding" in report.render(r)


@pytest.mark.parametrize("bad,match", [
    ({"kind": "exempt"}, "kind must be"), ({"reason": ""}, "needs reason"), ({"author": " "}, "needs author"),
    ({"date": "2026-12-05"}, "after the snapshot"), ({"team": "NOPE"}, "not in the extract"),
    ({"reason": "because"}, "at least 15"), ({"reason": "Moved under W0002 after the restructure"}, "worker id"),
    ({"author": "W0002"}, "worker id"), ({"team": "W0093"}, "leads nobody"),
])
def test_annotations_are_checked(bad, match):
    with pytest.raises(ValueError, match=match):
        run(anns=[dict(ANN, **bad)])
    with pytest.raises(ValueError, match="more than one"):
        run(anns=[ANN, ANN])


def test_missing_data_is_attributed_to_the_role_that_can_edit_it():
    dq = res(run(), "ASM-DQ-01")
    att = {a["field"]: a for a in dq["attribution"]}
    assert set(att) == {d["field"] for d in dq["detail"] if d["missing"]}
    assert att["no gender"]["roles"][0] == "Employee As Self" and att["no gender"]["self_service"]
    for a in att.values():
        assert a["roles"] and a["chain_id"] and a["basis"] == "inferred" and "Inferred" in a["note"]
    md = report.render(run())
    assert "may start the process that sets it (Change Personal Information) are Employee As Self" in md
    assert "inferred from the map" in md


def test_attribution_is_rebuilt_from_the_map():
    on_disk = json.loads((ROOT / "assessment" / "attribution" / "roles.json").read_text())
    assert on_disk == json.loads(json.dumps(attribution.build())), "run python3 assessment/attribution/build.py"
    chain_ids = {r[0] for r in __import__("duckdb").sql(f"select id from '{ROOT / 'data' / 'chain.parquet'}'").fetchall()}
    assert {e["chain_id"] for e in on_disk["entries"].values()} <= chain_ids


def test_catalogue_names_the_project_side_source():
    rows = {r["check_id"]: r for r in csv.DictReader(open(ROOT / "kb" / "library" / "assessment" / "checks.csv"))}
    for c in ("ORG-01", "ORG-04"):
        assert "project_span" in rows[c]["data_needed"] and "PSA-018" in rows[c]["data_needed"]
        assert "project_resource_plan_detail" in rows[c]["tables"]


def test_combined_span_is_never_estimated_and_is_bounded():
    rows = [{k: v for k, v in r.items() if k != "combined_span"} for r in synthetic.build()[0]]
    w = {r["id"]: r for r in engine.derive(engine.normalise(rows))}[PLANTED]
    assert w["project_span"] == 14 and w["combined_span"] is None
    side = {b["measure"] for b in res(run(rows), "ASM-ORG-02")["beside"]}
    assert not any("combined" in m for m in side)
    bad = [dict(r, combined_span=10) if r["id"] == PLANTED else r for r in synthetic.build()[0]]
    with pytest.raises(ValueError, match="combined_span"):
        run(bad)


def test_board_pack_needs_the_same_annotations_as_the_sheets(tmp_path):
    sys.path.insert(0, str(ROOT / "assessment" / "boardpack"))
    import pack
    rows = synthetic.build()[0]
    sheets.run(rows, tmp_path, "2026-12-01", "2026-12-02")            # sheets issued without the annotation
    with pytest.raises(pack.BoardPackBlocked, match="different team annotations"):
        pack.build(run(anns=[ANN]), rows, tmp_path, today="2026-12-02")
    sheets.run(rows, tmp_path, "2026-12-01", "2026-12-02", [ANN])
    doc = pack.build(run(anns=[ANN]), rows, tmp_path, today="2026-12-02")
    assert doc["annotations"]["teams"] == "fewer than 5"
    assert all(f["annotated"] in (0, "fewer than 5") for f in doc["findings"])
    assert "by HR Partner" not in json.dumps(doc) and "Leads delivery" not in json.dumps(doc)   # no author or reason
