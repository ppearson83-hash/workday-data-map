#!/usr/bin/env bash
# Load the demo consulting practice into a database migrated with blueprint/core/migrate.sh and blueprint/psa/migrate.sh,
# then check the row counts (PSA-001).
#   blueprint/psa/seed.sh [psql args]      e.g. blueprint/psa/seed.sh -d mydb
# Rerunnable: a second run adds nothing. Prints one "name count" line per row of seed/expected_counts.csv and exits 1
# if any count differs. Works with or without the core demo organisation (blueprint/core/seed.sh) in the same database.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
PSQL=(psql -X -q -v ON_ERROR_STOP=1 "$@")
"${PSQL[@]}" -f "$DIR/seed/seed.sql"
fail=0
while IFS=, read -r name expected || [ -n "$name" ]; do
  case "$name" in ''|name|'#'*) continue ;; esac
  case "$name" in
    consultants) sql="select count(*) from employment where worker_number like 'PSA-%'" ;;
    practice_org_units) sql="select count(*) from org_unit where code = 'PRAC-CONSULT' or code like 'TEAM-%'" ;;
    team_memberships) sql="select count(*) from org_assignment o join employment e on e.id = o.employment_id where e.worker_number like 'PSA-%' and o.org_type = 'team'" ;;
    customer_parties) sql="select count(*) from party p where 'customer' = any(p.roles) and exists (select 1 from psa.customer c where c.party_id = p.id) and not exists (select 1 from party o where 'customer' = any(o.roles) and not exists (select 1 from psa.customer c where c.party_id = o.id))" ;;
    line_reports) sql="select count(*) from assignment a join employment m on m.id = a.manager_employment_id where m.worker_number like 'PSA-%' and upper_inf(a.recorded_during)" ;;
    open_timesheet_approvals) sql="select count(*) from bp_task t join bp_instance i on i.id = t.bp_instance_id where i.bp_type = 'psa_timesheet_approval' and t.status = 'open'" ;;
    approved_hours) sql="select sum(hours)::int from psa.time_entry where status = 'approved'" ;;
    *) sql="select count(*) from psa.$name" ;;
  esac
  got="$("${PSQL[@]}" -A -t -c "$sql")"
  if [ "$got" = "$expected" ]; then echo "$name $got"; else echo "$name $got (expected $expected)"; fail=1; fi
done < "$DIR/seed/expected_counts.csv"
[ "$fail" = 0 ] && echo "psa seed counts match seed/expected_counts.csv" || { echo "psa seed counts differ from seed/expected_counts.csv" >&2; exit 1; }
