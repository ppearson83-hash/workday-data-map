#!/usr/bin/env bash
# HR-014 / SEC-029: apply the org tree changes that committed reorganisations made due today, as the registered
# reorg-apply service account.
#   blueprint/core/jobs/reorg_apply.sh [--dry-run] [psql connection arguments]
# Connects with CORE_JOB_DATABASE_URL when it is set, otherwise with the psql arguments and PG* variables. The login
# must be the account's own (a member of core_service); see blueprint/core/jobs/README.md. One call applies everything
# due: a rerun applies nothing new, and a missed day is caught up because each change is compared with the live tree.
# Prints counts and dates, never a unit's or a person's details, because the scheduled run's log is public.
set -euo pipefail
dry=false
if [ "${1:-}" = --dry-run ]; then dry=true; shift; fi
conn=()
if [ -n "${CORE_JOB_DATABASE_URL:-}" ]; then conn=("$CORE_JOB_DATABASE_URL"); fi
export PGCONNECT_TIMEOUT="${PGCONNECT_TIMEOUT:-20}"
err=$(mktemp)
trap 'rm -f "$err"' EXIT

# Terse errors and no psql connection text: only the job's own refusals (account, command, counts) reach the log.
if ! out=$(psql -X -q -A -t -v ON_ERROR_STOP=1 -v VERBOSITY=terse "${conn[@]}" "$@" \
             -c "select hr_reorg_apply_job(current_date, $dry)" 2>"$err"); then
  why=$(sed -n 's/.*ERROR:  \(hr_reorg_apply_job: .*\)$/\1/p' "$err" | head -1 | cut -c1-300)
  echo "${why:-reorg_apply: could not connect, or the database refused the run (details kept out of the public log)}"
  echo "::error::the reorganisation apply job did not run to the end"
  exit 1
fi
python3 - "$out" <<'PY'
import datetime, json, sys
r = json.loads(sys.argv[1].strip().splitlines()[-1])
gh = lambda kind, msg: print(f'::{kind}::{msg}')
if not r.get('ok'):
    gh('warning', f"reorganisation apply stopped by kill switch {r.get('switch')}: nothing applied (run logged as event {r.get('event_id')})")
    sys.exit(0)
print(f"{r['account']}: {r['due']} tree changes due on {r['as_of']}, {r['applied']} applied{' (dry run)' if r['dry_run'] else ''}")
today = datetime.date.today()
for k, what in (('expires_on', 'expires'), ('rotate_secret_by', 'needs its secret rotated')):
    d = r.get(k)
    if d and datetime.date.fromisoformat(d) - today <= datetime.timedelta(days=30):
        gh('warning', f"service account {r['account']} {what} on {d}: a security admin renews it (core_register_service_account)")
PY
