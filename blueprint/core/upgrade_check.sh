#!/usr/bin/env bash
# AI-028: prove that this branch's core migrations upgrade a database that already has data.
#   blueprint/core/upgrade_check.sh [base-ref]        default base: origin/main (the released core)
# 1. Builds the core as it is at base-ref (its migrations and its seed) in a fresh database.
# 2. Prints the row count of every core table, applies this branch's migrations, and prints them again.
#    Any table that lost or gained rows fails the check, as does a base migration edited since (migrate.sh's checksum).
#    The one exception: a NEW migration may add rows to a table it names in blueprint/core/upgrade_growth.csv
#    (a backfill or registration, with its reason). Losing rows always fails.
#    Policy tables may change without failing (tagged 'policy'; blueprint/core/upgrade_compare.sh, shared with
#    supabase/check.sh): migrate.sh reloads them from repo files on every run (blueprint/core/policy:
#    the autonomy policy from security/autonomy, the column classes from security/sensitivity/register.csv), so
#    they follow those files, not the migrations. A new register row or command must not need a core migration.
# 3. Compares the upgraded schema with a core built fresh from this branch: they must be the same.
# 4. Runs the core and area database tests with CORE_UPGRADE_FROM set, so every test database is built by the
#    released core and then upgraded by this branch.
set -euo pipefail
cd "$(dirname "$0")/../.."
BASE="${1:-origin/main}"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
git archive "$BASE" blueprint/core | tar -x -C "$TMP"
OLD="$TMP/blueprint/core"
new_migs=$(comm -13 <(ls "$OLD/migrations" | sort) <(ls blueprint/core/migrations | sort) | tr '\n' ' ')
echo "base $BASE: $(ls "$OLD/migrations" | wc -l) migrations; new here: ${new_migs:-none}"
DB="core_upgrade_$$"
psql -X -q -d postgres -c "create database $DB"
trap 'psql -X -q -d postgres -c "drop database if exists $DB with (force)" >/dev/null; rm -rf "$TMP"' EXIT
"$OLD/migrate.sh" -d "$DB" >/dev/null
"$OLD/seed.sh" -d "$DB" | tail -1
counts() {
  psql -X -A -t -F' ' -d "$DB" -c "select format('select %L, count(*) from %I;', c.relname, c.relname) from pg_class c
    join pg_namespace n on n.oid = c.relnamespace where n.nspname = current_schema() and c.relkind = 'r'
    and c.relname <> 'core_schema_migration' order by 1" | psql -X -A -t -F' ' -d "$DB" | sort
}
counts > "$TMP/before"
blueprint/core/migrate.sh -d "$DB"
counts > "$TMP/after"
echo "table before after"
# The comparison (growth exceptions, policy tables) lives in upgrade_compare.sh, shared with supabase/check.sh.
status=0
blueprint/core/upgrade_compare.sh "$TMP/before" "$TMP/after" "$new_migs" || status=$?
if [ "$status" = 1 ]; then echo "upgrade changed rows in existing tables" >&2; exit 1; fi
if [ "$status" != 0 ]; then echo "upgrade_compare.sh failed ($status)" >&2; exit "$status"; fi
blueprint/core/seed.sh -d "$DB" | tail -1
FRESH="${DB}_fresh"
psql -X -q -d postgres -c "create database $FRESH"
trap 'psql -X -q -d postgres -c "drop database if exists $DB with (force)" -c "drop database if exists $FRESH with (force)" >/dev/null; rm -rf "$TMP"' EXIT
CORE_UPGRADE_FROM= blueprint/core/migrate.sh -d "$FRESH" >/dev/null
dump() { pg_dump --schema-only --no-owner --no-privileges -d "$1" | grep -v -e '^\\restrict' -e '^\\unrestrict'; }
if ! diff <(dump "$DB") <(dump "$FRESH") > "$TMP/schema.diff"; then
  echo "the upgraded schema differs from a fresh build:" >&2; head -50 "$TMP/schema.diff" >&2; exit 1
fi
echo "upgraded schema matches a fresh build"
# Step 4 costs about 20 minutes. When nothing that builds the core changed since base-ref (same migrations,
# migrate.sh, seed and policy loader; tests excluded), a database built by the released core and upgraded by this
# branch IS a fresh build of this branch, which the core and check jobs already test (blueprint/core/tests,
# blueprint/finance/tests). Then only blueprint/psa/tests, which no other job runs, are left here (CI-005).
# UPGRADE_TESTS narrows the list (blueprint-schemas.yml runs core and the rest as parallel jobs).
tests="${UPGRADE_TESTS:-blueprint/core/tests blueprint/finance/tests blueprint/psa/tests}"
if diff -rq -x tests -x __pycache__ "$OLD" blueprint/core >/dev/null; then
  tests=$(tr ' ' '\n' <<<"$tests" | grep -x 'blueprint/psa/tests' || true)
  echo "core build unchanged since $BASE: upgraded = fresh, so of these tests only the PSA ones run here (core and finance run in their own jobs): ${tests:-none}"
fi
if [ "${UPGRADE_SKIP_TESTS:-}" != 1 ] && [ -n "$tests" ]; then
  # shellcheck disable=SC2086
  CORE_UPGRADE_FROM="$OLD" CORE_UPGRADE_INTO="$PWD/blueprint/core" python3 -m pytest -q -p no:cacheprovider $tests
fi
