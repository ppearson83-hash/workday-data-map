"""ASM-018 pay transparency readiness: planted gaps are reported, names stay in the HR-only file, the freeze is
reproducible."""
import csv, json, pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "assessment" / "paytransparency"))
import readiness  # noqa: E402
import pt_report as report  # noqa: E402

CAP = json.loads((pathlib.Path(readiness.__file__).parent / "capture_list.json").read_text())


def export(tmp, with_bonus=False, blank_grade_profile="Analyst II"):
    rows = []
    for i in range(24):
        prof = ["Analyst I", "Analyst II", "Engineer I", "Engineer II"][i % 4]
        r = {"id": f"W{i:03}", "name": f"Person {i}", "gender": "F" if i % 2 else "M", "job_profile": prof,
             "job_family": "Finance" if prof.startswith("Analyst") else "Engineering",
             "grade": "G3" if prof.endswith("I") and not prof.endswith("II") else "G4", "mlevel": "Individual",
             "location": "Dublin", "fte": "1", "hire_date": "2022-01-01", "base_pay": str(50000 + i * 1000),
             "allowances": "0", "benefits_in_kind": "0"}
        if with_bonus:
            r["bonus"] = "1000"
        if prof == blank_grade_profile:  # planted incomplete job profile
            r["grade"] = r["job_family"] = ""
        rows.append(r)
    rows[3]["base_pay"] = ""  # planted missing pay value
    p = tmp / "workers.csv"
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return p


def by_id(rep):
    return {r["id"]: r for r in rep["results"]}


def test_capture_list_covers_every_check():
    ids = [c["id"] for c in sorted(CAP["checks"], key=lambda c: c["order"])]
    assert ids[:2] == ["PE-03", "JA-01"] and {"PE-01", "PE-02", "PE-04", "PE-05"} <= set(ids)
    for c in CAP["checks"]:
        assert c["article"] and c["why_it_matters"] and c["fix_hint"]
        for f in c["needs"] + c["pay_components"]:
            assert CAP["fields"][f]["workday"] and CAP["fields"][f]["article"]


def test_planted_missing_component_and_incomplete_profile(tmp_path):
    rep, _ = readiness.run(export(tmp_path), tmp_path / "out", run_date="2026-12-02")
    r = by_id(rep)
    assert [x["id"] for x in rep["results"]][:2] == ["PE-03", "JA-01"]
    assert r["JA-01"]["status"] == "blocked" and r["JA-01"]["incomplete_profiles"] == ["Analyst II"]
    assert r["JA-01"]["blocking"]["profiles missing grade"] == 1
    assert r["PE-03"]["status"] == "blocked" and not rep["categories_can_be_formed"]
    assert "cannot yet be formed" in rep["categories_summary"] and "6 workers missing" in rep["categories_summary"]
    assert "bonus" in r["PE-01"]["not_in_export"]  # the missing pay component
    assert r["PE-01"]["blocking"]["workers missing base pay, annualised"] == 1
    assert r["PE-04"]["status"] == "not_in_export"


def test_counts_only_outside_hr_file(tmp_path):
    out = tmp_path / "out"
    readiness.run(export(tmp_path), out, run_date="2026-12-02")
    shared = [out / "readiness.json", out / "frozen_workers.csv", out / "manifest.json"]
    for p in shared:
        assert "Person " not in p.read_text()
    res = json.loads((out / "readiness.json").read_text())
    for page in (report.render_md(res), report.render_html(res)):
        assert "Person " not in page and "W003" not in page
    hr = list(csv.DictReader(open(out / "hr_only_blockers.csv")))
    assert {"id": "W003", "name": "Person 3", "missing": "base_pay"} in hr
    assert len(hr) == 7  # 6 in the incomplete profile + the missing base pay


def test_freeze_is_reproducible(tmp_path):
    rep1, man1 = readiness.run(export(tmp_path), tmp_path / "a", run_date="2026-12-02")
    rep2, man2 = readiness.run(tmp_path / "a" / "frozen_workers.csv", tmp_path / "b", run_date="2026-12-02")
    assert man1["content_sha256"] == man2["content_sha256"]
    assert man1["result_sha256"] == man2["result_sha256"] and rep1 == rep2
    assert (tmp_path / "a" / "frozen_workers.csv").read_bytes() == (tmp_path / "b" / "frozen_workers.csv").read_bytes()
    assert man1["rule_version"].startswith(CAP["version"]) and man1["reporting_year"] == 2026


def test_ready_export(tmp_path):
    reqs = tmp_path / "reqs.csv"
    reqs.write_text("requisition_id,location,range_min,range_max\nR1,Dublin,40000,50000\nR2,Dublin,,\n")
    rep, _ = readiness.run(export(tmp_path, with_bonus=True, blank_grade_profile=None), tmp_path / "o",
                           reqs_path=reqs, run_date="2026-12-02")
    r = by_id(rep)
    assert rep["categories_can_be_formed"] and r["JA-01"]["status"] == "computable"
    assert rep["categories"] == 4 and rep["categories_reportable"] == 0  # 3 women, 3 men each: too few
    assert r["PE-04"]["blocking"]["requisitions without a pay range"] == 1
    html = report.render_html(rep)
    assert "Why it matters" in html and "<svg" in html


def write(tmp, name, text):
    p = tmp / name
    p.write_bytes(text.encode("utf-8"))
    return p


def test_review_edge_cases(tmp_path):
    import hashlib, pytest
    hdr = "Employee ID,Name,Gender,Job Profile,Job Family,Compensation Grade,Management Level,Base Pay\n"
    rows = [f"E{i},Zürich Łukasz {i},{'W' if i % 2 else 'Mann'},Analyst,Fin,G3,IC,{50000 + i}\n" for i in range(10)]
    rows.append("E10,Solo Chief,Q,Chief Executive Officer,Exec,,Exec,300000\n")  # unrecognised gender, 1-holder profile
    out = tmp_path / "o"
    rep, man = readiness.run(write(tmp_path, "w.csv", hdr + "".join(rows)), out, run_date="2026-12-02")
    r = by_id(rep)
    assert rep["workers"] == 11  # Workday-style headers are understood
    assert r["PE-01"]["blocking"]["workers missing gender"] == 1  # 'Q' blocks; 'W' and 'Mann' are read
    assert r["JA-01"]["incomplete_profiles"] == [] and r["JA-01"]["incomplete_profiles_unnamed"] == 1
    shared = (out / "readiness.json").read_text(encoding="utf-8") + report.render_md(rep, man) + report.render_html(rep, man)
    assert "Chief Executive" not in shared and "Solo" not in shared
    assert hashlib.sha256((out / "frozen_workers.csv").read_bytes()).hexdigest() == man["content_sha256"]
    assert "Solo Chief" in (out / "hr_only_blockers.csv").read_text(encoding="utf-8")
    with pytest.raises(SystemExit):
        readiness.run(write(tmp_path, "d.csv", "id,gender\nW1,F\nW1,M\n"), tmp_path / "d")
    reqs = write(tmp_path, "r.csv", "requisition_id,location,range_min,range_max\n")
    rep2, man2 = readiness.run(export(tmp_path), tmp_path / "r", reqs_path=reqs, run_date="2026-12-02")
    assert by_id(rep2)["PE-04"]["status"] == "blocked" and by_id(rep2)["PE-04"]["not_in_export"] == []
    assert "requisitions" in man2["other_inputs_sha256"]


def test_profile_incomplete_on_any_holder(tmp_path):
    p = write(tmp_path, "w.csv", "id,gender,job_profile,job_family,grade,mlevel\nW1,F,P,Fam,G1,IC\nW2,M,P,Fam,,IC\n")
    r = by_id(readiness.run(p, tmp_path / "o", run_date="2026-12-02")[0])
    assert r["JA-01"]["status"] == "blocked" and r["PE-03"]["status"] == "blocked"
    q = write(tmp_path, "n.csv", "id,gender,grade\nW1,F,G1\n")
    r = by_id(readiness.run(q, tmp_path / "n", run_date="2026-12-02")[0])
    assert r["JA-01"]["status"] == "blocked" and r["JA-01"]["not_in_export"] == ["job_profile"]
