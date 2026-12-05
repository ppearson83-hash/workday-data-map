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

-- SEC-049: no API role may create temporary objects. A temporary table, view or function lives in pg_temp, which
-- PostgreSQL searches first unless a function's search_path names it last; the core pins pg_temp last in every
-- security definer function (0003, 0009, 0043), and this removes the ability to plant anything there at all.
-- Postgres grants TEMPORARY on every database to PUBLIC by default, so it is revoked from PUBLIC and, in case a
-- platform grants it directly, from each API role. The postgres role (the owner) keeps it for migrations.
do $$ begin
  execute format('revoke temporary on database %I from public, anon, authenticated, core_app', current_database());
end $$;

-- SEC-014: only the owner writes the production gate (environment_gate, gate_evidence). Supabase's service_role holds
-- BYPASSRLS and Supabase's default grants on every new table, sequence and function in public, so the gate's are
-- taken back from it here: a service key held by PostgREST or a job cannot record evidence or change the tier.
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'service_role') and to_regclass('environment_gate') is not null then
    revoke all on environment_gate, gate_evidence from service_role;
    revoke all on sequence gate_evidence_id_seq from service_role;
    revoke all on function core_gate_checks(), core_gate_checks_for(environment_gate), core_environment_gate_guard(),
      core_gate_evidence_append_only(), core_gate_evidence_stamp() from service_role;
  end if;
end $$;
