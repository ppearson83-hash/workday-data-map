"""TH-019: the thin HR compliance slice on the synthetic connector pull. Invented data only."""
import json, os, pathlib, re, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "health"))
sys.path.insert(0, str(ROOT / "backlog" / "health"))
import extract  # noqa: E402
import evidence  # noqa: E402
import people_compliance as pc  # noqa: E402
import synthetic_pull  # noqa: E402
import score as scoring  # noqa: E402

SALT = "inv-salt-for-tests-only-0123456789abcdef"
RAW_ID = re.compile(r"\b(?:emp|term|dsr)-\d{3}\b")


def make_store(tmp, settings=synthetic_pull.SLICE_SETTINGS):
    out = tmp / "pull"
    reads = synthetic_pull.write(str(out))
    store = tmp / "store"
    extract.to_store(str(out / "extract"), reads, str(store), "2026-12-01T06:00:00Z")
    if settings is not None:
        (store / "tenant_settings.json").write_text(json.dumps({"settings": settings}))
    return str(store)


@pytest.fixture(scope="module")
def slice_run(tmp_path_factory):
    store = make_store(tmp_path_factory.mktemp("pc"))
    doc = pc.run(store, synthetic_pull.AS_OF, "syn", salt=SALT)
    return store, doc


def test_every_planted_case_is_found_as_counts_by_country(slice_run):
    _, doc = slice_run
    got = {cid: r["by_group"] for cid, r in doc["checks"].items()}
    assert got == synthetic_pull.SLICE_PLANTED
    assert all(r["status"] == "red" for r in doc["checks"].values())
    assert doc["line"] == "people compliance: assessed"
    assert doc["beside"]["HC-C-001"]["failing"] == 1  # leavers with live access, reported beside the slice


def test_person_level_findings_open_one_restricted_case_and_the_result_holds_no_worker_id(slice_run):
    store, doc = slice_run
    cases = evidence.cases(store, "restricted")
    person = {c for c, r in doc["checks"].items() if r.get("case")}
    assert person == {"HC-D-014", "HC-D-015", "HC-D-017", "HC-D-022"}  # HC-D-016 lists requests, not people
    assert sorted(c["check_id"] for c in cases) == sorted(person)
    cat = pc.catalogue()
    for c in cases:
        assert c["owner_role"] == cat[c["check_id"]]["remediation"]["contact_role"]
    for cid in person:
        r = doc["checks"][cid]
        assert r["evidence_count"] == r["failing"] and re.fullmatch(r"[0-9a-f]{64}", r["evidence_sha256"])
    text = json.dumps(doc)
    assert not RAW_ID.search(text)
    # the restricted list holds salted keys, not the raw ids, and only the restricted role reads it
    lst = evidence.read_person_list(store, "syn", "HC-D-015", "restricted")
    assert len(lst["ids"]) == 2 and not RAW_ID.search(json.dumps(lst))
    with pytest.raises(PermissionError):
        evidence.read_person_list(store, "syn", "HC-D-015", "public")
    # what a score page, explain answer or one-pager may show
    for r in doc["checks"].values():
        assert not RAW_ID.search(json.dumps(evidence.public_view(r)))
    path = pc.write(doc, store)
    assert not RAW_ID.search(pathlib.Path(path).read_text())


def test_without_settings_the_tenant_named_checks_are_skipped_and_the_line_says_not_assessed(tmp_path):
    doc = pc.run(make_store(tmp_path, settings=None), synthetic_pull.AS_OF, "syn", salt=SALT)
    assert doc["checks"]["HC-D-015"] == {"status": "skipped", "detail": "needs tenant setting rtw_expiry_field"}
    assert doc["checks"]["HC-D-016"]["status"] == "skipped"
    assert doc["checks"]["HC-D-014"]["status"] == "red"
    assert doc["line"] == "people compliance: not assessed"


def test_a_run_without_the_slice_is_capped_by_the_not_tested_rule():
    cat = json.loads((ROOT / "backlog/health/checks.json").read_text())
    results = {c["id"]: {"status": "green"} for c in cat["checks"]}
    for cid in pc.SLICE:
        results[cid] = {"status": "skipped"}
    sc = scoring.score(cat, {"run_id": "x", "results": results})
    assert "HC-D-014" in sc["not_tested_cap_by"] and sc["cap"] is not None
    assert pc.assessed(results) == "people compliance: not assessed"
    assert "HC-D-014" in sc["not_run"]["line"]


def test_the_slice_needs_no_pay_data_nor_the_pay_transparency_dataset():
    declared = json.dumps({cid: {k: s[k] for k in ("source", "fields", "where", "group")} for cid, s in pc.SLICE.items()})
    assert not re.search(r"(?i)pay|salar|compens|bank|iban|wage|grade|penetration|transparen", declared)
    src = (ROOT / "health/people_compliance.py").read_text()
    assert "paytransparency" not in src
    # only the full pack (TH-008, HC-D-018) opens the frozen ASM-018 dataset; the slice never does
    assert not any(s.get("frozen") for s in pc.SLICE.values()) and pc.PACK["HC-D-018"] == {"frozen": True}


def test_the_store_is_refused_inside_a_repository(slice_run, tmp_path):
    _, doc = slice_run
    with pytest.raises(ValueError):
        pc.write(doc, str(ROOT / "nope"))


def test_the_snapshot_summary_says_whether_people_compliance_was_assessed():
    import snapshot
    md = (ROOT / "health/snapshot.py").read_text()
    assert "_people_line(res)" in md
    assert snapshot._people_line({}) == "people compliance: not assessed"
