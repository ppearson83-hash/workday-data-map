"""ASM-020 team sheets: one per manager from the synthetic extract, numbers equal the leadership output, own
organisation only, no pay or names, owner never defaults to the manager, board pack gated on issue date."""
import json, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assessment" / "teamsheets"))
sys.path.insert(0, str(ROOT / "assessment"))
import sheets  # noqa: E402
import synthetic  # noqa: E402

PAY = ("base_pay", "compa_ratio", "penetration", "pay_fte", "rating")  # field names; prose may say "salary"


def run(tmp_path, issue_on="2026-12-03"):
    rows, _ = synthetic.build()
    lead, issued = sheets.run(rows, tmp_path, "2026-12-01", issue_on)
    return rows, lead, issued


def test_one_sheet_per_manager_with_the_three_checks(tmp_path):
    rows, lead, issued = run(tmp_path)
    managers = {r["manager"] for r in rows if r["manager"] and r["manager"] != r["id"]}
    assert {m["manager"] for m in lead["managers"]} == managers == set(issued)
    for m in lead["managers"]:
        s = sheets.slug(m["manager"])
        for ext in ("md", "html", "json"):
            assert (tmp_path / "sheets" / f"{s}.{ext}").exists()
        assert [ln["check"] for ln in m["lines"]] == ["ORG-01", "ORG-05", "DQ-02"]


def test_sheet_numbers_equal_leadership_output(tmp_path):
    _, lead, _ = run(tmp_path)
    saved = json.loads((tmp_path / "leadership.json").read_text())
    for m in saved["managers"]:
        sheet = json.loads((tmp_path / "sheets" / f"{sheets.slug(m['manager'])}.json").read_text())
        assert sheet == m
        md = (tmp_path / "sheets" / f"{sheets.slug(m['manager'])}.md").read_text()
        assert f"{m['organisation_size']} people" in md and f"{m['direct_reports']} direct reports" in md


def test_own_organisation_only_and_no_pay_or_names(tmp_path):
    rows, lead, _ = run(tmp_path)
    ids = {r["id"] for r in rows}
    by = {m["manager"]: m for m in lead["managers"]}
    top = max(by.values(), key=lambda m: m["organisation_size"])
    small = min(by.values(), key=lambda m: m["organisation_size"])
    assert small["organisation_size"] < top["organisation_size"]  # each sheet is cut to its own subtree
    for m in lead["managers"]:
        p = tmp_path / "sheets" / sheets.slug(m["manager"])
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
            assert ln["owner"] == "owner not yet determined" and ln["why_it_matters"] and ln["what_to_do"]


def test_board_pack_waits_for_issue_date(tmp_path):
    run(tmp_path, issue_on="2026-12-10")
    assert sheets.board_pack_allowed(tmp_path, "2026-12-09")[0] is False
    assert sheets.board_pack_allowed(tmp_path, "2026-12-10")[0] is True
    assert sheets.board_pack_allowed(tmp_path / "none", "2026-12-10")[0] is False
    issued = json.loads((tmp_path / "issued.json").read_text())
    issued["issued"].pop(next(iter(issued["issued"])))
    (tmp_path / "issued.json").write_text(json.dumps(issued))
    ok, why = sheets.board_pack_allowed(tmp_path, "2026-12-11")
    assert not ok and "no issued sheet" in why
