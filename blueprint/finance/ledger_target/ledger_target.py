"""FIN-019 keep-your-ledger mode: the journal export contract, its checks, and the Business Central plan.

Pure functions only. Nothing here calls Business Central; the worker that does (and its retry rules) is
described in README.md and reuses migrate/src/bc.js.

    python3 blueprint/finance/ledger_target/ledger_target.py [--ledger-map <file>] blueprint/finance/ledger_target/examples/*.json

The plan reads the company's ledger map, by default migrate/config/ledger_map.json: the same file the migration uses.
"""
from __future__ import annotations

import base64
import hashlib
import json
import sys
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
# INT-024: the one company ledger map the migration and this export both read (business_central.json's maps are an
# example in the same shape, used only by tests that pass it on purpose).
SHARED_LEDGER_MAP = HERE.parents[2] / "migrate" / "config" / "ledger_map.json"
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


def map_account(ledger_map: dict, account) -> str:
    """INT-024: one account through a ledger map, exactly as the migration resolves it (migrate/src/ledgermap.js
    mapAccount): a listed code, else the same code when account_map._default is "same_code" (unless that code is
    the target of a listed one, which would merge two accounts). A LookupError says why there is no account."""
    a, account = ledger_map["account_map"], str(account)
    if account in a and not account.startswith("_"):
        return a[account]
    if a.get("_default") == "same_code":
        if any(not k.startswith("_") and v == account for k, v in a.items()):
            raise LookupError("ledger map: an unlisted account has the same code as a mapped target")
        return account
    raise LookupError("ledger map: an account has no Business Central account (account_map)")


def map_dimension(ledger_map: dict, dimension_type) -> str:
    """INT-024: one dimension type through a ledger map, as migrate/src/ledgermap.js mapDimension does."""
    d, t = ledger_map["dimension_map"], str(dimension_type)
    if t in d and not t.startswith("_"):
        return d[t]
    raise LookupError(f'ledger map: dimension "{t}" has no Business Central dimension (dimension_map)')


def load_ledger_map(path) -> dict:
    """A company's ledger map file (migrate/config/ledger_map*.json): the one mapping both the migration and this
    export use for that company. Its account_map and dimension_map replace the example ones in business_central.json."""
    m = json.loads(Path(path).read_text())
    return {**BC, "account_map": m["account_map"], "dimension_map": m["dimension_map"]}


def _resolve(fn, ledger_map, value):
    try:
        return fn(ledger_map, value)
    except LookupError:
        return None


def bc_plan(record: dict, mapping: dict = BC) -> dict:
    """The Business Central journal lines and dimension set lines for one record, or the mapping gaps that stop it.
    mapping: business_central.json, or a company's ledger map through load_ledger_map()."""
    gaps = sorted({f"account {line['account']} has no Business Central account" for line in record["lines"] if _resolve(map_account, mapping, line["account"]) is None}
                  | {f"dimension {t} has no Business Central dimension" for line in record["lines"] for t in line["dimensions"] if _resolve(map_dimension, mapping, t) is None})
    if gaps:
        return {"status": "rejected", "reason": "mapping_missing", "problems": gaps}
    h = record["header"]
    lines = []
    for line in record["lines"]:
        lines.append({
            "journalLine": {
                "lineNumber": line["line_no"] * 10000,
                "accountType": "G/L Account",
                "accountNumber": map_account(mapping, line["account"]),
                "postingDate": h["accounting_date"],
                "documentNumber": record["export_id"],
                "externalDocumentNumber": h["source_document"]["number"][:35],
                "amount": str(Decimal(line["debit"]) - Decimal(line["credit"])),
                "description": line["description"][:100],
                "comment": record["idempotency_key"],
            },
            "dimensionSetLines": [{"code": map_dimension(mapping, t), "valueCode": v} for t, v in sorted(line["dimensions"].items())],
        })
    return {"status": "ready", "journal": mapping["batch"]["journal_code"]["value"], "duplicate_check": f"generalLedgerEntries?$filter=documentNumber eq '{record['export_id']}'", "lines": lines}


def main(paths: list[str], ledger_map=SHARED_LEDGER_MAP) -> int:
    """Check each record and print its Business Central plan through the company's shared ledger map."""
    mapping = load_ledger_map(ledger_map)
    bad = 0
    for p in paths:
        record = json.loads(Path(p).read_text())
        problems = check(record)
        print(f"{p}: {'ok' if not problems else 'REJECTED'}")
        for problem in problems:
            print(f"  - {problem}")
        bad += bool(problems)
        if not problems:
            print(json.dumps(bc_plan(record, mapping), indent=1))
    return 1 if bad else 0


def resolve_main(args: list[str]) -> int:
    """`--resolve <ledger map json> <account>... [-- <dimension type>...]`: each account's Business Central account
    and each dimension type's Business Central dimension, or null. Used by the migration's tests to prove both
    sides resolve every code the same way (INT-024)."""
    m = json.loads(Path(args[0]).read_text())
    rest = args[1:]
    cut = rest.index("--") if "--" in rest else len(rest)
    accounts, dims = rest[:cut], rest[cut + 1:]
    print(json.dumps({"accounts": {a: _resolve(map_account, m, a) for a in accounts},
                      "dimensions": {d: _resolve(map_dimension, m, d) for d in dims}}))
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--resolve"]:
        sys.exit(resolve_main(sys.argv[2:]))
    if sys.argv[1:2] == ["--ledger-map"]:
        sys.exit(main(sys.argv[3:], sys.argv[2]))
    sys.exit(main(sys.argv[1:]))
