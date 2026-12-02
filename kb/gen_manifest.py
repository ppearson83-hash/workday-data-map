"""Generate a contract manifest (kb_manifest.json) for a knowledge base folder.

    python3 -m kb.gen_manifest kb/config/hr.json kb/snapshot/hr [--out <path>]

(python3 -m kb.refresh runs this for each snapshot after copying the masters.)

Everything measurable (rows, lines, bytes, sha256, columns, separators) is read
from the files. Only what cannot be measured (description, primary key, key
overrides, provenance) comes from the per-KB config. Output is deterministic:
the same files and config give a byte-identical manifest."""
import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

from kb.keys import CONTRACT_VERSION, MULTI_SEP, V1_1_KINDS

csv.field_size_limit(sys.maxsize)

# Column name -> (kind, multi). Applied to every CSV/JSON record unless the
# config overrides it. Keep in step with kb-contract.md "Key columns".
NAME_RULES = {
    "table": ("table_id", False), "table_id": ("table_id", False),
    "from_table": ("table_id", False), "to_table": ("table_id", False),
    "reference_tables": ("table_id", True), "primary_table_ids": ("table_id", True),
    "tables": ("table_id", True), "sample_tables": ("table_id", True),
    "bp_type": ("bp_id", False), "bp_id": ("bp_id", False), "related_bp_id": ("bp_id", False),
    "alias_bp_id": ("bp_id", False), "canonical_bp_id": ("bp_id", False),
    "triggers_next": ("bp_id", True), "typical_bps": ("bp_id", True),
    "op_id": ("op_id", False), "web_service_ops": ("op_id", True),
    "domain": ("domain_id", False), "domain_id": ("domain_id", False),
    "security_domain": ("domain_id", False), "security_domains": ("domain_id", True),
    "table_domains": ("domain_id", True), "column_domains": ("domain_id", True),
    "typical_domains": ("domain_id", True),
    "group_name": ("group_id", False), "security_group": ("group_id", False),
    "typical_security_group": ("group_id", False),
    "initiating_security_groups": ("group_id", True), "approval_security_groups": ("group_id", True),
    "initiating_groups": ("group_id", True), "approving_groups": ("group_id", True),
    "view_groups": ("group_id", True), "cancel_rescind_groups": ("group_id", True),
    "typical_security_groups": ("group_id", True), "bp_initiators": ("group_id", True),
    "bp_approvers": ("group_id", True),
    "column_ref": ("column_ref", False), "column_refs": ("column_ref", True),
    "op_ids": ("op_id", True), "data_source": ("source_ref", False), "data_sources": ("source_ref", True),
    "src": ("typed_ref", False), "dst": ("typed_ref", False), "bo_id": ("typed_ref", False),
}
PROVENANCE_COLUMNS = ("source", "classified_by")
FORMATS = {".csv": "csv", ".json": "json", ".md": "md", ".sql": "sql"}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def detect_sep(values):
    for sep in (MULTI_SEP, "; ", ";", ", "):
        if any(sep in v for v in values if isinstance(v, str)):
            return sep
    return MULTI_SEP


def load_records(path, fmt, records_path):
    if fmt == "csv":
        with open(path, newline="") as f:
            rows = list(csv.DictReader(f))
        with open(path, newline="") as f:
            cols = next(csv.reader(f), [])
        return rows, cols
    if fmt == "json":
        data = json.load(open(path))
        if records_path:
            for part in records_path.split("."):
                data = data[part]
        if isinstance(data, list) and all(isinstance(r, dict) for r in data):
            cols = sorted({k for r in data for k in r})
            return data, cols
        return None, sorted(data) if isinstance(data, dict) else []
    return None, []


def file_entry(kb_dir: Path, rel: str, cfg: dict):
    path = kb_dir / rel
    fmt = FORMATS.get(path.suffix, "other")
    raw = path.read_bytes()
    entry = {
        "path": rel,
        "format": fmt,
        "description": cfg.get("description", ""),
        "bytes": len(raw),
        "sha256": sha256(path),
        "lines": raw.count(b"\n"),
        "rows": None,
        "records_path": cfg.get("records_path"),
        "columns": [],
        "primary_key": cfg.get("primary_key"),
        "provenance": cfg.get("provenance"),
        "keys": [],
    }
    records, cols = load_records(path, fmt, cfg.get("records_path"))
    entry["columns"] = cols
    if records is None:
        return entry
    entry["rows"] = len(records)
    overrides = cfg.get("keys", {})
    keys = []
    for col in cols:
        rule = overrides.get(col, "auto")
        if rule is None:
            continue
        if rule == "auto":
            if col not in NAME_RULES:
                continue
            kind, multi = NAME_RULES[col]
            rule = {"kind": kind, "multi": multi}
        k = {"column": col, "kind": rule["kind"], "multi": bool(rule.get("multi", False))}
        if k["multi"]:
            vals = [r.get(col) for r in records]
            if any(isinstance(v, list) for v in vals):
                k["separator"] = None      # JSON array
            else:
                k["separator"] = rule.get("separator") or detect_sep(vals)
        keys.append(k)
    entry["keys"] = sorted(keys, key=lambda k: k["column"])
    if entry["provenance"] is None:
        for c in PROVENANCE_COLUMNS:
            if c in cols:
                entry["provenance"] = {"column": c}
                break
    return entry


def generate(config_path: Path, kb_dir: Path):
    cfg = json.load(open(config_path))
    exclude = cfg.get("exclude", [])
    files = []
    for p in sorted(kb_dir.rglob("*")):
        rel = p.relative_to(kb_dir).as_posix()
        if not p.is_file() or rel == "kb_manifest.json" or any(rel.startswith(e) for e in exclude):
            continue
        files.append(file_entry(kb_dir, rel, cfg.get("files", {}).get(rel, {})))
    return {
        "$schema": "https://github.com/ppearson83-hash/workday-data-map/blob/main/kb/schema/kb_manifest.schema.json",
        # The lowest contract version whose rules the manifest needs, so a KB that uses no 1.1 kind
        # keeps "1.0" and its manifest bytes do not change when the contract gains a minor version.
        "contract_version": CONTRACT_VERSION if any(k["kind"] in V1_1_KINDS for f in files for k in f["keys"]) else "1.0",
        "kb": {**cfg["kb"], "excluded_dirs": exclude},
        "files": files,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("kb_dir")
    ap.add_argument("--out", help="default: <kb_dir>/kb_manifest.json")
    a = ap.parse_args(argv)
    m = generate(Path(a.config), Path(a.kb_dir))
    out = Path(a.out) if a.out else Path(a.kb_dir) / "kb_manifest.json"
    out.write_text(json.dumps(m, indent=1, ensure_ascii=False) + "\n")
    print(f"{out}: {len(m['files'])} files")


if __name__ == "__main__":
    main()
