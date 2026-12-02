-- SEC-005: run once on Supabase after blueprint/core/migrate.sh, as the postgres role:
--   psql "$SUPABASE_DB_URL" -v ON_ERROR_STOP=1 -f blueprint/core/supabase/setup.sql
-- Supabase grants anon and authenticated every privilege on new tables, sequences and functions in public,
-- TRUNCATE included, and row-level security never applies to TRUNCATE. This takes all of that back, so the only
-- way in is core_app and its policies. Rerunning it is harmless.

revoke all on all tables in schema public from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;
revoke all on all functions in schema public from anon, authenticated;
alter default privileges in schema public revoke all on tables from anon, authenticated;
alter default privileges in schema public revoke all on sequences from anon, authenticated;
alter default privileges in schema public revoke all on functions from anon, authenticated;
alter default privileges for role postgres in schema public revoke all on tables from anon, authenticated;
alter default privileges for role postgres in schema public revoke all on sequences from anon, authenticated;
alter default privileges for role postgres in schema public revoke all on functions from anon, authenticated;

-- Signed-in users act as themselves through core_app; PostgREST sets request.jwt.claims from their token, and
-- core_person_id() maps its sub to person.auth_user_id. anon gets nothing.
grant core_app to authenticated;
