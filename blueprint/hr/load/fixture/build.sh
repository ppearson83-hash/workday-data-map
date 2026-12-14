#!/usr/bin/env bash
# HR-008: build the synthetic Workday staging run the loader's tests and demo use. Nothing is committed and nothing
# comes from a tenant: the core seed (fictional people) stands in for the Workday tenant.
#   blueprint/hr/load/fixture/build.sh <out_dir> -d <empty_db> [--as-of YYYY-MM-DD] [--history]
# --history (HR-015): 30 workers also get past job, cost centre and base pay versions and time-off lines
# (history.sql), and controls.csv also carries each employment's time-off balance per plan.
# 1. migrate the empty database, load the seed and give each row a made-up Workday id (workday_ids.sql)
# 2. write the core staging run (staging/writer.py), as a Workday extract through the engine would
# 3. add two rows a real extract can carry and the core must refuse: an employment whose worker is not in the extract
#    and a person with no Workday id (inject.py), so the rejects file has something to show
# 4. write <out_dir>/controls.csv, the Workday totals the reconciliation checks against (controls.sql)
set -euo pipefail
cd "$(dirname "$0")/../../../.."
OUT="$1"; shift
AS_OF="$(date -u +%F)"; ARGS=(); DB=""; HISTORY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --as-of) AS_OF="$2"; shift 2 ;;
    --history) HISTORY=1; shift ;;
    -d) DB="$2"; ARGS+=("$1" "$2"); shift 2 ;;
    *) ARGS+=("$1"); shift ;;
  esac
done
[ -n "$DB" ] || { echo "give the empty database with -d <db>" >&2; exit 2; }
PSQL=(psql -X -q -v ON_ERROR_STOP=1)
blueprint/core/migrate.sh "${ARGS[@]}" >/dev/null
blueprint/core/seed.sh "${ARGS[@]}" >/dev/null
"${PSQL[@]}" "${ARGS[@]}" -f blueprint/hr/load/fixture/workday_ids.sql
if [ "$HISTORY" = 1 ]; then "${PSQL[@]}" "${ARGS[@]}" -f blueprint/hr/load/fixture/history.sql; fi
rm -rf "$OUT"
python3 -m staging.writer --schema core --run-id hr-load-demo --out "$OUT" --as-of "$AS_OF" \
  --source synthetic:blueprint/core/seed/seed.sql "${ARGS[@]}" >/dev/null
python3 blueprint/hr/load/fixture/inject.py "$OUT"
"${PSQL[@]}" "${ARGS[@]}" -v as_of="$AS_OF" -v time_off="$HISTORY" -f blueprint/hr/load/fixture/controls.sql > "$OUT/controls.csv"
echo "wrote $OUT (as of $AS_OF)"
