-- SEC-005 shared core, migration 0009: who may see and change what, by position and scope.
-- 0008 turned row-level security on with no policies. This migration adds the policies that let the right people
-- back in, and nothing else: anything not granted here stays denied.
--
-- Identity. The API layer (PostgREST, Supabase or the MCP server) verifies the person's token and sets
-- request.jwt.claims (or request.jwt.claim.sub) for the transaction; core_person_id() maps its sub to
-- person.auth_user_id. An agent acting for the person (SEC-001) is the same person, with app.via_agent naming the
-- agent. A database login that end users can reach must never be granted core_app directly: whoever can set
-- request.jwt.claims could claim to be anyone.
--
-- Rights. A role grants read or write on sensitivity classes; a role assignment gives a role to a position with a
-- scope (self, org, org_subtree, all; segment is reserved and grants nothing yet). Whoever holds the position today
-- holds its roles, so moving a person out of a position moves the access with no role edit. Two implicit roles
-- apply to every signed-in person: employee_self (scope self) and all_staff (scope all, directory only).
--
-- Classes. Each column class lives in its own table (design 3.2), so a table-level policy is the field-class
-- projection: person = internal (directory), person_contact = contact, person_identity = gov_id,
-- person_sensitive = special_category, employment and its history = employment. compensation and bank are
-- registered for the HR area tables (HR-002); no core table holds them.

create table sensitivity_class (
  code text primary key,
  description text not null);
insert into sensitivity_class values
  ('internal', 'Directory: name, work email, job, org'),
  ('contact', 'Home address, personal email, phone, emergency contacts and dependents'),
  ('employment', 'Employment, assignment and org membership history'),
  ('gov_id', 'Government identifiers'),
  ('special_category', 'GDPR special category: date of birth, gender, ethnicity, disability'),
  ('compensation', 'Pay, grade, bonus (HR area tables)'),
  ('bank', 'Bank accounts (HR area tables)');

create table sensitivity_register (             -- which table holds which class, keyed by the person column
  table_name text primary key,
  class text not null references sensitivity_class,
  person_column text not null);
insert into sensitivity_register values
  ('person', 'internal', 'id'),
  ('person_contact', 'contact', 'person_id'),
  ('person_relationship', 'contact', 'person_id'),
  ('person_identity', 'gov_id', 'person_id'),
  ('person_sensitive', 'special_category', 'person_id'),
  ('employment', 'employment', 'person_id'),
  ('assignment', 'employment', 'employment_id'),
  ('org_assignment', 'employment', 'employment_id');

create table role_definition (
  code text primary key,
  area text not null check (area in ('core', 'hr', 'psa', 'finance')),
  implicit_scope text check (implicit_scope in ('self', 'all')),   -- set: every signed-in person holds it
  description text not null);
create table role_class_grant (
  role_code text not null references role_definition,
  class text not null references sensitivity_class,
  access text not null check (access in ('read', 'write')),         -- write implies read
  primary key (role_code, class));
create table role_assignment (
  id uuid primary key default gen_random_uuid(),
  position_id uuid not null references position,
  role_code text not null references role_definition,
  scope text not null check (scope in ('self', 'org', 'org_subtree', 'all', 'segment')),
  org_unit_id uuid references org_unit,          -- null with org scopes: the position's own supervisory org
  segment jsonb,                                 -- reserved for scope 'segment'
  valid_during daterange not null default daterange(current_date, null),
  unique (position_id, role_code, scope, org_unit_id));
comment on table role_assignment is 'Roles held by a position (owner: security). The person in the position holds them. SEC-005.';

insert into role_definition values
  ('employee_self', 'hr', 'self', 'Every worker, on their own record'),
  ('all_staff', 'core', 'all', 'Every signed-in person: the directory'),
  ('manager', 'hr', null, 'Line manager over a supervisory org and below'),
  ('hr_partner', 'hr', null, 'HR business partner: everything except bank and special category'),
  ('hr_admin', 'hr', null, 'HR administrator: everything'),
  ('payroll_admin', 'hr', null, 'Payroll: employment, government ids, pay and bank'),
  ('project_manager', 'psa', null, 'Runs projects: directory and staffing only, never pay, bank, ids or health'),
  ('security_admin', 'core', null, 'Assigns roles; no HR data');
insert into role_class_grant values
  ('employee_self', 'internal', 'read'), ('employee_self', 'contact', 'write'), ('employee_self', 'employment', 'read'),
  ('employee_self', 'gov_id', 'read'), ('employee_self', 'special_category', 'write'),
  ('employee_self', 'compensation', 'read'), ('employee_self', 'bank', 'write'),
  ('all_staff', 'internal', 'read'),
  ('manager', 'internal', 'read'), ('manager', 'contact', 'read'), ('manager', 'employment', 'read'),
  ('manager', 'compensation', 'read'),
  ('hr_partner', 'internal', 'write'), ('hr_partner', 'contact', 'write'), ('hr_partner', 'employment', 'write'),
  ('hr_partner', 'gov_id', 'write'), ('hr_partner', 'compensation', 'write'),
  ('hr_admin', 'internal', 'write'), ('hr_admin', 'contact', 'write'), ('hr_admin', 'employment', 'write'),
  ('hr_admin', 'gov_id', 'write'), ('hr_admin', 'special_category', 'write'), ('hr_admin', 'compensation', 'write'),
  ('hr_admin', 'bank', 'write'),
  ('payroll_admin', 'employment', 'read'), ('payroll_admin', 'gov_id', 'read'), ('payroll_admin', 'compensation', 'write'),
  ('payroll_admin', 'bank', 'write'),
  ('project_manager', 'internal', 'read');

-- ---------------------------------------------------------------------------------------------------------------
-- Who is asking.
create function core_auth_uid() returns uuid language sql stable as $$
  select nullif(coalesce(nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub',
                         nullif(current_setting('request.jwt.claim.sub', true), '')), '')::uuid
$$;
create function core_person_id() returns uuid language sql stable security definer as $$
  select id from person where auth_user_id = core_auth_uid() and core_auth_uid() is not null
$$;

-- Every role the signed-in person holds today, with the org it reaches (null = everyone or self).
create function core_my_roles() returns table (role_code text, scope text, org_unit_id uuid, position_id uuid)
language sql stable security definer as $$
  with me as (select core_person_id() as pid),
  held as (                                       -- positions I hold today, through a current assignment
    select a.position_id, p.supervisory_org_id
    from me join employment e on e.person_id = me.pid and e.status in ('active', 'on_leave')
    join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
    join position p on p.id = a.position_id)
  select r.code, r.implicit_scope, null::uuid, null::uuid
  from role_definition r, me where r.implicit_scope is not null and me.pid is not null
  union all
  select ra.role_code, ra.scope,
         case when ra.scope in ('org', 'org_subtree') then coalesce(ra.org_unit_id, h.supervisory_org_id) end,
         ra.position_id
  from role_assignment ra join held h on h.position_id = ra.position_id
  where ra.valid_during @> current_date and ra.scope <> 'segment'
$$;
create function core_my_grants() returns table (role_code text, scope text, org_unit_id uuid, position_id uuid,
                                                class text, access text)
language sql stable security definer as $$
  select r.role_code, r.scope, r.org_unit_id, r.position_id, g.class, g.access
  from core_my_roles() r join role_class_grant g on g.role_code = r.role_code
$$;

-- Orgs a person belongs to today: their supervisory org and every org membership.
create function core_person_orgs(p_person uuid) returns setof uuid language sql stable security definer as $$
  select a.supervisory_org_id from employment e
    join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
   where e.person_id = p_person and a.supervisory_org_id is not null
  union
  select oa.org_unit_id from employment e
    join org_assignment oa on oa.employment_id = e.id and oa.valid_during @> current_date and upper_inf(oa.recorded_during)
   where e.person_id = p_person
$$;

-- The grants that let the signed-in person reach p_person's data of class p_class (empty = no access).
create function core_access_chain(p_person uuid, p_class text, p_write boolean default false)
returns table (role_code text, scope text, org_unit_id uuid, position_id uuid, access text)
language sql stable security definer as $$
  select g.role_code, g.scope, g.org_unit_id, g.position_id, g.access
  from core_my_grants() g
  where g.class = p_class and (not p_write or g.access = 'write')
    and case g.scope
          when 'all' then true
          when 'self' then p_person = core_person_id()
          when 'org' then g.org_unit_id in (select core_person_orgs(p_person))
          when 'org_subtree' then exists (select 1 from org_closure c
                                          where c.ancestor_id = g.org_unit_id
                                            and c.descendant_id in (select core_person_orgs(p_person)))
          else false end
$$;
create function core_can(p_person uuid, p_class text, p_write boolean default false) returns boolean
language sql stable security definer as $$
  select p_person is not null and exists (select 1 from core_access_chain(p_person, p_class, p_write))
$$;
create function core_can_employment(p_employment uuid, p_class text, p_write boolean default false) returns boolean
language sql stable security definer as $$
  select core_can((select person_id from employment where id = p_employment), p_class, p_write)
$$;
create function core_has_role(p_role text) returns boolean language sql stable security definer as $$
  select exists (select 1 from core_my_roles() where role_code = p_role)
$$;

-- explain_access: why the signed-in person can or cannot read a field of a person. field is 'table.column'.
create function explain_access(p_person uuid, p_field text) returns jsonb language plpgsql stable security definer as $$
declare
  t text := split_part(p_field, '.', 1);
  cls text;
  chain jsonb;
begin
  select class into cls from sensitivity_register where table_name = t;
  if cls is null then
    return jsonb_build_object('field', p_field, 'allowed', false, 'reason', 'no grant', 'detail', 'table not in sensitivity_register');
  end if;
  select jsonb_agg(jsonb_build_object('role', c.role_code, 'scope', c.scope, 'org_unit_id', c.org_unit_id,
                                      'position_id', c.position_id, 'access', c.access) order by c.role_code)
    into chain from core_access_chain(p_person, cls) c;
  if chain is null then
    return jsonb_build_object('field', p_field, 'class', cls, 'allowed', false, 'reason', 'no grant');
  end if;
  return jsonb_build_object('field', p_field, 'class', cls, 'allowed', true, 'grants', chain);
end $$;

-- Pin every security definer function to this schema, temp last (same rule as org_closure_rebuild).
do $$ declare f text; begin
  foreach f in array array['core_person_id()', 'core_my_roles()', 'core_my_grants()', 'core_person_orgs(uuid)',
                           'core_access_chain(uuid, text, boolean)', 'core_can(uuid, text, boolean)',
                           'core_can_employment(uuid, text, boolean)', 'core_has_role(text)', 'explain_access(uuid, text)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
-- Functions are executable by PUBLIC by default; only core_app gets these (granted at the end).
revoke execute on function core_auth_uid(), core_person_id(), core_my_roles(), core_my_grants(), core_person_orgs(uuid),
  core_access_chain(uuid, text, boolean), core_can(uuid, text, boolean), core_can_employment(uuid, text, boolean),
  core_has_role(text), explain_access(uuid, text) from public;

-- ---------------------------------------------------------------------------------------------------------------
-- Policies. Everything below is for core_app only; other roles stay denied.
alter table sensitivity_class enable row level security;
alter table sensitivity_register enable row level security;
alter table role_definition enable row level security;
alter table role_class_grant enable row level security;
alter table role_assignment enable row level security;
alter table role_assignment force row level security;
grant select on sensitivity_class, sensitivity_register, role_definition, role_class_grant to core_app;
grant select, insert, update, delete on role_assignment to core_app;
create policy sensitivity_class_read on sensitivity_class for select to core_app using (core_person_id() is not null);
create policy sensitivity_register_read on sensitivity_register for select to core_app using (core_person_id() is not null);
create policy role_definition_read on role_definition for select to core_app using (core_person_id() is not null);
create policy role_class_grant_read on role_class_grant for select to core_app using (core_person_id() is not null);
create policy role_assignment_admin on role_assignment for all to core_app
  using (core_has_role('security_admin')) with check (core_has_role('security_admin'));

-- Organisation structure and the job catalogue: readable by anyone signed in; written by HR admin.
do $$ declare t text; begin
  foreach t in array array['org_unit', 'org_closure', 'job_profile', 'position', 'bp_definition'] loop
    execute format('create policy %I on %I for select to core_app using (core_person_id() is not null)', t || '_read', t);
  end loop;
  foreach t in array array['org_unit', 'job_profile', 'position'] loop
    execute format('create policy %I on %I for insert to core_app with check (core_has_role(''hr_admin''))', t || '_insert', t);
    execute format('create policy %I on %I for update to core_app using (core_has_role(''hr_admin'')) with check (core_has_role(''hr_admin''))', t || '_update', t);
  end loop;
end $$;

-- Person data, one class per table.
create policy person_read on person for select to core_app using (core_can(id, 'internal'));
create policy person_insert on person for insert to core_app with check (core_has_role('hr_admin') or core_has_role('hr_partner'));
create policy person_update on person for update to core_app using (core_can(id, 'internal', true)) with check (core_can(id, 'internal', true));
do $$ declare t text; c text; begin
  for t, c in select * from (values ('person_contact', 'contact'), ('person_relationship', 'contact'),
                                    ('person_identity', 'gov_id'), ('person_sensitive', 'special_category')) v loop
    execute format('create policy %I on %I for select to core_app using (core_can(person_id, %L))', t || '_read', t, c);
    execute format('create policy %I on %I for insert to core_app with check (core_can(person_id, %L, true))', t || '_insert', t, c);
    execute format('create policy %I on %I for update to core_app using (core_can(person_id, %L, true)) with check (core_can(person_id, %L, true))', t || '_update', t, c, c);
  end loop;
end $$;
-- person_relationship and person_contact rows may be removed by whoever may write them (people move house);
-- person, person_identity and person_sensitive keep 0008's no-delete.
grant delete on person_contact, person_relationship to core_app;
create policy person_contact_delete on person_contact for delete to core_app using (core_can(person_id, 'contact', true));
create policy person_relationship_delete on person_relationship for delete to core_app using (core_can(person_id, 'contact', true));

-- Employment and its history.
create policy employment_read on employment for select to core_app using (core_can(person_id, 'employment'));
create policy employment_insert on employment for insert to core_app with check (core_can(person_id, 'employment', true));
create policy employment_update on employment for update to core_app using (core_can(person_id, 'employment', true)) with check (core_can(person_id, 'employment', true));
do $$ declare t text; begin
  foreach t in array array['assignment', 'org_assignment'] loop
    execute format('create policy %I on %I for select to core_app using (core_can_employment(employment_id, ''employment''))', t || '_read', t);
    execute format('create policy %I on %I for insert to core_app with check (core_can_employment(employment_id, ''employment'', true))', t || '_insert', t);
    execute format('create policy %I on %I for update to core_app using (core_can_employment(employment_id, ''employment'', true)) with check (core_can_employment(employment_id, ''employment'', true))', t || '_update', t);
  end loop;
end $$;

-- Events: you see what you did and what happened to people whose employment you may see; you append as yourself.
create policy event_log_read on event_log for select to core_app using (
  actor_person_id = core_person_id()
  or (subject_type = 'employment' and core_can_employment(subject_id, 'employment'))
  or (subject_type = 'person' and core_can(subject_id, 'employment')));
create policy event_log_append on event_log for insert to core_app with check (
  actor_person_id = core_person_id() and actor_service is null
  and via_agent is not distinct from nullif(current_setting('app.via_agent', true), ''));

-- Processes: the initiator and the assignee see their own; the assignee decides.
create function core_bp_involved(p_instance uuid) returns boolean language sql stable security definer as $$
  select exists (select 1 from bp_instance where id = p_instance and initiator_person_id = core_person_id())
      or exists (select 1 from bp_task where bp_instance_id = p_instance and assignee_person_id = core_person_id())
$$;
do $$ begin execute format('alter function core_bp_involved(uuid) set search_path = %I, pg_temp', current_schema()); end $$;
revoke execute on function core_bp_involved(uuid) from public;
grant execute on function core_bp_involved(uuid) to core_app;
create policy bp_instance_read on bp_instance for select to core_app using (core_bp_involved(id));
create policy bp_instance_start on bp_instance for insert to core_app with check (
  initiator_person_id = core_person_id() and via_agent is not distinct from nullif(current_setting('app.via_agent', true), ''));
create policy bp_task_read on bp_task for select to core_app using (core_bp_involved(bp_instance_id));
create policy bp_task_decide on bp_task for update to core_app
  using (assignee_person_id = core_person_id())
  with check (assignee_person_id = core_person_id() and decided_by is not distinct from core_person_id());

-- Outbox: written in the same transaction as the event; read only by the integration service (not core_app).
create policy outbox_write on outbox for insert to core_app with check (core_person_id() is not null);

-- Sequences back (0008 revoked them), now that inserts are policed.
grant usage on sequence event_log_id_seq, outbox_id_seq, assignment_id_seq, org_assignment_id_seq to core_app;
grant execute on function core_auth_uid(), core_person_id(), core_my_roles(), core_my_grants(), core_access_chain(uuid, text, boolean),
  core_can(uuid, text, boolean), core_can_employment(uuid, text, boolean), core_has_role(text), explain_access(uuid, text) to core_app;
