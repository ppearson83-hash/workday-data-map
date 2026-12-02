"""ASM-013 market pay import: survey rows map to job profiles with unmatched rows listed; ranges compare to market."""
import json, pathlib, shutil, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assessment" / "market"))
import market  # noqa: E402

S = ROOT / "assessment" / "market" / "sample"


def test_sample_survey_maps_with_unmatched_listed(tmp_path):
    res = market.run(S / "survey.csv", S / "profiles.csv", S / "ranges.csv", tmp_path, S / "mapping.csv")
    by = {m["job_profile"]: m for m in res["matched"]}
    assert by["Financial Analyst"]["matched_by"] == "title"
    assert by["Sr Financial Analyst"]["survey_job_code"] == "FIN-200"  # 'Sr' normalises to 'Senior'
    assert by["People Partner"]["matched_by"] == "mapping file"
    assert [p["job_profile"] for p in res["unmatched_profiles"]] == ["Office Manager"]
    assert [s["survey_job_code"] for s in res["unmatched_survey_rows"]] == ["OPS-900"]
    md = (tmp_path / "market.md").read_text()
    assert "Office Manager" in md and "OPS-900" in md


def test_ranges_compare_to_market(tmp_path):
    res = market.run(S / "survey.csv", S / "profiles.csv", S / "ranges.csv", tmp_path, S / "mapping.csv")
    by = {c["job_profile"]: c for c in res["comparison"]}
    assert by["Sr Financial Analyst"]["status"] == "below_market" and by["Sr Financial Analyst"]["midpoint_to_p50"] == 0.85
    assert by["Financial Analyst"]["status"] == "competitive"
    assert res["basis"]["id"] == "BM-MKT-01" and res["basis"]["tolerance"] == 0.1 and res["library_version"]


def test_currency_mismatch_and_bad_mapping(tmp_path):
    for f in ("survey.csv", "profiles.csv", "ranges.csv"):
        shutil.copy(S / f, tmp_path / f)
    (tmp_path / "ranges.csv").write_text((S / "ranges.csv").read_text().replace("G3,48000,58000,68000,EUR", "G3,48000,58000,68000,USD"))
    (tmp_path / "mapping.csv").write_text("job_profile,survey_job_code\nPeople Partner,NOPE\n")
    res = market.run(tmp_path / "survey.csv", tmp_path / "profiles.csv", tmp_path / "ranges.csv", tmp_path / "o", tmp_path / "mapping.csv")
    by = {c["job_profile"]: c for c in res["comparison"]}
    assert by["Financial Analyst"]["status"] == "not_compared" and "USD" in by["Financial Analyst"]["note"]
    reasons = {p["job_profile"]: p["reason"] for p in res["unmatched_profiles"]}
    assert "unknown survey code NOPE" in reasons["People Partner"]
