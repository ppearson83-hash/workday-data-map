#!/usr/bin/env python3
"""Who can fix each gap (ASM-021): the role the map says may edit each field a finding counts.

    python3 assessment/attribution/build.py            # rewrites assessment/attribution/roles.json from data/

Each entry is one row of the map chain (data/chain.parquet): the business process and operation that edit the
field's table, and the security groups that may start that process. The engine reads roles.json (stdlib only) and
attaches it to findings that declare attribute_fields; the team sheets use it as the owner of each line, so a gap is
never put on a manager who cannot edit the field. Every chain row here is inferred (from Workday documentation and
the catalog, not from a tenant's own security setup), and each entry says so.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE.parent / "fixplan"))
import plan  # noqa: E402

# field label (as the check's detail rows name it) -> where the map says it is edited
SOURCES = {
    "no gender": {"bp": "change_personal_information", "op": "Human_Resources.Change_Personal_Information",
                  "object": "gender", "self_service": True,
                  "why": "Gender is personal data the worker declares; HR may correct it but should not supply it."},
    "no grade": {"bp": "edit_position_restrictions", "op": "Staffing.Edit_Position_Restrictions",
                 "object": "position_restrictions", "why": "The grade is held on the position's restrictions."},
    "no grade profile (range)": {"bp": "edit_position_restrictions", "op": "Staffing.Edit_Position_Restrictions",
                                 "object": "position_restrictions",
                                 "why": "The grade profile (pay range) is held on the position's restrictions."},
    "no current rating": {"bp": "performance_review", "op": "Performance_Management.Start_Performance_Review",
                          "object": "performance_review", "why": "A rating exists once the review is completed."},
    "no compa-ratio": {"bp": "edit_position_restrictions", "op": "Staffing.Edit_Position_Restrictions",
                       "object": "position_restrictions", "derived": True,
                       "why": "Workday derives the compa-ratio from pay and the grade profile's range, so it fills in "
                              "once the grade profile is set; nobody enters it."},
    "ORG-01": {"bp": "reorganization", "op": "Human_Resources.Add_Update_Organization", "object": "supervisory_organization",
               "why": "Spans change only when the organisation structure changes."},
}


def build(data_dir=REPO / "data"):
    chain, _ = plan.load_map(data_dir)
    out = {}
    for label, s in SOURCES.items():
        row = plan.pick_row(chain.get((s["bp"], s["op"]), []), s["object"])
        if row is None:
            raise SystemExit(f"{label}: the map has no chain row {s['bp']} -> {s['op']} on {s['object']}")
        roles = plan.roles(row)
        inferred = row.get("source") == "inferred" or not str(row.get("link_status") or "").startswith("exact")
        out[label] = {
            "roles": roles, "process": row["bp_name"], "op_id": row["op_id"], "table": s["object"],
            "chain_id": row["id"], "evidence_grade": row["evidence_grade"],
            "basis": "inferred" if inferred else "map",
            "roles_are": "the groups that may start the process that edits the field (its initiators), not the "
                         "field's own domain security",
            "self_service": bool(s.get("self_service")), "derived": bool(s.get("derived")),
            "note": s["why"] + (" Inferred: the map's chain row comes from Workday documentation and the catalog, "
                                "not from this organisation's security setup, so confirm the groups in the tenant."
                                if inferred else ""),
        }
    return {"generated_from": "data/chain.parquet", "notes": __doc__.strip().splitlines()[0], "entries": out}


def main():
    doc = build()
    (HERE / "roles.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
