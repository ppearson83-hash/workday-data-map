#!/usr/bin/env bash
# Build the synthetic staging fixture run (INT-029): migrate an EMPTY Postgres database, load the demo seeds and
# staging/fixture/extra.sql, then write the run with staging/writer.py. Every blueprint area is written:
#   core + hr + psa   one database: core seed, the HR schema (no seed yet), the PSA migrations and seed, then extra.sql
#                     (dates of birth and role assignments for everyone both seeds made)
#   finance           a second database "<db>_finance" made here: its seed brings its own company and cost centres,
#                     which clash with the core seed, so it loads on an empty core as blueprint/finance/tests do;
#                     then staging/fixture/finance_extra.sql posts three journals (FAB-004)
#   staging/fixture/build.sh <out_dir> -d <empty_db>     psql connection via PGHOST/PGPORT/PGUSER/PGPASSWORD
# The fixture is generated, never committed: CI builds it, adapters' tests read it, deploys upload it.
set -euo pipefail
cd "$(dirname "$0")/../.."
OUT="$1"; shift
DB=""; prev=""
for a in "$@"; do [ "$prev" = "-d" ] && DB="$a"; prev="$a"; done
[ -n "$DB" ] || { echo "give the empty database with -d <db>" >&2; exit 2; }
FIN_DB="${DB}_finance"
PSQL=(psql -X -q -v ON_ERROR_STOP=1)
blueprint/core/migrate.sh "$@" >/dev/null
blueprint/core/seed.sh "$@" >/dev/null
"${PSQL[@]}" "$@" -c "set client_min_messages = warning" -f blueprint/hr/schema.sql
blueprint/psa/migrate.sh "$@" >/dev/null
blueprint/psa/seed.sh "$@" >/dev/null
"${PSQL[@]}" "$@" -f staging/fixture/extra.sql
"${PSQL[@]}" "$@" -c "drop database if exists \"$FIN_DB\"" -c "create database \"$FIN_DB\""
blueprint/core/migrate.sh "$@" -d "$FIN_DB" >/dev/null
"${PSQL[@]}" "$@" -d "$FIN_DB" -c "set client_min_messages = warning" -f blueprint/finance/schema.sql -f blueprint/finance/seed/seed.sql
"${PSQL[@]}" "$@" -d "$FIN_DB" -f staging/fixture/finance_extra.sql
rm -rf "$OUT"
W=(python3 -m staging.writer --run-id demo-seed --out "$OUT" --as-of 2026-12-01 --pin-after 2026-01-01T00:00:00Z)
"${W[@]}" --schema core --source synthetic:blueprint/core/seed/seed.sql "$@"
"${W[@]}" --schema hr --source synthetic:blueprint/hr/schema.sql "$@"
"${W[@]}" --schema psa --source synthetic:blueprint/psa/seed/seed.sql "$@"
"${W[@]}" --schema finance --source synthetic:blueprint/finance/seed/seed.sql "$@" -d "$FIN_DB"
