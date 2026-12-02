# Scheduled core jobs (SEC-029)

A scheduled job connects to the core as its own database login and runs one function the core gives it. It never
holds the schema owner's rights, a person's token or an agent's name. Each job is a registered service account with
one named owner, a command in the autonomy policy, row ceilings, an expiry within a year and a secret rotation date
(see "Unattended jobs" in `blueprint/core/design.md`).

## leave-accrue: daily time-off plan lines (HR-005)

| | |
|---|---|
| Function | `leave_accrue_job(as_of date default current_date, dry_run boolean default false)` (migration 0033) |
| Command and rule | `job/accrue_time_off`, rule `R-ACCRUE-001` (`security/autonomy`), kill switch `AUTONOMY_OFF_R-ACCRUE-001` |
| Schedule | `.github/workflows/leave-accrue.yml`, 04:23 UTC daily, from main only, or run by hand with a dry run |
| Script | `blueprint/core/jobs/leave_accrue.sh [--dry-run] [psql connection arguments]` |
| Writes | the due `grant`, `accrual` and `expiry` lines on `leave_ledger`, one `leave.accrued` event per employment and plan, and one `svc.leave-accrue.accrual_run` event per run |

What each run does:

1. Refuses anyone but the account's login: a person, an agent or the application gets "not a service session".
2. Stops when a kill switch is off for everything, the rule or the command. The stop is logged as an `accrual_run`
   event and nothing is posted; the run shows a warning.
3. Counts the lines due on the run date and calls `core_service_gate('job/accrue_time_off', due, 0)`. A refusal (the
   account expired, does not list the command, or the count is over its own or the command's ceiling) posts nothing
   and fails the run.
4. Posts the lines with `leave_accrue`. A line already posted is never posted twice, so a rerun or a missed day is
   safe: the next run posts everything due up to its date.
5. Prints one line of counts, and a warning when the account expires or its secret is due for rotation within 30 days.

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
   does the writing. Set the row ceiling to about two lines per employee and plan (1 January posts the year's grant
   and the carry-over expiry together).
3. **The secret (Phill).** In GitHub, create the environment `core-jobs`, limit it to the `main` branch, and add the
   secret `CORE_JOB_DATABASE_URL` with the login's connection string. Until it is there the workflow notes "No hosted
   core yet" and stops.
4. **Check.** Run the workflow by hand with `dry_run` ticked. The log shows the account and the lines due.

Renew the account before it expires by registering it again with a new expiry, and rotate the login's password by
the rotation date (`core_service_account_review` flags both).
