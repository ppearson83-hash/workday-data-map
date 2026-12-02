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
