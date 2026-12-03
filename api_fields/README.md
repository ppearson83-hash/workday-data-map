# API field layer (MAP-019)

The map knows operation names from the catalog; this folder records what the essential migration operations send and return, read from Workday's published service schemas (the XSD and WSDL files in the public API directory, `community.workday.com/sites/default/files/file-hosting/productionapi/<Service>/v45.2/`). The field lists describe the published interface, not what a given tenant has configured: custom fields, hidden fields and the data in a tenant are not here, and no row comes from a tenant.

| File | What |
|---|---|
| `ops.csv` | The essential migration operations per area and the list that names each one: Finance from the essential-operations table in `blueprint/finance/apis.md` (plus `Get_Position_Budgets`, which Finance gap KG-02 names); HR from `kb/snapshot/hr/data/web_services_key_ops.json`; PSA from the migration pull order in `kb/snapshot/psa/apis/apis.md` |
| `fields_hr_psa.csv` | Fields of the HR and PSA operations, written by `capture.py`. Finance fields live in the Finance KB (`kb/snapshot/finance/apis/op_fields.csv`, FIN-017) |
| `not_captured.csv` | The definition-not-found worklist: names on those lists with no published schema field list, and why (REST endpoints, names that are not operations, PSA reads that need a custom report) |
| `capture.py` | `python3 api_fields/capture.py <schema_dir>` with the downloaded v45.2 `<Service>.xsd` and `<Service>.wsdl` files (not committed); `--public <cache_dir>` for the public load and export operations (MAP-034), fetching each service's published schema at run time into the cache |
| `ops_public.csv` | MAP-034: the public load and export operations (role `load` or `export`) of Workday's implementation tooling that had no field list, plus the operations Tenant Build sends (role `tenant_build`). Operation names only, written by `ops_public.py` from the implementation catalogue gap list in the private store; area from `data/apis.parquet` |
| `fields_public.parquet` | MAP-034: their request and response fields, in the columns of `data/api_fields.parquet` (names, paths, types, cardinality; no schema text). The engine's request check (`engine/ie/fieldcheck.py`) reads it after `data/api_fields.parquet` |
| `coverage_public.csv`, `not_captured_public.csv` | MAP-034: operations listed and captured per area, and the ones the published v45.2 schema does not have |

`pipeline/api_fields.py` joins both into `data/api_fields.parquet` and fails if a listed operation has no fields or an op_id does not resolve to `data/apis.parquet`.

Covered: 117 Finance, 23 HR and 18 PSA operations (154 distinct; `Get_Workers`, `Get_Customers`, `Get_Projects` and `Get_Customer_Invoices` are on two lists). All are read from v45.2 except `Get_Fiscal_Years` and `Put_Fiscal_Year`, which first appear in v46.0.

How a field is recorded: one row per path from the request or response root, depth-first in schema order, extension bases first. A reference to another object (`*_Reference`) is a leaf. A group that repeats a parent type, or sits deeper than eight levels, is listed but not expanded, and its `kind` says so. `required` is minOccurs ≥ 1 outside a choice; `in_choice` marks alternatives.

MAP-034 coverage (v45.2): HR 771 of 780 operations, Finance 664 of 666, Platform 32 of 34; 77,878 fields. The gap list had no operations in the PSA area of `data/apis.parquet`. The 13 not captured are names the published v45.2 schema does not have (for example `Put_Job_Level`, `Get_Agencies`).
