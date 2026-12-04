-- Platform: an auditor login is its own kind of writer, not the owner.
--
-- core_writer_kind (0013, 0028) ends in `else 'owner'`: a login that is not in a session, not a service account, not
-- the owner, not core_app and not core_loader counts as the owner. A login that is a member of core_auditor (SEC-007,
-- 0046) fell through to that branch, so any check of the form `core_writer_kind() = 'owner'` (the owner's bypasses in
-- segregation of duties, the HR loader and the finance module) would have let an auditor through, if the auditor
-- could ever reach it. Today the auditor's grants are read-only and every read it is given admits it by membership
-- (FIN-016's fin_require_finance_role, read_review, read_queries), so nothing relied on the fall-through; this closes
-- it before something does.
--
-- Now a core_auditor member that is none of the kinds above is 'auditor'. Owner checks refuse it, app checks refuse
-- it, and the event_log and recorded_during stamps treat it like any non-app, non-loader writer (it has no write
-- grants, so it never reaches them). A login that is both core_app and core_auditor stays 'app'.
create or replace function core_writer_kind() returns text language sql stable security definer as $$
  select case
    when core_in_session() then 'app'
    when core_service_account() is not null then 'service'
    when (select rolsuper or rolbypassrls from pg_roles where rolname = session_user) then 'owner'
    when pg_has_role(session_user, (select relowner from pg_class where oid = 'event_log'::regclass), 'usage') then 'owner'
    when pg_has_role(session_user, 'core_app', 'member') then 'app'
    when pg_has_role(session_user, 'core_loader', 'member') then 'loader'
    when pg_has_role(session_user, 'core_auditor', 'member') then 'auditor'
    else 'owner' end
$$;
comment on function core_writer_kind() is
  'Who is writing: app, service, owner, loader or auditor (core 0055: a core_auditor member is never the owner).';
-- create or replace drops the pinned search_path; pin it again (0013). Execute stays revoked from public.
do $$ begin
  execute format('alter function core_writer_kind() set search_path = %I, pg_temp', current_schema());
end $$;
