"""Flatten the integration engine's concept library into a keyed KB file (MAP-018).

    python3 -m kb.integration_concepts          # writes kb/library/integration/concepts.csv and source.json

engine/knowledge/concepts.yaml stays the master and is read as it is (the engine
thread owns it). Each concept becomes one row per Workday source, best first, with
the contract keys table_id, column_ref and op_id, so kb.validate can check them and
the explorer can join a concept to tables, columns and security domains. A concept
with no Workday source gets one row with empty keys and the engine's note.

op_id comes from the first segment of ws_path (Get_Workers/...). WS_SERVICE names the
Workday web service for each operation the concepts use; an operation the API catalog
does not list keeps its name in ws_operation and leaves op_id empty, so it is reported
as not in the map rather than as a broken key.

source.json records the sha256 of concepts.yaml. The main pipeline has no YAML parser,
so tests/test_kb_libraries.py compares that hash with the file and fails when
concepts.yaml changes without this being re-run."""
import csv
import hashlib
import json
from pathlib import Path

from kb.keys import MULTI_SEP, REPO, Resolver

SOURCE = REPO / "engine" / "knowledge" / "concepts.yaml"
OUT = REPO / "kb" / "library" / "integration"
WS_SERVICE = {"Get_Workers": "Human_Resources", "Get_Payment_Elections": "Payroll"}
HEAD = ["concept_id", "label", "group", "type", "rank", "table_id", "column_ref", "op_id", "ws_operation",
        "raas_field", "ws_path", "confidence", "synonyms", "notes", "source"]


def rows(concepts, resolver):
    out = []
    for cid in sorted(concepts):
        c = concepts[cid]
        base = {"concept_id": cid, "label": c.get("label", ""), "group": c.get("group", ""), "type": c.get("type", ""),
                "synonyms": MULTI_SEP.join(c.get("synonyms") or []), "notes": " ".join(str(c.get("notes", "")).split()),
                "source": "inferred"}
        srcs = c.get("workday") or []
        if not srcs:
            out.append({**base, "rank": 0, "table_id": "", "column_ref": "", "op_id": "", "ws_operation": "",
                        "raas_field": "", "ws_path": "", "confidence": ""})
        for i, s in enumerate(srcs, 1):
            ws = (s.get("ws_path") or "").split("/", 1)[0]
            op = f"{WS_SERVICE[ws]}.{ws}" if ws in WS_SERVICE else ""
            out.append({**base, "rank": i, "table_id": s.get("table", ""),
                        "column_ref": f"{s['table']}.{s['column']}" if s.get("table") and s.get("column") else "",
                        "op_id": op if op and resolver.resolves("op_id", op) else "",
                        "ws_operation": ws if ws and not (op and resolver.resolves("op_id", op)) else "",
                        "raas_field": s.get("raas_field", ""), "ws_path": s.get("ws_path", ""),
                        "confidence": s.get("confidence", "")})
    return out


def main():
    import yaml
    raw = SOURCE.read_bytes()
    concepts = yaml.safe_load(raw)
    OUT.mkdir(parents=True, exist_ok=True)
    rs = rows(concepts, Resolver())
    with open(OUT / "concepts.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, HEAD, lineterminator="\n")
        w.writeheader()
        w.writerows(rs)
    (OUT / "source.json").write_text(json.dumps({
        "master": SOURCE.relative_to(REPO).as_posix(), "sha256": hashlib.sha256(raw).hexdigest(),
        "concepts": len(concepts), "rows": len(rs), "regenerate": "python3 -m kb.integration_concepts"}, indent=1) + "\n")
    print(f"{OUT / 'concepts.csv'}: {len(concepts)} concepts, {len(rs)} rows")


if __name__ == "__main__":
    main()
