-- SEC-009 shared core, migration 0021: segregation of duties as data.
--
-- * A duty is something a role lets its holder do (change bank details, run payroll, approve an invoice).
--   sod_role_duty says which roles carry which duties. A toxic pair is a sod_rule row naming two duties one holder
--   must not combine; the no_self_approval row says nobody approves a process they started. Rules are rows: adding a
--   pair is an insert, with no migration and no deployment.
-- * Giving someone both duties of an active toxic pair is refused, whether it happens by assigning a role to a
--   position (role_assignment) or by moving a person into a position that carries roles (assignment), unless a
--   logged override (sod_override) for that person and rule covers the whole time they would hold both. An override
--   always ends (at most 90 days) and is approved by the signed-in person, who may not be its beneficiary, so the
--   roles it allows must end by then too: when the override expires the roles have already dropped off. An override
--   cannot be deleted or shortened while the roles it covers would still be in conflict.
-- * Every change to the rule tables is written to sod_audit (append-only), with the signed-in person.
-- * Agents and unattended jobs hold duties only through a named grant (sod_agent_duty, security/agent-identity.md),
--   checked the same way.
-- * Approving a bp_task for a process the approver started is refused, including through delegation: neither the
--   person deciding nor the person they act for (on_behalf_of_person_id) may be the initiator.
-- * v_sod_conflict is the standing report: every person or agent holding both duties of an active toxic pair today,
--   with the override that allows it, if any. It reads through a security definer function that returns rows only
--   to a security_admin session (or the owner), because the people and positions it joins are row-level secured.
-- * Checks for one person are serialised with a transaction advisory lock, so two concurrent role grants cannot
--   both pass.
-- * payroll_admin keeps reading bank details but no longer changes them (bank write moves to read), so payroll and
--   bank changes sit with different people, as the bank_and_payroll rule requires.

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

-- Payroll reads bank details to pay people but does not change them (SEC-009): bank write stays with HR admin and
-- the employee.
update role_class_grant set access = 'read' where role_code = 'payroll_admin' and class = 'bank';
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

-- Append-only audit of the rule tables.
create table sod_audit (
  id bigint generated always as identity primary key,
  table_name text not null,
  op text not null,
  old_row jsonb,
  new_row jsonb,
  actor_person_id uuid,
  via_agent text,
  db_user text not null default session_user,
  at timestamptz not null default now());
comment on table sod_audit is 'Every insert, update and delete on the segregation-of-duties tables, with who made it (owner: security). Append-only. SEC-009.';

create function sod_audit_write() returns trigger language plpgsql security definer as $$
begin
  insert into sod_audit (table_name, op, old_row, new_row, actor_person_id, via_agent)
  values (tg_table_name, tg_op,
          case when tg_op <> 'INSERT' then to_jsonb(old) end, case when tg_op <> 'DELETE' then to_jsonb(new) end,
          core_person_id(), core_via_agent());
  return null;
end $$;
create function sod_audit_refuse() returns trigger language plpgsql as $$
begin
  raise exception 'sod_audit is append-only' using errcode = 'insufficient_privilege';
end $$;
create trigger sod_audit_append_only before update or delete on sod_audit
  for each row execute function sod_audit_refuse();
create trigger sod_audit_no_truncate before truncate on sod_audit
  for each statement execute function sod_audit_refuse();

-- People holding a position at some time in p_during.
create function sod_position_holders(p_position uuid, p_during daterange) returns setof uuid
language sql volatile security definer as $$
  select distinct e.person_id from assignment a join employment e on e.id = a.employment_id
   where a.position_id = p_position and a.valid_during && p_during and upper_inf(a.recorded_during)
     and e.status in ('active', 'on_leave')
$$;

-- Active toxic pairs a person holds at some time in p_during, through their roles, with the dates they hold both
-- and no override covering those dates. Volatile, so after the advisory lock it sees rows committed meanwhile.
create function sod_person_violations(p_person uuid, p_during daterange)
returns table (rule_code text, duty_a text, duty_b text, overlap daterange)
language sql volatile security definer as $$
  with held as (
    select d.duty_code, ra.valid_during * a.valid_during as during
      from employment e
      join assignment a on a.employment_id = e.id and upper_inf(a.recorded_during)
      join role_assignment ra on ra.position_id = a.position_id and ra.valid_during && a.valid_during
      join sod_role_duty d on d.role_code = ra.role_code
     where e.person_id = p_person and e.status in ('active', 'on_leave')
    union all
    select d.duty_code, daterange(null, null) from role_definition r join sod_role_duty d on d.role_code = r.code
     where r.implicit_scope is not null)
  select distinct r.code, r.duty_a, r.duty_b, x.during * y.during * p_during
    from sod_rule r
    join held x on x.duty_code = r.duty_a
    join held y on y.duty_code = r.duty_b and y.during && x.during
   where r.active and r.kind = 'toxic_pair' and (x.during * y.during) && p_during
     and not exists (select 1 from sod_override o where o.rule_code = r.code and o.person_id = p_person
                                                    and o.valid_during @> (x.during * y.during * p_during))
$$;

create function sod_assert_person(p_person uuid, p_during daterange, p_what text) returns void
language plpgsql volatile security definer as $$
declare v record;
begin
  perform pg_advisory_xact_lock(hashtext('sod:person:' || p_person));
  select * into v from sod_person_violations(p_person, p_during) limit 1;
  if found then
    raise exception 'segregation of duties: % would give person % both % and % from % (rule %); it needs a logged override that covers those dates',
      p_what, p_person, v.duty_a, v.duty_b, v.overlap, v.rule_code using errcode = 'check_violation';
  end if;
end $$;

-- A role given to a position: check everyone holding it in that time. A vacant position passes; the person who
-- moves in later is checked by the assignment trigger below.
create function sod_check_role_assignment() returns trigger language plpgsql security definer as $$
declare holder uuid;
begin
  perform pg_advisory_xact_lock(hashtext('sod:position:' || new.position_id));
  for holder in select sod_position_holders(new.position_id, new.valid_during) order by 1 loop
    perform sod_assert_person(holder, new.valid_during, 'role ' || new.role_code);
  end loop;
  return null;
end $$;
create trigger role_assignment_sod after insert or update on role_assignment
  for each row execute function sod_check_role_assignment();

-- A person moving into (or staying longer in) a position that carries roles.
create function sod_check_assignment() returns trigger language plpgsql security definer as $$
declare holder uuid;
begin
  if not upper_inf(new.recorded_during) then
    return null;
  end if;
  perform pg_advisory_xact_lock(hashtext('sod:position:' || new.position_id));
  select person_id into holder from employment where id = new.employment_id;
  if holder is not null then
    perform sod_assert_person(holder, new.valid_during, 'assignment to position ' || new.position_id);
  end if;
  return null;
end $$;
create trigger assignment_sod after insert or update on assignment
  for each row execute function sod_check_assignment();

-- A person becoming active again (pre-hire to active, a rehire) or an employment moving to another person: check
-- every position they hold from today.
create function sod_check_employment() returns trigger language plpgsql security definer as $$
begin
  if new.status in ('active', 'on_leave')
     and (old.status is distinct from new.status or old.person_id is distinct from new.person_id) then
    perform sod_assert_person(new.person_id, daterange(current_date, null), 'employment ' || new.id || ' becoming ' || new.status);
  end if;
  return null;
end $$;
create trigger employment_sod after update on employment
  for each row execute function sod_check_employment();

-- Rules and mappings can be added or switched on from the app (the report then lists existing holders at once),
-- but never weakened there: switching a rule off, changing its duties, or deleting a rule, duty or mapping is a
-- reviewed migration, so a security admin cannot drop a rule, give themselves a role and switch it back on.
create function sod_refuse_weakening() returns trigger language plpgsql security definer as $$
begin
  if core_writer_kind() <> 'app' then
    return coalesce(new, old);
  end if;
  if tg_op = 'DELETE' or tg_table_name <> 'sod_rule' then
    raise exception 'segregation of duties: % on % would weaken the rules; that is a reviewed migration, not an app change',
      lower(tg_op), tg_table_name using errcode = 'insufficient_privilege';
  end if;
  -- sod_rule update: switching on and rewording are fine; anything else weakens or swaps the rule.
  if (old.active and not new.active) or new.duty_a is distinct from old.duty_a or new.duty_b is distinct from old.duty_b
     or new.kind is distinct from old.kind or new.code is distinct from old.code then
    raise exception 'segregation of duties: update on sod_rule would weaken the rules; that is a reviewed migration, not an app change'
      using errcode = 'insufficient_privilege';
  end if;
  return coalesce(new, old);
end $$;
create trigger sod_rule_no_weakening before update or delete on sod_rule
  for each row execute function sod_refuse_weakening();
create trigger sod_role_duty_no_weakening before update or delete on sod_role_duty
  for each row execute function sod_refuse_weakening();
create trigger sod_duty_no_weakening before update or delete on sod_duty
  for each row execute function sod_refuse_weakening();

-- Overrides: the approver is the signed-in person and never the beneficiary (or the agent's owner); an override
-- cannot be deleted or shortened while the roles it covers would still be in conflict.
create function sod_override_stamp() returns trigger language plpgsql security definer as $$
begin
  if new.agent is not null then
    perform pg_advisory_xact_lock(hashtext('sod:agent:' || new.agent));   -- the same lock as the grant check
  end if;
  if tg_op = 'UPDATE' then
    -- An override keeps its approver, beneficiary and rule; an edit may only shorten it or reword the reason.
    new.approved_by_person_id := old.approved_by_person_id;
    new.created_at := old.created_at;
    if new.rule_code is distinct from old.rule_code or new.person_id is distinct from old.person_id
       or new.agent is distinct from old.agent or not (old.valid_during @> new.valid_during) then
      raise exception 'segregation of duties: an override can only be shortened; approve a new one instead'
        using errcode = 'check_violation';
    end if;
  elsif core_in_session() then
    new.approved_by_person_id := core_person_id();
    new.created_at := now();
  end if;
  if new.approved_by_person_id is not distinct from new.person_id
     or exists (select 1 from sod_agent_duty g where g.agent = new.agent and g.owner_person_id = new.approved_by_person_id) then
    raise exception 'segregation of duties: an override is approved by someone other than the person or agent owner it covers'
      using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger sod_override_stamp before insert or update on sod_override
  for each row execute function sod_override_stamp();

create function sod_override_release() returns trigger language plpgsql security definer as $$
begin
  if old.person_id is not null then
    -- Only from today: dates already passed were covered when they happened.
    perform sod_assert_person(old.person_id, old.valid_during * daterange(current_date, null),
                              'removing or shortening override ' || old.id);
  elsif exists (select 1 from sod_agent_duty a join sod_agent_duty b on b.agent = a.agent and b.valid_during && a.valid_during
                  join sod_rule r on r.active and r.code = old.rule_code and r.duty_a = a.duty_code and r.duty_b = b.duty_code
                 where a.agent = old.agent
                   and (a.valid_during * b.valid_during) && (old.valid_during * daterange(current_date, null))
                   and not exists (select 1 from sod_override o where o.agent = old.agent and o.rule_code = old.rule_code
                                     and o.id <> old.id and o.valid_during @> (a.valid_during * b.valid_during)) ) then
    raise exception 'segregation of duties: agent % still holds the duties override % covers; end the grant first', old.agent, old.id
      using errcode = 'check_violation';
  end if;
  return null;
end $$;
create trigger sod_override_release after delete or update on sod_override
  for each row execute function sod_override_release();

create function sod_check_agent_duty() returns trigger language plpgsql security definer as $$
declare r record; theirs text[];
begin
  perform pg_advisory_xact_lock(hashtext('sod:agent:' || new.agent));
  -- The owner of an agent never benefits from an exception they approved, whichever was written first.
  if exists (select 1 from sod_override o where o.agent = new.agent and o.approved_by_person_id = new.owner_person_id
                                           and o.valid_during && new.valid_during) then
    raise exception 'segregation of duties: person % approved an override for agent % and cannot own its grant',
      new.owner_person_id, new.agent using errcode = 'check_violation';
  end if;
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

-- The standing conflict report: who holds both duties of an active toxic pair today. The people, positions and roles
-- it joins are row-level secured, so it reads as the owner, and returns rows only to a security_admin session (or
-- the owner, with no session).
create function sod_conflict_report()
returns table (holder_kind text, holder text, person_id uuid, agent text, owner_person_id uuid, rule_code text,
               duty_a text, duty_b text, via text, override_until date)
language sql stable security definer as $$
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
   group by ha.holder_kind, ha.holder, ha.person_id, ha.agent, ha.owner_person_id, r.code, r.duty_a, r.duty_b
    having core_has_role('security_admin') or core_writer_kind() = 'owner'
$$;
create view v_sod_conflict with (security_invoker = true) as select * from sod_conflict_report();
comment on view v_sod_conflict is 'SEC-009: every person or agent holding both duties of an active toxic pair today, how, and the override that allows it (null: none). Expired overrides and the roles they allowed drop off by date. Rows only for security_admin.';

-- Row-level security: deny by default; the security admin manages the rules and reads the report and the audit.
do $$ declare t text; begin
  foreach t in array array['sod_duty', 'sod_role_duty', 'sod_rule', 'sod_override', 'sod_agent_duty'] loop
    execute format('alter table %I enable row level security', t);
    execute format('grant select, insert, update, delete on %I to core_app', t);
    execute format('create policy %I on %I for all to core_app using (core_has_role(''security_admin'')) with check (core_has_role(''security_admin''))', t || '_admin', t);
    execute format('create trigger %I after insert or update or delete on %I for each row execute function sod_audit_write()', t || '_audit', t);
  end loop;
end $$;
alter table sod_override force row level security;
alter table sod_agent_duty force row level security;
alter table sod_audit enable row level security;
alter table sod_audit force row level security;
grant select on sod_audit to core_app;
create policy sod_audit_read on sod_audit for select to core_app using (core_has_role('security_admin'));
grant select on v_sod_conflict to core_app;
-- Pin the security definer functions, temp last.
do $$ declare f text; begin
  foreach f in array array['sod_position_holders(uuid, daterange)', 'sod_person_violations(uuid, daterange)',
                           'sod_assert_person(uuid, daterange, text)', 'sod_check_role_assignment()', 'sod_check_assignment()',
                           'sod_override_stamp()', 'sod_override_release()', 'sod_audit_write()', 'sod_conflict_report()',
                           'sod_check_agent_duty()', 'sod_check_self_approval()', 'sod_check_employment()',
                           'sod_refuse_weakening()'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
revoke execute on function sod_position_holders(uuid, daterange), sod_person_violations(uuid, daterange),
  sod_assert_person(uuid, daterange, text), sod_conflict_report() from public;
grant execute on function sod_conflict_report() to core_app;
