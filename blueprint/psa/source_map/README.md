# PSA migration source map (PSA-015)

Where every column of every PSA-owned table comes from in Workday, so the first load (PSA-016) can generate its
extracts from one file instead of guessing.

| File | What it holds |
|---|---|
| `source_map.csv` | One row per column of every psa-owned table (`ownership.csv`): `source_type` (`wws` SOAP web service, `rest`, `raas` custom report, `data_lake`, `none`), the Workday table, the operation in KB form (`Resource_Management.Get_Projects`), the response field path or report field, `confidence` (high, medium, low), `inferred` (yes or no), and for `none` the database default or the manual step the load takes instead. |
| `raas_reports.csv` | The custom reports the load needs where no read-only operation returns the data: billable transactions, invoice proposals, utilisation, budget vs actual and project time. Each names its proposed Workday data source, its prompts, the PSA tables it feeds and every field it must return. |
| `overrides.csv` | Reviewed hand corrections; a row here wins over the generated one and its `note` is kept. Empty today; a row for a column that does not exist fails the check. |
| `build.py` | Generates both CSVs from public inputs only. `--check` fails on a stale file or a broken rule. |

```bash
python3 blueprint/psa/source_map/build.py           # rewrite both files
python3 blueprint/psa/source_map/build.py --check   # exit 1 on a stale file, a missing column or an unresolved op
```

## How a column is matched

For each table the Workday tables come from `crosswalk.csv` (primary first, then merged), and the operation that
reads each one from `data/extraction_plan.parquet`. Each column is then matched to a response field of that operation
(`data/api_fields.parquet`), after the Workday entity prefix is dropped (`Customer_Contract_Line_Start_Date` is
`start_date` on a contract line):

Only the Workday table's own fields count: the group named after it (`Customer_Contract_Line_Replacement_Data`) or
the object's top data element, never a child list (installments, tasks, attendees, qualifications). The primary table
may also take the reference to the object it sits in (a contract line's `Customer_Contract_Reference`).

- **exact**: the column is the field, or `x_id` is `X_Reference`. High confidence.
- **synonym**: a reviewed synonym in `build.py` (`employment_id` is `Worker_Reference`). Medium, inferred. Only the
  primary Workday table gives synonyms; merged tables give references only.
- **SOAP operation with no field list in the KB**, or a **REST resource**: the field is named by guess, a Workday
  field name from the KB that matches the column (`Expense_Report_Reference` for `expense_report_id`). Low, inferred.
- **raas**: the column is routed to a named report field in `build.py`. Medium, inferred.
- **none**: `id`, `created_at`, `updated_at` and `attributes` are set by the database; PSA-native tables (no Workday
  equivalent) start empty; any other column gets its database default, null, or a manual step when it is required.
  These unmatched rows are low confidence and inferred: the KB has no field, which does not prove Workday has none.

## Limits

- The report data source names are proposals. Confirm each one in the tenant before building the report.
- Fields named by guess (`inferred = yes`, confidence low) need a check against a live response before PSA-016
  relies on them. Record each correction in `overrides.csv`.
- Nothing here is read from a tenant. Tenant field lists stay in the private store (SEC-003).
