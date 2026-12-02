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
is the extract step. Columns outside the shape are refused, so nothing extra (amounts, comments, names) is loaded.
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

## Limits

- Ages are calendar days (7 stands in for 5 business days); a holiday calendar would sharpen BP-02.
- FIN-04 (manual journal share), FIN-05 (certification) and the FIN controls of ASM-017 read the same tables but are
  not in this pack yet; PSA-02 and PSA-04 need project cost and plan tables.
