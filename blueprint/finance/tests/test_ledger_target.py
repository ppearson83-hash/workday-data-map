"""FIN-019 keep-your-ledger contract: the three filled examples pass, broken records are refused before they are
sent, the Business Central mapping marks where each field comes from, and the design note's FIN item table covers
every Finance backlog item. No database or network needed."""
import copy
import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HERE = ROOT / "blueprint" / "finance" / "ledger_target"
spec = importlib.util.spec_from_file_location("ledger_target", HERE / "ledger_target.py")
lt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lt)

EXAMPLES = sorted((HERE / "examples").glob("*.json"))


def load(name):
    return json.loads((HERE / "examples" / name).read_text())


def test_three_seeded_events():
    assert [p.name for p in EXAMPLES] == ["payroll_cost_journal.json", "psa_customer_invoice.json", "supplier_invoice.json"]
    sources = {json.loads(p.read_text())["header"]["journal_source"] for p in EXAMPLES}
    assert sources == {"customer_invoice", "payroll", "supplier_invoice"}


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_example_passes_and_maps(path):
    record = json.loads(path.read_text())
    assert lt.check(record) == []
    plan = lt.bc_plan(record)
    assert plan["status"] == "ready"
    assert len(plan["lines"]) == len(record["lines"])
    assert sum(lt.Decimal(x["journalLine"]["amount"]) for x in plan["lines"]) == 0
    assert {x["journalLine"]["documentNumber"] for x in plan["lines"]} == {record["export_id"]}
    assert all(len(x["journalLine"]["documentNumber"]) <= 20 for x in plan["lines"])


def test_export_id_is_stable_and_fits():
    key = "supplier_invoice:9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d:v1"
    assert lt.export_id(key) == lt.export_id(key)
    assert lt.export_id(key) != lt.export_id(key[:-1] + "2")
    assert re.fullmatch(r"FL[A-Z2-7]{12}", lt.export_id(key))


def broken(change):
    record = load("supplier_invoice.json")
    change(record)
    return lt.check(record)


@pytest.mark.parametrize("why,change", [
    ("unbalanced", lambda r: r["lines"][0].update(debit="2001.00")),
    ("both sides on one line", lambda r: r["lines"][0].update(credit="1.00")),
    ("zero line", lambda r: r["lines"][0].update(debit="0.00")),
    ("one line", lambda r: r.update(lines=r["lines"][:1])),
    ("date outside period", lambda r: r["header"].update(period="2026-10")),
    ("export id not from key", lambda r: r.update(export_id="FLAAAAAAAAAAAA")),
    ("key names another document", lambda r: r.update(idempotency_key=r["idempotency_key"].replace("9a8b", "0000"))),
    ("float amount", lambda r: r["lines"][0].update(debit=2000.0)),
    ("unknown field", lambda r: r["header"].update(extra=1)),
    ("actor type missing", lambda r: r["header"].pop("posted_by_type")),
])
def test_broken_record_is_refused(why, change):
    assert broken(change), why


def test_unmapped_account_or_dimension_is_rejected_not_sent():
    record = load("psa_customer_invoice.json")
    record["lines"][1]["account"] = "4999"
    record["lines"][2]["dimensions"]["region"] = "WEST"
    plan = lt.bc_plan(record)
    assert plan["status"] == "rejected" and plan["reason"] == "mapping_missing"
    assert plan["problems"] == ["account 4999 has no Business Central account", "dimension region has no Business Central dimension"]


def test_mapping_marks_every_field_source():
    bc = lt.BC
    rows = bc["line_fields"] + [bc["batch"]["journal_code"], bc["batch"]["post_action"]] + list(bc["read_back"].values())
    assert rows and all(r["source"] in {"docs", "docs+migrate", "assumed"} for r in rows)
    assert all(u.startswith("https://learn.microsoft.com/") for u in bc["sources"].values())


def test_design_note_lists_every_fin_item_once():
    items = json.loads((ROOT / "backlog" / "areas" / "finance.json").read_text())
    items = items["items"] if isinstance(items, dict) else items
    ids = sorted(i["id"] for i in items)
    note = (HERE / "README.md").read_text()
    rows = re.findall(r"^\| (FIN-\d{3}) \|[^|]*\| (needed|reduced|not needed) \|", note, re.M)
    assert sorted(r[0] for r in rows) == ids


def test_company_ledger_map_resolves_like_the_migration():
    """INT-024: the export resolves accounts through a company's ledger map with the migration's rules."""
    m = lt.load_ledger_map(ROOT / "migrate" / "config" / "ledger_map.json")
    assert lt.map_account(m, "6000") == "6000"          # _default same_code copies the chart as it is
    assert lt.map_dimension(m, "cost_center") == "COSTCENTER"
    listed = {"account_map": {"_default": "same_code", "1200": "13100"}, "dimension_map": {}}
    assert lt.map_account(listed, "1200") == "13100"
    with pytest.raises(LookupError):
        lt.map_account(listed, "13100")                  # would merge two accounts
    with pytest.raises(LookupError):
        lt.map_account(lt.BC, "9999")
    with pytest.raises(LookupError):
        lt.map_account(lt.BC, "_about")
    record = load("supplier_invoice.json")
    plan = lt.bc_plan(record, {**m, "dimension_map": {t: "D" + t.upper()[:9] for line in record["lines"] for t in line["dimensions"]}})
    assert plan["status"] == "ready"
    assert [x["journalLine"]["accountNumber"] for x in plan["lines"]] == [line["account"] for line in record["lines"]]
