"""TH-011: append-only, hash-chained evidence ledger. Synthetic snapshots only."""

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from health import ledger

ROOT = Path(__file__).resolve().parents[1]


def snap(run_id, day, green=True, score=700):
    status = "green" if green else "red"
    return {"snapshot": {"run_id": run_id, "as_of": f"2030-01-{day:02d}", "results": {
                "HC-X-001": {"status": status, "metric": 0, "population": 10, "failing": 0 if green else 2,
                             "evidence": ["inv-id-1"], "sources": [{"file": "calls/a.json", "rows": 10}]},
                "HC-X-002": {"status": "skipped", "evidence": [], "sources": []}}},
            "score": {"score": score, "band": "Fair", "cap": None, "coverage": {"overall": 0.5},
                      "catalogue_version": "0.3", "scoring_version": "1"}}


@pytest.fixture
def db(tmp_path):
    d = ledger.connect(tmp_path / "ledger.sqlite")
    for i, day in enumerate((1, 2, 3), 1):
        ledger.append(d, snap(f"run-{i:04d}", day, green=i != 2, score=700 + i))
    return d


def test_chain_verifies(db):
    assert ledger.verify(db) == (True, None, "ok 3 runs")


@pytest.mark.parametrize("table", ledger.TABLES)
def test_update_and_delete_are_refused(db, table):
    for sql in (f"update {table} set run_id = 'x'", f"delete from {table}"):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            db.execute(sql)


def _tamper(db, sql):
    db.execute("drop trigger results_no_update")
    db.execute("drop trigger scores_no_update")
    db.execute(sql)


def test_changed_evidence_hash_names_the_first_broken_run(db):
    _tamper(db, "update results set evidence_sha256 = 'f' || substr(evidence_sha256, 2) where run_id = 'run-0002'")
    ok, broken, _ = ledger.verify(db)
    assert not ok and broken == "run-0002"


def test_changed_result_and_score_break_the_chain(db):
    _tamper(db, "update results set status = 'green' where run_id = 'run-0002' and check_id = 'HC-X-001'")
    assert ledger.verify(db)[1] == "run-0002"


def test_changed_score_breaks_the_chain(tmp_path):
    d = ledger.connect(tmp_path / "l.sqlite")
    ledger.append(d, snap("a", 1)); ledger.append(d, snap("b", 2))
    _tamper(d, "update scores set score = 850 where run_id = 'a'")
    assert ledger.verify(d)[1] == "a"


def test_export_verifies_with_the_stdlib_script_on_a_clean_copy(db, tmp_path):
    doc = ledger.export(db, since="2030-01-02", until="2030-01-03")
    assert [r["run_id"] for r in doc["runs"]] == ["run-0002", "run-0003"]
    assert doc["chain"]["anchor_sha256"] != ledger.GENESIS
    clean = tmp_path / "clean"; clean.mkdir()
    (clean / "ledger_verify.py").write_text((ROOT / "health/ledger_verify.py").read_text())
    (clean / "export.json").write_text(json.dumps(doc))
    run = lambda: subprocess.run([sys.executable, "-I", "ledger_verify.py", "export.json"], cwd=clean,
                                 capture_output=True, text=True)
    out = run()
    assert out.returncode == 0 and out.stdout.strip() == "ok 2 runs"
    doc["results"][0]["evidence_sha256"] = "0" * 64
    (clean / "export.json").write_text(json.dumps(doc))
    out = run()
    assert out.returncode == 1 and "run-0002" in out.stdout


def test_evidence_values_are_not_stored(db):
    dump = "\n".join(db.iterdump())
    assert "inv-id-1" not in dump and "calls/a.json" not in dump


def test_store_and_export_refuse_the_repository(tmp_path):
    with pytest.raises(ledger.LedgerError, match="SEC-003"):
        ledger.connect(ROOT / "public" / "ledger.sqlite")
    d = tmp_path / "l.sqlite"
    ledger.main(["verify", str(d)])
    assert ledger.main(["export", str(d), str(ROOT / "ledger-export.json")]) == 1
    assert not (ROOT / "ledger-export.json").exists()


def test_cli_append_verify(tmp_path, capsys):
    files = []
    for i in (1, 2):
        p = tmp_path / f"{i}.json"; p.write_text(json.dumps(snap(f"r{i}", i))); files.append(str(p))
    d = str(tmp_path / "l.sqlite")
    assert ledger.main(["append", d, *files]) == 0
    assert ledger.main(["verify", d]) == 0
    assert "ok 2 runs" in capsys.readouterr().out


def test_export_of_a_backfilled_ledger_keeps_the_chain(tmp_path):
    d = ledger.connect(tmp_path / "l.sqlite")
    for rid, day in (("a", 5), ("b", 1), ("c", 6)):
        ledger.append(d, snap(rid, day))
    doc = ledger.export(d, since="2030-01-02")
    assert [r["run_id"] for r in doc["runs"]] == ["a", "b", "c"]
    assert [r["run_id"] for r in ledger.export(d, until="2030-01-04")["runs"]] == ["b"]


def test_a_rebuilt_chain_fails_against_a_head_kept_elsewhere(tmp_path, capsys):
    path = tmp_path / "l.sqlite"
    d = ledger.connect(path)
    head = ledger.append(d, snap("a", 1))["run_sha256"]
    for t in ledger.TABLES:
        d.execute(f"drop trigger {t}_no_delete")
    for t in ("results", "scores", "runs"):
        d.execute(f"delete from {t}")
    d.commit()
    ledger.append(d, snap("a", 1, green=False))
    assert ledger.main(["verify", str(path)]) == 0  # internally consistent
    assert ledger.main(["verify", str(path), "--head", head]) == 1
    assert "rebuilt" in capsys.readouterr().out


def test_ledger_refuses_any_repository(tmp_path):
    (tmp_path / "other" / ".git").mkdir(parents=True)
    with pytest.raises(ledger.LedgerError):
        ledger.connect(tmp_path / "other" / "deep" / "l.sqlite")
