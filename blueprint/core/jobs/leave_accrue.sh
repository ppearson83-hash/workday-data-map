#!/usr/bin/env bash
# HR-005 / SEC-029: post the time-off plan lines due today, as the registered leave-accrue service account.
#   blueprint/core/jobs/leave_accrue.sh [--dry-run] [psql connection arguments]
# Connects with CORE_JOB_DATABASE_URL when it is set, otherwise with the psql arguments and PG* variables. The login
# must be the account's own (a member of core_service); see blueprint/core/jobs/README.md. Prints one line of counts
# and dates, never a person's details, because the scheduled run's log is public.
set -euo pipefail
dry=false
if [ "${1:-}" = --dry-run ]; then dry=true; shift; fi
conn=()
if [ -n "${CORE_JOB_DATABASE_URL:-}" ]; then conn=("$CORE_JOB_DATABASE_URL"); fi
export PGCONNECT_TIMEOUT="${PGCONNECT_TIMEOUT:-20}"
# Terse errors and no psql connection text: a failure must not print the host, the login or a failing row. Only the
# job's own refusals (which name the account, the command and counts) reach the log.
err=$(mktemp)
trap 'rm -f "$err"' EXIT
if ! out=$(psql -X -q -A -t -v ON_ERROR_STOP=1 -v VERBOSITY=terse "${conn[@]}" "$@" \
             -c "select leave_accrue_job(current_date, $dry)" 2>"$err"); then
  why=$(sed -n 's/.*ERROR:  \(leave_accrue_job: .*\)$/\1/p' "$err" | head -1 | cut -c1-300)
  echo "${why:-leave_accrue: could not connect, or the database refused the run (details kept out of the public log)}"
  echo "::error::leave accrual did not run"
  exit 1
fi
echo "$out"
python3 - "$out" <<'PY'
import datetime, json, sys
r = json.loads(sys.argv[1])
gh = lambda kind, msg: print(f'::{kind}::{msg}')
if not r.get('ok'):
    gh('warning', f"leave accrual stopped by kill switch {r.get('switch')}: nothing posted (run logged as event {r.get('event_id')})")
    sys.exit(0)
print(f"{r['account']}: {r['due']} plan lines due on {r['as_of']}, {r['posted']} posted{' (dry run)' if r['dry_run'] else ''}")
today = datetime.date.today()
for k, what in (('expires_on', 'expires'), ('rotate_secret_by', 'needs its secret rotated')):
    d = r.get(k)
    if d and datetime.date.fromisoformat(d) - today <= datetime.timedelta(days=30):
        gh('warning', f"service account {r['account']} {what} on {d}: a security admin renews it (core_register_service_account)")
PY
