# Runnable tenant health checks

`backlog/health/checks.json` says **what** to check. This folder makes checks **run**: each pack in `packs/`
turns catalogue checks into calls on the live tenant MCP tools (`tenant_wql_query`, `tenant_soap_get`,
`tenant_rest_get`, `tenant_run_report`, all read-only) plus a threshold rule. The same pack runs in two places:

- `runner.py`: Python, used by tests against recorded fixtures (`fixtures/`) and by offline runs.
- `runner.mjs`: JavaScript, used server-side by the private signed-in Tenant health page (the Worker's `/health` route).
  It must give the same result as `runner.py` on every fixture (conformance test).

The ten native audit checks (HC-C-025 to HC-C-030, HC-D-013, HC-D-037, HC-I-019, HC-I-020) can also be scored from
exported delivered audits with the NativeAudit rule (`assessment/controls/native_audit.py`, Python only); its
`health_results()` gives the `{check id: {status, detail?}}` shape the score takes. See `assessment/controls/README.md`.

Nothing in this folder is published as a static file: only the private `/health` function bundles the code, the
generated modules below and nothing else (`pipeline/publish.json`). Fixtures are synthetic, never tenant data.

## Offline: the scored snapshot of a capture store (`capture.py score`, `snapshot.py`)

`python3 health/capture.py score <store> [--as-of D] [--no-network] [--run-id R]` scores a private capture store
(`capture/README.md`) with no tenant connection and writes `<store>/snapshots/<run id>.json` and `.md`.

- **Pack checks** run from the store. A recorded call answers first. A query that is a plain
  `SELECT fields FROM source [WHERE ...]` and has no recording is answered from a bulk read of the same source and
  data source filter whose parts hold every field selected or tested; parts are put together by `workdayID`. The
  text after FROM must be the bulk read's own (white space outside quotes aside), or the bulk read had no WHERE and
  the query's WHERE is small enough to evaluate on its rows: tests joined by AND only or by OR only, each
  `field is empty`, `field is not empty` or `field = != < <= > >= literal` (true, false, a number, a quoted string;
  ordering only for numbers and ISO dates; text equality only on text values, never on an instance). `limit` and
  `cursor` page the answer as the live tool does. Of several bulk reads that fit, the newest `captured_at` answers.
- A bulk part that differs from its manifest hash, is incomplete or does not line up, and a WHERE test whose reading
  is not certain on the values, make the check an `error` (`BulkUnusable`). A query nothing in the store answers
  makes the check `skipped` with the reason "not in the store" (`capture.py replay` keeps it an `error`,
  `NotRecorded`). Write a new pack check as a failing count and a population count with a small WHERE when it
  should replay from bulk data (`packs/people_data.md`).
- **Delivered audits** exported to `<store>/native_audits` run through the NativeAudit importer. When a check has
  both, the audit wins over the pack's stand-in query and the other result is kept as `alternate`.
- **Everything else** is `skipped` with the reason from the store's `capture_list.json`.
- **Score**: `score` is SCORE.md over all 144 checks (not run lowers coverage, an untested severity-5 check caps,
  under 60% coverage is "Not scored"). `score_runnable` is the `/health` page's scope: the checks a pack or an
  exported audit could run, with `catalogue_reach`.
- **Format**: `snapshot` has the page's snapshot keys (`run_id, extracted_at, as_of, scoring_version,
  catalogue_version, parameter_set, packs, results`) plus `mode: "offline"`, so it is a valid history entry, and the
  file has the keys of the page's "Download snapshot JSON" (`snapshot, score, moved, trend`). Each result adds
  `sources` (store file names) and, for a pack check, `query_hash` (the first 16 hex of the sha256 of its rendered
  queries and every rule field, join included, so two runs of the same rules at the same as-of date have the same hash). Results hold statuses, counts, rates, hashed ids and file names, never a row.
- A snapshot is tenant data. `snapshot.write` refuses a folder inside this repository and any folder with a `.git`
  above it; `snapshots/` and `native_audit_salt` are in `.gitignore`.

## Trend view and board one-pager (`onepager.py`, TH-013)

`python3 health/onepager.py <store> [--run R]` writes `<store>/onepager/<run id>.html`: one A4 page with the score,
band, cap, movement since the previous run, coverage, a trend chart (overall and pillar scores with the bands shaded,
a diamond on restated runs and a red ring on runs under 60% coverage), the four checks costing the most points, open
severity-5 findings and severity-5 checks not tested (by title, with the reason), the per-framework coverage table and
the statement that the score is a diagnostic and not an audit opinion. The chart and the page read scores only through
`scores_table()`, which today reads `<store>/snapshots/*.json`; when the TH-011 ledger lands only that function changes.
`render()` takes a layout-neutral model, so the ASM-010 board pack can print its own content in the same layout. The
page holds catalogue titles, scores and counts, never a result row, hash or worker id, and is refused inside a repository.

## Verify saved snapshots (TH-011)

Run `python3 health/snapshot_proof.py <first.json> <second.json>` on existing files in append order.
The command prints the run id and a SHA-256 checkpoint for each snapshot. Keep those checkpoints separately
from the snapshots. To verify the files later, add one `--expect <sha256>` per snapshot, in the same order.
Verification stops at the first mismatch and reports the run id. The checkpoint covers the preceding
checkpoint and the whole document, including results, evidence and score. JSON formatting can change without
affecting it. The command reads the files in place and returns checkpoints on standard output.

### The evidence ledger (`ledger.py`)

`python3 health/ledger.py append <store>/ledger.sqlite <snapshot.json> ...` appends each scored run to an
insert-only SQLite store in the private store (the command refuses a path inside this repository). It has the
SCORE.md tables `runs`, `results` and `scores`; each run row holds the hash of its result rows (status, counts and
the SHA-256 of its evidence and sources, never the evidence itself), the hash of its score and the hash of the run
before it. The database refuses UPDATE and DELETE on all three tables. `ledger.py verify <db>` prints `ok N runs`
or the first run whose rows or link changed. `ledger.py export <db> <out.json> --from D --to D` writes runs,
results, scores and the chain proof for a date range. `append` prints each run's hash: keep the last one outside
the store and pass it as `--head` to `verify` or `ledger_verify.py`, which catches a chain rebuilt from scratch by
someone holding the file. An auditor checks it on any machine with
`python3 ledger_verify.py <out.json>` (that one file, standard library only).

### Evidence and person-level lists (`evidence.py`, TH-017)

Evidence is kept to ids, counts, bands, hashes and timestamps: `EvidenceWriter.record` refuses any other field
(dates and plain numbers only under exact names such as `as_of` or `failing`), and a name, an IBAN or an all-digit
"hash" in an allowed field. `snapshot.write` runs every result's status and counts through the same allow-list. Bank, tax and worker values are keyed with a per-tenant salt kept in
`<store parent>/.keys/<store name>.evidence_salt`, never in the store, the ledger or an export. `snapshot.write`
moves every result's id list (the runner's hashed Workday ids) to `<store>/restricted/<run>/<check>.json` (0600, 90-day retention) and the snapshot
keeps `evidence_count` and `evidence_sha256`; a people or payroll finding there is a case for the HR owner.
Only the restricted level reads those files (`read_person_list(..., role="restricted")`, `cases`). The score page
shows evidence counts only, and `explain` never carries the lists (tests/test_health_evidence.py); new views use
`public_view`. Retention counts from the day the snapshot is written. Back up the `.keys` folder with the store:
a store moved without it gets a new salt. `python3 health/evidence.py purge <store>` deletes lists
past retention; the counts and hashes in the ledger chain stay verifiable.

## Live, through the one tenant access layer (`live.py`, TH-020)

`python3 health/live.py run run.json granted.csv <store> --log <file>` reads every pack check from a tenant through
`tenant_access/access.py`. Each call is checked against the shared read-only rules (`tenant_access/read_rules.json`, the same file
the live MCP checks) and sent through security's pull gate. The gate pins the named tenant, checks every request and
signs one pull record, which goes to `<store>/pull_records/`. Each answer is kept in the store as a recorded call, so
the snapshot and the area findings come from the same replay as every other run. A read the run's plan does not cover
is not sent, and its check is `skipped`. Credentials come from the environment only (`WDPULL_*`, and
`WDPULL_RECORD_KEY` for the record). `tests/test_tenant_access.py` fails if code under `health/` reaches a tenant any
other way. Who else reads a tenant, and what each must change to use the layer: `tenant_access/ADOPTION.md`.

## A customer's pull (`extract.py`, TH-004)

The read-only connector (`assessment/connector`, ASM-004) leaves one JSONL file per complete read and the read list it
pulled with. `python3 health/extract.py score <extract dir> <reads.json> <store> [--as-of D] [--run-id R]` turns
each WQL read into a bulk item of `<store>/bulk/pull/` (its query, every row, the hash `capture.py` checks), then
writes the scored snapshot and the area findings with no network. The rules run for the day the pull finished
(`--captured-at`, else the extract folder's time) unless `--as-of` says otherwise, and the snapshot is named
`pull-<that moment>`; a run id that exists already is refused rather than overwritten. The same pack rules score it through the same
replay as the demo capture, so there is no second rule engine. `import` does the first step only.

- Reads that are not WQL, are skipped in the read list, have a query with no plain field list, or have no extract
  file are left out, and the command prints each with its reason. The checks they would have answered are
  `skipped` ("not in the store"); a value the replay cannot read for certain is an `error`. Neither is ever red.
- The store is tenant data, so `import` refuses a folder inside this repository or under a `.git`.
- The gate's plan (`security/pull_gate/pull_plan.py`) is built from the assessment checks (`kb/library/assessment`),
  not from the health packs, so a pull covers only the pack fields those checks also name. Until the plan also reads
  the health packs' fields, a check whose fields were not pulled stays `skipped`.
- `health/synthetic_pull.py` writes a made-up pull of three sources with ten planted findings (`PLANTED`);
  `tests/test_health_extract.py` scores it and checks that every catalogue id has a status, exactly the planted
  findings fail, an unreadable value is an error, a missing read is skipped, and `query_hash` is the same over two runs.

## Thin HR compliance slice (`people_compliance.py`, TH-019)

`python3 health/people_compliance.py run <store> [--as-of D] [--run-id R]` runs five people checks that need no pay
data (HC-D-014 right to work, HC-D-015 expired work authorisation, HC-D-016 overdue data subject requests, HC-D-017
leavers past retention, HC-D-022 contract or employment end passed) through the same offline replay as the packs, and
reports leavers with live access (HC-C-001) beside them. Results are counts by country; a person-level finding opens
one case for the role its catalogue remediation names, through the TH-017 evidence writer (salted ids under
`<store>/restricted/`), and the result keeps only `evidence_count` and `evidence_sha256`. The tenant's own names (the
expiry field, the request source and its fields) come from `tenant_settings.json` (`rtw_expiry_field`, `dsr_source`,
`dsr_country_field`, `dsr_due_field`, `dsr_open_field`); without them those checks are skipped. The snapshot summary
says "people compliance: not assessed" unless all five ran, and HC-D-014 (severity 5) not tested caps the band.

### The full HR compliance pack (`--full`, TH-008)

`people_compliance.py run <store> --full [--pay-transparency <dir>]` adds the rest of the HR compliance checks: HC-D-019
(implausible dates), HC-D-020 (core fields empty), HC-D-023 (expired certifications) and HC-I-005 (new hires without a
background check) reuse their pack's failing query with the country added and keep the pack's thresholds; HC-D-018
reads the ASM-018 frozen pay transparency dataset (hash checked against its manifest, emptiness counted by location and
attribute, no pay value read); HC-D-021 counts events over 30 days in an inbox from the tenant's event source
(`bp_event_source` and its field settings); HC-C-020 is listed as not runnable (SOAP reads). In the full pack HC-D-016
and HC-D-017 name the policy they tested against (`dsr_policy_version`, `retention_policy_version`) or are skipped.
`health/hr_compliance.json` switches the pack on and names its gates: ASM-003 privacy controls and the ASM-019 output
level tests. `tests/test_health_hr_compliance.py` runs those gate tests and fails while the pack is enabled and a gate
fails, and `run --full` refuses (`PackDisabled`) when the pack is switched off.

## Due in 30 days (`due_soon.py`, TH-023)

`python3 health/due_soon.py run <store> [--as-of D] [--run-id R]` lists what will become a finding in the next 30 days
for four date-driven checks: contract or employment end dates (HC-D-022), expiring certifications (HC-D-023), business
process steps about to age past their limit (HC-D-021) and delegations about to run longer than 30 days (HC-C-009).
Anything already past is the check's finding, never a warning. Each check names the business process or task that
closes it (`closes`, checked against `data/processes.parquet` and `data/apis.parquet` by the tests). The summary in
`<store>/due_soon/<run>.json` holds counts only; each responsible manager's own list is written at the restricted level
(one file per manager, salted keys). Warnings never touch a result or the score. Delivery to a manager's inbox is left
to the target system. The tenant's field and source names come from `tenant_settings.json`.

## Payroll pack (`payroll_pack.py`, TH-009)

Off by default: `health/payroll_pack.json` has `enabled: false` until its gates (SEC-010 wall, ASM-003, ASM-019) pass,
and `run` raises `PackDisabled` until then. `payroll_pack.py reduce <raw dir> <store> --run-id R` reads one JSON file per
payroll source (`INPUTS`), keeps only the listed columns, keys workers, payees and bank accounts with the tenant's
evidence salt, and turns pay into signs (net pay), ratios (hourly rate to minimum wage) and percent changes (pay group
totals) before anything is written; `stored_ok()` refuses any amount, account number, IBAN or raw worker field.
`payroll_pack.py run <store> --run-id R [--audits <export dir>]` scores HC-D-025 to HC-D-029, HC-D-032 (shared
accounts, `shared_accounts.evaluate_keyed`), HC-D-034 to HC-D-036 from that reduced file, and HC-D-037 through the
NativeAudit rule type. Person-level findings are restricted cases; results hold counts.

## Area agents (`areas.py`, TH-033)

`backlog/health/areas.json` splits the catalogue into twelve areas (security and access, business process
configuration, HR data, compensation and payroll, absence and time, finance controls and close, PSA, integrations,
reporting, AI agents and API clients, tenant change hygiene, release adoption). Each area has an agent:
`python3 health/areas.py run <store>` runs every area agent on each snapshot in `<store>/snapshots` that has no
findings yet and writes `<store>/findings/<run id>/<area>.json`, `areas.json` and `areas.md`. `capture.py score`
calls it after writing a snapshot, so every new snapshot is checked area by area.

An area's findings are its own 300-850 sub-score (the SCORE.md arithmetic over the area's checks only, so an area
under 60% coverage is "Not scored"), its reds and ambers with the catalogue's why and next step, what changed since
the previous snapshot (new red, fixed, worse, better, newly tested, no longer tested), and its coverage gap: the checks
that did not run, ordered by how much coverage each would add to the whole tenant score, with the reason. Findings are
tenant data: `areas.write` refuses a folder inside a git checkout. `python3 health/areas.py check` checks the split.

Each area's pack is `packs/area_<area>.json`: the checks researched for that area and replayed offline on the private
capture (`backlog/health/proposals/`), plus earlier catalogue checks the research made runnable. None of them has been
sent to a live tenant yet. Ordering a date-time field against a date literal is answered offline only when every
time zone from UTC-14 to UTC+14 gives the same answer, otherwise the check is an error (`BulkUnusable`).

## Data quality and configuration integrity (`dataconfig/`, TH-010)

`health/dataconfig/pack.json` joins eight catalogue checks to the engines that already own them and adds no rule of
its own: HC-D-019 is the assessment engine's ASM-DQ-02 and ASM-DQ-03 (catalogue DQ-01), HC-D-020 is the people pack's
ASM-DQ-01 (DQ-02) with ASM-DQ-04 (DQ-04), HC-C-023 is ASM-CFG-01 and ASM-CFG-02 (PLT-02), all in
`assessment/packs/data_config.json`; HC-C-024 is the `area_reporting` runner check; HC-C-027 to HC-C-030 are
Workday's delivered audits through the NativeAudit importer, config only. A check's status is its worst rule; a rule
whose tables (its `needs`: `worker_record`, `assignment`, `org_object`, `report_field` in `engine.EXTRA`) were not
supplied or are empty, or that finds nothing in scope, is skipped, never green. Each check, and each native audit report, names the ASM-006 setup object its
findings are about (`setup_object`, from `kb/library/assessment/setup_objects.csv`) where one exists.

    python3 health/dataconfig/pack_run.py extract.tsv extra.json --audits <export dir> > results.json
    python3 health/dataconfig/pack_page.py results.json > dataconfig.html      # private store only
    python3 health/dataconfig/pack_page.py --sample > health/dataconfig/sample.html

`run.health_results()` gives the `{check id: {status, detail?}}` shape the score takes. The page draws every chart
and check with what was found, why it matters and what to do; `sample.html` is the made-up tenant of
`sample_tenant.py`, whose planted findings `tests/test_data_config.py` expects exactly. Results hold statuses, counts,
field labels and setup ids; native audit findings are in their stored form (ids and keyed hashes).

## Staff side (`staffside/`, TH-022)

Is this tenant healthy for the people in it? `health/staffside/pack.json` runs through the same `pack_run.py`:
HC-D-060 (staff requests waiting more than 10 working days), HC-D-061 (self-service changes reversed or redone by
HR), HC-D-062 (requests sent back to the employee) and HC-D-063 (pay results with an error or a retro payment) are
the assessment engine's `staff_side` rules over the business process steps (`bp_step`) and pay results
(`pay_result`); HC-D-016 (data subject requests overdue) is reused as it is (`source: catalogue`). A staff request is
one instance of a leave, expense or personal data process type. Every output is a share, a count, a median or an age
band by request type or pay period, groups under 5 requests (or paid workers) are suppressed (a group counts
requests, not people, because the steps carry no requester key), and no rule lists a worker, manager or approver
at any output level (`tests/test_staff_side.py`). The four checks came in with catalogue 0.4, so earlier runs show as
restated points on the trend rather than as a fall.

    python3 health/staffside/staff_page.py --sample > health/staffside/sample.html

## Chunked runs (`/health/run`, `/health/score`)

The page has to work on a free Cloudflare Worker (at most 50 outbound fetches and about 10 ms CPU per request, no
file system) as well as on Vercel, so one run is many small requests driven by the browser:

1. `POST /health/run` with `{}` returns the **plan**: `{run, run_id, as_of, checks: [ids], packs: [{pack, title, checks}],
   budget, expires_in}`. No Workday call. `run` is a sealed run token bound to the session; it carries `as_of`,
   `run_id` and the start time, and expires after 10 minutes (`RUN_TTL_S`): the whole-run deadline.
2. `POST /health/run` with `{run, checks: [ids]}` runs those checks in order (`runner.mjs` `runCheck`) and returns
   `{run_id, as_of, results: {id: result}, remaining: [ids], calls, answered, unauthorized_calls}`. A batch makes at
   most `BATCH.calls` = 45 Workday calls (5 under the Worker's 50). Before each check after the first it stops when
   the check's worst case (`maxCalls`: 1 or 2 calls for a `failing` check, else 1 per 200 rows up to `max_rows`, plus
   the join) would not fit the calls left, after 15 checks, or after 20 s; the rest come back in `remaining`, which the
   browser sends next. A check that still runs past 45 calls ends as `error` with detail `CallBudgetExceeded`, never a
   crash; no Workday call is made after 30 s; a batch also stops starting checks once 1,500 rows were read, to keep CPU per request low (`DeadlineExceeded`).
3. `POST /health/score` with `{run, results: {id: {status, detail?}}, history, parameters?}` returns
   `{meta, score, moved, trend, checks, sim}`. Statuses only (plus a result's error class name as `detail`, the reason a check was
   not tested), so the body stays small; no Workday call. `meta` is the snapshot header (`run_id, extracted_at, as_of,
   scoring_version, catalogue_version, parameter_set, packs`); the browser adds the results it collected to make the
   snapshot and keeps it (localStorage, last 12).
   - `parameters` is the run's parameter set: `{materiality: {overall, per_company: {company: amount}}, currency,
     set_by, set_at}`. It comes back cleaned as `meta.parameter_set` (`null` when none was sent), so it is stored with
     the run; a malformed one is a 400 `bad_parameters`. History entries may carry their own `parameter_set`.
   - `score` (see `backlog/health/SCORE.md`) carries `catalogue_version` and `scoring_version`, `not_tested` (each
     check that was skipped, errored or has no result, with its reason), `not_tested_cap_by` (the severity-5 ones,
     which cap the score at 669), `frameworks` (per framework: checks, tested, passed, amber, failed, not_tested),
     `not_run.line` (the people and payroll checks that did not run) and the fixed `disclaimer`. A run under 60%
     coverage has `band: "Not scored"` and `score`, `uncapped` and the pillar scores are `null`.
   - `score.catalogue_reach` is `{runnable, total, top_severity_not_runnable}`: the score covers the checks a pack can
     run, and the severity-5 checks no pack runs yet are named there because they are outside the score and its caps.
   - `moved` is `null` without history. When the previous run's parameter set differs (materiality or currency; who
     set it and when do not count) it is `{refused: "parameter_set", delta: null, moves: [], notes: [why]}`: the two
     runs are not compared until the earlier one is restated.
   - `trend` is one point per history snapshot
     plus this run, each scored under today's catalogue and scoring version (`restated: true` when the snapshot was
     taken under another version, which history entries may name in `catalogue_version` / `scoring_version`). `checks`
     maps every catalogue id to `{title, pillar, severity, fix_hint}`; for runnable checks it adds the catalogue's
     insight text when present (`domain, why_it_matters, business_risk, affected, next_step, source, impact_area`) and
     `rule: {metric, green_max, amber_max}` from the pack. Query text never leaves the server.
   - `sim` is `{config, checks: [[id, pillar, severity]]}`: the numbers of the scoring config and the scored checks,
     which is all the browser needs to re-score a what-if with `whatif.mjs` (below) without another request.
4. `POST /health/score` with `{import: <snapshot file>, history}` (no run token) returns
   `{history, imported, dropped, trimmed, trend, sim}`: the history adapter (`history.mjs`) merging runs from a file
   the person picked into the snapshots this browser holds. Nothing is read from the tenant and nothing is stored.

### Another tenant (CONN-003)

Each Authorise connection offered to the live tools on /connections also has its own health page,
`/t/<connection id>/health`: the same checks against that tenant, signed in through that connection's API client. Its
cookie and the browser's snapshots stay under that path, so tenants never mix (connections/README.md).

## History (`history.mjs`)

One place turns "runs over time", wherever they come from, into what the score and the trend chart take:
`[{run_id, extracted_at, parameter_set, results: {id: {status}}, catalogue_version?, scoring_version?}]`, oldest first,
statuses only. Two sources today and a third expected:

1. **Local snapshots**: what the page keeps in `localStorage` and sends with each `/health/score` call. `parseHistory`
   is strict: a malformed entry or more than `HISTORY_MAX` = 36 snapshots is a 400, so the browser cannot smuggle
   anything in. 36 fits the Worker: a score answer with 36 snapshots of history measures about 1.6 ms of CPU
   (3.3 ms with the JIT off, as a cold isolate), because the trend is scored with `whatif.mjs` rather than 36 full
   `score()` calls; the old cap of 12 took 1.7 ms with full scoring, and 90 snapshots would take 7 ms.
2. **An imported snapshot file**: `importHistory(file, local, allowed)` accepts one snapshot, a list of them,
   `{snapshots: [...]}`, `{history: [...]}` or the page's own "Download snapshot JSON" (`{snapshot: {...}}`), reads at
   most `IMPORT_MAX` = 400 entries, and drops (and counts, as `dropped`) entries that are not snapshots or whose
   `extracted_at` is not an ISO date or date-time, rather than refusing the file. Results for ids outside `allowed`
   (the runnable checks) are left out without a look, which also keeps a large file cheap. It de-duplicates by
   `run_id` (the later one wins), sorts by extract time as an instant (`Date.parse`, so offsets compare correctly) and
   keeps the newest 36. Damaged entries in the browser's own history are dropped and counted apart (`local_dropped`),
   never blamed on the file. A file of no known shape is a 400 `bad_import`. The page reads only the fields the score
   needs out of the chosen file and posts only its newest 36 runs by extract time, with today's run alongside even if
   the browser no longer holds it (history cleared, storage blocked), so the trend keeps today's point. Today's score
   is left alone: the imported runs show on the history chart and in the progress card, and the next run takes them
   into account. A refused import (400, 413, 429) is explained in its own words.
3. **The daily snapshot / change ledger** (TH-024..031, not merged yet) should export one of the shapes above, or add
   its own to `snapshotsOf()`. Nothing else needs to change.

## What-if (`whatif.mjs`)

`simScore(config, checks, statuses, prior)` is the arithmetic of `score()` and nothing else (pillar health,
re-weighting, coverage, the repeat-red weight, the two caps, the band), written as one self-contained function with no
imports and no outside names, because `page.mjs` inlines its source into the page script the way it inlines the design
system's DOM builders. The browser can then move the score as boxes are ticked without a request, and the server uses
it for the trend, where a full `score()` per snapshot would be wasteful. `prior` is `redRuns(history)`: how many runs
in a row each check was already red, which is what the repeat weight needs. It also returns `contributions` (points
each check is losing) and `stake` (points a check would lose if it turned red), which the factors panel needs.

It must give `score()`'s numbers exactly: `mcp/test/score.test.js` runs both over every `score` case of
`tests/fixtures/health/score_cases.json` plus generated status mixes and repeat-red histories, and
`mcp/test/health-bundle.test.js` runs the copy inlined in the page script of a Wrangler-style bundle against
`score()`. The page checks it too at run time: if the browser's base score disagreed with the server's, the simulator,
the factors and next best fix are left out and Fix first shows only the server's points per check. There is no Python twin, because nothing stores its output.

## The page (`page.mjs`)

Server-side the page is a constant string with the CSP nonce spliced in. It is on the shared design system
(`design/`, AI-030): `design/dist/design.mjs` gives the CSS and `ui.js` (theme toggle, tooltips), inlined in the one
nonce style and the one nonce script, and the page's own rules use its tokens only. The design system's builders
return HTML strings, and this page's data arrives in the browser, so `scoreGauge()` and `statTile()` run once at
module load as skeletons the script fills in, and the script builds findings with the markup of `insight()` and
`checkRow()` (`ds-insight`, `ds-check`), with `textContent` only and no `style=""` attributes (the CSP has no
`unsafe-inline`). A test compares that markup with the builders' output.

- **Insights first**: a one-sentence headline, Top risks (`reason_codes` as insight cards: status, severity, points
  lost, what we found, why it matters, what to do), Fix first (the three fixes worth the most points, re-scored with
  `whatif.mjs` so the points and any move in the cap are exact for today's results; a future run can still differ,
  hence "about"), and caps and coverage in plain words.
- **Score factors**, the credit-report panel: the scored checks in six groups by their catalogue impact area (access
  control, financial controls, payroll accuracy, data quality, integration reliability, compliance, plus "other
  checks" for an unset impact area). Each group gets a grade on the score's own five bands (what it earned of what it
  could earn), an impact level (High, Medium or Low: the share of the score it can move), the points it is losing now,
  the move since the last run, whether it holds the cap, and a button that ticks its failing checks in the simulator.
  When the run is not scored the panel says so before the grades.
- **Try a fix**, the what-if simulator: tick failing checks (and severity-5 checks that were not tested, which hold a
  cap) and the score, the band, the cap and the band scale move live, worked out in the browser with the server's own
  arithmetic. "Tick the top three" fills it from Fix first.
- **Next best fix**: the same fixes ranked by points for the work. The catalogue carries no effort, so the size of the
  job is estimated from the failing records (Small up to 5, Medium up to 50, else Large) and every line says it is an
  estimate from the result, not a quote.
- **Streaks, milestones and badges**: worked out from the snapshots this browser holds, with a progress-to-next-band
  bar under the gauge. Streak = runs in a row with no new red; checks turned green = a check that was red or amber in
  one run and green in the next, across the runs kept here; milestones = the band today, the first run that reached
  each band, no critical reds. Ten badges, earned ones
  solid and the rest showing what they take. "No critical reds" needs no severity-5 red and none untested; "All green" needs
  at least one result and every result green. A newly earned badge gets one subtle pulse (none with reduced motion) and
  is named once in the status line; what has been celebrated is remembered in `localStorage` (`wdmap-health-progress`),
  so it is celebrated once. Clearing the history clears it. Nothing here leaves the browser.
- **Visuals**: the 300 to 850 gauge with the five bands, cap mark and uncapped score; stat tiles for coverage,
  uncapped score, cap and points lost; a tile per pillar (sub-score on the band scale, status mix, coverage); the
  trend (band shading, restated and not-scored markers, hover values, table view); what moved as a diverging bar per
  check.
- **All checks**: grouped by pillar and severity (or status), filter by status, pillar and text, sort; each line
  shows why the check matters and opens to the full insight, the result against the pack's thresholds, business risk,
  who is affected, fix hint, source and impact area. A check without `why_it_matters` shows general guidance from its
  pillar and severity, labelled as such, so no result is ever shown without a reason to care.
- **Not scored**: under 60% coverage the gauge shows the coverage and "not scored", with no number and no pointer;
  the trend marks such a run on the baseline.
- **Caps** name what is behind them: red severity-5 checks and, separately, severity-5 checks that were not tested.
- **What was not tested**: every check of the run with no result and its reason, the people and payroll line
  (`not_run.line`), and "Critical checks we can't run yet" (severity-5 checks no pack runs, which the score does not
  cover). **By framework**: the per-framework table. The fixed disclaimer sits under the gauge and in the footer.
- History goes back to the server with each snapshot's versions and `parameter_set`; when the last run used another
  parameter set, "What moved" says the runs are not compared. The trend also carries a one-line summary (points up or
  down over the scored runs, and the best so far) and a file picker that adds runs through the history adapter.
- Status is never colour alone (glyph and word on every pill); light and dark follow the system or the Theme button.
- `riskCard`, `fixCard`, `renderGauge`, `renderRow` and friends are small separate functions so a shared design
  system can replace them one at a time.

Workday answers 401 both for an expired sign-in and for a resource outside the API client's scopes. Each batch reports
`answered` and `unauthorized_calls`; when a whole run had 401s and nothing answered, the page treats the sign-in as
expired and posts `/health/signout`.

Guards on every POST: `Origin` must be this site (or `Sec-Fetch-Site: same-origin` without one), signed-in session,
`Content-Type: application/json` exactly, body at most 200 KB and a JSON object, run token valid for this session
(409 `run_expired` otherwise), check ids distinct and from the plan, results and history `{check id: {status}}` with
known statuses, and a well-formed parameter set where one is given. Per session and 10 minutes (`RUN_LIMIT`, in memory per instance): 4 runs started, 40 requests to
`run` and `score`, and 4 x the runnable checks run; plus the per-IP limit of the map server.

Packs, the catalogue and the scoring config are imported, never read from disk: `pipeline/health_modules.py` (run by
`pipeline/run.sh`) writes `packs/index.mjs` from `packs/*.json` (not `example.json`), `catalogue.mjs` from
`catalogue.json` and `scoring.mjs` from `scoring.json`; edit the JSON and rerun it (`tests/test_health_modules.py`
fails on a stale module). Configuration comes in as
`handleHealth(req, env)`: the Worker passes its `env`; tests pass a plain object.

## Scoring (`score.mjs`, `scoring.json`)

`score.mjs` is the JavaScript twin of `backlog/health/score.py`; design in `backlog/health/SCORE.md`.

- `scoring.json` is the one versioned config: pillar weights, severity weights, status credit (the amber credit),
  repeat-finding weight, minimum coverage, caps, bands, framework families and the people/payroll domains. Change a
  number there, bump `scoring_version` (and the `scoring_version` in `backlog/health/checks.json`), run
  `pipeline/run.sh`, and both implementations score with it; no code changes. It holds no tenant data.
- `catalogue.json` keeps each check's `frameworks` and `domain` for the framework table and the not-run line.
- Run records: `runRecord(catalogue, snapshot, parameterSet)` gives the row to store (versions, parameter set,
  results, score, `restated: false`); `restate(record, catalogue, parameterSet?, history?, config?, restatedAt?)`
  returns a new row with `restated: true` and `restates` (what the original was scored under) and never changes the
  original; `explainRuns(catalogue, prev, cur)` throws `NotComparable` when the two rows differ in parameter set,
  catalogue version or scoring version. They are pure functions over JSON: where the rows are kept is TH-011.
- Lockstep: `tests/fixtures/health/score_cases.json` holds synthetic cases with their expected outputs. Python
  (`tests/test_health_score.py`, full `checks.json`) and JS (`mcp/test/score.test.js`, trimmed `catalogue.json`) must
  both give them exactly; `tests/test_health_conformance.py` adds generated cases. After an intended change,
  `UPDATE_HEALTH_FIXTURES=1 python -m pytest tests/test_health_score.py` rewrites the expectations: review the diff.

## Pack format (`packs/<pack>.json`)

```json
{"pack": "integration", "title": "Integration health", "catalogue_version": "0.1",
 "checks": [{
   "id": "HC-I-001",                       // catalogue id in backlog/health/checks.json (same pillar, severity)
   "title": "Integration events failing",
   "population": {"tool": "tenant_wql_query", "args": {"query": "SELECT ... FROM ..."}},
   "failing":    {"tool": "tenant_wql_query", "args": {"query": "SELECT ... WHERE ..."}},
   "fail_when":  {"field": "status", "op": "in", "value": ["Failed", "Error"]},
   "metric": "count",                      // "count" = failing rows, "rate" = failing / population (0..1)
   "green_max": 0, "amber_max": 2,         // metric <= green_max green, <= amber_max amber, else red
   "evidence_field": "workdayID",          // id field kept (sha256-hashed) for failing rows; never names
   "notes": "why this query, known limits"
 }]}
```

Rules:
- Give `failing` (its `total` is the failing count) **or** `fail_when` (rows of `population` are fetched, up to
  `max_rows`, default 2000, and filtered), not both. `population` is optional for `metric: "count"`. With a `join` (below), `fail_when` is optional.
- `fail_when` ops: `eq`, `ne`, `in`, `not_in`, `empty`, `not_empty`, `gt`, `lt`, `older_than_days`, `has_id` (a
  multi-instance field holds any of the ids in `value`) and `shares_id_with` (the field and the field named in `value`
  hold a common instance, e.g. one security group that both initiates and approves; TH-033), `text_contains` and
  `text_not_contains` (a string field, or an instance's descriptor, or any item of a list of them, holds the text in
  `value`, a non-empty string; case-sensitive, by code point. A field with no text, empty or an instance with no
  descriptor, matches neither)
  (field is an ISO date, value is days before the run's `as_of`). Combine with `{"all": [...]}` or `{"any": [...]}`.
- A tool error gives status `error`; a check whose tool is unavailable gives `skipped`. Neither is a red.
- A `fail_when` check (with or without a join) must read its whole population: when the tool's `total` is more than
  the rows fetched (`max_rows`, or a page that stopped early) the check is an `error` (`PopulationTruncated`),
  because a count over part of the rows is only a lower bound. Raise `max_rows`, or use a `failing` count query.
- Dates in query args: write `{{as_of}}` or `{{as_of-30d}}`; the runner fills in ISO dates relative to the run date.
- A tenant's own ids and names (business process types, journal statuses, ledger accounts, a company, an integration
  system, a report and its owner) are never in a pack (TH-034). Write `{{tenant:<key>}}` (key: lower case, digits, `_`
  and `.`) anywhere in the check except `id`, `title` and `notes`; the run fills it from the tenant settings. A value
  must be letters, digits, `_`, `.` or `-` (1 to 120, not `.` or `..`), so it cannot change a query or a URL path. A missing or unsafe value gives
  `skipped` with `needs tenant setting <keys>`, never a red and never a call. Settings live with the tenant's data,
  never in the repository: `<store>/tenant_settings.json` (`{"settings": {key: value}}`) or the file
  `HEALTH_TENANT_SETTINGS_FILE` names for Python runs, and the Worker secret `HEALTH_TENANT_SETTINGS` (same JSON) for
  the /health page. Fixtures carry invented values in `tenant_settings`; `tests/test_health_tenant_settings.py` fails
  if a pack holds a 32-hex id.
- Field names are what the live tool returns inside `untrusted_record`.

## Joins (two queries in one check)

When one query can't answer a check (WQL can't join across data sources), a `fail_when` check can join its
`population` rows to the rows of a second read query:

```json
{"id": "HC-I-018", "title": "Integrations run as implementer accounts",
 "population": {"tool": "tenant_wql_query", "args": {"query": "SELECT ... FROM integrationEvents"}},
 "join": {"query": {"tool": "tenant_wql_query", "args": {"query": "SELECT ... FROM allWorkdayAccounts"}},
          "on": ["ranAsSystemUser", "account"],    // [population field, join field]; one string if both are the same
          "how": "inner",                           // "inner" (default), "left" or "anti"
          "prefix": "acct_",                        // join fields are merged as acct_<field>; default "j_"; must not be empty
          "max_rows": 2000},                        // optional; default the check's max_rows, then 2000
 "fail_when": {"field": "acct_isImplementer", "op": "eq", "value": true},
 "metric": "rate", "green_max": 0, "amber_max": 0, "evidence_field": "workdayID"}
```

- Both queries are fetched in full (up to `max_rows`). Rows match on equal field values: an instance
  `{descriptor, id}` compares by `id`, and a list of instances matches if any id matches. Strings and numbers never
  match each other (`"1"` is not `1`); empty values, booleans and objects without an `id` match nothing.
- `inner` keeps population rows with a match, `left` keeps all of them, `anti` keeps those with no match. A kept row
  fails when `fail_when` holds for it merged with any one of its matches (`left`: or with no join fields when it has
  none). Without `fail_when`, every kept row fails (the usual case for `anti`).
- Each population row is counted once, so `failing` never exceeds `population`, and `rate` is failing / population.
  Evidence comes from the merged row, so `evidence_field` may name a population field or a prefixed join field.
- If the join query has more rows than `max_rows` the check is an `error` (`JoinTruncated`), because matching
  against part of it would give false failures (`anti`) or false passes (`inner`). Errors and unavailable tools on
  the join query give `error` and `skipped`, as on the population query. `join` can't be combined with `failing`.
- `{{as_of}}` tokens work in the join query's args. `packs/example.json` has synthetic anti, inner and left joins.
