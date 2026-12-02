"""MAP-014: diff two builds of the map and list the KB rows that cite removed or renamed ids."""
import json
import subprocess
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from kb import map_diff
from kb.keys import REPO

DATA = REPO / "data"
FILES = ("tables", "columns", "apis", "domains")
OP_OLD = "absence_management_adjust_time_off"      # Absence_Management.Adjust_Time_Off, cited by the HR KB
OP_NEW = "absence_management_adjust_time_off_v2"


def _write(d: Path, name: str, rows, schema):
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), d / f"{name}.parquet")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """A fixture build: the committed build with one table removed and one operation renamed, made consistent
    the way a real release would be (the table's columns and domain rows go, nothing else references it)."""
    old = {n: pq.read_table(DATA / f"{n}.parquet") for n in FILES}
    rows = {n: t.to_pylist() for n, t in old.items()}
    # A table some KB cites, with columns, whose domains all secure other tables too, and that nothing else references.
    secured = {}
    for r in rows["domains"]:
        if r["table_name"]:
            secured.setdefault(r["domain"], set()).add(r["table_name"])
    referenced = {t for r in rows["columns"] for t in (r["ref_tables"] or []) if t != r["table_name"]}
    referenced |= {t for r in rows["apis"] for t in (r["tables"] or [])}
    cited = {h["value"] for s in map_diff.stale_rows(_all_removed(rows)) for h in s["refs"] if h["kind"] == "table_id"}
    table = next(r["table_name"] for r in sorted(rows["tables"], key=lambda r: r["table_name"])
                 if r["table_name"] in cited and r["table_name"] not in referenced and r["n_columns"]
                 and all(len(secured.get(dm, ())) > 1 for dm in (r["domains"] or [])))
    assert any(r["name"] == OP_OLD for r in rows["apis"])
    d = tmp_path_factory.mktemp("new_build")
    _write(d, "tables", [r for r in rows["tables"] if r["table_name"] != table], old["tables"].schema)
    _write(d, "columns", [r for r in rows["columns"] if r["table_name"] != table], old["columns"].schema)
    _write(d, "domains", [r for r in rows["domains"] if r["table_name"] != table], old["domains"].schema)
    _write(d, "apis", [{**r, "name": OP_NEW} if r["name"] == OP_OLD else r for r in rows["apis"]], old["apis"].schema)
    return table, d


def _all_removed(rows):
    """A diff that removes every table, used only to find which tables the KBs cite."""
    empty = {"added": [], "removed": [], "renamed": [], "changed": []}
    return {"tables": {**empty, "removed": sorted(r["table_name"] for r in rows["tables"])},
            "columns": dict(empty), "operations": dict(empty), "domains": dict(empty)}


def test_same_build_has_no_changes():
    rep = map_diff.run(DATA, DATA)
    assert all(v == 0 for c in rep["counts"].values() for v in c.values())
    assert rep["stale_kb_rows"] == []
    assert "Nothing changed" in map_diff.to_markdown(rep)


def test_reports_exactly_one_table_removed_and_one_operation_renamed(built):
    table, new = built
    rep = map_diff.run(DATA, new)
    d = rep["diff"]
    assert d["tables"]["removed"] == [table]
    assert d["operations"]["renamed"] == [{"from": "Absence_Management.adjust_time_off", "to": "Absence_Management.adjust_time_off_v2"}]
    others = [(k, s) for k in map_diff.KINDS for s in ("added", "removed", "renamed", "changed") if d[k][s]]
    assert sorted(others) == [("operations", "renamed"), ("tables", "removed")], json.dumps(d, default=str)[:2000]


def test_lists_every_kb_row_citing_a_removed_or_renamed_id(built):
    table, new = built
    rep = map_diff.run(DATA, new)
    stale = rep["stale_kb_rows"]
    refs = [(s["kb"], s["file"], h["value"], h["status"]) for s in stale for h in s["refs"]]
    assert any(v == table and st == "removed" for _, _, v, st in refs)
    assert any(v.lower() in ("absence_management.adjust_time_off", f"op:absence_management.adjust_time_off")
               or v.lower().endswith("absence_management.adjust_time_off") for _, _, v, st in refs if st == "renamed")
    for s in stale:
        assert s["kb"] and s["file"] and s["key"], s
        for h in s["refs"]:
            if h["status"] == "renamed":
                assert h["now"] == "Absence_Management.adjust_time_off_v2"
    # Every row the KB manifests key on the table is listed: count them independently.
    expected = 0
    for kb, d, man in map_diff._kb_targets():
        for f in man["files"]:
            for k in f.get("keys", []):
                want = {"table_id": table, "typed_ref": f"table:{table}"}.get(k.get("kind"))
                if want:
                    recs, _ = map_diff.load_records(Path(d) / f["path"], f.get("format"), f.get("records_path"))
                    sep = k.get("separator") if k.get("multi") else None
                    expected += sum([v for v, _ in map_diff.split_values(r.get(k["column"]), sep)].count(want) for r in recs or [])
    listed = sum(1 for s in stale for h in s["refs"] if h["kind"] == "table_id" and h["value"] == table)
    assert listed == expected and expected > 0


def test_writes_markdown_and_json_and_changes_nothing(built, tmp_path):
    _, new = built
    before = subprocess.run(["git", "status", "--porcelain", "--", "data", "kb"], cwd=REPO, capture_output=True, text=True).stdout
    r = subprocess.run([sys.executable, "-m", "kb.map_diff", "--new", str(new), "--out", str(tmp_path)], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    rep = json.loads((tmp_path / "map_diff.json").read_text())
    md = (tmp_path / "map_diff.md").read_text()
    assert rep["counts"]["tables"]["removed"] == 1 and rep["counts"]["operations"]["renamed"] == 1
    assert "## Knowledge base rows to fix" in md and "renamed to `Absence_Management.adjust_time_off_v2`" in md
    assert str(REPO) not in md, "the PR body must not carry local paths"
    after = subprocess.run(["git", "status", "--porcelain", "--", "data", "kb"], cwd=REPO, capture_output=True, text=True).stdout
    assert after == before


def test_refuses_to_write_into_data_or_kb(built):
    _, new = built
    for out in ("data/diff", "kb"):
        r = subprocess.run([sys.executable, "-m", "kb.map_diff", "--new", str(new), "--out", str(REPO / out)], cwd=REPO,
                           capture_output=True, text=True)
        assert r.returncode == 2 and "must not be inside" in r.stderr


def test_ambiguous_rename_stays_removed_and_added():
    old = {"tables": {}, "columns": {}, "domains": {}, "operations": {
        "Staffing.Get_Workers": {"read_only": True, "verb": "get", "tables": []}}}
    new = {"tables": {}, "columns": {}, "domains": {}, "operations": {
        "Staffing.Get_Workers_A": {"read_only": True, "verb": "get", "tables": []},
        "Staffing.Get_Workers_B": {"read_only": True, "verb": "get", "tables": []}}}
    d = map_diff.diff_builds(old, new)["operations"]
    assert d["renamed"] == [] and d["removed"] == ["Staffing.Get_Workers"] and len(d["added"]) == 2


def test_change_that_only_follows_a_removal_is_not_reported():
    t = lambda **k: {"business_object": "X", "pk": "id", "domains": [], **k}
    c = lambda **k: {"data_type": "VARCHAR", "key": None, "ref_tables": [], "column_domains": [], **k}
    old = {"tables": {"a": t(), "b": t()}, "columns": {"a.id": c(), "a.b_id": c(ref_tables=["b"]), "b.id": c()},
           "operations": {}, "domains": {}}
    new = {"tables": {"a": t(pk="key")}, "columns": {"a.id": c()  , "a.b_id": c()}, "operations": {}, "domains": {}}
    d = map_diff.diff_builds(old, new)
    assert d["tables"]["removed"] == ["b"] and d["columns"]["removed"] == []
    assert d["columns"]["changed"] == []
    assert d["tables"]["changed"] == [{"id": "a", "changes": {"pk": {"from": "id", "to": "key"}}}]


def test_renamed_table_flags_rows_citing_its_columns(tmp_path):
    t = lambda: {"business_object": "X", "pk": "id", "domains": []}
    c = lambda: {"data_type": "VARCHAR", "key": None, "ref_tables": [], "column_domains": []}
    cols = ("id", "workday_id", "display_id", "amount", "currency")
    old = {"tables": {"pay_line": t()}, "columns": {f"pay_line.{x}": c() for x in cols}, "operations": {}, "domains": {}}
    new = {"tables": {"pay_line_v2": t()}, "columns": {f"pay_line_v2.{x}": c() for x in cols}, "operations": {}, "domains": {}}
    d = map_diff.diff_builds(old, new)
    assert d["tables"]["renamed"] == [{"from": "pay_line", "to": "pay_line_v2"}]
    assert all(d["columns"][s] == [] for s in ("added", "removed", "renamed", "changed"))
    (tmp_path / "facts.csv").write_text("id,table,col,ref\n1,pay_line,pay_line.amount,column:pay_line.currency\n2,other,other.x,table:other\n")
    man = {"files": [{"path": "facts.csv", "format": "csv", "primary_key": ["id"], "keys": [
        {"column": "table", "kind": "table_id"}, {"column": "col", "kind": "column_ref"}, {"column": "ref", "kind": "typed_ref"}]}]}
    stale = map_diff.stale_rows(d, [("test", tmp_path, man)])
    assert [s["key"] for s in stale] == [{"id": "1"}]
    assert sorted((h["value"], h["status"], h["now"]) for h in stale[0]["refs"]) == [
        ("pay_line", "renamed", "pay_line_v2"), ("pay_line.amount", "renamed", "pay_line_v2.amount"),
        ("pay_line.currency", "renamed", "pay_line_v2.currency")]


def test_similar_names_alone_do_not_make_a_rename():
    old = {"tables": {}, "columns": {}, "operations": {}, "domains": {
        "Process: Inventory Pick List - Create/Edit": {"secures": ["pick_list"]}}}
    new = {"tables": {}, "columns": {}, "operations": {}, "domains": {
        "Process: Par Inventory - Create/Edit": {"secures": ["par_location"]}}}
    d = map_diff.diff_builds(old, new)["domains"]
    assert d["renamed"] == [] and len(d["removed"]) == 1 and len(d["added"]) == 1
    # Tables with the same three standard columns but unrelated names are not paired either.
    t = {"business_object": "X", "pk": "id", "domains": []}
    c = {"data_type": "VARCHAR", "key": None, "ref_tables": [], "column_domains": []}
    std = ("id", "workday_id", "display_id")
    old = {"tables": {"award_line": t}, "columns": {f"award_line.{x}": c for x in std}, "operations": {}, "domains": {}}
    new = {"tables": {"shipment": t}, "columns": {f"shipment.{x}": c for x in std}, "operations": {}, "domains": {}}
    assert map_diff.diff_builds(old, new)["tables"]["renamed"] == []


def test_markdown_escapes_pipes_in_keys():
    rep = {"old": "data", "new": "fx", "counts": {k: {s: 0 for s in ("added", "removed", "renamed", "changed")} for k in map_diff.KINDS},
           "diff": {k: {"added": [], "removed": [], "renamed": [], "changed": []} for k in map_diff.KINDS},
           "stale_kb_rows": [{"kb": "hr", "file": "f.csv", "key": {"raw": "a | b"}, "refs": [
               {"column": "op_id", "kind": "op_id", "value": "S.Op", "status": "removed"}]}]}
    line = [l for l in map_diff.to_markdown(rep).splitlines() if l.startswith("| hr |")][0]
    assert "a \\| b" in line and line.count(" | ") == 4
