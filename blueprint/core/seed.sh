#!/usr/bin/env bash
# Load the demo organisation into a migrated core database and check the row counts (HR-001).
#   blueprint/core/seed.sh [psql args]      e.g. blueprint/core/seed.sh -d mydb
# Skips loading if the database already has people. Prints one "name count" line per row of
# seed/expected_counts.csv and exits 1 if any count differs from the committed value.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
PSQL=(psql -X -q -v ON_ERROR_STOP=1 "$@")
people="$("${PSQL[@]}" -A -t -c 'select count(*) from person')"
if [ "$people" = "0" ]; then
  "${PSQL[@]}" -f "$DIR/seed/seed.sql"
elif [ "$("${PSQL[@]}" -A -t -c "select count(*) from person where public_id = 'P-000210'")" = "0" ] \
     && grep -q '^-- HR-023 AWKWARD CASES' "$DIR/seed/seed.sql"; then
  # A database seeded before HR-023 (an upgrade from an older core): add only the awkward cases. That section is
  # self-contained apart from the id function, and touches none of people 1..209.
  echo "person already has rows: adding the HR-023 cases only"
  { sed -n '/^create or replace function pg_temp.uid/,/as \$\$/p' "$DIR/seed/seed.sql" | sed '1s/^/begin;\n/'
    sed -n '/^-- HR-023 AWKWARD CASES/,$p' "$DIR/seed/seed.sql"; } | "${PSQL[@]}" -f -
else
  echo "person already has rows: not loading the seed again"
fi
# A database seeded before HR-017 (migration 0041): add the demo categories and assign the demo job profiles.
if [ "$("${PSQL[@]}" -A -t -c "select to_regclass('worker_category') is not null and not exists (select 1 from worker_category)
                                  and exists (select 1 from job_profile where code = 'CEO')")" = t ]; then
  echo "adding the HR-017 categories to the demo job profiles"
  { sed -n '/^create or replace function pg_temp.uid/,/as \$\$/p' "$DIR/seed/seed.sql" | sed '1s/^/begin;\n/'
    sed -n '/^-- HR-017 CATEGORIES BEGIN/,/^-- HR-017 CATEGORIES END/p' "$DIR/seed/seed.sql"
    echo 'commit;'; } | "${PSQL[@]}" -f -
fi
fail=0
while IFS=, read -r name expected || [ -n "$name" ]; do
  case "$name" in ''|name|'#'*) continue ;; esac
  case "$name" in
    supervisory_levels)
      sql="select max(c.depth) + 1 from org_closure c join org_unit a on a.id = c.ancestor_id and a.org_type = 'supervisory' and a.parent_id is null" ;;
    seed_events)
      # The seed's own events. Changes to personal details also write events (HR-024, migration 0022), and how many
      # depends on when that migration ran, so they are not counted here.
      # Posting leave plan lines (HR-005, migration 0030) writes leave.accrued events, which are not the seed's own either.
      # HR-017's category events (migration 0041) are counted with its tables, not here.
      sql="select count(*) from event_log where event_type not in ('person.detail.changed', 'leave.accrued', 'worker_category.changed', 'job_profile.category_changed')" ;;
    seed_bp_definitions)
      # The seed's process definitions and 0010's leave. Later migrations add their own (HR-002's hire v2 and
      # change_job, HR-014's reorganization, HR-012's pay processes and merit cycle, HR-006's termination, HR-032's pay_correction, HR-013's application_match), and tests seed part-way through the migrations,
      # so those are not counted here.
      sql="select count(*) from bp_definition where (bp_type, version) not in (('hire', 2), ('change_job', 1), ('reorganization', 1), ('request_compensation_change', 1), ('request_one_time_payment', 1), ('compensation_review', 1), ('termination', 1), ('pay_correction', 1), ('application_match', 1))" ;;
      # change_job, HR-014's reorganization, HR-012's pay processes and merit cycle, HR-006's termination, HR-032's pay_correction, SEC-011's retention_batch), and tests seed part-way through the migrations,
      # so those are not counted here.
      sql="select count(*) from bp_definition where (bp_type, version) not in (('hire', 2), ('change_job', 1), ('reorganization', 1), ('request_compensation_change', 1), ('request_one_time_payment', 1), ('compensation_review', 1), ('termination', 1), ('pay_correction', 1), ('retention_batch', 1))" ;;
    *)
      # A table a later migration adds (HR-017's worker_category) is skipped on a database built part-way.
      if [ "$("${PSQL[@]}" -A -t -c "select to_regclass('$name') is null")" = t ]; then continue; fi
      sql="select count(*) from $name" ;;
  esac
  got="$("${PSQL[@]}" -A -t -c "$sql")"
  if [ "$got" = "$expected" ]; then echo "$name $got"; else echo "$name $got (expected $expected)"; fail=1; fi
done < "$DIR/seed/expected_counts.csv"
[ "$fail" = 0 ] && echo "seed counts match seed/expected_counts.csv" || { echo "seed counts differ from seed/expected_counts.csv" >&2; exit 1; }
