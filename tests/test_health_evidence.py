"""TH-017: evidence holds ids, counts, bands, hashes and timestamps only; person-level lists are restricted."""

import json
import os
import re
import sys
from pathlib import Path

import pytest

from health import evidence, ledger

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backlog" / "health"))
import score as scoring  # noqa: E402

SALT = "inv-salt-for-tests"


@pytest.fixture
def store(tmp_path):
    s = tmp_path / "store"
    s.mkdir()
    return s


@pytest.mark.parametrize("fields", [
    {"worker_name": "Ima Inventedperson"},
    {"worker_id": "Ima Inventedperson"},
    {"iban": "GB82WEST12345698765432"},
    {"bank_hash": "GB82WEST12345698765432"},
    {"note": "anything"},
    {"birth_date": "1980-04-01"},
    {"pay_rate": 52000.0},
    {"salary_metric": 91234},
    {"bank_hash": "40000000123456789012"},
    {"ssn_hash": "1234567890123456"},
])
def test_writer_refuses_names_and_bank_values(store, fields):
    with pytest.raises(evidence.EvidenceRefused):
        evidence.EvidenceWriter(store, SALT).record(fields)


def test_writer_accepts_ids_counts_bands_hashes_and_timestamps(store):
    ok = {"worker_id": "inv-worker-1", "group_ids": ["inv-group-1"], "failing": 3, "population": 40,
          "lag_band": "1-4", "query_hash": "ab" * 8, "extracted_at": "2030-01-02T03:04:05Z", "status": "red"}
    assert evidence.EvidenceWriter(store, SALT).record(ok) == ok


def test_bank_and_tax_keys_are_salted_per_tenant(store):
    a = evidence.EvidenceWriter(store, "inv-tenant-a").hash_key("GB82WEST12345698765432", "bank")
    b = evidence.EvidenceWriter(store, "inv-tenant-b").hash_key("GB82WEST12345698765432", "bank")
    assert a != b and a.startswith("h:") and "GB82" not in a
    import hashlib
    assert a[2:] not in hashlib.sha256(b"bank:GB82WEST12345698765432").hexdigest()


def test_salt_is_kept_outside_the_store(store, monkeypatch):
    monkeypatch.delenv(evidence.SALT_ENV, raising=False)
    evidence.tenant_salt(store)
    path = Path(evidence.salt_path(store))
    assert path.exists() and store not in path.parents
    assert oct(path.stat().st_mode & 0o777) == "0o600"


def _doc(run="run-0001"):
    return {"snapshot": {"run_id": run, "as_of": "2030-01-01", "results": {
        "HC-D-014": {"status": "red", "failing": 2, "population": 9, "evidence": ["aaaa1111bbbb2222", "cccc3333dddd4444"]},
        "HC-C-003": {"status": "red", "failing": 1, "population": 4, "evidence": ["eeee5555ffff6666"]},
        "HC-C-001": {"status": "green", "failing": 0, "population": 9, "evidence": []}}},
        "score": {"score": 600, "band": "Fair"}}


def test_restrict_moves_id_lists_and_keeps_count_and_hash(store):
    doc = evidence.restrict(_doc(), store, today="2030-01-01", people_checks={"HC-D-014"}, salt=SALT)
    r = doc["snapshot"]["results"]["HC-D-014"]
    assert "evidence" not in r and r["evidence_count"] == 2 and re.fullmatch(r"[0-9a-f]{64}", r["evidence_sha256"])
    assert "aaaa1111bbbb2222" not in json.dumps(doc)
    with pytest.raises(PermissionError):
        evidence.read_person_list(store, "run-0001", "HC-D-014", role="board")
    body = evidence.read_person_list(store, "run-0001", "HC-D-014", role="restricted")
    assert body["ids"] == ["aaaa1111bbbb2222", "cccc3333dddd4444"] and body["case"]["owner_role"] == "hr_owner"
    assert oct((store / "restricted/run-0001/HC-D-014.json").stat().st_mode & 0o777) == "0o600"
    assert [c["check_id"] for c in evidence.cases(store, "restricted")] == ["HC-D-014"]
    with pytest.raises(PermissionError):
        evidence.cases(store, "viewer")


def test_purge_keeps_the_ledger_chain_verifiable(store):
    doc = evidence.restrict(_doc(), store, today="2030-01-01", salt=SALT)
    (store.parent / "ledger").mkdir()
    db = ledger.connect(store.parent / "ledger" / "ledger.sqlite")  # away from the store's .keys salt folder
    ledger.append(db, doc)
    assert evidence.purge(store, today="2030-03-01") == []  # inside 90 days
    gone = evidence.purge(store, today="2030-06-01")
    assert len(gone) == 2 and not (store / "restricted/run-0001").exists()
    assert ledger.verify(db)[0] and doc["snapshot"]["results"]["HC-D-014"]["evidence_count"] == 2


def test_person_rows_never_reach_explain_or_public_view(store):
    prev, cur = _doc("run-0001"), _doc("run-0002")
    ids = set(prev["snapshot"]["results"]["HC-D-014"]["evidence"])
    for d in (prev, cur):
        evidence.restrict(d, store, today="2030-01-01", people_checks={"HC-D-014"}, salt=SALT)
    cat = json.loads((ROOT / "backlog/health/checks.json").read_text())
    out = json.dumps(scoring.explain(cat, prev["snapshot"], cur["snapshot"]), default=str)
    assert not any(i in out for i in ids)
    raw = _doc()["snapshot"]["results"]["HC-D-014"]
    view = evidence.public_view(raw)
    assert "evidence" not in view and view["evidence_count"] == 2


def test_score_page_shows_evidence_counts_only():
    page = (ROOT / "health/page.mjs").read_text()
    uses = re.findall(r"\.evidence\b[^;\n]{0,40}", page)
    assert uses and all(re.match(r"\.evidence(\s*&&|\.length)", u) for u in uses), uses


def test_result_fields_go_through_the_allow_list(store):
    doc = _doc()
    doc["snapshot"]["results"]["HC-C-001"]["failing"] = "Ima Inventedperson"
    with pytest.raises(evidence.EvidenceRefused):
        evidence.restrict(doc, store, salt=SALT)


def test_restricted_files_are_owner_only_even_when_rewritten(store):
    w = evidence.EvidenceWriter(store, SALT)
    w.person_list("r1", "HC-D-014", ["aaaa1111bbbb2222"], today="2030-01-01")
    p = store / "restricted/r1/HC-D-014.json"
    p.chmod(0o644)
    w.person_list("r1", "HC-D-014", ["aaaa1111bbbb2222"], today="2030-01-01")
    assert oct(p.stat().st_mode & 0o777) == "0o600"
    (store / "restricted/stray.txt").write_text("x")
    assert evidence.purge(store, today="2030-01-02") == []
