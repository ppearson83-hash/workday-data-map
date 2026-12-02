# The event and transaction layer (ASM-011)

Process, close and services checks need history, not only the current state: how long a step waited and on whom,
when a period closed, when a journal was posted, which hours were billed. The engine loads four more tables beside the
people extract (`engine.EXTRA`) and runs `packs/events.json` over them with the same privacy rules as every pack.

| Table | One row per | Columns | Read source in Workday |
|---|---|---|---|
| `bp_step` | step of a business process instance | process, instance, step, step_order, **waiting_on** (manager, hr_partner, finance_partner, employee, other), **approver** (a pseudonymous key for the person it waited on, never a worker id), **absent_no_delegate** (1 when that person was on approved absence with no delegate while it waited), started, completed (blank while open), outcome (approved, sent_back, rescinded, corrected, cancelled, open) | a custom report on Business Process Events (`report:business_process_events`, as FIN-09 and FIN-10 name it); `waiting_on` comes from the step's awaiting-action role, `absent_no_delegate` from Time Off and Delegations for the awaiting person over the wait |
| `period_close` | ledger period | period, period_end, closed | `Financial_Management.Get_Ledger_Year_and_Ledger_Periods` with the period status activity (FIN-03) |
| `journal` | journal entry | journal, period, posted, source (manual or system) | `Financial_Management.Get_Journals` (FIN-04, FIN-15) |
| `time_block` | worker, day and project | worker, project, work_date, hours, billable (1/0), billed (1/0) | WQL on time blocks, or `Resource_Management` time and billing reads (PSA-01, PSA-03) |

The connector (ASM-004) reads these through the pull gate like any other source; turning its raw pages into these rows
is the extract step (below). Columns outside the shape are refused, so nothing extra (amounts, comments, names) is loaded.
Values are typed on load (flags must be 0 or 1, dates are read as YYYY-MM-DD even with a time), so a CSV extract gives
the same figures as typed rows. A period may appear once, every journal's period must be in `period_close`, and an
approver key that matches a worker id is refused.

## Checks (`packs/events.json`)

| Check | Catalogue | Metric | Green / amber up to | Basis |
|---|---|---|---|---|
| ASM-EV-BP-02 | BP-02 | share of step instances waiting more than 7 days, split by process, step and owner, with the days waited on an absent approver with no delegate; each row's `n` is the people it waited on, so a step one person handles is suppressed | 10% / 20% | heuristic |
| ASM-EV-BP-06 | BP-06 | share of instances sent back, rescinded or corrected | 5% / 10% | heuristic |
| ASM-EV-FIN-03 | FIN-03 | average days from period end to close | 4.8 / 6.4 days | APQC (top quartile 4.8, median about 6.4) |
| ASM-EV-FIN-15 | FIN-15 | share of manual journals posted after their period had closed; journals posted during close are shown for context only (they are normal accrual work) | 0 / 2% | heuristic |
| ASM-EV-PSA-01 | PSA-01 | non-billable share of hours, by organisation | 30% / 34% | SPI 2025-26 |
| ASM-EV-PSA-03 | PSA-03 | share of billable hours more than 30 days old that are still not billed, by project | 3% / 5% | the catalogue's SPI and vendor band, measured in hours not revenue |

Every row is at process, step, organisation or project level, never a person; a project or organisation with fewer
than the minimum cohort of people is suppressed. Open steps age to the run date (`run_date.as_of`).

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

`event_extract.py` turns connector extracts (WQL rows as JSONL) into the tables above. One mapping file per table
(`mappings/<table>_wql.json`) names the WQL data source and, for each input the shaper understands, the WQL field that
holds it and the pull-plan field it stands for. Only mapped fields are read from a row; a mapping that names a table,
an input or an output column outside the shape is refused, so an amount, a comment or a name has no way in.
`connector/run_events.py <store> [<another pull's store>]` shapes the extracts of one or more fetched pulls, runs
`packs/events.json` and writes everything under the first store (which must be outside every git work tree): the tables
(`events/<table>.tsv`), the results and their report, a limits report with names and types only (`events_limits.md`)
and the row counts in a private detail file. Each pull's extract, read list and record go into a snapshot folder of
that pull's own. The run date is the day the latest of the pulls finished. It prints file names and fixed words,
never a number.

| Table | WQL source | What a row is | State |
|---|---|---|---|
| `bp_step` | `businessProcessTransactions` (field names checked against the source's field list) | **one business process instance, not one step** | shaped |
| `period_close` | `ledgerPeriodStatusActivityForFinancialReporting` (field names from the map's catalogue, **not confirmed**) | one ledger period instance; open or closed as its latest status row says | shaped once the field names are confirmed |
| `journal` | `journalLines` | one posted journal | **not shaped**: no field is confirmed for the day a journal was posted or for its ledger period |
| `time_block` | none yet | | **not shaped**: no mapping |

**`bp_step` is instance level.** The source returns one row per business process instance, with no row per step, and
the shaper does not invent steps:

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

**BP-02 is not given a colour on end-to-end durations.** Its thresholds are for a wait on a step. Unless both the
awaiting step and its assignment date were read, every row is an end-to-end duration, and the runner writes
ASM-EV-BP-02 as `not_assessable` with that reason in the results and the report (`event_extract.qualify`). When both
are read, BP-02 has a figure, with a note that finished instances still count end to end and that its split by step
shows only awaiting steps the minimum cohort of people hold. BP-06 counts instances and stands either way. True step
rows need the event record source (`businessProcessSteps` in the WQL source list), whose field list has not been read
yet (`capture/requests/0008-asm025-event-sources.json` asks for it).

**`period_close` reads the status rows as a history.** Per ledger period instance (and company and ledger type when a
mapping reads them; two periods with one label stay two rows), the latest row by its update moment decides: the
period is closed only if that row's status equals a closed status of the mapping exactly ("Not Closed" is not
closed), and its date is the close date, so a period reopened and closed again shows the last close. If the source
turns out to hold one row per close activity group instead of a history, a period whose last-updated group is closed
would read as closed while another group is open: the field list will say which it is.

A table is "not shaped", with the reason in the limits report, when a needed input is missing, when it arrived but no
value could be read as a date, or when no row survives; an empty table that reads as "nothing waits" is never written.

**People.** The only person reference written is `bp_step.approver`: HMAC-SHA256 of the awaiting person's id under a
private salt (`events/approver_salt` in the store, 64 hex characters, mode 0600, refused if anyone else can read it),
cut to 20 characters. A step awaiting several people gets one key for the group. Manager, HR partner and subject
fields are compared and dropped, and instance and journal ids are keyed the same way (the kind of key is part of
what is hashed, so one id gives unrelated approver and instance keys). The shaper refuses to return tables in which a
person id of the extract or a worker id of the people extract is a cell or a word inside a label, or in which a
label holds the name of anyone seen in a person field ("Approval by Jane Doe (EMP123)" is refused twice over).

**Gated pulls.** A gated pull selects only the mapped fields that stand for a field of the pull plan, plus the row
key, so the query reads nothing the staff notice does not list. Two templates are in `connector/demo/`, each one
read-only WQL GET (the connector makes one WQL read per pull, so they are two requests and two stores):

| Template | Plan | Selects | Gives |
|---|---|---|---|
| `demo-events-bp` | BP-02, BP-06 | the event id, initiated and completed date-times and the transaction status of instances of every business process type initiated in the last 365 days (the whole source times out when read at once) | `bp_step` with no process type, no awaiting step and no approver: BP-06 only; BP-02 is not assessable |
| `demo-events-close` | FIN-03 | ledger period, its status, the status update date and the fiscal period end date | `period_close`, so FIN-03 |

The plan names these reads by the catalogue's fields, which for BP-02 are a performance review's. The read is
wider: every business process type, plus the row key, filtered on the initiation date. So the run file carries a
`read_scope` (`event_extract.scope`: the data source and whose rows, every field selected, the filter field), and the
staff notice and the preview print it under "Exactly what this run reads"; it is part of the notice text the gate
hashes and the signed record names. The date window also means instances initiated before it are not read, open ones
included, so the oldest waits are missing: the results say so on BP-06 (and on BP-02 when it has a figure). Reading
open instances without the cutoff would need an OR on a flag that makes the source scan everything again, which is
the read that timed out.

The plan names no field for the business process type, the awaiting step or the awaiting persons, and none for
journals (the Finance knowledge base lists journals as a known gap), so a gated pull cannot read them until the check
catalogue does; there is no template for `journal` or `time_block`. The shaper already handles those inputs when an
extract holds them.

## Limits

- The extract step gives instance-level `bp_step` rows, an unconfirmed `period_close` mapping and no `journal` or
  `time_block` (see above), so on a gated tenant pull BP-02, FIN-15, PSA-01 and PSA-03 are not assessable yet.
- Ages are calendar days (7 stands in for 5 business days); a holiday calendar would sharpen BP-02.
- FIN-04 (manual journal share), FIN-05 (certification) and the FIN controls of ASM-017 read the same tables but are
  not in this pack yet; PSA-02 and PSA-04 need project cost and plan tables.
