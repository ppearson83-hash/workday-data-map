"""FIN-019 keep-your-ledger mode: the journal export contract, its checks, and the Business Central plan.

Pure functions only. Nothing here calls Business Central; the worker that does (and its retry rules) is
described in README.md and reuses migrate/src/bc.js.

    python3 blueprint/finance/ledger_target/ledger_target.py blueprint/finance/ledger_target/examples/*.json
"""
from __future__ import annotations

import base64
import hashlib
import json
import sys
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA = json.loads((HERE / "journal_export.schema.json").read_text())
BC = json.loads((HERE / "business_central.json").read_text())


def export_id(idempotency_key: str) -> str:
    """'FL' + 12 base32 characters of sha256(key): stable, upper case, 14 characters (fits Code[20])."""
    digest = hashlib.sha256(idempotency_key.encode()).digest()
    return "FL" + base64.b32encode(digest).decode()[:12]


def check(record: dict) -> list[str]:
    """Every reason this record must not be sent. An empty list means it may go to any ledger target."""
    import jsonschema

    problems = [f"schema: {e.json_path}: {e.message}" for e in jsonschema.Draft202012Validator(SCHEMA).iter_errors(record)]
    if problems:
        return problems
    h, lines = record["header"], record["lines"]
    if record["export_id"] != export_id(record["idempotency_key"]):
        problems.append("export_id is not derived from idempotency_key")
    if not h["accounting_date"].startswith(h["period"]):
        problems.append(f"accounting_date {h['accounting_date']} is outside period {h['period']}")
    if record["idempotency_key"].split(":")[1] != h["source_document"]["id"]:
        problems.append("idempotency_key does not name the source document id")
    debit = credit = Decimal(0)
    for line in lines:
        d, c = Decimal(line["debit"]), Decimal(line["credit"])
        if (d == 0) == (c == 0):
            problems.append(f"line {line['line_no']}: exactly one of debit and credit must be non-zero")
        debit, credit = debit + d, credit + c
    if debit != credit:
        problems.append(f"journal does not balance: debits {debit}, credits {credit}")
    if len({line["line_no"] for line in lines}) != len(lines):
        problems.append("line_no repeats")
    return problems


def bc_plan(record: dict, mapping: dict = BC) -> dict:
    """The Business Central journal lines and dimension set lines for one record, or the mapping gaps that stop it."""
    accounts, dims = mapping["account_map"], mapping["dimension_map"]
    gaps = sorted({f"account {line['account']} has no Business Central account" for line in record["lines"] if line["account"] not in accounts}
                  | {f"dimension {t} has no Business Central dimension" for line in record["lines"] for t in line["dimensions"] if t not in dims})
    if gaps:
        return {"status": "rejected", "reason": "mapping_missing", "problems": gaps}
    h = record["header"]
    lines = []
    for line in record["lines"]:
        lines.append({
            "journalLine": {
                "lineNumber": line["line_no"] * 10000,
                "accountType": "G/L Account",
                "accountNumber": accounts[line["account"]],
                "postingDate": h["accounting_date"],
                "documentNumber": record["export_id"],
                "externalDocumentNumber": h["source_document"]["number"][:35],
                "amount": str(Decimal(line["debit"]) - Decimal(line["credit"])),
                "description": line["description"][:100],
                "comment": record["idempotency_key"],
            },
            "dimensionSetLines": [{"code": dims[t], "valueCode": v} for t, v in sorted(line["dimensions"].items())],
        })
    return {"status": "ready", "journal": mapping["batch"]["journal_code"]["value"], "duplicate_check": f"generalLedgerEntries?$filter=documentNumber eq '{record['export_id']}'", "lines": lines}


def main(paths: list[str]) -> int:
    bad = 0
    for p in paths:
        record = json.loads(Path(p).read_text())
        problems = check(record)
        print(f"{p}: {'ok' if not problems else 'REJECTED'}")
        for problem in problems:
            print(f"  - {problem}")
        bad += bool(problems)
        if not problems:
            print(json.dumps(bc_plan(record), indent=1))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
