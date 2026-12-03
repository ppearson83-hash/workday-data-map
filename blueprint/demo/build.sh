#!/usr/bin/env bash
# Build the 500-person demo company (AI-014) from an empty database, through the real migrations and seeds:
#   core migrations, the core demo organisation, PSA migrations, the PSA consulting practice, then blueprint/demo/seed.sql.
#   blueprint/demo/build.sh [psql args]        e.g. blueprint/demo/build.sh -d demo   (the database must be empty)
# Prints one "name count" line per row of blueprint/demo/expected_counts.csv and a checksum of the demo data
# (blueprint/demo/checksum.sql), and exits 1 if a count differs. Two builds give the same counts and checksum.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
BP="$(dirname "$DIR")"
PSQL=(psql -X -q -v ON_ERROR_STOP=1 "$@")
if [ "$("${PSQL[@]}" -A -t -c "select count(*) from pg_tables where schemaname in ('public', 'psa')")" != 0 ]; then
  echo "the database is not empty: build the demo company into a new database (createdb demo)" >&2; exit 1
fi
start=$SECONDS
export PGOPTIONS="${PGOPTIONS:-} -c client_min_messages=warning"
"$BP/core/migrate.sh" "$@" >/dev/null
"$BP/core/seed.sh" "$@" >/dev/null
"$BP/psa/migrate.sh" "$@" >/dev/null
"$BP/psa/seed.sh" "$@" >/dev/null
"${PSQL[@]}" -f "$DIR/seed.sql"
fail=0
while IFS=, read -r name expected sql || [ -n "$name" ]; do
  case "$name" in ''|name|'#'*) continue ;; esac
  got="$("${PSQL[@]}" -A -t -c "$sql")"
  if [ "$got" = "$expected" ]; then echo "$name $got"; else echo "$name $got (expected $expected)"; fail=1; fi
done < "$DIR/expected_counts.csv"
echo "checksum $("${PSQL[@]}" -A -t -f "$DIR/checksum.sql")"
echo "built in $((SECONDS - start)) s"
[ "$fail" = 0 ] || { echo "demo counts differ from blueprint/demo/expected_counts.csv" >&2; exit 1; }
