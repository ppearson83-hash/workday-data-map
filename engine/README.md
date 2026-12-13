# Spec-to-integration engine

Give it a supplier's interface specification; it produces a **Functional Design**, a **Technical Design**
and a **built, tested integration**, using the Workday data map (`../data/*.parquet`) to find source fields,
paths, APIs and security domains.

The point is flex and efficiency: **every integration is configuration, not code.** A new supplier is a new
`spec.yaml` (plus a short `decisions.yaml`); the engine, the transform vocabulary and the runtime never change.

```
 supplier spec (PDF / xls / OpenAPI / sample file)
        │  1. INGEST     AI agent (or adapter) writes spec.yaml in the Interface Spec Model  ── schemas/interface_spec.md
        ▼
   spec.yaml ──► 2. RESOLVE   field → concept → Workday column, path from Worker, domain   ── knowledge/concepts.yaml + data map
        │                     + analyst decisions.yaml (constants, run parameters, calculated fields)
        ▼
   mapping.yaml ─► 3. PATTERN   cheapest Workday pattern that fits (EIB, Core Connector, PECI,     ── knowledge/patterns.yaml
        │                       RaaS + external job, Orchestrate, Studio...) with effort and limits
        ▼
        4. BUILD     report_definition.yaml (custom report / RaaS), transform.xslt (Workday Document
        │            Transformation), integration.yaml (runs on the generic runtime outside Workday)
        ▼
        5. TEST      synthetic Workday extract → both build targets → outputs compared byte for byte
        │            → output validated against the supplier spec (mandatory, lengths, codes, formats)
        ▼
        6. DOCUMENT  FDD.md and TDD.md, generated from the same mapping, so docs and build can't drift
```

## Run

```bash
pip install -r engine/requirements.lock      # exact pins, Python 3.13
cd engine
python3 -m ie build examples/*/
python3 -m pytest -q tests
```

Each example gets an `out/` folder: `FDD.md`, `TDD.md`, `mapping.yaml`, `build/`, `test/`.

**Running on a schedule (INT-020).** `python3 -m ie.host <folder> <raas.json> --deliver sftp://... --log run.jsonl`
renders, validates, delivers with a credential from the scheduler's secret store and logs counts and hashes only.
Where it runs, what it costs and the weekly reference run: [host/README.md](host/README.md).

**True deltas (INT-005).** Add `--state <folder>` for a spec with a `delta` block: the host keeps the last delivered
run's snapshot there and sends only adds, changes and the spec's leaver record for each worker who has gone. The
folder must be outside any git checkout; [host/README.md](host/README.md) says where it lives on each host.

**Money files (INT-017).** A pay, pension or payment file declares a `money` block: where its control figures come
from (`pay_results`, `payment_run` or `ledger_control`), the amount fields that must tie, and the launch parameters
that name one period. `ie.run_integration` and `ie.host` then need `--control control.json` (the source's number of detail
records, `lines`, and a total per amount field) and `--runs <folder>` (outside any git checkout). Each run writes a run record with the
source figures, the file's figures and the difference. A run that differs by any amount, even a penny, is refused and no
file is written or delivered; a period that already has a released run is refused with that run's id unless the run
is a re-issue with `--reissue-by` and `--reissue-reason`, which the record keeps. A run counts as released only once its file
is written or delivered (a `<run_id>.released` marker beside the record), so a failed delivery can simply be retried;
the runs folder is refused inside a git checkout, period parameters are compared trimmed with dates as `YYYY-MM-DD`,
and synthetic runs never block a real period. The build's synthetic run record,
`out/test/run_record.json`, ties the file to the amounts in the extract before any transform, and the finance owner's
sign-off names it (INT-015): rebuild with a different result and they sign again. Bank and government id values
(sensitivity classes `bank`, `gov_id`) are masked in every committed test file, keeping their length so fixed-width
positions hold; the comparisons and validation use the real synthetic values. PAPDIS uses it.

**Fixed-width files (INT-011).** Each field has `position: {start, length}` (start is checked to follow on from the
field before it) and `pad: zero` for numbers right-aligned in zeros; anything else is left-aligned in spaces. The
validator cuts every line at those positions and checks line length, padding, alignment, ASCII when the spec says
`encoding: ascii`, each value against its field, and header and trailer counts and totals against the detail lines.
`money.minor_units: 2` lets a file write pence while its control figures stay in pounds, and the `unaccent` transform
turns accented Latin letters into plain ones (one for one, so XSLT `translate()` is its exact twin). The bank example's
committed test files carry masked bank details, so a synthetic host run of it fails validation on purpose; run it from
`ie.build` instead.

**Bank files (FIN-012).** `examples/payment_pain001` is an ISO 20022 pain.001.001.09 credit transfer file for the
Finance module's supplier payment runs. XML specs can now say `format.namespace`, a `format.root` path
(`Document/CstmrCdtTrfInitn`), records written once with their counts and control sums (the group header), a record's
`xml_parent` (the payment information block that holds the credit transfers), attributes in `xml_path`
(`Amt/InstdAmt/@Ccy`), and `format.xsd`, a published schema the validator applies before the spec's own checks. The
ISO 20022 schema is not committed, because its terms don't plainly allow redistribution: `python3
schemas/iso20022/fetch.py` downloads it and pins its sha256 (`schemas/iso20022/SOURCE.md`). The file's extract is not a Workday report:
a detail field with `source: {kind: input, key: ...}` reads a key of the hand-off the Finance module gives
(`fin_payment_run_file_input`). `python3 -m ie payment-run <run.json> <folder outside git>` turns a released run into
the entries, launch parameters and control figures for `ie.run_integration`, which writes the file only when it ties
to the run's own count and control sum, and once per run (the money block, INT-017). A run that is not released,
mixes currencies, or has an amount that is not a positive figure in whole cents is refused whole.
`python3 -m ie camt053 <statement.xml>` reads a camt.053 bank statement for reconciliation and refuses the whole file
unless every statement's opening balance plus its booked entries equals its closing balance (and the bank's own
transaction summary, where given, agrees); lines come back signed, with the end-to-end id our pain.001 gave the
payment. Both are files only: nothing connects to a bank or moves money (SEC-002).

**Payroll export (HR-010).** `examples/payroll_export_xero` is the period payroll export: one object per employee in
the parts of Xero Payroll UK's `Employee`, `Employment` and `SalaryAndWage` objects. A JSON spec can now name
`format.json_schema`: a committed schema file under `schemas/` with its sha256, `parts` (which key of a record is
which schema component) and `not_held` (properties the supplier requires and the source does not hold: counted in
every report, never failed, never invented). The validator checks every record's parts after the spec's own checks,
with messages that name the rule and never quote a value; decimal and integer fields are written as JSON numbers
with the digits they have (`52500.00` stays `52500.00`; no amount passes through a binary float), and a value that
is not a plain JSON number stays text for the validator to report. A money file with a schema is refused before its
period is used up when it fails a check. Only for a file checked against a JSON schema, never a bank file with an
`xsd` (FIN-012 stays strict: any issue refuses), a cell a register decision with handling `exception` leaves blank is
not counted (DEC-001, gender). The extract is not a Workday report; `context.source_label` names the source in the
generated FDD and TDD (they say Workday unless a spec sets it), and the TDD then says which of its Workday pattern
sections do not apply:
`python3 -m ie payroll-export <plan.json> <folder outside git> --payroll-calendar-id ID --earnings-rate-id ID` turns
the core's `payroll_export_plan` into the entries, launch parameters and control figures, recounts employees,
starters, leavers and base pay from the records and refuses a hand-off that does not tie, and writes the export
report (control totals, changes, next period, exceptions; worker numbers only). `python3 -m ie payroll-export-verify
<plan.json> <file>` gives the file's sha256 for the core's export record and refuses a rerun whose bytes differ from
the recorded file. Xero has no period file, so the period, version, totals and next-period section are in the report
and the core's record, not in the file (`examples/payroll_export_xero/SOURCE.md`). Files only: nothing calls Xero.

**Map version.** Every `mapping.yaml` starts with a `map:` block (the `map_version` the MCP server reports for this
`data/` commit, the catalog export date, and the `data/manifest.json` hashes of the parquet files the engine read).
FDD and TDD show the same `map_version`. The build exits non-zero, naming the example and field, if a catalog column
the spec relies on (concept hint or decision) no longer exists in `data/`.

**CI.** The `engine-test` job in `.github/workflows/engine.yml` (also the deploy gate on main) rebuilds both examples, runs `tests/`, and fails if the
committed `out/` folders are stale, so a catalog refresh can't silently change a delivered integration.

**Header and trailer records (INT-004).** A spec may list records that occur `once` before and after the one
repeating detail record. Their fields take a fixed `value:` (record type codes) or an `aggregate:` computed from the
detail lines as written: `{fn: count}` or `{fn: sum, of: <detail field id>}`. The runtime sums with exact decimals;
the XSLT twin sums with a tail-recursive template that applies the detail field's own transform, so both targets
agree byte for byte. The validator recomputes every count and total from the detail lines in the file.

**Decision register (INT-013).** `knowledge/decision_register.yaml` records what happens to a Workday value a
supplier's code set cannot carry, once per code set (concept plus allowed codes), with an owner role, reason, legal
basis, the supplier's written answer, outcome and date. A coded field whose transform could recode a value (a value
map's `else`, or `default()`) only builds when an entry covers it and has an owner and outcome; otherwise the build
stops naming the field. Every interface with the same code set reuses the entry (the census reuses PAPDIS's gender
decision DEC-001 with no `decisions.yaml` line). Each run's `test_report.json` lists people affected per decision
(counts only), and the FDD lists every decision with owner, reason and date.

**Number rounding (INT-027).** The `number` op rounds half away from zero on the decimal text, not on a double:
the first dropped digit decides, so 0.015 gives 0.02, -0.015 gives -0.02 and 1.235 gives 1.24. One leading `+` and
surrounding spaces are ignored, and a zero result never carries a minus sign. Anything that is not a plain decimal
(`1e3`, `1,000`, `NaN`, `+-5`, non-ASCII digits or spaces) gives blank, and so does a value with more than 15
significant digits before the point plus decimals (leading zeros do not count), because XSLT's only number type is a double and is exact only up to there. The runtime
(`transforms.number`) and the XSLT do the same digit arithmetic, so their files are byte-identical; a test runs both
over a few hundred half-way and edge values.

**Blueprint as a second source (INT-018).** `knowledge/concepts_blueprint.yaml` binds each concept to a SQL
expression over the free-to-run blueprint schema (`blueprint/core/migrations`, `blueprint/hr/schema.sql`), or records
a gap with its reason; nothing is guessed. Every build also writes `out/blueprint/coverage.json` (which fields the
blueprint can source, and why the rest can't) and `out/blueprint/extract.sql`, which returns the same JSON shape as
the Workday report. Those rows go through the same runtime, so transforms, decisions and validation are shared. A test
loads the same synthetic people into both shapes and checks the SCIM output is identical apart from the two gap
fields (preferred given and family name, which the blueprint holds only as one display name). Coverage today:
SCIM 10 of 12 fields, PAPDIS 9 of 28 (address keys, pension and payroll results are not in the blueprint yet),
census 5 of 6. The database test needs Postgres (`PGHOST=... python -m pytest engine/tests`); CI runs one.

**Migration extractor (INT-019).** For a customer leaving Workday the target is a blueprint table, not a supplier
file. `python3 -m ie target core employment` reads the table from the SQL files (CREATE TABLE plus later ALTER TABLE)
and prints a spec: one field per staging-contract column, required from NOT NULL, codes from `CHECK ... IN`, concept
hints from `concepts_blueprint.yaml`. The build then makes the Workday report definition as usual and, because the
spec has `context.staging`, writes the extract as a staging run (`out/staging/manifest.json` plus
`<schema>/<table>.parquet`, contract version 1) with `staging/writer.py`'s own functions, so it feeds the same route
as the Business Central and Fabric targets. `out/blueprint/target_columns.json` marks every column sourced, derived,
constant or no Workday source (`target_class:` in decisions.yaml marks a derived key) and lists the differences from
the hand-kept `kb/snapshot/hr/data/target_schema_mapping.csv`. A Postgres test loads the same rows into the real
schema and checks `staging/writer.py` writes byte-identical parquet and the same manifest entry. The example's staging run
is gitignored (it holds person_id columns and row counts); `out/test/test_report.json` records its sha256, so CI
still catches a change in the bytes.

INT-034 adds `core.person` and `core.external_ref`, so the Business Central employee load reads people, their
employments and their Workday keys from the engine. A jsonb column becomes one engine field per key, listed in
`knowledge/blueprint_json.yaml` (`legal_name__given`, `legal_name__family`), and the extractor joins them into the JSON
text Postgres itself prints (keys shortest first, Postgres's escaping). A text primary key is written only when its
values sort the same in C and en_US collations (lowercase letters and digits, or uuid-shaped throughout); anything
else is refused rather than written in a different order. A database whose locale sorts letter pairs as one letter (Danish, Czech) needs C collation on the key column. Both tables are checked byte for byte against
`staging/writer.py` through Postgres, including names with quotes, accents and backslashes.

**PII gate at ingest (INT-028, SEC-022).** Supplier samples, spec extracts and attachments reach a model only
through `ie.ingest.prepare(text, name)` (or `python3 -m ie ingest SAMPLE`). It runs `gate()` from
`security/pii/detect.py`, hands on only the scrubbed text and a report that names rules and places, never values,
and raises `SampleRefused` when real-looking people remain, so unsafe text cannot be forwarded by forgetting a check.
Then ask the supplier for a synthetic file. `ie.testdata.FICTIONAL_NAMES` and its docstring state the generator's
safe ranges.

**Value maps checked (INT-006).** `knowledge/value_maps_verified.yaml` lists Workday's delivered reference values
for each value map, confirmed against a Workday tenant on 2026-12-02, and where each lands; a test fails if a map
change sends one elsewhere. Genders other than Male and Female follow DEC-001, and Semimonthly has no PAPDIS
frequency code. A customer's own values go in that integration's `decisions.yaml`, never in the repo.

**Ingest adapters (INT-002).** `ie/adapters.py` converts machine-readable supplier specs into the Interface Spec
Model: `from_openapi` (one OpenAPI 3 component schema becomes a JSON record), `from_xsd` (one repeating element
becomes an XML record) and `from_field_table` (a CSV field list, for csv or fixed-width files). A small base file
supplies what a machine spec never says (supplier, transport, population). Every source passes the PII gate in strict
mode first: a field list holding a real-looking person is refused, not scrubbed. Anything an adapter had to guess is
marked `unsure: <reason>`, and `ie/specmodel.py` checks the result (`python3 -m ie check-spec`). The build refuses a
spec that is invalid or still has an unsure field, so a person must review each guess. PDFs go through
`skills/pdf-spec-ingest.md`, a prompt that drafts a spec from gated text and marks every uncertain field.
`ingest/conversions.yaml` lists each conversion; `python3 -m ie convert-all` regenerates `ingest/out/`, and a test
fails when the committed output is stale or when converted PAPDIS and SCIM differ from the hand-written specs
anywhere not listed in `ingest/differences.yaml`.

**Validation report.** `ie.validate.validate(spec, text)` checks CSV, fixed-width, JSON and XML output against the spec
(mandatory, type, length, codes, date formats, fields not in the spec) and returns one shape for every format:
`{format, status: pass|fail, records, issues: [{row, field, error}]}`. Row 0 means the file or header.

## Worked examples

| Example | Spec | Format | Pattern chosen | Result |
|---|---|---|---|---|
| `examples/papdis` | UK PAPDIS 1.1 pension file (public standard, 55 fields) | CSV to SFTP, per pay period | EIB outbound + Document Transformation | 55/55 fields sourced (28 Workday, 7 run parameters, 2 constants, 18 agreed blank); XSLT and runtime outputs identical; Gender taken from Reporting Gender (PAPDIS accepts only M/F); anything else is reported as an exception |
| `examples/scim` | SCIM 2.0 User + Enterprise extension (RFC 7643) | JSON over HTTPS, delta | RaaS pulled by an external job | 12/12 fields resolved with no decisions file; JSON validated against the spec; the synthetic unknown-status row is sent with `active` blank and reported as an exception |
| `examples/census` | Salary census with header, detail and trailer records (illustrative, INT-004) | CSV to SFTP, annual | EIB outbound + Document Transformation | Header and trailer from the spec (`value:` record types, `aggregate:` count and control total); trailer count and total computed from the detail lines by both targets, identical byte for byte, and checked again by the validator |
| `examples/bank_payment_fixed` | UK payroll bank credit file: header, 100-character Standard 18-style credit records, trailer with count and pence total (INT-011, our layout) | Fixed width to SFTP, per pay date | EIB outbound + Document Transformation | Runtime and XSLT identical; validated by position and padding; ties to the payment run (INT-017); bank details masked |
| `examples/payment_pain001` | ISO 20022 pain.001.001.09 supplier credit transfer file (FIN-012), from a released payment run | XML uploaded through the bank's channel, per payment run | EIB outbound + Document Transformation | Valid against the published pain.001 schema; group header count and control sum computed from the credit transfers and checked again; ties to the payment run, once per run (INT-017); bank details masked |
| `examples/blueprint_person` | Blueprint table `core.person` (INT-034, generated spec) | Staging run (parquet + manifest) | RaaS pulled by an external job | 11 fields for 10 columns: legal name from two key fields into jsonb, id derived from the worker WID, created_at from the run's loaded_at, auth_user_id and event_id left to the new system |
| `examples/blueprint_external_ref` | Blueprint table `core.external_ref` (INT-034, generated spec) | Staging run (parquet + manifest) | RaaS pulled by an external job | 4 columns: the worker WID as text and as the person uuid, system and object constant |
| `examples/blueprint_employment` | Blueprint table `core.employment` (INT-019, generated spec) | Staging run (parquet + manifest) | RaaS pulled by an external job | 9 columns: 6 sourced, 2 derived keys from the worker WID, 1 constant; status from Currently Active, with anything else sent blank under DEC-005; three differences from the hand-kept mapping listed (pre-hires, contracts, position) |

The PAPDIS run found three real problems on synthetic data before anyone looked at a tenant: NINOs with spaces
were cut to 9 characters (fixed once in the concept library, so every future spec gets it), PAPDIS makes `Address2`
mandatory although many UK addresses have one line (fixed with a calculated-field decision), and Workday gender
values beyond Male/Female have no PAPDIS code (decided: use Reporting Gender, report anything else as an exception).

## Where AI fits, and where it doesn't

- **Ingest** is the AI step: reading a 30-page PDF into `spec.yaml`. Deterministic adapters can cover machine-readable specs later (OpenAPI, XSD, CSV field tables).
- **Resolve** is deterministic and explainable: every field says how it matched (`hint`, `synonym`, `decision`, `catalog_search`) and its confidence. An agent may propose `decisions.yaml` entries; a consultant agrees them.
- **Build, test and documents** are pure functions of the mapping. No generated code to review line by line: the XSLT is compiled from a 9-op vocabulary with a Python twin, and the test proves they agree.

## Security design per integration (SEC-023)

Every outbound build designs the integration's own security and stops if a control is missing
(`ie/security.py`):

- **Classes.** Each field sent carries one SEC-004 class (`class` in `mapping.yaml`), read from
  `security/sensitivity/domain_classes.csv` through the field's domain. Constants are `public`, launch parameters
  `internal`, and sums take the class of what they add up. A field with no domain (a calculated field or custom
  object) needs `fields.<id>.security: {domain, class}` in decisions.yaml. A decision may raise a class but never
  lower it.
- **Domains.** The smallest Get-only set that covers the fields, chosen from data domains (Person Data, Worker Data,
  Public Reporting Items, Reports). Among equals it picks the least sensitive class, then the fewest exposed columns.
  Each domain shows how many catalog columns it exposes (`data/domains.parquet`, table- and column-level grants),
  and gets a ⚠ above 10 per mapped field.
- **Controls in decisions.yaml `security:`:**
  - `group` is constrained with a `scope`, or unconstrained with a `reason`.
  - A file transport needs payload `encryption` (pgp, cms or age) and a `key_owner`. `https_api` needs a
    `credential_owner`.
  - `owners.integration_owner` and `owners.data_owner` are required.
  - Every exception, such as ISU password expiry off, needs a reason, a rotation rule and an owner. An empty
    list needs `no_exceptions_reason`. An unknown transport method stops the build.
  - A domain named in decisions.yaml must secure the field's column in the catalog.
  - All owners are roles, never people.
- **Output.** `out/security/summary.json` lists the domains, the classes sent, the recipient, the transport, the
  owners and the exceptions. It is what disclosure sign-off (INT-014/015) and minimisation (INT-016) read. TDD
  section 6 and FDD section 7 render the same design.

## Inbound loads (INT-009)

A spec with `direction: inbound` builds a load into Workday instead of a report out of it.
`examples/time_off_inbound/` is an illustrative absence tracker sending approved time off to `Enter_Time_Off`:

```bash
python3 -m ie build examples/time_off_inbound
```

- **Target.** `context.target_operation` names an operation in `knowledge/inbound_operations.yaml`, which lists its
  slots (each with the element path and reference ID type) and the schema it is checked against. Spec fields reach a
  slot by concept, or by `target:` in decisions.yaml for tenant configuration such as Time Off Types.
- **Field check (INT-035).** Copied Workday schema files stay private, so the repo holds no XSD. `ie/fieldcheck.py`
  checks every request against the operation's request fields in `data/api_fields.parquet`: unknown elements,
  required elements, repeats, value types (date, decimal digits and scale, string length, boolean), reference IDs,
  the entry order and the ID types from `knowledge/inbound_operations.yaml`. If a schema fetched at run time is
  placed at the operation's `xsd:` path (`knowledge/wsdl/`, gitignored), the load is also validated against it.
  Workday validates again on submit, after the preview.
- **Rejects.** A row with a bad date, a non-positive quantity or a code missing from the value map is rejected with
  its reason and listed in `LOAD.md`. It is never loaded with a guess, and value maps for reference IDs may not have
  `else`.
- **Controls.** Before anything else, `out/load/control.json` checks the supplier's `.ctl` record count and control
  total against the file, rows in = loaded + rejected, and the loaded total = the total in the requests.
  `ready_for_human_step` is true only when every check passes.
- **Nothing is submitted.** The build writes `out/load/request_NNN.xml` and stops (`submitted: false`). A person
  loads them through an EIB, or through the live MCP's preview then submit, as `LOAD.md` sets out. Auto-complete is
  off unless decisions.yaml turns it on, so entries go through the tenant's own approvals.

## Engine tools for an agent (INT-007)

`python3 -m ie.mcp_server` is a local MCP server (stdio) with five tools: `check_spec`, `resolve`, `pick_pattern`,
`compile` and `validate_output`. Each returns what the command line produces (tests/test_tools.py compares them
byte for byte with the committed examples), and every result carries the `map_version`.

```json
{"mcpServers": {"integration-engine": {"command": "python3", "args": ["-m", "ie.mcp_server"], "cwd": "<repo>/engine"}}}
```

- **Who is signed in.** The OS account that started the server, recorded as `os:<account>`. A tool argument can't
  name a caller (unknown arguments are refused), and `tools.Session` refuses to run without one.
- **Where specs go.** The spec and decisions arrive as YAML text in the call, so they never pass through the public
  site. `compile` writes only to `~/.local/share/ie-engine/runs/os_<account>/<run id>/` (change with `--workspace`),
  never to the repository, `data/` or `knowledge/`.
- **Audit.** Every call, refused or not, appends a line to `audit.jsonl` in the workspace: time, caller, tool, a
  SHA-256 of the spec (never the spec itself), outcome and `map_version`.
- **Not on `/mcp`.** The anonymous map endpoint keeps only its read-only map tools (SEC-017). There is no network
  transport here on purpose: a hosted engine server belongs behind the AI platform's sign-in, which passes its
  verified subject to `tools.Session`.

## Files

| Path | What |
|---|---|
| `schemas/interface_spec.md` | Interface Spec Model: the one shape every supplier spec is turned into |
| `schemas/concepts.md` | Concept library format |
| `knowledge/concepts.yaml` | 127 reusable business concepts mapped to catalog columns (all verified against the map) |
| `knowledge/decision_register.yaml`, `ie/decisions.py` | Decision register for values a supplier's code set cannot carry, and the build gate |
| `knowledge/patterns.yaml` | 13 Workday integration patterns with limits, effort, delta requirements and 12 ordered selection rules |
| `ie/resolve.py` | Field → concept → Workday source, path from Worker, security domain |
| `ie/pattern.py` | Executable twin of the selection rules |
| `ie/transforms.py`, `ie/runtime.py`, `ie/xslt.py` | Transform vocabulary, generic runtime (csv/fixed/json/xml), XSLT 1.0 compiler |
| `ie/testdata.py`, `ie/validate.py` | Synthetic RaaS extracts with edge cases; spec validator (CSV, fixed width, JSON, XML with a published schema) |
| `ie/security.py` | Least-privilege security design, sensitivity classes and the build gate for missing controls (SEC-023) |
| `ie/inbound.py`, `ie/fieldcheck.py`, `knowledge/inbound_operations.yaml`, `templates/load.md.j2` | Inbound loads: supplier file to schema-checked web service requests with controls (INT-009) |
| `ie/tools.py`, `ie/mcp_server.py` | Engine stages as tools for a signed-in caller, with an audit log; local MCP server (INT-007) |
| `ie/payment_run.py`, `ie/camt053.py`, `schemas/iso20022/` | Bank files (FIN-012): a released payment run as pain.001 run inputs; a camt.053 statement read whole only when it balances; the pinned fetch of the published pain.001 schema |
| `ie/mapver.py` | Map version pin read from `mcp/data/map.json.gz` and `data/manifest.json` |
| `templates/fdd.md.j2`, `templates/tdd.md.j2` | Document templates |

## Guardrails

- The engine never writes to a Workday tenant. The TDD ends with a manual deployment checklist.
- Test data is synthetic. Never commit tenant extracts to this repo (the explorer is public on Vercel Hobby).
- Gaps the core catalog can't fill (pay results detail, UK auto-enrolment status, benefit elections) are flagged, not guessed.
