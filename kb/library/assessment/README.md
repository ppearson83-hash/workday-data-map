# Assessment check catalogue (KB contract 1.1)

The 72 checks the consultant-in-a-box runs, in contract form so each one joins to the map with the same keys HR, PSA and Finance use. The master was `consultant-in-a-box/check_catalogue.csv` in the project files; this file is now the one to edit.

| Column | Key kind | Meaning |
|---|---|---|
| `tables` | table_id, multi | Catalog tables the check reads |
| `column_refs` | column_ref, multi | `table_id.column` for each catalog column the check reads |
| `op_ids` | op_id, multi | API operations to read it, when the API catalog lists them |
| `data_sources` | source_ref, multi | Other read sources: `wql:<data source alias>` (`wql:any` when the check can use any worker data source), `report:<name>` for a Workday report, `external:<name>` for something outside Workday |
| `candidate_ops` | none | Operations Workday documents but the API catalog does not list yet (Core Implementation Service security reads); not a key until the catalog has them |
| `derived_from` | none | Checks whose results this one combines (`*` means every non-derived check) |
| `not_in_catalog` | none | Data the check needs that the catalog does not have |
| `setup_needed` | none (checked against `setup_objects.csv`) | The setup objects the check needs beyond the catalog (ASM-006) |
| `history_needed` | none | What the extract must supply (ASM-017, for ASM-011): `setup_only` (configuration only), `transactions` (current transaction records, such as invoices or payments) or `event_history` (business process or change history: who did what, when). Filled for the Finance pack so far |
| `map_support_stated` | none | The hand-written support label from the original catalogue |

`data_needed` and `read_source` keep the original free text.

The Finance pack (FIN-01 to FIN-16) takes its read sources from the Finance knowledge base (`kb/snapshot/finance/apis/operations.csv`), written in its `op_id` form. FIN-07 to FIN-16 are the controls an auditor runs first (ASM-017): duplicate supplier invoices and payments, bank details changed before payment, a payment run built and released by one person, match overrides, aged receivables, unapplied cash, DSO and DPO, late manual journals and budget check overrides. A source with no operation is a `report:` data source, which the customer builds.

`map_support` is not stored. `python3 -m kb.validate --all` computes it from the keys and lists every check where it disagrees with `map_support_stated` (rules in `kb/libraries.py`). The report is [`kb/reports/assessment.md`](../../reports/assessment.md).

## The setup layer (ASM-006)

`setup_objects.csv` lists the configuration the checks need that the catalog does not hold: grade ranges, compensation plans, business process definitions and steps, business process security policies, security group to domain policies, role assignments, worktags, posting rules, journals, integration systems and the rest. Each row has its catalog `tables` and `op_ids` (keyed and validated like the checks), `data_sources`, the `read_path` in words, `evidence` (`evidenced` = read in a live system, `documented` = Workday documents the path, `none` = no read path yet), `evidence_areas` (the packs an evidenced read covers, or `all`; outside them it counts as documented), the `evidence_note`, the `limits`, and a `source` tag (`catalog`, `workday_docs`, `inferred`).

Every partial check must name what it is missing in `setup_needed` (validation fails otherwise). `kb.validate` computes `map_support_with_setup`: a check is supported once every setup object it needs has an evidenced or documented read path. The report shows the count before and after, and so does the explorer's Coverage tab. The first evidenced paths are the Finance reads of 2026-12-01 (domain and business process security policies, business process definitions, ledger and worktags), read-only in a demo system; only the method is recorded here, never the values read, and their limits (truncated group lists, Finance areas only) are in `limits`.

After editing: `python3 -m kb.gen_manifest kb/config/assessment.json kb/library/assessment`, then `python3 -m kb.validate --all --report-dir kb/reports` and `pipeline/run.sh` (the checks are published as `data/assessment_checks.parquet` for the explorer).
