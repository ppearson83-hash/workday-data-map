#!/usr/bin/env bash
# Build the synthetic staging fixture run (STG-001): migrate an EMPTY Postgres database, load the demo seed and
# staging/fixture/extra.sql, then write the run with staging/writer.py.
#   staging/fixture/build.sh <out_dir> -d <empty_db>     psql connection via PGHOST/PGPORT/PGUSER/PGPASSWORD
# The fixture is generated, never committed: CI builds it, adapters' tests read it, deploys upload it.
set -euo pipefail
cd "$(dirname "$0")/../.."
OUT="$1"; shift
blueprint/core/migrate.sh "$@" >/dev/null
blueprint/core/seed.sh "$@" >/dev/null
psql -X -q -v ON_ERROR_STOP=1 "$@" -f staging/fixture/extra.sql
rm -rf "$OUT"
python3 -m staging.writer --schema core --run-id demo-seed --out "$OUT" --source synthetic:blueprint/core/seed/seed.sql \
  --as-of 2026-12-01 --pin-after 2026-01-01T00:00:00Z "$@"
