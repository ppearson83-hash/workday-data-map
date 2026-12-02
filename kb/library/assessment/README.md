# Assessment check catalogue (KB contract 1.1)

The 62 checks the consultant-in-a-box runs, in contract form so each one joins to the map with the same keys HR, PSA and Finance use. The master was `consultant-in-a-box/check_catalogue.csv` in the project files; this file is now the one to edit.

| Column | Key kind | Meaning |
|---|---|---|
| `tables` | table_id, multi | Catalog tables the check reads |
| `column_refs` | column_ref, multi | `table_id.column` for each catalog column the check reads |
| `op_ids` | op_id, multi | API operations to read it, when the API catalog lists them |
| `data_sources` | source_ref, multi | Other read sources: `wql:<data source alias>` (`wql:any` when the check can use any worker data source), `report:<name>` for a Workday report, `external:<name>` for something outside Workday |
| `candidate_ops` | none | Operations Workday documents but the API catalog does not list yet (Core Implementation Service security reads); not a key until the catalog has them |
| `derived_from` | none | Checks whose results this one combines (`*` means every non-derived check) |
| `not_in_catalog` | none | Data the check needs that the catalog does not have |
| `map_support_stated` | none | The hand-written support label from the original catalogue |

`data_needed` and `read_source` keep the original free text.

`map_support` is not stored. `python3 -m kb.validate --all` computes it from the keys and lists every check where it disagrees with `map_support_stated` (rules in `kb/libraries.py`). The report is [`kb/reports/assessment.md`](../../reports/assessment.md).

After editing: `python3 -m kb.gen_manifest kb/config/assessment.json kb/library/assessment`, then `python3 -m kb.validate --all --report-dir kb/reports` and `pipeline/run.sh` (the checks are published as `data/assessment_checks.parquet` for the explorer).
