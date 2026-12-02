#!/usr/bin/env bash
# INT-029: build a staging run from staged SQL and hand its rows back.
#   migrate/stage/build.sh <work_dir> <run_id> <source> <table>...     psql connection via PG* variables
# <work_dir>/load.sql is loaded into a new, empty database with the core migrations applied; staging/writer.py
# writes the run to <work_dir>/run; the named tables (core.person ...) are exported, after their row counts and
# sha256 are checked against the manifest, to <work_dir>/rows.json. Everything under <work_dir> is tenant data:
# it stays on the machine that ran it or leaves sealed.
set -euo pipefail
work=$(cd "$1" && pwd); run_id=$2; source=$3; shift 3
cd "$(dirname "$0")/../.."
db="stage_$(echo "$run_id" | tr -c 'a-z0-9\n' '_')_$$"
psql -X -q -v ON_ERROR_STOP=1 -d postgres -c "drop database if exists \"$db\"" -c "create database \"$db\""
trap 'psql -X -q -d postgres -c "drop database if exists \"$db\"" >/dev/null 2>&1 || true' EXIT
blueprint/core/migrate.sh -d "$db" >/dev/null
# STAGE_SCHEMAS="core finance" adds the Finance blueprint, for ledger history; core alone is the default.
schemas=${STAGE_SCHEMAS:-core}
case " $schemas " in *" finance "*) psql -X -q -v ON_ERROR_STOP=1 -d "$db" -f blueprint/finance/schema.sql >/dev/null ;; esac
psql -X -q -v ON_ERROR_STOP=1 -d "$db" -f "$work/load.sql" >/dev/null
rm -rf "$work/run"
for schema in $schemas; do
  case "$schema" in core|finance) ;; *) echo "unknown schema" >&2; exit 2 ;; esac
  python3 -m staging.writer --schema "$schema" --run-id "$run_id" --out "$work/run" --source "$source" -d "$db" >/dev/null
done
python3 migrate/stage/export.py "$work/run" "$work/rows.json" "$@"
