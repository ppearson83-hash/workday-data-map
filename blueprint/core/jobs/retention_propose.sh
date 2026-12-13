#!/usr/bin/env bash
# SEC-011 / SEC-029: propose the leavers and rejected candidates past their retention period to a privacy officer,
# as the registered privacy-retention service account. The job never erases: a privacy officer approves the batch in
# the inbox, and the erasure runs under their name.
#   blueprint/core/jobs/retention_propose.sh [--dry-run] [psql connection arguments]
# Connects with CORE_JOB_DATABASE_URL when it is set, otherwise with the psql arguments and PG* variables. The login
# must be the account's own (a member of core_service); see blueprint/core/jobs/README.md. One call proposes at most
# RETENTION_BATCH subjects (default 50) in one inbox task; the next run proposes the rest.
# Prints counts and dates only, never an id or a name, because the scheduled run's log is public.
set -euo pipefail
dry=false
if [ "${1:-}" = --dry-run ]; then dry=true; shift; fi
batch="${RETENTION_BATCH:-50}"
[[ "$batch" =~ ^[0-9]+$ ]] || { echo "RETENTION_BATCH must be a whole number"; exit 2; }
conn=()
if [ -n "${CORE_JOB_DATABASE_URL:-}" ]; then conn=("$CORE_JOB_DATABASE_URL"); fi
export PGCONNECT_TIMEOUT="${PGCONNECT_TIMEOUT:-20}"
err=$(mktemp)
trap 'rm -f "$err"' EXIT

# Terse errors and no psql connection text: only the job's own refusals (account, command, counts) reach the log.
if ! out=$(psql -X -q -A -t -v ON_ERROR_STOP=1 -v VERBOSITY=terse "${conn[@]}" "$@" \
             -c "select retention_propose_job($dry, $batch)" 2>"$err"); then
  why=$(sed -n 's/.*ERROR:  \(retention_propose_job: .*\)$/\1/p' "$err" | head -1 | cut -c1-300)
  echo "${why:-retention_propose: could not connect, or the database refused the run (details kept out of the public log)}"
  echo "::error::the retention job did not run to the end"
  exit 1
fi
python3 - "$out" <<'PY'
import datetime, json, sys
r = json.loads(sys.argv[1].strip().splitlines()[-1])
gh = lambda kind, msg: print(f'::{kind}::{msg}')
if not r.get('ok'):
    gh('warning', f"retention job stopped by kill switch {r.get('switch')}: nothing proposed (run logged as event {r.get('event_id')})")
    sys.exit(0)
print(f"{r['account']}: {r['due']} past the retention period ({r['people']} leavers, {r['candidates']} rejected candidates), "
      f"{r['proposed']} proposed to a privacy officer{' (dry run)' if r['dry_run'] else ''}"
      f"{'; more are due and wait for the next run' if r['more'] else ''} (run logged as event {r['event_id']})")
if r.get('held'):
    gh('notice', f"{r['held']} of the {r['scanned']} records checked are past their period but held (an open process, an unpaid payment "
                 f"or the like) and were not proposed")
today = datetime.date.today()
for k, what in (('expires_on', 'expires'), ('rotate_secret_by', 'needs its secret rotated')):
    d = r.get(k)
    if d and datetime.date.fromisoformat(d) - today <= datetime.timedelta(days=30):
        gh('warning', f"service account {r['account']} {what} on {d}: a security admin renews it (core_register_service_account)")
PY
