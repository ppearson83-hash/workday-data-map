#!/usr/bin/env bash
# AI-028: prove that this branch's core migrations upgrade a database that already has data.
#   blueprint/core/upgrade_check.sh [base-ref]        default base: origin/main (the released core)
# 1. Builds the core as it is at base-ref (its migrations and its seed) in a fresh database.
# 2. Prints the row count of every core table, applies this branch's migrations, and prints them again.
#    Any table that lost or gained rows fails the check, as does a base migration edited since (migrate.sh's checksum).
#    The one exception: a NEW migration may add rows to a table it names in blueprint/core/upgrade_growth.csv
#    (a backfill or registration, with its reason). Losing rows always fails.
#    Policy tables may change without failing (tagged 'policy'): migrate.sh reloads them from repo files on every run (blueprint/core/policy:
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
grow=""
for m in $new_migs; do
  grow="$grow $(awk -F, -v m="$m" 'NR > 1 && $1 == m {print $2}' blueprint/core/upgrade_growth.csv 2>/dev/null | tr '\n' ' ')"
done
# Tables written only by the policy loaders in blueprint/core/policy/*.sql (core_load_autonomy_policy,
# core_load_catalog_classes); tests/test_upgrade_policy_tables.py keeps this list in step with those loaders.
POLICY_TABLES="autonomy_agent_ceiling autonomy_command autonomy_rule catalog_column_class"
join -a1 -a2 -e0 -o 0,1.2,2.2 "$TMP/before" "$TMP/after" | awk -v grow="$grow" -v policy="$POLICY_TABLES" '
  BEGIN { n = split(grow, g, " "); for (i = 1; i <= n; i++) ok[g[i]] = 1
          n = split(policy, p, " "); for (i = 1; i <= n; i++) pol[p[i]] = 1 }
  { tag = ""
    if ($2 != $3 && ($1 in pol)) tag = "   policy (reloaded from repo files)"
    else if ($2 != $3 && $2 != 0) tag = ($3 > $2 && ($1 in ok)) ? "   grew (upgrade_growth.csv)" : "   CHANGED"
    print $0 tag }' | tee "$TMP/table"
if grep -q CHANGED "$TMP/table"; then echo "upgrade changed rows in existing tables" >&2; exit 1; fi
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
if [ "${UPGRADE_SKIP_TESTS:-}" != 1 ]; then
  CORE_UPGRADE_FROM="$OLD" CORE_UPGRADE_INTO="$PWD/blueprint/core" python3 -m pytest -q -p no:cacheprovider blueprint/core/tests blueprint/finance/tests blueprint/psa/tests
fi
