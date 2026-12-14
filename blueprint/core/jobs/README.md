# Scheduled core jobs (SEC-029)

A scheduled job connects to the core as its own database login and runs one function the core gives it. It never
holds the schema owner's rights, a person's token or an agent's name. Each job is a registered service account with
one named owner, a command in the autonomy policy, row ceilings, an expiry within a year and a secret rotation date
(see "Unattended jobs" in `blueprint/core/design.md`).

## leave-accrue: daily time-off plan lines (HR-005)

| | |
|---|---|
| Function | `leave_accrue_job(as_of date default current_date, dry_run boolean default false, batch int default 500)` (migration 0033) |
| Command and rule | `job/accrue_time_off`, rule `R-ACCRUE-001` (`security/autonomy`), kill switch `AUTONOMY_OFF_R-ACCRUE-001` |
| Schedule | `.github/workflows/leave-accrue.yml`, 04:23 UTC daily, from main only, or run by hand with a dry run |
| Script | `blueprint/core/jobs/leave_accrue.sh [--dry-run] [psql connection arguments]`; `LEAVE_ACCRUE_BATCH` sets the batch |
| Writes | the due `grant`, `accrual` and `expiry` lines on `leave_ledger`, one `leave.accrued` event per employment and plan, and one `svc.leave-accrue.accrual_run` event per call |

What each call does:

1. Refuses anyone but the account's login: a person, an agent or the application gets "not a service session" or no
   execute right.
2. Refuses unless the policy lists `job/accrue_time_off` as `rule_completed`, and unless the account is live and holds
   the command (`core_service_gate` with no rows). Nothing is written.
3. Stops when a kill switch is off for everything, the rule or the command. The stop is logged as an `accrual_run`
   event and nothing is posted; the run shows a warning.
4. Takes at most `batch` employment and plan pairs with lines due, locks each one, and collects its due lines under
   the lock, so what it counts is exactly what it posts. No call holds more than `batch` locks, and a pair with
   nothing due is never locked, so time-off requests are not held up.
5. Calls `core_service_gate('job/accrue_time_off', lines, 0)`. A refusal (over the account's or the command's row
   ceiling) posts nothing and fails the run.
6. Posts the lines. A line already posted is never posted twice, so a rerun or a missed day is safe: the next run
   posts everything due up to its date. The result says whether more pairs are due, and the script calls again (each
   call is its own transaction) until none are.
7. The script prints the total, and a warning when the account expires or its secret is due for rotation within 30
   days.

A dry run counts every due line without locking, posting or checking the row ceiling.

### Setting it up on a hosted core

The repository is public, so none of these values are committed.

1. **The login (deployer).** On the hosted database, as the owner:
   `create role svc_leave_accrue login password '<generated>'; grant core_service to svc_leave_accrue;`
   The login must be its own: not a superuser, not BYPASSRLS, not a member of the owner, `core_app` or `core_loader`.
   On Supabase connect directly (port 5432), not through the transaction pooler, so the session user is this login.
2. **The account (a security admin, signed in as a person, never an agent).** Through the API, call
   `core_register_service_account('leave-accrue', 'Daily time-off plan lines (HR-005)', <owner person id>,
   'svc_leave_accrue', array['job/accrue_time_off'], array[]::text[], <row ceiling>, 0, current_date + 365,
   current_date + 90)`. The owner is the HR person who answers for the job. The job needs no tables: the function
   does the writing. The row ceiling applies to one call: a batch of 500 pairs posts about 1,000 lines on 1 January (each
   pair's grant and carry-over expiry) and up to 6,000 on a monthly plan's first run.
3. **The secret (Phill).** In GitHub, create the environment `core-jobs`, limit it to the `main` branch, and add the
   secret `CORE_JOB_DATABASE_URL` with the login's connection string. Until it is there the workflow notes "No hosted
   core yet" and stops.
4. **Check.** Run the workflow by hand with `dry_run` ticked. The log shows the account and the lines due.

Renew the account before it expires by registering it again with a new expiry, and rotate the login's password by
the rotation date (`core_service_account_review` flags both).

## reorg-apply: daily org tree changes from committed reorganisations (HR-014)

| | |
|---|---|
| Function | `hr_reorg_apply_job(as_of date default current_date, dry_run boolean default false)` (migration 0049) |
| Command and rule | `job/apply_reorganisation`, rule `R-REORG-001` (`security/autonomy`), kill switch `AUTONOMY_OFF_R-REORG-001` |
| Schedule | `.github/workflows/reorg-apply.yml`, 00:07 UTC daily, from main only, or run by hand with a dry run |
| Script | `blueprint/core/jobs/reorg_apply.sh [--dry-run] [psql connection arguments]` |
| Writes | `org_unit.parent_id` and `position.supervisory_org_id` from the dated rows covering the run date, and one `svc.reorg-apply.reorg_apply_run` event per call |

A reorganisation writes everyone's job change, dated, when it is approved; only the live tree waits for the date, so
scopes and approval routes change on the day and not before. Each call refuses anyone but the account's login,
refuses unless the policy lists `job/apply_reorganisation` as `rule_completed` and the account holds it, stops on a
kill switch (logged), checks the row ceiling against the changes due, and applies them. A change already applied is
never applied again, and a missed day is caught up: the run compares the dated rows covering its date with the live
columns. `hr_reorg_drift()` returns the changes due and not applied, the oldest start and the days overdue, for the
health check. Set it up as for leave-accrue above, with the login `svc_reorg_apply`, the account name `reorg-apply`,
the command `job/apply_reorganisation`, a row ceiling of a few thousand, and the secret `CORE_REORG_JOB_DATABASE_URL`
in the `core-jobs` environment.

## directory-sync: directory accounts from HR events (HR-009, SEC-016)

| | |
|---|---|
| Functions | `core_directory_lock()`, `core_directory_due()`, `core_directory_extract(worker numbers)`, `core_directory_result(outbox id, ok, result, error)`, `core_directory_listing(accounts)` (migration 0076) |
| Command and rule | `job/sync_directory`, rule `R-DIRECTORY-001` (`security/autonomy`), kill switch `AUTONOMY_OFF_R-DIRECTORY-001` |
| Schedule | None in this repository: there is no directory to call. Run it from the customer's scheduler every few minutes (`run`) and daily (`reconcile`), **one instance at a time** |
| Script | `blueprint/core/jobs/directory_sync.py run | full-sync | reconcile [psql connection arguments]` |
| Writes | In the directory: SCIM 2.0 `POST /Users` and `PUT /Users/{id}`, found by `externalId` (the worker number); never a delete. In the core: the outbox row's `processed_at`, `attempts`, `last_error` and `result`; `directory_account`; one `svc.directory-sync.directory_listing` event per reconciliation |

**One instance.** Every mode (`run`, `full-sync`, `reconcile`) first takes the run lock: `core_directory_lock()`, a
Postgres session advisory lock held on a connection the job keeps open until it ends, so it is released however the
run ends, a crash included. A second instance started while one runs prints that the lock is held, sends nothing and
exits 1. This matters because the job looks for an account by `externalId` and creates one when it finds none: two
runs side by side could each find none and each create it. Schedule one job, with no overlapping runs (a concurrency
group of one), and do not run it by hand while the schedule is on; the lock is the backstop, not the plan. It guards
runs against the same database only, so one directory must be fed from one database.

An approved hire queues `provision.account`, an approved job change `provision.account_update` and an approved
termination `provision.account_close`, each due on its own date (the hire date, the effective date, the day after the
last day). A hire, job change or termination taken back with `hr_rescind` queues `provision.account_update`, due at
once: the account is put back to what HR now says (a rescinded hire's account is disabled; a rescinded termination's
is enabled again). Someone who is not employed and has no account is not given a disabled one. `run` takes what is due, asks the core for the integration engine's extract of those workers, turns each
row into a SCIM User with the engine's mapping and validator (`engine/examples/scim`, which must carry a valid
sign-off, INT-015), and creates, replaces or disables the account. A worker with another job still running keeps
their account. A call that fails is tried three times, then recorded on the outbox row; the row is tried again on
each later run, five runs in all, and `core_integration_failures()` lists it with the error until it succeeds
(`core_integration_retry(id)` gives it five more). That list holds directory messages only, and it, the retry,
`directory_account` and the reconciliation are for security admins and for HR admins whose role reaches everyone
(scope all); an HR admin for one part of the organisation sees none of them. The HR event committed before the job ran
and is never changed.

`full-sync` creates or updates every worker's account: the first load, and the repair after an outage. `reconcile`
lists the directory, stores the list in `directory_account` and prints two counts; `core_directory_reconciliation()`
gives the rows: active accounts with no active employment, and active employments with no active account. It exits 3
when either count is not zero. A security admin is told that no active worker matches an account; only HR and the
auditor are told that its worker has left. A listed entry with no id is skipped and counted (`skipped`, with a
warning in the log). The listing counts as one row against the row ceiling whatever the directory's size.

Settings, all from the scheduler's secret store: `SCIM_BASE_URL` (https), `SCIM_TOKEN`, `CORE_JOB_DATABASE_URL` (the
job's own login), and `SCIM_INTEGRATION` when the signed integration folder lives elsewhere (the committed example
is unsigned on purpose, so a real run needs the customer's signed copy). Set the account up as for leave-accrue above:
login `svc_directory_sync`, account `directory-sync`, command `job/sync_directory`, no tables, a row ceiling of the
most messages one run should deliver (a few hundred; the listing is not counted by its size). The job holds no table grant; it reads the fields in the SCIM example's
disclosure record (`engine/examples/scim/out/DISCLOSURE.md`) and nothing else. The log prints counts, statuses and
outbox ids only.
## privacy-retention: weekly retention proposals (SEC-011)

| | |
|---|---|
| Function | `retention_propose_job(dry_run boolean default false, batch int default 50)` (migration 0070) |
| Command and rule | `job/propose_retention`, rule `R-RETAIN-001` (`security/autonomy`), kill switch `AUTONOMY_OFF_R-RETAIN-001` |
| Schedule | `.github/workflows/retention-propose.yml`, 05:41 UTC on Mondays (started by `.github/cron/dispatch.mjs`), from main only, or run by hand with a dry run |
| Script | `blueprint/core/jobs/retention_propose.sh [--dry-run] [psql connection arguments]`; `RETENTION_BATCH` sets the batch |
| Writes | one `retention_batch` process with one review task for the `privacy_officer` role, and one `svc.privacy-retention.retention_run` event per call. It erases nothing |

The job only proposes. Each call refuses anyone but the account's login, refuses unless the policy lists
`job/propose_retention` as `rule_completed` and the account holds it, stops on a kill switch (logged), and takes at
most `batch` subjects (200 at most) that are past their period in `security/privacy/retention.csv` and held by
nothing: a person all of whose employments ended 6 years ago or more, and a rejected hire 6 months old or more. It
checks the row ceiling against that count and opens one inbox task listing ids, public ids and the date each period
ended, never a name. A subject already in a waiting batch, or in one denied in the last 30 days, is left out. A run
checks at most 1,000 subjects, oldest first; one held for good (history from before chain text version 2) is left
out before that count, and the result and the run's event give `scanned` and `held`, so a queue that is mostly held
is visible in the log.

A privacy officer approves or denies the task in the inbox, as a person. On approval `core_erase` runs for each
subject under that officer's name with every hold and gate checked again; what cannot go (a hold that appeared since,
the officer's own record, one the officer acted in) is skipped with the reason and proposed again by a later run.
One `retention.batch_decided` event records the outcome.

Set it up as for leave-accrue above, with the login `svc_privacy_retention`, the account name `privacy-retention`,
the command `job/propose_retention`, a row ceiling of 200 or less, an owner who is the privacy lead, and the secret
`CORE_RETENTION_JOB_DATABASE_URL` in the `core-jobs` environment.
