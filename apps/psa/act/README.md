# PSA act commands (PSA-002)

Time entry for consultants on the one write contract ([mcp/act/CONTRACT.md](../../../mcp/act/CONTRACT.md), AI-002):
preview first, then submit with the token and an idempotency key.

| Command | Input | Writes |
|---|---|---|
| `psa/log_time` | `entries[]` (project_code, task?, work_date, hours, is_billable?, comment?) **or** `free_text`, with optional `as_of` | `time_entry` rows as drafts on the worker's own assignments, or internal time |
| `psa/prefill_week` | `week_of`, optional `as_of`, optional `calendar_events[]` (date, hours, title, project_code); or `week_of` with `remove: 'calendar'` | draft `time_entry` rows from the worker's forecast (source `ai_drafted`) and calendar (source `calendar`); or one `time_draft_removal` row that deletes the week's calendar drafts ([0006](../../../blueprint/psa/migrations/0006_timesheet_prefill.sql)) |
| `psa/submit_timesheet` | `week_of` (any day of the week; defaults to this week) | one `timesheet_submission` row. Its trigger ([0004](../../../blueprint/psa/migrations/0004_timesheet_submission.sql)) marks that week's timesheet and draft entries as submitted |

Both commands are steps of the Enter Time process. They set `policy_id: 'psa/enter_time'`, so their tier and rule come from that row of `security/autonomy/commands.csv`: `rule_completed` under R-TIME-001. Time inside the rule is recorded (as a draft, or submitted) at once. Anything outside it, such as a day over the scheduled hours, a week over 40 hours or a closed project, goes to the project manager with the rule's reasons and is never refused. Approving submitted time is a separate step: PSA-004's weekly routing (`psa.time_route`, [blueprint/psa/README.md](../../../blueprint/psa/README.md)), under the policy row `psa/review_project_time`.

## Pre-filled weeks (PSA-013)

`psa/prefill_week` drafts a week for the worker to check, correct and then submit themselves; it never submits. Each confirmed booking with forecast hours that week (`resource_allocation`) gets those hours, less what the worker already has on that project, filling the working days up to the scheduled day and only days up to `as_of` (a part week gets the same share). Entries the worker already made are never changed. Forecast hours that do not fit are reported as `FORECAST_NOT_PLACED` and not drafted. Calendar events, when a calendar is connected, become drafts marked `calendar` that count toward the forecast; `remove: 'calendar'` takes them all out of the week in one action.

`psa.missing_time(period_start, period_end)` lists, per project manager, the assigned workers with no submitted or approved timesheet for each week of the period, for reminders before the billing run.

## Free text, with no model

[parse.mjs](parse.mjs) splits a sentence into pieces of time, and [resolve.mjs](resolve.mjs) matches each piece to the worker's own assignments.

- **Hours** accept `4h`, `2.5 hrs`, `1h30`, `90 minutes`, `30m`, `an hour`, `half a day` and `a full day` (the worker's scheduled day).
- **Dates** accept `today`, `yesterday`, `the day before yesterday`, weekday names (`Monday`, `last Friday`), `24 Nov`, `Nov 24`, `24/11` and `2026-11-24`. They are counted back from `as_of`. A piece with no date takes the date of the nearest piece that has one.
- **Project** is the one whose code, name, customer or task names share the most words with the piece. Only the worker's own assignments are candidates, plus internal projects (no customer, `non_billable`). If a named project code isn't the worker's, the command refuses with `NOT_AUTHORIZED`.
- **Task** is the one the words name. If no task is named, it is the assignment's task, then the task the worker last booked on that project, then the project's only task.
- If a piece matches no project, two projects or two tasks, the dry-run returns `INPUT_INVALID` with `detail.needs_choice`. That lists each question with its options, and nothing is written. The structured `entries[]` form takes the same choices explicitly and never reads text.

[test/phrasings.json](test/phrasings.json) holds 30 phrasings with their expected entries, clarifying choices or refusals. They are read for demo consultant 1, who is on PRJ-001 (Northwind Retail) and PRJ-021 (Acme discovery).

```
npm ci --prefix mcp/act && npm ci --prefix apps/psa/act
node --test apps/psa/act/test/psa_act.test.mjs apps/psa/act/test/prefill.test.mjs   # conformance kit K01-K09 on every command, the fixture, acceptance tests
```

The CI workflow is `.github/workflows/psa-act.yml`.
