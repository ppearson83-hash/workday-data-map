# People metrics

The written definitions of the people measures (HR-007). Each one comes from an `rpt_*` view or function in the core
(`blueprint/core/migrations/0044_people_analytics.sql`). The same text is in the `rpt_metric` table, so the headcount
page and the question tool (AI-009) show it beside every figure. Every view runs with the reader's own rights: a
manager's figures cover their part of the organisation, and pay is empty for a reader without the pay grant.

| Measure | Definition | Formula | Source |
|---|---|---|---|
| Headcount | Employments active, on leave or starting by the date (a pending hire counts from its start date), as known at the moment asked. A person with two employments counts twice; count primary employments only for people. | `count(*)` | `rpt_headcount_on(on, known_at)` |
| FTE | Full-time equivalent of the employments in headcount, from each one's assignment on the date. | `sum(fte)` | `rpt_headcount_on(on, known_at)` |
| Joiners | Employments whose first active day falls in the period. | `count(*) filter (where movement = 'hire')` | `rpt_movements_between(from, to, known_at)` |
| Leavers | Employments whose last day employed falls in the period. | `count(*) filter (where movement = 'termination')` | `rpt_movements_between(from, to, known_at)` |
| Turnover rate | Leavers in the period divided by the average of headcount at its start and its end. | `leavers / ((headcount(from) + headcount(to)) / 2.0)` | `rpt_movements_between` and `rpt_headcount_on` |
| Length of service | Years from the hire date to the date, for each employment in headcount. | `avg(years_of_service)` | `rpt_headcount_on(on, known_at)` |
| Absence rate | Days of time off taken in a month (all plans together, so no one's sickness or parental leave shows) divided by the weekdays in that month. | `sum(days_taken) / sum(working_days)` | `rpt_absence` |
| Span of control | Direct reports in headcount per manager today. | `avg(direct_reports)` | `rpt_span_of_control` |
| Compa-ratio | Annual base pay divided by the midpoint of the pay grade band. | `annual_base_pay / band_mid` | `rpt_comp_bands` |
| Open positions | Positions approved and not yet filled today. | `count(*)` | `rpt_open_positions` |
| Process cycle time | Time from a task's creation to its decision, per process type and step. | `percentile_cont(0.5) within group (order by decided_at - created_at)` | `rpt_process_cycle_time` |

## As of a date, as known at a moment

`rpt_headcount_on(on, known_at)` and `rpt_movements_between(from, to, known_at)` take a business date and a moment of
knowledge. A termination date corrected later gives two answers for a date in between: the figure as it was reported
before the correction (`known_at` before it) and the corrected figure (`known_at` now). Both are tested in
`blueprint/core/tests/test_people_analytics.py` against hand-counted values.

## Pay

Pay is annualised from the component's frequency: annual 1, semiannual 2, quarterly 4, monthly 12, semimonthly 24,
biweekly 26, weekly 52, daily 260, hourly 2080 x FTE (`rpt_annualise`).
