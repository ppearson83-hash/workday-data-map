#!/usr/bin/env bash
# SEC-015: the exit drill, end to end, on any plain PostgreSQL 16 server (PGHOST, PGPORT, PGUSER, PGPASSWORD).
#   security/exit/drill.sh [--no-leak-suite] [--keep-export <dir>]
# 1. Builds the core from this checkout (migrate, seed) in a new database, as a hosted database would hold it.
# 2. Exports it with the one command (security/exit/export.py): Parquet, a plain dump, roles and the manifest.
# 3. Restores the export into a new database with stock extensions only and checks it (restore_check.py): every
#    table, row count and content checksum, the audit chain head, smoke tests, and the SEC-005 leak suite on the
#    restored copy.
# Exits non-zero when any check fails. Both databases are dropped at the end. Prints counts and hashes only.
set -euo pipefail
cd "$(dirname "$0")/../.."
LEAK=--leak-suite; OUT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --no-leak-suite) LEAK=""; shift ;;
    --keep-export) OUT="$2"; shift 2 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
command -v psql >/dev/null || { echo "Needs the Postgres client tools (psql, pg_dump, createdb)." >&2; exit 2; }
[ -n "${PGHOST:-}" ] || { echo "Set PGHOST (and PGPORT, PGUSER, PGPASSWORD) to a plain PostgreSQL server." >&2; exit 2; }
SRC="exit_drill_src_$$"
TMP=""
if [ -z "$OUT" ]; then TMP="$(mktemp -d)"; OUT="$TMP"; fi
cleanup() {
  psql -X -q -d postgres -c "drop database if exists $SRC with (force)" >/dev/null 2>&1 || true
  [ -z "$TMP" ] || rm -rf "$TMP"
}
trap cleanup EXIT
psql -X -q -d postgres -c "create database $SRC"
blueprint/core/migrate.sh -d "$SRC" >/dev/null 2>&1
blueprint/core/seed.sh -d "$SRC" 2>/dev/null | tail -1
python3 security/exit/export.py --db "$SRC" --out "$OUT"
EXPORT="$(ls -d "$OUT"/"$SRC"-* | tail -1)"
python3 security/exit/restore_check.py --export "$EXPORT" --server postgres $LEAK
