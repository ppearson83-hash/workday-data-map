"""SEC-025: the write ledger's SQLite schema keeps records append-only.

Runs the exact statements the Durable Object runs (LEDGER_SCHEMA in mcp/ledger.js) in SQLite, and shows an insert
works while UPDATE and DELETE fail, and that the subject search treats underscores in references literally.
"""
import json
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs node to read mcp/ledger.js")


def schema():
    out = subprocess.run(["node", "--input-type=module", "-e",
                          "import { LEDGER_SCHEMA, LEDGER_FIELDS } from './mcp/ledger.js';"
                          "console.log(JSON.stringify({ s: LEDGER_SCHEMA, f: LEDGER_FIELDS }))"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return json.loads(out)


@pytest.fixture()
def db():
    spec = schema()
    con = sqlite3.connect(":memory:")
    for stmt in spec["s"]:
        con.execute(stmt)
    cols = spec["f"] + ["prev_hash", "hash"]

    def add(i, refs):
        row = {c: None for c in cols}
        row.update(recorded_at=f"2026-12-02T00:00:0{i}Z", event_type="tenant_write.sent", actor_person_id="wdp_" + "0" * 24,
                   tenant="t", tool="tenant_soap_call", subject_refs=json.dumps(refs), outcome="ok", prev_hash="p", hash=f"h{i}")
        con.execute(f"INSERT INTO write_record ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [row[c] for c in cols])

    add(1, ["Worker Employee_ID=21001"])
    add(2, ["Worker EmployeeXID=21001"])
    return con


def test_insert_works_update_and_delete_fail(db):
    assert db.execute("SELECT count(*) FROM write_record").fetchone()[0] == 2
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        db.execute("UPDATE write_record SET outcome = 'refused'")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        db.execute("DELETE FROM write_record")
    with pytest.raises(sqlite3.IntegrityError):  # hash is UNIQUE: a record can't be replayed into the chain
        db.execute("INSERT INTO write_record (recorded_at, event_type, actor_person_id, tenant, tool, subject_refs, outcome, prev_hash, hash)"
                   " VALUES ('x','tenant_write.sent','unknown','t','x','[]','ok','p','h1')")
    assert db.execute("SELECT count(*) FROM write_record").fetchone()[0] == 2


def test_subject_search_escapes_wildcards(db):
    # The same LIKE ... ESCAPE the ledger's find() builds: '_' must match only an underscore.
    term = "Employee_ID=21001"
    pattern = "%" + "".join("\\" + c if c in "\\%_" else c for c in term) + "%"
    rows = db.execute("SELECT hash FROM write_record WHERE subject_refs LIKE ? ESCAPE '\\'", [pattern]).fetchall()
    assert rows == [("h1",)]
