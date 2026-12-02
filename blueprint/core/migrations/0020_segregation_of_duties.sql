-- SEC-009 shared core, migration 0020: segregation of duties as data.
--
-- * A duty is something a role lets its holder do (change bank details, run payroll, approve an invoice).
--   sod_role_duty says which roles carry which duties. A toxic pair is a sod_rule row naming two duties one holder
--   must not combine; the no_self_approval row says nobody approves a process they started. Rules are rows: adding a
--   pair is an insert, with no migration and no deployment.
-- * Assigning a role (role_assignment) that gives someone both duties of an active toxic pair is refused, unless a
--   logged override (sod_override) for that person and rule covers the whole assignment. An override always ends
--   (at most 90 days) and is approved by someone else, so the role assignment it allows must end by then too: when
--   the override expires the role has already dropped off.
-- * Agents and unattended jobs hold duties only through a named grant (sod_agent_duty, security/agent-identity.md),
--   checked the same way.
-- * Approving a bp_task for a process the approver started is refused, including through delegation: neither the
--   person deciding nor the person they act for (on_behalf_of_person_id) may be the initiator.
-- * v_sod_conflict is the standing report: every person or agent holding both duties of an active toxic pair today,
--   with the override that allows it, if any.
-- Known gap, left for the Security thread: moving a person into a position that already carries roles (assignment)
-- is not checked here; the report still lists the result.

create table sod_duty (
  code text primary key,
  description text not null);
comment on table sod_duty is 'Something a role lets its holder do, for segregation-of-duties rules (owner: security). SEC-009.';

create table sod_role_duty (
  role_code text not null references role_definition,
  duty_code text not null references sod_duty,
  primary key (role_code, duty_code));
comment on table sod_role_duty is 'The duties each role carries (owner: security). SEC-009.';

create table sod_rule (
  code text primary key,
  kind text not null check (kind in ('toxic_pair', 'self_approval')),
  duty_a text references sod_duty,
  duty_b text references sod_duty,
  description text not null,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  check ((kind = 'toxic_pair') = (duty_a is not null and duty_b is not null)),
  check (duty_a <> duty_b));
comment on table sod_rule is 'Segregation-of-duties rules as rows: toxic duty pairs and the self-approval rule (owner: security). SEC-009.';

create table sod_override (
  id uuid primary key default gen_random_uuid(),
  rule_code text not null references sod_rule,
  person_id uuid references person,
  agent text,
  reason text not null check (length(trim(reason)) > 0),
  approved_by_person_id uuid not null references person,
  valid_during daterange not null
    check (not lower_inf(valid_during) and not upper_inf(valid_during) and upper(valid_during) - lower(valid_during) <= 90),
  created_at timestamptz not null default now(),
  check ((person_id is null) <> (agent is null)),
  check (approved_by_person_id is distinct from person_id));
comment on table sod_override is 'A logged, time-limited exception to one rule for one person or agent, approved by someone else (owner: security). SEC-009.';

create table sod_agent_duty (
  agent text not null,
  owner_person_id uuid not null references person,
  duty_code text not null references sod_duty,
  valid_during daterange not null default daterange(current_date, null),
  primary key (agent, duty_code));
comment on table sod_agent_duty is 'The narrow grant of a named agent or unattended job, as duties, with the person accountable for it (owner: security). SEC-009.';

insert into sod_duty values
  ('change_bank_details', 'Change a worker''s or supplier''s bank details'),
  ('run_payroll', 'Run or complete a pay run'),
  ('create_rate_card', 'Create or change a customer rate card'),
  ('approve_invoice', 'Approve a customer invoice'),
  ('assign_roles', 'Assign security roles'),
  ('hold_hr_data', 'Read or change HR records');

insert into role_definition (code, area, description) values
  ('billing_admin', 'psa', 'Sets up customer contracts and rate cards (SEC-009)'),
  ('invoice_approver', 'finance', 'Approves customer invoices (SEC-009)')
on conflict do nothing;

-- payroll_admin also holds bank write (0009); it carries run_payroll here only, so assigning it alone is not
-- blocked. Whether payroll should keep bank write is for the Security thread (security/sod/README.md).
insert into sod_role_duty values
  ('hr_admin', 'change_bank_details'), ('hr_admin', 'hold_hr_data'),
  ('hr_partner', 'hold_hr_data'),
  ('payroll_admin', 'run_payroll'), ('payroll_admin', 'hold_hr_data'),
  ('billing_admin', 'create_rate_card'),
  ('invoice_approver', 'approve_invoice'),
  ('security_admin', 'assign_roles');

insert into sod_rule (code, kind, duty_a, duty_b, description) values
  ('no_self_approval', 'self_approval', null, null, 'Nobody approves a process they started, directly or as a delegate'),
  ('bank_and_payroll', 'toxic_pair', 'change_bank_details', 'run_payroll', 'Change bank details and run payroll'),
  ('rate_card_and_invoice', 'toxic_pair', 'create_rate_card', 'approve_invoice', 'Create a rate card and approve the invoice it prices'),
  ('roles_and_hr_data', 'toxic_pair', 'assign_roles', 'hold_hr_data', 'Assign roles and hold HR data');

-- People holding a position at some time in p_during.
create function sod_position_holders(p_position uuid, p_during daterange) returns setof uuid
language sql stable security definer as $$
  select distinct e.person_id from assignment a join employment e on e.id = a.employment_id
   where a.position_id = p_position and a.valid_during && p_during and upper_inf(a.recorded_during)
     and e.status in ('active', 'on_leave')
$$;

-- The duties a person holds at some time in p_during through their roles, leaving out one role assignment.
create function sod_person_duties(p_person uuid, p_during daterange, p_skip uuid default null)
returns table (duty_code text, role_code text) language sql stable security definer as $$
  select d.duty_code, ra.role_code
    from employment e
    join assignment a on a.employment_id = e.id and a.valid_during && p_during and upper_inf(a.recorded_during)
    join role_assignment ra on ra.position_id = a.position_id and ra.valid_during && p_during
                           and ra.valid_during && a.valid_during and ra.id is distinct from p_skip
    join sod_role_duty d on d.role_code = ra.role_code
   where e.person_id = p_person and e.status in ('active', 'on_leave')
  union
  select d.duty_code, r.code from role_definition r join sod_role_duty d on d.role_code = r.code
   where r.implicit_scope is not null
$$;

create function sod_check_role_assignment() returns trigger language plpgsql security definer as $$
declare
  holder uuid; r record; mine text[]; theirs text[];
begin
  select coalesce(array_agg(duty_code), '{}') into mine from sod_role_duty where role_code = new.role_code;
  if mine = '{}' then
    return null;
  end if;
  for holder in select sod_position_holders(new.position_id, new.valid_during) loop
    select coalesce(array_agg(duty_code), '{}') into theirs from sod_person_duties(holder, new.valid_during, new.id);
    for r in select * from sod_rule where active and kind = 'toxic_pair' loop
      if ((r.duty_a = any (mine) and (r.duty_b = any (mine) or r.duty_b = any (theirs)))
          or (r.duty_b = any (mine) and r.duty_a = any (theirs)))
         and not exists (select 1 from sod_override o where o.rule_code = r.code and o.person_id = holder
                                                         and o.valid_during @> new.valid_during) then
        raise exception 'segregation of duties: role % would give person % both % and % (rule %); it needs a logged override that covers the whole assignment',
          new.role_code, holder, r.duty_a, r.duty_b, r.code using errcode = 'check_violation';
      end if;
    end loop;
  end loop;
  return null;
end $$;
create trigger role_assignment_sod after insert or update on role_assignment
  for each row execute function sod_check_role_assignment();

create function sod_check_agent_duty() returns trigger language plpgsql security definer as $$
declare r record; theirs text[];
begin
  select coalesce(array_agg(duty_code), '{}') into theirs from sod_agent_duty
   where agent = new.agent and valid_during && new.valid_during;
  for r in select * from sod_rule where active and kind = 'toxic_pair' loop
    if r.duty_a = any (theirs) and r.duty_b = any (theirs)
       and not exists (select 1 from sod_override o where o.rule_code = r.code and o.agent = new.agent
                                                       and o.valid_during @> new.valid_during) then
      raise exception 'segregation of duties: agent % would hold both % and % (rule %); it needs a logged override',
        new.agent, r.duty_a, r.duty_b, r.code using errcode = 'check_violation';
    end if;
  end loop;
  return null;
end $$;
create trigger sod_agent_duty_check after insert or update on sod_agent_duty
  for each row execute function sod_check_agent_duty();

-- Runs after core_bp_task_stamp, so decided_by is the session's person.
create function sod_check_self_approval() returns trigger language plpgsql security definer as $$
declare initiator uuid;
begin
  if new.status <> 'approved' or new.step_type <> 'approval'
     or (tg_op = 'UPDATE' and old.status = new.status and old.decided_by is not distinct from new.decided_by) then
    return null;
  end if;
  if not exists (select 1 from sod_rule where code = 'no_self_approval' and active) then
    return null;
  end if;
  select initiator_person_id into initiator from bp_instance where id = new.bp_instance_id;
  if initiator is not null and initiator in (new.decided_by, new.on_behalf_of_person_id)
     and not exists (select 1 from sod_override o where o.rule_code = 'no_self_approval' and o.person_id = initiator
                                                     and o.valid_during @> current_date) then
    raise exception 'segregation of duties: person % started this process and cannot approve it, directly or as a delegate (rule no_self_approval)',
      initiator using errcode = 'check_violation';
  end if;
  return null;
end $$;
create trigger bp_task_sod after insert or update on bp_task
  for each row execute function sod_check_self_approval();

-- The standing conflict report: who holds both duties of an active toxic pair today.
create view v_sod_conflict with (security_invoker = true) as
  with person_duty as (
    select e.person_id, d.duty_code, ra.role_code
      from employment e
      join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
      join role_assignment ra on ra.position_id = a.position_id and ra.valid_during @> current_date
      join sod_role_duty d on d.role_code = ra.role_code
     where e.status in ('active', 'on_leave')),
  holder as (
    select 'person'::text as holder_kind, p.person_id::text as holder, p.person_id, null::text as agent,
           null::uuid as owner_person_id, p.duty_code, p.role_code as via from person_duty p
    union all
    select 'agent', g.agent, null, g.agent, g.owner_person_id, g.duty_code, 'agent grant: ' || g.duty_code
      from sod_agent_duty g where g.valid_during @> current_date)
  select ha.holder_kind, ha.holder, ha.person_id, ha.agent, ha.owner_person_id, r.code as rule_code, r.duty_a, r.duty_b,
         string_agg(distinct ha.via, ', ') || ' + ' || string_agg(distinct hb.via, ', ') as via,
         (select max(upper(o.valid_during)) from sod_override o
           where o.rule_code = r.code and o.valid_during @> current_date
             and (o.person_id = ha.person_id or o.agent = ha.agent)) as override_until
    from sod_rule r
    join holder ha on ha.duty_code = r.duty_a
    join holder hb on hb.duty_code = r.duty_b and hb.holder_kind = ha.holder_kind and hb.holder = ha.holder
   where r.active and r.kind = 'toxic_pair'
   group by ha.holder_kind, ha.holder, ha.person_id, ha.agent, ha.owner_person_id, r.code, r.duty_a, r.duty_b;
comment on view v_sod_conflict is 'SEC-009: every person or agent holding both duties of an active toxic pair today, how, and the override that allows it (null: none). Expired overrides and the roles they allowed drop off by date.';

-- Row-level security: deny by default; the security admin manages the rules and reads the report.
do $$ declare t text; begin
  foreach t in array array['sod_duty', 'sod_role_duty', 'sod_rule', 'sod_override', 'sod_agent_duty'] loop
    execute format('alter table %I enable row level security', t);
    execute format('grant select, insert, update, delete on %I to core_app', t);
    execute format('create policy %I on %I for all to core_app using (core_has_role(''security_admin'')) with check (core_has_role(''security_admin''))', t || '_admin', t);
  end loop;
end $$;
alter table sod_override force row level security;
alter table sod_agent_duty force row level security;
grant select on v_sod_conflict to core_app;
-- Pin the security definer functions, temp last.
do $$ declare f text; begin
  foreach f in array array['sod_position_holders(uuid, daterange)', 'sod_person_duties(uuid, daterange, uuid)',
                           'sod_check_role_assignment()', 'sod_check_agent_duty()', 'sod_check_self_approval()'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
revoke execute on function sod_position_holders(uuid, daterange), sod_person_duties(uuid, daterange, uuid) from public;
