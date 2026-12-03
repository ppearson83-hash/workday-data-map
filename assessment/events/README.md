# The event and transaction layer (ASM-011)

Process, close and services checks need history, not only the current state: how long a step waited and on whom,
when a period closed, when a journal was posted, which hours were billed. The engine loads more tables beside the
people extract (`engine.EXTRA`) and runs `packs/events.json` over them with the same privacy rules as every pack.

| Table | One row per | Columns | Read source in Workday |
|---|---|---|---|
| `bp_step` | step of a business process instance | process, instance, step, step_order, **waiting_on** (manager, hr_partner, finance_partner, employee, other), **approver** (a pseudonymous key for the person it waited on, never a worker id), **absent_no_delegate** (1 when that person was on approved absence with no delegate while it waited), started, completed (blank while open), outcome (approved, sent_back, rescinded, corrected, cancelled, open) | a custom report on Business Process Events (`report:business_process_events`, as FIN-09 and FIN-10 name it); `waiting_on` comes from the step's awaiting-action role, `absent_no_delegate` from Time Off and Delegations for the awaiting person over the wait |
| `period_close` | ledger period | period, period_end, closed | `Financial_Management.Get_Ledger_Year_and_Ledger_Periods` with the period status activity (FIN-03) |
| `journal` | journal entry | journal, period, posted, source (manual or system) | `Financial_Management.Get_Journals` (FIN-04, FIN-15) |
| `time_block` | worker, day and project | worker, project, work_date, hours, billable (1/0), billed (1/0) | WQL on time blocks, or `Resource_Management` time and billing reads (PSA-01, PSA-03) |
| `account_reconciliation` | account and period | account (a chart of accounts code, never a person), period, due, certified (blank if not certified) | `Financial_Management.Get_Account_Reconciliation_Definitions` and the account reconciliation status report (FIN-05); no mapping yet |
| `project_plan` | project | project, revenue, cost, budget_cost, estimate_at_completion | project costing and plan-versus-actual reports (PSA-02, PSA-04); no mapping yet |
| `holiday` | public holiday | holiday_date | not read from Workday: the customer's own calendar, `holidays.csv` in the store (ASM-027) |

The connector (ASM-004) reads these through the pull gate like any other source; turning its raw pages into these rows
is the extract step (below). Columns outside the shape are refused, so nothing extra (amounts, comments, names) is loaded.
Values are typed on load (flags must be 0 or 1, dates are read as YYYY-MM-DD even with a time), so a CSV extract gives
the same figures as typed rows. A period may appear once, every journal's period must be in `period_close`, and an
approver key that matches a worker id is refused.

## Checks (`packs/events.json`)

| Check | Catalogue | Metric | Green / amber up to | Basis |
|---|---|---|---|---|
| ASM-EV-BP-02 | BP-02 | share of step instances waiting more than a working week (more than 5 business days with a holiday calendar, otherwise more than 7 calendar days; each row says which in `days_counted`), split by process, step and owner, with the days waited on an absent approver with no delegate; each row's `n` is the people it waited on, so a step one person handles is suppressed | 10% / 20% | heuristic |
| ASM-EV-BP-06 | BP-06 | share of instances sent back, rescinded or corrected | 5% / 10% | heuristic |
| ASM-EV-FIN-03 | FIN-03 | average days from period end to close | 4.8 / 6.4 days | APQC (top quartile 4.8, median about 6.4) |
| ASM-EV-FIN-04 | FIN-04 | share of journals whose source is manual, by period | 5% / 15% | Hackett 2025 (peers about 15% manual, leaders about 1%) |
| ASM-EV-FIN-05 | FIN-05 | share of reconciliations due before the run date that were certified late or not at all, by period | 0 / 5% | practice (PwC) |
| ASM-EV-FIN-15 | FIN-15 | share of manual journals posted after their period had closed; journals posted during close are shown for context only (they are normal accrual work) | 0 / 2% | heuristic |
| ASM-EV-PSA-01 | PSA-01 | non-billable share of hours, by organisation | 30% / 34% | SPI 2025-26 |
| ASM-EV-PSA-02 | PSA-02 | share of projects with revenue whose margin is below 35%; per-project margin only for projects with enough people booking time | 10% / 25% | SPI (35% margin norm) |
| ASM-EV-PSA-03 | PSA-03 | share of billable hours more than 30 days old that are still not billed, by project | 3% / 5% | the catalogue's SPI and vendor band, measured in hours not revenue |
| ASM-EV-PSA-04 | PSA-04 | share of budgeted projects whose estimate at completion, or cost to date if higher, is above budgeted cost | 5% / 10% | SPI (more than 10% of projects over plan) |

Every row is at process, step, organisation or project level, never a person; a project or organisation with fewer
than the minimum cohort of people is suppressed. Open steps age to the run date (`run_date.as_of`).

Business days (ASM-027): with a `holiday` table, a wait counts the weekdays after it started, up to and including the
day it ended, that are not holidays (`engine.wait_days`); a wait of more than 5 such days is over a working week.
Without one it counts calendar days and more than 7, as before. The weekend is Saturday and Sunday. Project rows carry margins and overrun shares, never
amounts, and `n` is the people who booked time to the project, so a project fewer people work on is suppressed, as is one where a single person books more than half the hours (its margin would stand for that person's cost). A project with no cost or estimate is left out, not counted as healthy.


## Synthetic history

`synthetic_events.build(workers, as_of)` plants one finding per check on the synthetic tenant (see its docstring), and
`tests/test_events.py` fails with the check id if a check stops catching it.

```
python3 - <<'PY'
import json, sys; sys.path[:0] = ["assessment", "assessment/events"]
import engine, synthetic, synthetic_events
rows = synthetic.build()[0]
extra, _ = synthetic_events.build(rows, "2026-12-01")
print(json.dumps(engine.run_pack(json.load(open("assessment/packs/events.json")), rows, "2026-12-01", extra=extra), indent=1))
PY
```

## The extract step (ASM-025)

`event_extract.py` turns connector extracts (WQL rows as JSONL) into the tables above. A mapping file
(`mappings/*.json`) names the WQL data source and, for each input the shaper understands, the WQL field that holds it
and the pull-plan field it stands for. Only mapped fields are read from a row; a mapping that names a table, an input
or an output column outside the shape is refused, so an amount, a comment or a name has no way in. A table may have
two mappings, each for another data source: the primary one and a secondary one (`"secondary": true`). A pull is
shaped with the mapping of the source it read.
`connector/run_events.py <store> [<another pull's store>]` shapes the extracts of one or more fetched pulls, runs
`packs/events.json` and writes everything under the first store (which must be outside every git work tree): the tables
(`events/<table>.tsv`), the results and their report, a limits report with names and types only (`events_limits.md`)
and the row counts in a private detail file. Each pull's extract, read list and record go into a snapshot folder of
that pull's own. The run date is the day the latest of the pulls finished. It prints file names and fixed words,
never a number.

| Table | Mapping | WQL source | What a row is | State |
|---|---|---|---|---|
| `bp_step` | `bp_step_steps_wql.json` (primary) | `businessProcessSteps` (Business Process Event Records; field names from the source's field list) | **one event record: a true step** | shaped; no row of the source has been read from a tenant yet |
| `bp_step` | `bp_step_wql.json` (secondary) | `businessProcessTransactions` (field names checked against the source's field list) | one business process instance, not one step | shaped |
| `period_close` | `period_close_wql.json` (primary) | `ledgerPeriodStatusActivityForFinancialReporting` (field list read) | one ledger period instance; open or closed as its latest status row says | **not shaped**: the source has no period end field |
| `period_close` | `period_close_closes_wql.json` (secondary) | `periodCloses` (field names from the source's field list), with the period end joined from `fiscalPeriods` (ASM-029) | one period close event of a company and fiscal period | shaped when the fiscal period read is in the pull; without it **not shaped** and counted as context only |
| `journal` | `journal_wql.json` | `journalLines` | one posted journal | **not shaped**: no field is confirmed for the day a journal was posted or for its ledger period |
| `time_block` | none yet | | | **not shaped**: no mapping |

**`bp_step` at step level (event records).** `businessProcessSteps` returns one row per event record, so each row
is one step of one instance with its own dates:

- `started` is the day the record was created (`createdOn`) and `completed` the day it was completed
  (`completedOn`), blank while it awaits action. The window of a read is on `createdOn`: the source has no
  `dateAndTimeInitiated`;
- `process` is the label of the business process name and `step` the label of the workflow step (the step type
  when the step is not read). Labels of instances only, never free text. The `process` and `overallProcess` fields
  are not read: their labels name the person the event is about;
- `outcome` is the status of the record, matched exactly against the statuses the mapping lists. A record with a
  status the mapping does not list, or with none, is not loaded. Skipped and not-required steps are not listed:
  nobody waited on them;
- a record whose step type the mapping lists as automated (initiation, service, integration, batch, report) is not
  loaded, because its zero wait would dilute the share of slow steps; a record that ended with no completion date
  is not loaded either;
- `waiting_on` comes from the awaiting roles (`awaitingRoles`), compared with the mapping's role words and never
  written: a role that matches no word is "other". Only when no role was read does the step type decide; otherwise
  it is "other". A gated pull reads the roles since SEC-043 (`security/pull_gate/source_fields.json`), never the
  awaiting persons, the assigned worker or who completed the step;
- `approver` is one salted key for the awaiting persons, else the people the record is assigned to, else the
  person who completed it;
- `step_order` is `order1` when it is a number. Workday often gives letters; then it is blank;
- `absent_no_delegate` is 0 on every row. It needs the approved absence of the awaiting person over the wait as
  well as the delegation, and neither is read;
- `instance` is the salted key of the business process transaction when that field is read; otherwise each record
  is its own instance.

**`bp_step` at instance level (the fallback).** `businessProcessTransactions` returns one row per business process
instance, with no row per step, and the shaper does not invent steps:

- a finished instance is one row named "Whole process (instance level)", from initiation to completion, with
  `waiting_on` = other and no approver;
- an instance still in progress is one row for the step awaiting action, starting at the assignment date when that
  field is read and at initiation otherwise (which overstates the wait on that step);
- `outcome` comes from the transaction status, matched exactly against the statuses the mapping lists (so
  "Incomplete" is never "completed"), then the rescind date and the corrected and sent-back flags. An instance whose
  status the mapping does not list, or that has none, is not loaded: it is never assumed approved;
- an instance that ended (rescinded, cancelled and so on) with no end date is kept with a zero-length duration, so
  BP-06 counts it and it never ages as if it were still waiting;
- the process and step names are taken from the label of a type or step instance only, never from free text;
- `waiting_on` comes from comparing the awaiting persons with the row's manager, HR partner and subject fields, then
  from the step name, and is "other" when neither is read;
- `step_order` is blank and `absent_no_delegate` is 0 on every row: absence and delegation reads are not in the pull.

**Which check each grain supports** (`event_extract.qualify` writes the reason into the results and the report):

| Rows | BP-02 (wait on a step) | BP-06 (instances reworked) |
|---|---|---|
| step level (event records) | a figure, when the step or its type and the completion dates were read; the note says what a row is and, when no person field was read, that the split by step and owner is hidden | `not_assessable`: the source leaves send-backs out unless asked, and rescinds and corrections belong to the transaction |
| instance level | `not_assessable` unless both the awaiting step and its assignment date were read: an end-to-end duration against a step threshold would be a false colour | a figure |

So the two checks come from two reads. Both are reads of one table, so one run takes one of them; two extracts for
`bp_step` are refused.

**`period_close` has no figure yet, because no source read so far has a period end.** FIN-03 is the days from period
end to close.

- `ledgerPeriodStatusActivityForFinancialReporting`: its field list has `ledgerPeriod`, `ledgerPeriodStatus` and
  `lastUpdateDate`, but the fiscal period end date is a prompt the source requires (beside a start date and a
  company or company hierarchy), not a field. A read without the prompts returns nothing.
- `periodCloses`: it has the fiscal period, the company, the status, the completion date and an expected
  completion date, and answers only when prompted with a company. It has no period end either.

A period end is never made up: not from the label of the fiscal period, not from the expected completion date. Both
mappings leave `period_end` null, nothing is shaped, and FIN-03 is `not_assessable` with that reason. From
`periodCloses` the reader counts, in the private detail file only (`events_detail.json`, `context`), the period
close events read, how many are complete and the days from the expected completion date to completion. That is
lateness against the organisation's own plan, not the close cycle time, and it gets no colour. The next step is a
fiscal period source with an end date, joined on the fiscal period (`capture/requests/0021-asm025-event-rows.json`
asks for the field list of `fiscalPeriods`).

Both shapers stay in place for the day a period end is mapped. The status rows are read as a history: per ledger
period instance (and company and ledger type when a mapping reads them; two periods with one label stay two rows),
the latest row by its update moment decides. The period is closed only if that row's status equals a closed status
of the mapping exactly ("Not Closed" is not closed), and its date is the close date, so a period reopened and closed
again shows the last close.

A table is "not shaped", with the reason in the limits report, when a needed input is missing, when it arrived but no
value could be read as a date, or when no row survives; an empty table that reads as "nothing waits" is never written.

**People.** The only person reference written is `bp_step.approver`: HMAC-SHA256 of the person's id under a
private salt (`events/approver_salt` in the store, 64 hex characters, mode 0600, refused if anyone else can read it),
cut to 20 characters. A step awaiting several people gets no key: a key for a group would let the cohort count (people waited on) count
groups instead of people, so a group of fewer than 5 could be published. Manager, HR partner and subject
fields are compared and dropped, role names are compared and dropped, and instance and journal ids are keyed the
same way (the kind of key is part of what is hashed, so one id gives unrelated approver and instance keys). The
shaper refuses to return tables in which a person id of the extract or a worker id of the people extract is a cell
or a word inside a label, or in which a label holds the name of anyone seen in a person field ("Approval by Jane
Doe (EMP123)" is refused twice over).

**Prompts.** Some sources answer only when prompted. A mapping lists them under `prompts`, and the query passes
them in the source's brackets (`FROM source(prompt = "value")`). A window prompt takes the dates of the mapping's
window. A prompt whose value is one of the tenant's own instance ids (the company of `periodCloses`) is a
`run_value`: the run supplies it, no file of this repository holds it, and without it the query is refused. The
company lookup below answers it inside the run, so no request file holds one.

**Lookups (ASM-029).** A lookup (`mappings/lookups/`) is a read beside a mapping, never a table. A `join` lookup gives
one value per instance id: `fiscal_period_end` reads `workdayID` and `fiscalPeriodEndDate` from `fiscalPeriods`, and
the period close mapping names it under `period_end` with `"join"` instead of a field, so each close event gets the
end date of its fiscal period by the fiscal period's id. A close event whose period is not in the read is not loaded;
no end date is made up. A `prompt` lookup gives the ids a `run_value` prompt is answered with: `company` reads every
company's `workdayID` (at most `max_values`, 100), and the mapping's `prompt_lookups` says which prompt it answers.
Only instance ids (32 hex characters) and plain dates are taken from a lookup.

Each lookup and each prompted read is its own gated pull under the one staff notice (`demo_pull.pull_with_lookups`):
the fiscal periods, the company ids, then `periodCloses` once per company. The lines this adds to the public job
log are fixed: never how many companies there are, how many reads were made, or whether one company's read failed,
whatever the failure (a 401 or an "expired" answer on one company's read included, since that can depend on the
company; a dead refresh token has already failed the lookups). Those are in the sealed artifact (`pulls/<read>/`),
and FIN-03 says when it was measured on part of the companies. Only a failed lookup ends the run, as a failed single
read always has. The table states every event template prints (shaped or not) still show whether any row was shaped.
The company ids stay in the sealed pull and the private store (each read's own read list) until the deletion date;
the raw company rows are not kept. The sealed artifact is padded to size bands (SEC-045), so its size says
little; the job's duration still grows with the number of companies. This is the lesson from the dropped `prompt_from` of the capture request: an ok or error per
item that depends on tenant data leaks one bit per item through the log.

**Gated pulls.** A gated pull selects only the mapped fields that stand for a field of the pull plan, plus the row
key, so the query reads nothing the staff notice does not list. The templates are in `connector/demo/`, each one
read-only WQL GET (the connector makes one WQL read per pull, so the period closes template makes several pulls):

| Template | Plan | Selects | Gives |
|---|---|---|---|
| `demo-events-bp` | BP-02 | the event record id, the step, its type, the business process name, the awaiting roles, the status and the created and completed dates of the event records of every business process type created in the last 90 days | `bp_step` at step level with no approver; the awaiting role is read (SEC-043) and becomes a fixed code: BP-02; BP-06 is not assessable |
| `demo-events-bp-instances` | BP-02, BP-06 | the event id, initiated and completed date-times and the transaction status of instances of every business process type initiated in the last 365 days (the whole source times out when read at once) | `bp_step` at instance level with no process type, no awaiting step and no approver: BP-06; BP-02 is not assessable |
| `demo-events-close` | FIN-03 | nothing: it is refused before any read, because the ledger status source has no field for the period end | nothing; FIN-03 has no figure |
| `demo-events-period-closes` | FIN-03 | every fiscal period's id and end date, every company's id, then for each company the period close event id, fiscal period, status and completion date | `period_close` with the joined period end: FIN-03, the average days from period end to close, per close event |

The plan names these reads by the catalogue's fields. For BP-02 they are an event record's (`event_record.step`,
`step_type`, `created_on`, `completed_on`, `status`, `business_process_name`, added to the check catalogue for this
read) and, for the instance read, a performance review's. The read is wider than the names say: every business
process type, plus the row key, filtered on a date and, for the step source, prompted with a start and an end
moment. So the run file carries a `read_scope` (`event_extract.scope`: the data source and whose rows, every field
selected, the filter field, the prompts), and the staff notice and the preview print it under "Exactly what this
run reads"; it is part of the notice text the gate hashes and the signed record names. The date window also means
records created before it are not read, open ones included, so the oldest waits are missing: the results say so.

The plan names no field for the awaiting persons, the transaction a record belongs to or the step order
(the map's `event_record` table does not hold them), and none for journals (the Finance knowledge base lists
journals as a known gap) or for anything of `periodCloses`. A gated pull cannot read them until the map and the
check catalogue do; there is no template for `journal`, `time_block` or `periodCloses`. The shaper already handles
those inputs when an extract holds them.

**Not proven until the capture request runs** (`capture/requests/0021-asm025-event-rows.json`, read-only):

- whether `businessProcessSteps` answers with the `createdOn` window alone or needs its start and end moment
  prompts (the request asks both ways; the mapping passes the prompts, as the source's description says);
- the status and step type labels of event records (the mapping lists Workday's usual ones; a label not listed is
  not loaded), what `order1` holds, and whether `awaitingRoles` names roles the mapping's words match;
- how many records a 90-day window returns, and so whether the gated read finishes;
- the status labels of `periodCloses`, and whether `fiscalPeriods` has an end date to join on.

## Limits

- The extract step gives `bp_step` at step level or at instance level (one read each, so BP-02 and BP-06 come from
  two pulls), no `period_close` (no source read so far has a period end, so FIN-03 and FIN-15 are not assessable)
  and no `journal` or `time_block` (see above), so PSA-01 and PSA-03 are not assessable on a tenant pull either.
- The step-level mapping has not met a row of a tenant yet: see "Not proven until the capture request runs".
- Ages are calendar days (7 stands in for 5 business days); a holiday calendar would sharpen BP-02.
- FIN-04 (manual journal share), FIN-05 (certification) and the FIN controls of ASM-017 read the same tables but are
  not in this pack yet; PSA-02 and PSA-04 need project cost and plan tables.
