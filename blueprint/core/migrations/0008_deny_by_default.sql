-- SEC-027 shared core, migration 0008: deny by default until the SEC-005 policies exist.
-- Every table core_app can touch has row-level security on. Only the three pure reference tables get a policy
-- (read-only); every other table has none, so a login role granted core_app reads and writes no rows at all.
-- Tables that hold or point at a person also FORCE row-level security, so the table owner is held to it too:
-- run migrations and seed.sh as a role with BYPASSRLS (a superuser, or Supabase's postgres role).
-- org_unit and org_closure are enabled but not forced: org_closure_rebuild() is security definer and must still
-- read and rebuild the whole tree as the owner.

-- Pure reference data: readable, never writable, by the application role.
do $$ declare t text; begin
  foreach t in array array['ref_code', 'currency', 'company'] loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy %I on %I for select to core_app using (true)', t || '_read', t);
  end loop;
end $$;

-- No policies: nothing is visible or writable through core_app.
do $$ declare t text; begin
  foreach t in array array['org_unit', 'org_closure', 'job_profile', 'position', 'bp_definition'] loop
    execute format('alter table %I enable row level security', t);
  end loop;
  foreach t in array array['person', 'person_contact', 'person_identity', 'person_sensitive', 'person_relationship',
                           'employment', 'assignment', 'org_assignment', 'external_ref',
                           'bp_instance', 'bp_task', 'event_log', 'outbox'] loop
    execute format('alter table %I enable row level security', t);
    execute format('alter table %I force row level security', t);
  end loop;
end $$;

-- A person is never deleted: leavers end their employment, and erasure (when it comes) is its own audited process.
revoke delete on person, person_contact, person_identity, person_sensitive, person_relationship from core_app;

-- Sequences: nextval would show roughly how many rows a table holds. Inserts are refused anyway until SEC-005.
revoke usage on sequence event_log_id_seq, outbox_id_seq, assignment_id_seq, org_assignment_id_seq from core_app;
