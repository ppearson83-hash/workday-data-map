# Knowledge base contract (v1.1)

One set of rules that every Workday knowledge base in this project follows (HR, PSA, Finance, and any later one), so that an agent, the explorer or the map MCP server can follow a chain from data to business process to API to security across all of them with no per-KB special cases.

The contract has five parts:

1. **Join keys**: one canonical format for `table_id`, `bp_id`, `op_id`, `domain_id` (plus `group_id` and typed references).
2. **Manifest**: every KB folder has a generated `kb_manifest.json` that lists each file, its row count, hash, primary key, provenance column and which columns carry which keys. Shape: [`schema/kb_manifest.schema.json`](schema/kb_manifest.schema.json).
3. **Alias table**: [`bp_aliases.csv`](bp_aliases.csv) maps every BP name or id the KBs used to one canonical `bp_id`, and [`bp_registry.csv`](bp_registry.csv) is the canonical BP list.
4. **Validator**: `python3 -m kb.validate <kb folder>` checks a KB against all of the above and writes a conformance report.
5. **Source and confidence**: every published row says where it came from and how sure the map is; chain rows grade their evidence per hop (section 5). Current reports: [`reports/hr.md`](reports/hr.md), [`reports/psa.md`](reports/psa.md), [`reports/finance.md`](reports/finance.md), and for the two libraries in section 6, [`reports/assessment.md`](reports/assessment.md) and [`reports/integration.md`](reports/integration.md). All five conform (0 errors), and CI fails on any error.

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

### column_ref (contract 1.1)

**Format:** `<table_id>.<column>`, both as the catalog spells them. Regex `[a-z0-9][a-z0-9_]*\.[a-z0-9][a-z0-9_]*`.

**Resolves to:** `data/columns.parquet` (`table_name`, `column_name`). An unresolved column_ref is an error.

| Library | File, row | column_ref |
|---|---|---|
| Assessment | `kb/library/assessment/checks.csv`, ORG-01 | `supervisory_organization.supervisory_manager` |
| Integration | `kb/library/integration/concepts.csv`, `person.legal_first_name` rank 1 | `worker.legal_name_first_name` |

### source_ref (contract 1.1)

A read source that is not an API operation, typed by what it is:

| Form | Meaning |
|---|---|
| `wql:<alias>` | A WQL data source by its alias (`wql:allActiveEmployees`), or `wql:any` when any worker data source will do |
| `report:<name>` | A Workday report, snake_case (`report:period_close`) |
| `external:<name>` | Something outside Workday (`external:release_notes`) |

Regex `wql:[A-Za-z][A-Za-z0-9_]*|report:[a-z][a-z0-9_]*|external:[a-z][a-z0-9_]*`. There is no reference list for data sources or reports yet, so the validator checks format only. An API operation is never a source_ref: it is an `op_id`, and an operation the API catalog does not list goes in a non-key column (`candidate_ops`) until it does.

### Typed references

Columns that mix kinds (graph node ids, edge ends) use `<kind>:<canonical id>`, with kind one of `table`, `bp`, `op`, `domain`, `group`, `column` (1.1), `bo` (business object name), `area`. The part after the colon follows the rule for that kind, so `bp:create_job_requisition` is valid and `bp:Create Job Requisition` is not. Typed references are allowed only in columns the manifest declares as `typed_ref`. An unresolved typed reference has the severity of its kind: `domain:` and `group:` are warnings, `table:`, `bp:` and `op:` errors.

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
| column_ref (1.1) | `column_ref`; multi: `column_refs` |
| source_ref (1.1) | `data_source`; multi: `data_sources` |
| op_id, multi (1.1) | `op_ids` |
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

## 5. Source and confidence on published rows (MAP-004)

Every relationship-like row the explorer and the map MCP server publish says where it came from and how sure the map is, so a documented link and a name-match guess never read the same. The executable form is [`provenance.py`](provenance.py); `python3 -m kb.validate --all` fails on any published row that breaks it. This section adds rules for the published datasets only; the rules for KB files (sections 1 to 4, contract v1.0) are unchanged.

### Allowed values

| Column | Values | Meaning |
|---|---|---|
| `source` | `catalog` | Workday Data Cloud catalog export (tables, columns, foreign keys, domains) |
| | `public_api_directory` | Workday web service operation catalogue (operations, and the process an operation's directory entry names) |
| | `workday_docs` | Stated in Workday documentation, as recorded by the KB authors |
| | `tenant` | Exists in a real tenant. Only on Finance rows that come from `finance-kb/tenant/` (a business process type the tenant has); never on an HR or PSA row, and never with tenant values (SEC-003) |
| | `inferred` | Name matching, heuristics or general knowledge. Verify before relying on it |
| `confidence` | `high`, `medium`, `low` | What the KB states for the row (`med` is `medium`). When it states none: `high` for a documented source, `medium` when its source text also names an inferred part (`workday_docs+inferred`), `low` for `inferred` |

Neither column may be null or empty. A KB's free-text source becomes one value by the first origin it names in this order: `tenant`, `workday_docs`, `public_api_directory`, `catalog`, `inferred` (`workday_docs+catalog` is `workday_docs`: the docs state the link, the catalog only confirms the table exists). `docs` and `doc.workday.com` count as `workday_docs`; `general knowledge` counts as `inferred`.

### Datasets and how each is tagged

| Dataset (`data/`) | Relationship | source | confidence |
|---|---|---|---|
| `relationships` | table to table (foreign key) | `catalog` | `high` |
| `domains` | table or column to security domain | `catalog` | `high` |
| `apis` | operation to tables (`pipeline/apis.py` name matching) | `inferred` | `medium` when the whole object names the table (`table_match = exact`), else `low` (`partial`, `none`) |
| `process_tables` | table to business process | HR: `inferred` (business object name to table), Finance and PSA: the `bp_object_map.csv` row's source, chain-only pairs `inferred` | KB's, or the default |
| `process_apis` | business process to operation | HR `bp_op_links.csv`: `workday_docs` (process file) or `public_api_directory` (operation catalogue); Finance and PSA `operations.csv`: `public_api_directory`; chain rows: `workday_docs` when `op_confidence = high`, else `inferred` | KB's |
| `processes` | the process itself | KB's source (Finance BP types known only from the tenant: `tenant`, `high`); the text as written is in `source_note` | KB's, or the default |
| `process_steps`, `security_groups` | step, group to typical domains | KB's source | KB's, or the default |
| `chain` | table to process to operation to domains (MAP-007) | per hop (`src_*` columns, below); `source` is the weakest hop | the process-to-operation link's |

The process datasets, steps and groups also carry `kb` (`hr`, `psa`, `finance`). When two KB rows give the same link, the published row is the strongest: documented before inferred, then higher confidence.

### Chain rows and the evidence grade

A chain row (`mcp/data/map.json.gz` `chain`, one per row of each KB's chain file) keeps one source per hop in `hops`: `table`, `table_to_bp`, `bp`, `bp_to_op`, `op`, `domains`. A hop the row does not have is absent. `table_to_bp` takes the source of the KB's `bp_object_map.csv` row for that table and process when there is one, else `inferred`. The row's `confidence` is that of its process-to-operation link (`low` when it has none), and `evidence_grade` is computed from the hops:

| Grade | Rule |
|---|---|
| `A` | The row names a process and no hop is `inferred` |
| `B` | `bp_to_op` is documented (any source but `inferred`), and another hop is `inferred` or the row names no process (a table-to-operation row) |
| `C` | `bp_to_op` is `inferred` (a name match or a low-confidence link) |
| `D` | No `bp_to_op` hop: the row stops before an operation |

The grade ignores confidence on purpose: it says what kind of evidence each link has, and `confidence` says how sure the KB was. The row's `source` is still its weakest hop, for clients that read only `source`; sort and filter on `evidence_grade`, never on that. In `data/processes.parquet` each process gets an `evidence_grade` by the same rule, from its own source and its best table link and best operation link, and the explorer's process list sorts by it.

## Snapshot

The explorer pipeline (`pipeline/processes.py`), the MCP bundle (`mcp/build_bundle.py`) and the validator read the knowledge bases only from `kb/snapshot/{hr,psa,finance}/`, through one loader, `kb/snapshot.py`. It is the only file that names where the masters live. `snapshot.path(kb, file)` refuses a file that is not in the snapshot's `kb_manifest.json` and refuses to read a snapshot whose files no longer match it.

- `kb/snapshot/<kb>/kb_manifest.json`: the contract manifest of the snapshot.
- `kb/snapshot/SNAPSHOT.json`: the hash list. Per KB, the sha256 of every copied file (equal to the master at the import commit), the snapshot hash, the manifest hash, and the master files left out.
- Left out of the snapshot: `source/`, `scripts/`, `tenant/` and any file with `tenant` in its name (tenant records stay off the public repo, SEC-003).
- `data/manifest.json` (`knowledge_bases.<kb>.sha256`) and the MCP bundle (`meta.kb_snapshots`) record the same snapshot hashes.

To take a newer version of a KB: `python3 -m kb.refresh` (or `--check` to see the diff only), then `pipeline/run.sh`, `python3 -m kb.validate --all --report-dir kb/reports`, and commit everything in one pull request.

## 6. Libraries under the contract (MAP-018, contract 1.1)

Two files that are not Workday knowledge bases follow the same rules, so they join to the map with the same keys:

| Library | Folder | Master | Report |
|---|---|---|---|
| Assessment check catalogue (72 checks) | `kb/library/assessment/` | `checks.csv` itself | [`reports/assessment.md`](reports/assessment.md) |
| Integration concept library (127 concepts) | `kb/library/integration/` | `engine/knowledge/concepts.yaml`, flattened by `python3 -m kb.integration_concepts` | [`reports/integration.md`](reports/integration.md) |

`python3 -m kb.validate --all` validates them after the three KBs and adds one section to each report (rules in [`libraries.py`](libraries.py)):

- **Assessment:** per check, how many of its tables and columns resolve, which tables are stubs, how many op_ids resolve, and its other sources; a `map_support` computed from those, next to the hand-written `map_support_stated`, with every disagreement listed (as info, not an error: the two labels answer slightly different questions, and the list is for a person to review). `pipeline/checks.py` publishes the checks with the computed value as `data/assessment_checks.parquet` (`chk` in the explorer's SQL tab). The setup layer (ASM-006) adds `setup_objects.csv`, one row per configuration object the checks need beyond the catalog with its read path and evidence; each check names its `setup_needed`, and the report shows `map_support_with_setup` next to the catalog-only value. It is published as `data/setup_objects.parquet` (`setup` in the SQL tab).
- **Integration:** per concept, whether every Workday source column resolves; the count of fully resolved concepts equals the engine's own catalog check (`tests/test_kb_libraries.py`), and concepts with no source in the core catalog are listed with the engine's note.

A manifest says `contract_version` 1.1 only when it declares a 1.1 kind; the HR, PSA and Finance manifests stay 1.0 and their reports are unchanged.

## Changing the contract

Bump `contract_version` (in `keys.py`) for any rule change, update this file, `keys.py`, the schema and the tests in one commit, then regenerate the manifests and reports. A new KB conforms when `python3 -m kb.validate` exits 0 on it.

## When Workday releases: the map diff (MAP-014)

`python3 -m kb.map_diff --new <new data dir> --out <dir>` compares a new build of `data/` (from a new catalog export
or API list) with the committed one. It writes `map_diff.md`, ready to paste as a pull request body, and `map_diff.json`.
Both list the tables, columns, operations and domains that were added, removed, renamed or changed, and every KB row
(file and primary key) whose key columns cite a removed or renamed id, using the join keys above. Fix those rows before
the new build merges, or the KB answers with ids the map no longer has. The command only reads; it refuses to write
inside `data/` or `kb/`. A scheduled agent that opens the pull request is the next step.

## Between releases: the drift job (AI-015)

`python3 -m kb.drift psa` (weekly, `.github/workflows/kb-drift.yml`) checks the PSA knowledge base's SOAP operations
against Workday's public operation directory, `operations/index.html` on the host Tenant Build fetches WSDLs from. It is
one GET of a public page: no tenant, no token, no record read, and every call goes in the run's call log.

- The last reviewed KB is the file at the commit named `baseline_commit` in `kb/drift_state/psa.json` (or
  `--baseline-ref <sha>`, the workflow's `baseline_ref` input). A row it has that the snapshot lacks, while the
  directory still lists the operation, is restored exactly as it was, and the report names the directory entry that
  shows it exists. A run that writes the state file moves `baseline_commit` to the commit it ran on. To accept a
  deliberate removal, set `baseline_commit` to a commit that has it, in the same pull request.
- A restore changes the snapshot only. Fix the KB master too, or the next `python3 -m kb.refresh` copies the master
  back and drops the row again; the pull request body says so.
- A KB operation the directory no longer lists is reported and recorded in `kb/drift_state/psa.json`, not removed.
- `kb/drift_state/psa.json` records, per service, the directory's version, operation count and a sha256 of the sorted
  names. It holds no operation names: the repository keeps no copy of the catalogue beyond the ids the KB has.
- With `--write` it rewrites the KB file, its `kb_manifest.json` and its `SNAPSHOT.json` entry (the master hash is left
  as it was), and the state file. Nothing differs: "No drift on <date>", no file changes, no pull request.

The workflow commits a drift to a `bot/kb-drift-psa-*` branch and opens a pull request with the report, the scorecard
and the call log, unless one from an earlier run is still open. It rebuilds `data/`, reruns the map eval, scans the
commit and the report with gitleaks, and starts `ci.yml` on the branch, because a pull request opened by a workflow
token starts no workflow of its own. The job's token can write to any branch; what keeps the change off `main` is the
repository ruleset (required `ci-gate` and `fresh` checks, a reviewed pull request), not the job. The checkout keeps no
credentials, so the token is used only by the push and pull request steps. Other KBs and REST operations are later
slices.
