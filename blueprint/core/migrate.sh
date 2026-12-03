#!/usr/bin/env bash
# Apply the shared core migrations (HR-001) to a Postgres database, in order, once each.
#   blueprint/core/migrate.sh                 uses PGHOST/PGPORT/PGUSER/PGPASSWORD/PGDATABASE like psql
#   blueprint/core/migrate.sh -d mydb         any extra arguments go to psql
# Each file runs in one transaction together with its row in core_schema_migration, so a failed file leaves
# nothing behind and a second run applies nothing. A file that changed after it was applied is an error:
# add a new migration instead of editing an old one.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)/migrations"
PSQL=(psql -X -q -v ON_ERROR_STOP=1 "$@")
# AI-028 upgrade test (blueprint/core/upgrade_check.sh): with CORE_UPGRADE_FROM set to an older copy of
# blueprint/core, a database that has no core yet is first built by that copy, so the rest runs as an upgrade.
# Only this copy upgrades (CORE_UPGRADE_INTO names it), so a test that copies migrate.sh elsewhere builds from scratch.
if [ -n "${CORE_UPGRADE_FROM:-}" ] && [ "${CORE_UPGRADE_INTO:-}/migrations" = "$DIR" ] \
   && [ "$("${PSQL[@]}" -A -t -c "select to_regclass('core_schema_migration') is null")" = t ]; then
  CORE_UPGRADE_FROM= "$CORE_UPGRADE_FROM/migrate.sh" "$@" >/dev/null
fi
"${PSQL[@]}" -c "set client_min_messages = warning; create table if not exists core_schema_migration (
  version text primary key, sha256 text not null, applied_at timestamptz not null default now())"
for v in $("${PSQL[@]}" -A -t -c "select version from core_schema_migration order by version"); do
  [ -f "$DIR/$v.sql" ] || { echo "migration $v is recorded as applied but its file is missing" >&2; exit 1; }
done
applied=0
for f in "$DIR"/[0-9]*.sql; do
  v="$(basename "$f" .sql)"
  sum="$(sha256sum "$f" | cut -d' ' -f1)"
  have="$("${PSQL[@]}" -A -t -c "select sha256 from core_schema_migration where version = '$v'")"
  if [ -n "$have" ]; then
    [ "$have" = "$sum" ] || { echo "migration $v was changed after it was applied (add a new migration instead)" >&2; exit 1; }
    continue
  fi
  { echo 'begin;'; cat "$f"; echo; echo "insert into core_schema_migration (version, sha256) values ('$v', '$sum');"; echo 'commit;'; } \
    | "${PSQL[@]}" -f -
  echo "applied $v"
  applied=$((applied + 1))
done
echo "core migrations: $applied applied, $(ls "$DIR"/[0-9]*.sql | wc -l) in total"
# SEC-006: the autonomy policy from security/autonomy, applied on every run (it replaces itself, keeps kill switches).
for f in "$(dirname "$DIR")"/policy/*.sql; do
  # A copy of the core holding only older migrations has no policy tables yet: skip the policy there.
  [ -f "$f" ] || continue
  [ "$("${PSQL[@]}" -A -t -c "select to_regprocedure('core_load_autonomy_policy(jsonb)') is not null")" = t ] || continue
  "${PSQL[@]}" -f "$f" >/dev/null
done
# SEC-029: give core_service its policy on any row-secured table added since (idempotent; skipped before 0025).
if [ "$("${PSQL[@]}" -A -t -c "select to_regprocedure('core_service_sync()') is not null")" = t ]; then
  "${PSQL[@]}" -A -t -c "select core_service_sync()" >/dev/null
fi
