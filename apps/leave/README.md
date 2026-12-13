# Leave: the first usable slice (HR-021)

An employee signs in, asks for leave on one plan, their manager approves or denies it on an approvals page, and both steps land in `event_log`. Deliberately narrow: one plan (Annual leave, 25 days), a fixed opening balance, no accrual, no agent. HR-005 (time off) widens it. **Inbox** (`/inbox`, HR-003) shows every task waiting for you from any area, decides in one tap, and lets you hand your approvals to a colleague for a date range.

## Run it

```
apps/leave/run.sh
```

From a clean checkout this starts Postgres 16 in Docker (the CI image), applies `blueprint/core/migrations` (including `0010_leave_request.sql`, this slice's migration), loads the seed, creates the `leave_web` login role, installs `pg` if needed and serves http://127.0.0.1:4100/. To use a Postgres you already have, set `PGHOST`, `PGPORT`, `PGUSER` and `PGPASSWORD` to a user that can create databases and roles. Running it again reuses the `leave_demo` database.

Then, in two browser windows (or one after signing out):

1. Sign in as `person42@demo.invalid` (Demo Person 42, an employee). Pick a first and last day and send the request.
2. Sign in as `person18@demo.invalid` (Demo Person 18, their manager). Open **Approvals** and approve or deny it.
3. Back as person 42: the request shows approved and the available balance has gone down.

Sign-in is demo-only: a seeded work email and no password. The server binds 127.0.0.1 and must never be deployed.

To see the two events for a request:

```
psql -d leave_demo -f apps/leave/queries/request_events.sql                   # the latest request
psql -d leave_demo -v request_id=<id> -f apps/leave/queries/request_events.sql
```

## Hire and Change Job (HR-002)

`POST /events` takes JSON `{"type": "hire" | "change_job", "input": {...}}` from a signed-in person. With `?dry_run=true` (the default) it returns the plain-language diff, the effective date, pay against the grade, the approval route and any warnings, and writes nothing. With `?dry_run=false` it submits the change for approval; send an `Idempotency-Key` header so a retry returns the first submission. When the last approval lands in the inbox, one `worker.hired` or `job.changed` event is written with the employment, assignment, org_assignment and compensation rows that carry its id. Everything is decided by `hr_event()` in `blueprint/core/migrations/0026_hire_and_change_job.sql`.

```
curl -b leave_session=... -H 'content-type: application/json' 'http://127.0.0.1:4100/events?dry_run=true' \
  -d '{"type": "change_job", "input": {"employment_id": "<id>", "effective_date": "2027-01-01", "fte": 0.8}}'
```

## Correct and rescind (HR-004)

`POST /bp/{event id}/correct` with `{"changes": {"effective_date": "...", "fte": 0.8, "pay": {"amount": 48000}}}` and `POST /bp/{event id}/rescind` with `{"reason": "..."}` fix a completed hire or job change in one step. With `?dry_run=true` (the default) they show the fields before and after, later events on the same worker and any exported payroll period the change reaches. With `?dry_run=false` they write one correcting or rescinding event and rebuild the worker's job and pay rows from the events; the original event is never changed. `GET /workers/{employment id}/timeline?known_at=...` lists the versions and events as they were known at that moment. HR partners and HR admins may do this; agents may preview only. See `0027_correct_and_rescind.sql`.

## My page (HR-011)

**Headcount** (`/reports/headcount`) shows headcount, FTE, joiners and leavers (month to date) and open positions by company, cost center or supervisory org, as of any date, with the data date. Every figure links to `/reports/rows.json`, which returns its rows and the query that produced them. The definitions are at `/reports/metrics` (HR-007, `blueprint/hr/people-metrics.md`). In this demo Demo Person 18 holds the manager role over their own subtree; everyone else sees only their own row. Browser test `e2e/headcount.spec.js`.

**Me** (`/me`) shows the signed-in person's own job, open requests and who each waits on, time off, contact details, emergency contacts and pay account (masked). A phone or email change shows the change first, then saves one event with the person as actor. **Change my pay account** (`/me/bank`) shows the effective date (5 days out at the earliest, never in a pay period already sent to payroll) and the first pay period, asks the person to sign in again, sends a code to their phone or personal email and tells their recent contacts, work email and in-app messages; the change applies only with the code, and a phone or personal email changed in the last 30 days sends the person to HR instead. Signing in again is demo-only here, like sign-in: the typed work email sets a signed 10-minute cookie that the server turns into the token's `auth_time` (a real deployment re-authenticates with the identity provider); there is no message sender, so read a code with `psql -d leave_demo -c "select payload ->> 'code' from outbox where topic = 'notify.bank_change.code' order by id desc limit 1"`. `GET /me.json` returns the same data (another person's id gives 404). See `0042_self_service.sql`; browser test `e2e/me.spec.js`. **My data** (`/me/data`, SEC-011) lists every place that shows the signed-in person rows about themselves and offers that record as a JSON download (`/me/data.json`); both call `my_data()`, which takes no person, so there is no id to change, and reads with the person's own rights, so nothing the row rules hide from them is in it (the page says how many places are not shown and that the privacy officer holds the complete copy). See `0068_subject_export.sql`.

## How it is built

- **Everything goes through the database.** `server.mjs` logs in as `leave_web`, which holds only `core_app`, sets `app.person_id` for each transaction and calls functions: `leave_submit`, `leave_decide`, `leave_me`, `leave_my_requests`, `leave_my_approvals`, `leave_demo_sign_in`. `core_app` has no privilege on the leave tables, so a direct `INSERT` into `leave_ledger` is refused.
- **Submit** writes one `bp_instance`, one open `bp_task` assigned to the requester's manager from `assignment`, one `leave_request` and one `leave.requested` event.
- **Approve** writes a `leave.approved` event with `decided_by`, closes the task and writes one `taken` line in `leave_ledger` that points at both events. **Deny** writes `leave.denied` and no ledger line.
- **Balance (HR-005, migration `0030_time_off_ledger.sql`)**: the balance is the sum of the person's `leave_ledger` lines. The plan's rules post `grant` (or monthly `accrual`) and `expiry` lines (`leave_accrue`, a daily job; submitting posts your own due lines first). *How the balance was reached* (`/leave/lines?date=`) lists every line with a running total, and a future date projects the year-end carry-over, the next grant and carried days that expire. `GET /balance?date=` returns the same as JSON. Reviewer check: `select * from leave_balance_check()` returns no rows.
- **Team overlap**: the approver sees, under each open request, who else in the requester's team is off or has asked to be off on those dates (`leave_team_overlap`, also `GET /leave/{id}/overlap`).
- **Cancel**: *Cancel this leave* withdraws a pending request, or adds a `cancelled` line that reverses an approved request's `taken` line; the original line is never changed (`leave_cancel`, also `POST /leave/{id}/cancel` with JSON and `?dry_run=true|false`). Agents may preview a cancellation only.
- **Who can decide**: only the task's assignee, never the requester. A task you are not assigned answers exactly like one that does not exist.
- **For agents (AI-002)**: both write functions take an idempotency key (the same key and arguments return the first result) and a dry-run flag (validate, write nothing), and record `via_agent`.
- **Identity**: `app.person_id` is demo-grade, since any `core_app` session can set it. SEC-005 swaps `leave_actor()` for a lookup of `auth.uid()` against `person.auth_user_id`; nothing else changes.
- **Row-level security**: the leave tables force it with no policies, so only the functions reach them. The functions are `SECURITY DEFINER` and need an owner with `BYPASSRLS` (the superuser that runs `migrate.sh`, or `postgres` on Supabase), because SEC-027 puts the core tables under forced row-level security too.

## Tests

- Database: `blueprint/core/tests/test_leave.py` (runs with the core tests in the `blueprint-schemas` workflow).
- Browser: `apps/leave/e2e/leave.spec.js` at 375 px, run by the `leave-slice` workflow:
  `apps/leave/run.sh --no-serve`, then `LEAVE_DATABASE_URL=postgres://leave_web:leave_web_local@localhost:5432/leave_demo npx playwright test -c apps/leave/playwright.config.js`.
