# Knowledge base contract (v1.0)

One set of rules that every Workday knowledge base in this project follows (HR, PSA, Finance, and any later one), so that an agent, the explorer or the map MCP server can follow a chain from data to business process to API to security across all of them with no per-KB special cases.

The contract has four parts:

1. **Join keys**: one canonical format for `table_id`, `bp_id`, `op_id`, `domain_id` (plus `group_id` and typed references).
2. **Manifest**: every KB folder has a generated `kb_manifest.json` that lists each file, its row count, hash, primary key, provenance column and which columns carry which keys. Shape: [`schema/kb_manifest.schema.json`](schema/kb_manifest.schema.json).
3. **Alias table**: [`bp_aliases.csv`](bp_aliases.csv) maps every BP name or id the KBs used to one canonical `bp_id`, and [`bp_registry.csv`](bp_registry.csv) is the canonical BP list.
4. **Validator**: `python3 -m kb.validate <kb folder>` checks a KB against all of the above and writes a conformance report. Current reports: [`reports/hr.md`](reports/hr.md), [`reports/psa.md`](reports/psa.md), [`reports/finance.md`](reports/finance.md). All three conform (0 errors), and CI fails on any error.

The executable form of the key rules is [`keys.py`](keys.py). If this file and `keys.py` disagree, `keys.py` is what the validator enforces; fix whichever is wrong in the same commit.

## 1. Join keys

A key column holds the bare canonical id. No `table:` or `op:` prefix, no surrounding spaces, no notes in brackets. Notes go in a separate column.

### table_id

**Format:** the catalog table name exactly as in the Data Cloud "Core Workday Catalog" export: lowercase snake_case, may start with a digit. Regex `[a-z0-9][a-z0-9_]*`.

**Resolves to:** `data/tables.parquet` column `table_name` (1,250 tables).

| KB | File, row | table_id |
|---|---|---|
| HR | `hr-kb/data/hr_tables.csv`, row for the Worker business object | `worker` |
| PSA | `psa-kb/data_model/tables.csv`, row for Customer Contract Line | `customer_contract_line` |

### bp_id

**Format:** snake_case of the Workday business process type name. Lowercase, words joined by `_`. Regex `[a-z][a-z0-9]*(_[a-z0-9]+)*`. To derive one from a name (`kb.keys.bp_id_from_name`): drop anything in brackets, keep the part before ` / `, then lowercase and replace every run of non-alphanumerics with `_`.

**Resolves to:** [`bp_registry.csv`](bp_registry.csv) (no BP list exists in the catalog; business processes live in the tenant). A value that is not canonical but appears in [`bp_aliases.csv`](bp_aliases.csv) is reported with its canonical replacement.

| KB | File, row | Value in the KB today | bp_id |
|---|---|---|---|
| HR | `hr-kb/data/business_processes_hr.csv`, first row | `bp_id` `create_job_requisition` (`bp_name` `Create Job Requisition`) | `create_job_requisition` |
| PSA | `psa-kb/business_processes/business_processes.csv`, row 2 | `customer_contract_event` | `customer_contract_event` |

The BP display name (`Create Job Requisition`) belongs in a `bp_name` column, not in a key column.

### op_id

**Format:** `<Service>.<Operation>`.

- `Service` is the API catalog segment with every run of spaces or punctuation replaced by `_`, keeping Workday's capitalisation (`Absence Management` → `Absence_Management`, `Jobs & Positions` → `Jobs_Positions`).
- `Operation` is the operation name: for SOAP, the Workday operation name with underscores (`Submit_Project`); for REST and other non-SOAP tools, the catalog tool name with the segment prefix removed (`create_projects_plan_phases`).
- Regex `[A-Za-z][A-Za-z0-9]*(_[A-Za-z0-9]+)*\.[A-Za-z][A-Za-z0-9_-]*` (hyphens are allowed in the operation, e.g. `Put_Multiple-Element_Revenue_Allocation`).
- HTTP method and path of a REST endpoint go in `http_method` and `rest_path` columns, not in the id.

**Resolves to:** `data/apis.parquet` (3,362 operations): `op_id` resolves when `lower(slug(Service)) + "_" + lower(Operation)`, or the bare `Operation` for tools named without the segment prefix, equals an `apis.name` in that segment. Case-insensitive, so `Get_ACA_Employee_Data` and `Get_Aca_Employee_Data` resolve to the same operation; write Workday's spelling.

| KB | File, row | Value in the KB today | op_id |
|---|---|---|---|
| HR | `hr-kb/data/web_services_hr.csv`, row `absence_management_adjust_time_off` (segment Absence Management, title Adjust Time Off) | `Absence_Management.Adjust_Time_Off` (`op:Absence_Management.Adjust_Time_Off` in the graph) | `Absence_Management.Adjust_Time_Off` |
| PSA | `psa-kb/apis/operations.csv`, first row | `Resource_Management.Submit_Project` | `Resource_Management.Submit_Project` |

An operation that is not in `data/apis.parquet` (a newer REST endpoint, a renamed SOAP operation) may still be listed, but it is reported as unresolved until the API catalog includes it.

### domain_id

**Format:** the exact Workday security domain name, as the catalog or the tenant spells it, including punctuation and brackets. No surrounding spaces, no newline, no `|`, no `domain:` prefix.

**Resolves to:** `data/domains.parquet` column `domain`, plus the three generic catalog domains the pipeline leaves out (`Public Reporting Items`, `Audits: Workday Support`, `Internal Requests (public)`). The catalog only knows domains that secure tables or columns; domains that secure business processes, tasks and web services exist only in a tenant. So an unresolved `domain_id` is a **warning**, not an error. A domain name with a note in it (`Self-Service: Contact Information (name varies)`) should be fixed anyway.

| KB | File, row | domain_id |
|---|---|---|
| HR | `hr-kb/data/table_security_domains.csv`, row for `absence_input` | `Worker Data: Time Off (Adjustments and Overrides)` |
| PSA | `psa-kb/security/domains.csv`, first row | `Access Customer (Segmented)` |

### group_id

The exact Workday security group name (`HR Partner`, `Project Manager`). Same format rule as `domain_id`. There is no reference list yet, so the validator checks format only.

### Typed references

Columns that mix kinds (graph node ids, edge ends) use `<kind>:<canonical id>`, with kind one of `table`, `bp`, `op`, `domain`, `group`, `bo` (business object name), `area`. The part after the colon follows the rule for that kind, so `bp:create_job_requisition` is valid and `bp:Create Job Requisition` is not. Typed references are allowed only in columns the manifest declares as `typed_ref`. An unresolved typed reference has the severity of its kind: `domain:` and `group:` are warnings, `table:`, `bp:` and `op:` errors.

### Multi-valued cells

In CSV, several values in one cell are separated by ` | ` (space, pipe, space). In JSON, use an array; a list written as a string (`"['a', 'b']"`) is a violation. Other separators (`; `) are reported as a warning.

## 2. Manifest

Every KB folder has `kb_manifest.json` at its root, generated by:

```
python3 -m kb.gen_manifest kb/config/<kb>.json <kb folder>        # writes <kb folder>/kb_manifest.json
```

In this repo the knowledge bases live in the pinned snapshot `kb/snapshot/<kb>/` (see "Snapshot" below), and `python3 -m kb.refresh` regenerates each snapshot's manifest after copying the masters.

The generator measures everything it can (bytes, sha256, line count, row count, columns, separators, key columns by column name). The per-KB config in `kb/config/` supplies only what cannot be measured: description, primary key, JSON record path, key-column overrides, and folders to skip (`source/`, `scripts/`). Never type a manifest by hand.

Required metadata per file (see the schema for types):

| Field | Meaning |
|---|---|
| `path` | Relative to the KB folder |
| `format` | `csv`, `json`, `md`, `sql`, `other` |
| `description` | One sentence |
| `bytes`, `sha256` | Of the file as generated |
| `lines` | Newline count, what `wc -l` prints |
| `rows` | Records: CSV data rows without the header (a quoted newline does not start a new record, so `rows` can be less than `lines - 1`), or the length of the JSON array at `records_path`. `null` for prose |
| `columns` | CSV header, or the union of JSON record keys |
| `primary_key` | Columns that make a row unique, or `null` |
| `provenance` | `{"column": "source"}`: the column saying where each fact came from (`catalog`, `workday_docs`, `public_api_directory`, `tenant`, `inferred`), or `null` |
| `keys` | One entry per key column: `column`, `kind`, `multi`, `separator` |

Key columns are found by name. These column names are recognised automatically (anything else needs a config override):

| Kind | Column names |
|---|---|
| table_id | `table`, `table_id`, `from_table`, `to_table`; multi: `reference_tables`, `primary_table_ids`, `tables`, `sample_tables` |
| bp_id | `bp_id`, `bp_type`, `related_bp_id`, `canonical_bp_id`, `alias_bp_id`; multi: `triggers_next`, `typical_bps` |
| op_id | `op_id`; multi: `web_service_ops` |
| domain_id | `domain`, `domain_id`, `security_domain`; multi: `security_domains`, `table_domains`, `column_domains`, `typical_domains` |
| group_id | `group_name`, `security_group`, `typical_security_group`; multi: the `*_groups` columns, `bp_initiators`, `bp_approvers` |
| typed_ref | `src`, `dst`, `bo_id` |

For a new KB, prefer these column names (`table_id`, `bp_id`, `op_id`, `domain_id`, `group_name`) so no override is needed.

## 3. Alias table

`kb/bp_aliases.csv` has one row per `(source_kb, alias)`:

| Column | Meaning |
|---|---|
| `source_kb` | `hr`, `psa`, later `finance` |
| `alias` | The value the KB used: a BP display name (`alias_kind = name`) or an id that is not canonical (`alias_kind = id`) |
| `canonical_bp_id` | The one canonical `bp_id` |
| `source_file`, `note` | Where it was seen, and why it maps there |

Rules, all checked by the tests: no `(source_kb, alias)` appears twice; every `canonical_bp_id` is in `bp_registry.csv`; an alias that is itself a canonical id maps to itself. Built by `python3 -m kb.build_bp_aliases` (reads the masters; `--snapshot` reads `kb/snapshot/`); manual merges are the dictionaries at the top of `kb/build_bp_aliases.py`, each with its reason.

One mapping was changed on the way in: psa-kb mapped `assign_roles` to `edit_project`, but Assign Roles is its own Workday business process type and HR uses it, so it is canonical `assign_roles` here.

## 4. Validator

```
python3 -m kb.validate hr|psa|finance [--report-dir kb/reports]     # one snapshot
python3 -m kb.validate --all --report-dir kb/reports    # what CI runs
python3 -m kb.validate <kb folder> [--manifest <path>]
```

It checks the manifest against the schema, every file's bytes, hash, lines and rows against the manifest, primary key uniqueness, and every declared key column for format and resolution. It writes `<kb>.json` and `<kb>.md` with, per file, the declared keys and how many rows fail format or do not resolve, plus examples and the canonical replacement where the alias table knows one.

Severity: **error** for a missing or changed file, wrong count, duplicate primary key, a key value in the wrong format, and an unresolved `table_id`, `op_id` or `bp_id`. **Warning** for an unresolved `domain_id` or `group_id`, a non-standard separator, no provenance column, no primary key or description. **Info** for rows the alias table can fix.

Exit code: `0` no errors, `1` errors, `2` manifest unreadable. With `--fail-on integrity` only integrity errors (manifest schema, a file missing, unlisted or changed since the manifest was generated, wrong line or row count) give `1`; content errors stay in the report. CI runs the full check (any error fails) on every snapshot, regenerates `kb/reports/` and fails if the reports differ from what is committed, so a change in a KB's warnings is reviewed in the pull request.

### Conforming a KB

`python3 -m kb.conform hr psa` rewrites the HR and PSA masters into contract form (Finance has `finance-kb/scripts/conform_contract.py`); it is idempotent, so run it after any research thread updates a master, then `python3 -m kb.refresh`. What it does: HR `bp_type` display names become `bp_name` next to a canonical `bp_id`; `op:` and `Segment: Operation (note)` references become `<Service>.<Operation>` (the text as written stays in `web_service_ops_raw`); PSA REST paths and renamed SOAP operations get their catalog op_id, and operations not in the catalog move to `apis/operations_unresolved.csv` (`candidate_op_id`), with `op_candidate` on chain rows that named them. The report has no timestamps, so the same input gives the same bytes.

## Snapshot

The explorer pipeline (`pipeline/processes.py`), the MCP bundle (`mcp/build_bundle.py`) and the validator read the knowledge bases only from `kb/snapshot/{hr,psa,finance}/`, through one loader, `kb/snapshot.py`. It is the only file that names where the masters live. `snapshot.path(kb, file)` refuses a file that is not in the snapshot's `kb_manifest.json` and refuses to read a snapshot whose files no longer match it.

- `kb/snapshot/<kb>/kb_manifest.json`: the contract manifest of the snapshot.
- `kb/snapshot/SNAPSHOT.json`: the hash list. Per KB, the sha256 of every copied file (equal to the master at the import commit), the snapshot hash, the manifest hash, and the master files left out.
- Left out of the snapshot: `source/`, `scripts/`, `tenant/` and any file with `tenant` in its name (tenant records stay off the public repo, SEC-003).
- `data/manifest.json` (`knowledge_bases.<kb>.sha256`) and the MCP bundle (`meta.kb_snapshots`) record the same snapshot hashes.

To take a newer version of a KB: `python3 -m kb.refresh` (or `--check` to see the diff only), then `pipeline/run.sh`, `python3 -m kb.validate --all --report-dir kb/reports`, and commit everything in one pull request.

## Changing the contract

Bump `contract_version` (in `keys.py`) for any rule change, update this file, `keys.py`, the schema and the tests in one commit, then regenerate the manifests and reports. A new KB conforms when `python3 -m kb.validate` exits 0 on it.
