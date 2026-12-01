-- HR-001 shared core, migration 0003: one org tree plus closure (design 3.3).
-- Replaces Workday's nine organisation types and PSA's org_unit. Finance cost centers are org units with
-- org_type = cost_center (FIN-005 maps dimension_value onto them).

create table org_unit (
  id uuid primary key default gen_random_uuid(),
  org_type text not null check (org_type in ('supervisory','company','cost_center','region','location','pay_group',
                                             'business_unit','practice','team','matrix','custom')),
  code text not null,
  name text not null,
  company_id uuid references company,          -- owning legal entity, where there is one
  parent_id uuid references org_unit,
  manager_position_id uuid,                    -- FK added in 0004 once position exists
  valid_during daterange not null default daterange(current_date, null),
  attributes jsonb not null default '{}',
  created_at timestamptz not null default now(),
  unique (org_type, code),
  check (parent_id is distinct from id));
create index org_unit_parent on org_unit (parent_id);
comment on table org_unit is 'Every organisation (supervisory, company, cost center, region, location, pay group, PSA team or practice). Owner: HR. Approvals route to roles on org units.';

create table org_closure (                     -- maintained by trigger; never written by applications
  ancestor_id uuid not null references org_unit on delete cascade,
  descendant_id uuid not null references org_unit on delete cascade,
  depth int not null,
  primary key (ancestor_id, descendant_id));
create index org_closure_descendant on org_closure (descendant_id);
comment on table org_closure is 'Ancestor and descendant pairs of org_unit (depth 0 = itself). Rebuilt by trigger on any org_unit insert, delete or parent change. Owner: HR.';

-- Refuse a parent change that would create a cycle.
create function org_unit_no_cycle() returns trigger language plpgsql as $$
begin
  if new.parent_id is not null and exists (
       select 1 from org_closure where ancestor_id = new.id and descendant_id = new.parent_id) then
    raise exception 'org_unit %: parent % is one of its own descendants', new.id, new.parent_id
      using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger org_unit_no_cycle before update of parent_id on org_unit
  for each row execute function org_unit_no_cycle();

-- Rebuild the whole closure once per statement. Org trees hold thousands of rows, not millions,
-- so a full rebuild is simpler and safer than incremental maintenance.
-- security definer so an application role can change org_unit without write access to org_closure.
-- Its search_path is pinned below to the schema the migration ran in, with pg_temp last, so a caller's
-- temporary table named org_unit or org_closure cannot stand in for the real one.
create function org_closure_rebuild() returns trigger language plpgsql security definer as $$
begin
  -- One rebuild at a time: a concurrent writer waits here, then sees the other's committed rows.
  lock table org_closure in exclusive mode;
  -- A cycle (including one made by a single statement that inserts or re-parents several rows) is refused.
  if exists (
    with recursive walk(id, parent_id) as (select id, parent_id from org_unit
      union all select w.id, o.parent_id from walk w join org_unit o on o.id = w.parent_id)
    cycle id, parent_id set is_cycle using path
    select 1 from walk where is_cycle) then
    raise exception 'org_unit: a parent is one of its own descendants (cycle in the org tree)'
      using errcode = 'check_violation';
  end if;
  delete from org_closure where true;
  insert into org_closure (ancestor_id, descendant_id, depth)
  with recursive walk(ancestor_id, descendant_id, depth) as (
    select id, id, 0 from org_unit
    union all
    select w.ancestor_id, c.id, w.depth + 1 from walk w join org_unit c on c.parent_id = w.descendant_id)
  select ancestor_id, descendant_id, depth from walk;
  return null;
end $$;
do $$ begin
  execute format('alter function org_closure_rebuild() set search_path = %I, pg_temp', current_schema());
end $$;
create trigger org_closure_rebuild after insert or delete or update of parent_id on org_unit
  for each statement execute function org_closure_rebuild();
