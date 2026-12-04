#!/usr/bin/env bash
# AI-028: prove the core upgrade on Supabase's own Postgres image, as Supabase's postgres role (not a superuser).
#   blueprint/core/supabase/check.sh [base-ref]      default base: origin/main; database: PGDATABASE or postgres
# CI runs it in the `supabase` job of blueprint-schemas.yml against the supabase/postgres image.
# 1. Builds the released core (base-ref's migrations, seed and setup.sql) in Supabase's database.
# 2. Applies this branch's migrations and setup.sql; an existing table that gains or loses rows fails, unless a new
#    migration declares the growth in blueprint/core/upgrade_growth.csv; policy tables reloaded from repo files are
#    exempt (blueprint/core/upgrade_compare.sh, shared with upgrade_check.sh).
# 3. Checks what Supabase's API roles can reach: anon nothing in public, authenticated only through core_app,
#    service_role not the production gate (SEC-014).
# 4. Signs in as a seeded person through request.jwt.claims (as PostgREST does): they read their own employment and
#    not everyone's;
#    anon reading person is refused.
set -euo pipefail
cd "$(dirname "$0")/../../.."
BASE="${1:-origin/main}"
DB="${PGDATABASE:-postgres}"
PSQL=(psql -X -q -v ON_ERROR_STOP=1 -d "$DB")
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
for i in $(seq 1 60); do
  [ "$("${PSQL[@]}" -A -t -c "select count(*) from pg_roles where rolname in ('anon', 'authenticated')" 2>/dev/null)" = 2 ] && break
  sleep 2
done
"${PSQL[@]}" -A -t -c "select format('connected as %s (superuser %s, bypassrls %s) to %s, %s', rolname, rolsuper, rolbypassrls,
  current_database(), version()) from pg_roles where rolname = session_user"
git archive "$BASE" blueprint/core | tar -x -C "$TMP"
OLD="$TMP/blueprint/core"
new_migs=$(comm -13 <(ls "$OLD/migrations" | sort) <(ls blueprint/core/migrations | sort) | tr '\n' ' ')
echo "base $BASE: $(ls "$OLD/migrations" | wc -l) migrations; new here: ${new_migs:-none}"
"$OLD/migrate.sh" -d "$DB" | tail -1
"$OLD/seed.sh" -d "$DB" | tail -1
"${PSQL[@]}" -f "$OLD/supabase/setup.sql" 2>&1 | grep -v 'no privileges could be revoked' || true
counts() {
  "${PSQL[@]}" -A -t -F' ' -c "select format('select %L, count(*) from public.%I;', c.relname, c.relname) from pg_class c
    join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'public' and c.relkind = 'r'
    and c.relname <> 'core_schema_migration' order by 1" | "${PSQL[@]}" -A -t -F' ' | sort
}
counts > "$TMP/before"
blueprint/core/migrate.sh -d "$DB"
"${PSQL[@]}" -f blueprint/core/supabase/setup.sql 2>&1 | grep -v 'no privileges could be revoked' || true
counts > "$TMP/after"
# The same comparison as upgrade_check.sh (growth declared in upgrade_growth.csv, policy tables reloaded from repo
# files), from the one shared script; only tagged lines are shown.
status=0
blueprint/core/upgrade_compare.sh "$TMP/before" "$TMP/after" "$new_migs" > "$TMP/table" || status=$?
grep -E '   (CHANGED|grew|policy)' "$TMP/table" || true
if [ "$status" = 1 ]; then echo "upgrade changed rows in existing tables" >&2; exit 1; fi
if [ "$status" != 0 ]; then echo "upgrade_compare.sh failed ($status)" >&2; exit "$status"; fi
echo "upgrade kept every existing row, declared growth and reloaded policy tables aside ($(wc -l < "$TMP/after") tables)"

# What Supabase's API roles reach. anon: nothing. authenticated: only by being a member of core_app.
"${PSQL[@]}" -A -t -c "select c.relname || ' (' || c.relkind::text || ')' from pg_class c join pg_namespace n on n.oid = c.relnamespace
  where n.nspname = 'public' and c.relkind in ('r', 'v', 'm', 'S', 'p')
    and (has_table_privilege('anon', c.oid, 'select, insert, update, delete, truncate, references, trigger')
      or (c.relkind = 'S' and has_sequence_privilege('anon', c.oid, 'usage, select, update')))" > "$TMP/anon"
if [ -s "$TMP/anon" ]; then echo "anon can reach these core relations:" >&2; cat "$TMP/anon" >&2; exit 1; fi
"${PSQL[@]}" -A -t -c "select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
  cross join lateral aclexplode(coalesce(c.relacl, acldefault('r', c.relowner))) a
  where n.nspname = 'public' and c.relkind in ('r', 'v', 'm', 'S', 'p') and a.grantee = 'authenticated'::regrole" > "$TMP/auth"
if [ -s "$TMP/auth" ]; then echo "authenticated holds direct grants (it must go through core_app):" >&2; cat "$TMP/auth" >&2; exit 1; fi
[ "$("${PSQL[@]}" -A -t -c "select pg_has_role('authenticated', 'core_app', 'member')")" = t ] \
  || { echo "authenticated is not a member of core_app: run blueprint/core/supabase/setup.sql" >&2; exit 1; }
echo "anon reaches no core relation; authenticated reaches them only through core_app"

# SEC-049: no API role can create temporary objects (pg_temp shadowing); setup.sql revokes TEMPORARY from PUBLIC.
temp="$("${PSQL[@]}" -A -t -c "select string_agg(r, ', ') from unnest(array['anon', 'authenticated', 'core_app']) r
  where has_database_privilege(r, current_database(), 'TEMPORARY')")"
[ -z "$temp" ] || { echo "these roles can create temporary objects: $temp (run blueprint/core/supabase/setup.sql)" >&2; exit 1; }
echo "anon, authenticated and core_app cannot create temporary objects"

# SEC-014: service_role (BYPASSRLS) cannot write the production gate; setup.sql revokes it.
gate="$("${PSQL[@]}" -A -t -c "select string_agg(t, ', ') from unnest(array['environment_gate', 'gate_evidence']) t
  where exists (select 1 from pg_roles where rolname = 'service_role')
    and has_table_privilege('service_role', t, 'select, insert, update, delete, truncate')")"
[ -z "$gate" ] || { echo "service_role can reach the production gate: $gate (run blueprint/core/supabase/setup.sql)" >&2; exit 1; }
echo "service_role cannot reach the production gate tables"

# A signed-in person, the way PostgREST does it: role authenticated, the token's claims in request.jwt.claims.
SUB="$("${PSQL[@]}" -A -t -c "update person set auth_user_id = gen_random_uuid()
  where id = (select id from person where auth_user_id is null order by id limit 1) returning auth_user_id")"
SUB="$(printf '%s' "$SUB" | head -1)"
# employment is a 'personal' class table: a person sees their own row and, without a manager or HR role, no one else's.
seen="$("${PSQL[@]}" -A -t -c "begin; set local role authenticated;
  select set_config('request.jwt.claims', json_build_object('sub', '$SUB', 'role', 'authenticated')::text, true);
  select count(*) filter (where e.person_id = p.id) || ' ' || count(*) from employment e
    left join person p on p.auth_user_id = '$SUB'; commit;" | tail -1)"
total="$("${PSQL[@]}" -A -t -c "select count(*) from employment")"
read -r own visible <<< "$seen"
[ "$own" -ge 1 ] || { echo "a signed-in person cannot read their own employment (saw: $seen)" >&2; exit 1; }
[ "$visible" -lt "$total" ] || { echo "a signed-in person reads every employment row ($visible of $total)" >&2; exit 1; }
echo "a signed-in person reads their own employment and $visible of $total employment rows"
if "${PSQL[@]}" -c "begin; set local role anon; select count(*) from person; commit;" >/dev/null 2>&1; then
  echo "anon can read person" >&2; exit 1
fi
echo "anon is refused on person"
echo "Supabase upgrade check passed"
