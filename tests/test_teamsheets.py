"""ASM-020 team sheets: one per manager from the synthetic extract, numbers equal the leadership output, own
organisation only, no pay or names, owner never defaults to the manager, board pack gated on issue date."""
import json
import re, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assessment" / "teamsheets"))
sys.path.insert(0, str(ROOT / "assessment"))
import sheets  # noqa: E402
import synthetic  # noqa: E402

PAY = ("base_pay", "compa_ratio", "penetration", "pay_fte", "\"rating\"")  # field names and keys; labels like "no current rating" are fine


def run(tmp_path, issue_on="2026-12-03"):
    rows, _ = synthetic.build()
    lead, issued = sheets.run(rows, tmp_path, "2026-12-01", issue_on)
    return rows, lead, issued


def test_one_sheet_per_manager_with_the_three_checks(tmp_path):
    rows, lead, issued = run(tmp_path)
    managers = {r["manager"] for r in rows if r["manager"] and r["manager"] != r["id"]}
    assert {m["manager"] for m in lead["managers"]} == managers == set(issued)
    for m in lead["managers"]:
        s = m["sheet"]
        for ext in ("md", "html", "json"):
            assert (tmp_path / "sheets" / f"{s}.{ext}").exists()
        assert [ln["check"] for ln in m["lines"]] == ["ORG-01", "ORG-05", "DQ-02"]


def test_sheet_numbers_equal_leadership_output(tmp_path):
    _, lead, _ = run(tmp_path)
    saved = json.loads((tmp_path / "leadership.json").read_text())
    for m in saved["managers"]:
        sheet = json.loads((tmp_path / "sheets" / f"{m['sheet']}.json").read_text())
        assert sheet == m
        md = (tmp_path / "sheets" / f"{m['sheet']}.md").read_text()
        assert f"{m['organisation_size']} people" in md and f"{m['direct_reports']} direct reports" in md


def test_own_organisation_only_and_no_pay_or_names(tmp_path):
    rows, lead, _ = run(tmp_path)
    ids = {r["id"] for r in rows}
    by = {m["manager"]: m for m in lead["managers"]}
    top = max(by.values(), key=lambda m: m["organisation_size"])
    small = min(by.values(), key=lambda m: m["organisation_size"])
    assert small["organisation_size"] < top["organisation_size"]  # each sheet is cut to its own subtree
    for m in lead["managers"]:
        p = tmp_path / "sheets" / m["sheet"]
        for ext in ("md", "html", "json"):
            text = pathlib.Path(f"{p}.{ext}").read_text()
            assert not any(k in text for k in PAY)
            assert not any(f"{int(float(r['base_pay']))}" in text for r in rows if r.get("base_pay"))
            others = {i for i in ids if i != m["manager"] and i in text}
            assert not others, (m["manager"], others)  # no report is named


def test_owner_never_defaults_to_manager(tmp_path):
    _, lead, _ = run(tmp_path)
    for m in lead["managers"]:
        for ln in m["lines"]:
            assert ln["owner"] and ln["why_it_matters"] and ln["what_to_do"]
            assert not re.match(r"manager\b", ln["owner"], re.I)          # never the line manager by default
            if ln["check"] == "ORG-01":
                assert "Organization Administrator" in ln["owner"] and "inferred" in ln["owner"]
            for f, who in ln.get("owner_by_field", {}).items():
                assert who != "owner not yet determined" and "inferred" in who, f


def test_board_pack_waits_for_issue_date(tmp_path):
    run(tmp_path, issue_on="2026-12-10")
    assert sheets.board_pack_allowed(tmp_path, "2026-12-09")[0] is False
    assert sheets.board_pack_allowed(tmp_path, "2026-12-10")[0] is True
    assert sheets.board_pack_allowed(tmp_path / "none", "2026-12-10")[0] is False
    import pytest
    with pytest.raises(ValueError):
        run(tmp_path / "bad", issue_on="12/3/2026")
    issued = json.loads((tmp_path / "issued.json").read_text())
    (tmp_path / "issued.json").write_text(json.dumps(dict(issued, as_of="2025-01-01")))
    assert sheets.board_pack_allowed(tmp_path, "2026-12-11")[0] is False  # issue record from another run
    (tmp_path / "issued.json").write_text(json.dumps(issued))
    issued = json.loads((tmp_path / "issued.json").read_text())
    issued["issued"].pop(next(iter(issued["issued"])))
    (tmp_path / "issued.json").write_text(json.dumps(issued))
    ok, why = sheets.board_pack_allowed(tmp_path, "2026-12-11")
    assert not ok and "no issued sheet" in why


def test_top_manager_matches_the_leadership_pack(tmp_path):
    import engine
    rows, lead, _ = run(tmp_path)
    pack = json.loads((ROOT / "assessment" / "packs" / "people.json").read_text())
    res = {r["id"]: r for r in engine.run_pack(pack, rows, "2026-12-01")["results"]}
    top = max(lead["managers"], key=lambda m: m["organisation_size"])
    assert top["organisation_size"] == len(rows)
    org01 = next(x for x in top["lines"] if x["check"] == "ORG-01")["values"]
    dq02 = next(x for x in top["lines"] if x["check"] == "DQ-02")["values"]
    assert round(org01["metric"], 4) == res["ASM-ORG-01"]["metric"]  # the pack reports 4 decimals
    assert round(dq02["metric"], 4) == res["ASM-DQ-01"]["metric"]


def test_small_teams_show_no_split_and_no_band(tmp_path):
    rows = [{"id": "M", "manager": "", "org": "X", "gender": "F", "grade": "G1", "location": "L", "profile": "P"},
            {"id": "A", "manager": "M", "org": "X", "gender": "", "grade": "G1", "location": "L", "profile": "P"}]
    lead, _ = sheets.run(rows, tmp_path, "2026-12-01", "2026-12-03")
    dq = next(x for x in lead["managers"][0]["lines"] if x["check"] == "DQ-02")
    assert dq["status"] == "too_small" and dq["values"]["missing_by_field"] == {} and dq["values"]["people_missing_any"] is None
    org = next(x for x in lead["managers"][0]["lines"] if x["check"] == "ORG-01")
    assert org["values"]["own_span_narrow"] and "counts as narrow" in org["found"]
    assert sheets.safe(2) == "fewer than 3" and sheets.safe(0) == 0 and sheets.safe(4) == 4


def test_slug_collisions_do_not_overwrite(tmp_path):
    rows = [{"id": "TOP", "manager": ""}, {"id": "W.1", "manager": "TOP"}, {"id": "W_1", "manager": "TOP"},
            {"id": "a", "manager": "W.1"}, {"id": "b", "manager": "W_1"}, {"id": "c", "manager": "NOT-HERE"}]
    lead, _ = sheets.run(rows, tmp_path, "2026-12-01", "2026-12-03")
    names = [m["sheet"] for m in lead["managers"]]
    assert len(names) == len(set(names)) == 3 and lead["managers_not_in_extract"] == 1
