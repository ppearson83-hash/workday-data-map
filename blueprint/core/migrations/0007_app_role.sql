-- HR-001 shared core, migration 0007: the application role.
-- Applications and agents connect as the signed-in person (SEC-001) through a login role that is granted core_app;
-- on Supabase run `grant core_app to authenticated;`. Row-level security policies come with SEC-005.

do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'core_app') then
    create role core_app nologin;
  end if;
end $$;

grant select on ref_code, currency, company, external_ref, org_closure, event_log_status, worker_current to core_app;
grant select, insert, update, delete on person, person_contact, person_identity, person_sensitive, person_relationship,
  org_unit, job_profile, position, employment,
  bp_definition, bp_instance, bp_task, outbox to core_app;
-- History is closed, never deleted: a correction ends recorded_during on the old version and inserts a new one.
grant select, insert, update on assignment, org_assignment to core_app;
grant insert, select on event_log to core_app;              -- append-only: no update, delete or truncate
revoke update, delete, truncate on event_log from public;
grant usage on sequence event_log_id_seq, outbox_id_seq, assignment_id_seq, org_assignment_id_seq to core_app;
grant execute on function assignment_as_of(uuid, date, timestamptz), worker_as_of(date, timestamptz) to core_app;
