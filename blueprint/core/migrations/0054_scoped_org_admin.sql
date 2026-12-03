-- HR-029: an HR admin sets up only the teams and positions in their scope.
--
-- 0009 let any hr_admin insert or update any org unit and any position, whatever the scope on their role. An HR
-- admin scoped to one branch could rename, re-parent or add units anywhere, and move positions into or out of other
-- branches, around HR-014's rule that a structure change needs rights over every org it touches. Now:
--   - an HR admin with scope all may set up anything, as before;
--   - an HR admin scoped to an org (scope org) or a branch (scope org_subtree) may change a unit inside it and keep
--     or put it under a parent inside it, add a unit under a parent inside it, and add or change a position whose
--     team is inside it (before and after the change);
--   - moving a unit needs every unit below it covered too (else a narrow scope pulls a hidden branch into a wider one);
--   - a scoped admin writes supervisory teams only (a company, cost center, location or other org type needs scope
--     all), names a manager seat only from a team they cover, keeps a team's company (or leaves it empty), and gives
--     a position no location or a location unit;
--   - a unit with no parent (a top-level org, a project team, a location or company) needs scope all;
--   - an agent session writes none of it directly: Create Position, Close Position and Reorganization are draft_only
--     for agents (security/autonomy/commands.csv).
-- Each check reads the tree as the statement found it, so a scoped admin adds a parent and its child in two
-- statements, not one. Job profiles stay with any HR admin: the job catalogue belongs to no org. Segment-scoped HR
-- admins hold no org role here (core_my_roles leaves segment rows out).
-- HR-014's scope check (hr_reorg_orgs) gains the same rule: a change_parent step touches every unit below the one it
-- moves.

-- ---------------------------------------------------------------------------------------------------------------
-- What the signed-in admin covers. PL/pgSQL keeps the plan for the session (as 0050 does for core_my_roles), so a
-- check on every row of a large update stays cheap.
create function core_hr_admin_covers(p_org uuid) returns boolean language plpgsql stable security definer as $$
begin
  return core_person_id() is not null and not core_agent_session() and exists (
    select 1 from core_my_roles() r
    where r.role_code = 'hr_admin'
      and (r.scope = 'all'
           or (p_org is not null and r.scope = 'org' and r.org_unit_id = p_org)
           or (p_org is not null and r.scope = 'org_subtree'
               and exists (select 1 from org_closure c where c.ancestor_id = r.org_unit_id and c.descendant_id = p_org))));
end $$;
comment on function core_hr_admin_covers(uuid) is
  'HR-029: does the signed-in person (not an agent) hold hr_admin with scope all, or with an org or branch scope that covers this org (null = scope all only).';

-- The orgs a scoped admin covers, for the set-form USING clauses (built once per statement).
create function core_hr_admin_orgs() returns setof uuid language plpgsql stable security definer as $$
begin
  if core_person_id() is null or core_agent_session() then
    return;
  end if;
  return query
    select r.org_unit_id from core_my_roles() r where r.role_code = 'hr_admin' and r.scope = 'org' and r.org_unit_id is not null
    union
    select c.descendant_id from core_my_roles() r join org_closure c on c.ancestor_id = r.org_unit_id
    where r.role_code = 'hr_admin' and r.scope = 'org_subtree';
end $$;
comment on function core_hr_admin_orgs() is 'HR-029: the orgs the signed-in HR admin covers through an org or branch scope (scope all is core_hr_admin_covers(null)).';

-- Is this org unit row (as inserted, or as it would be after an update) one the signed-in admin may write? Scope all:
-- anything. Otherwise: a supervisory team (it was one and stays one) that they cover, under a parent they cover or
-- the parent it already had (and, when it moves, with every unit below it covered), with no manager seat, the seat
-- it had or a seat whose team they cover (the seat decides who approves for the team), and its company unchanged or
-- empty. Security invoker: the stored row is read through the caller's own read policy, so the check reveals nothing
-- they could not read. Stable: the tree as the statement found it.
create function core_org_unit_write_ok(o org_unit, p_insert boolean) returns boolean
language sql stable security invoker as $$
  with cur as (select x.* from org_unit x where not p_insert and x.id = o.id)
  select core_hr_admin_covers(null) or (
    core_person_id() is not null
    and o.org_type = 'supervisory'
    and case when p_insert
             then core_hr_admin_covers(o.parent_id) and o.company_id is null
             else core_hr_admin_covers(o.id)
                  and exists (select 1 from cur where cur.org_type = 'supervisory')
                  and (o.company_id is null or (select cur.company_id from cur) is not distinct from o.company_id)
                  and ((select cur.parent_id from cur) is not distinct from o.parent_id
                       or (core_hr_admin_covers(o.parent_id)
                           and not exists (select 1 from org_closure c where c.ancestor_id = o.id and c.descendant_id <> o.id
                                           and not core_hr_admin_covers(c.descendant_id)))) end
    and (o.manager_position_id is null
         or (not p_insert and (select cur.manager_position_id from cur) is not distinct from o.manager_position_id)
         or core_hr_admin_covers((select p.supervisory_org_id from "position" p where p.id = o.manager_position_id))))
$$;
comment on function core_org_unit_write_ok(org_unit, boolean) is 'HR-029: may the signed-in HR admin insert or update this org unit row.';

do $$ declare f text; begin
  foreach f in array array['core_hr_admin_covers(uuid)', 'core_hr_admin_orgs()', 'core_org_unit_write_ok(org_unit, boolean)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke all on function %s from public', f);
    execute format('grant execute on function %s to core_app', f);
  end loop;
end $$;

drop policy org_unit_insert on org_unit;
drop policy org_unit_update on org_unit;
drop policy position_insert on "position";
drop policy position_update on "position";

-- USING: the row is the admin's as it stands (set form: the covered orgs once per statement). WITH CHECK: the row as
-- written passes the rules above.
create policy org_unit_insert on org_unit for insert to core_app
  with check (core_org_unit_write_ok(org_unit, true));
create policy org_unit_update on org_unit for update to core_app
  using ((select core_hr_admin_covers(null)) or id in (select core_hr_admin_orgs()))
  with check (core_org_unit_write_ok(org_unit, false));
-- A position: its team covered (before, through USING, and after), and no location or a location unit. Set form only,
-- so a large update checks each row with a hash probe.
create policy position_insert on "position" for insert to core_app
  with check ((select core_hr_admin_covers(null))
              or (supervisory_org_id in (select core_hr_admin_orgs())
                  and (location_id is null or location_id in (select l.id from org_unit l where l.org_type = 'location'))));
create policy position_update on "position" for update to core_app
  using ((select core_hr_admin_covers(null)) or supervisory_org_id in (select core_hr_admin_orgs()))
  with check ((select core_hr_admin_covers(null))
              or (supervisory_org_id in (select core_hr_admin_orgs())
                  and (location_id is null or location_id in (select l.id from org_unit l where l.org_type = 'location'))));

-- ---------------------------------------------------------------------------------------------------------------
-- HR-014's scope check: a change_parent step also touches every unit below the one it moves (0049 counted only the
-- unit and its new parent). Otherwise as 0049.
create or replace function hr_reorg_orgs(p_scenario uuid) returns uuid[] language sql stable security definer as $$
  -- A unit the scenario creates is covered by its parent (named by its own create_unit step), so it is left out.
  with s as (select effective_date d from hr_reorg_scenario where id = p_scenario),
  nw as (select hr_reorg_new_unit_id(p_scenario, z.payload ->> 'code') id from hr_reorg_step z
         where z.scenario_id = p_scenario and z.kind = 'create_unit')
  select coalesce(array_agg(distinct x) filter (where x is not null and x not in (select id from nw)), '{}') from (
    select (st.payload ->> k)::uuid as x
    from hr_reorg_step st cross join unnest(array['org_unit_id', 'parent_id', 'to_org_id']) k
    where st.scenario_id = p_scenario and st.payload ? k and st.payload ->> k ~* '^[0-9a-f-]{36}$'
    union all
    -- A unit a step moves: everything below it moves with it.
    select c.descendant_id from hr_reorg_step st
    join org_closure c on c.ancestor_id::text = st.payload ->> 'org_unit_id'
    where st.scenario_id = p_scenario and st.kind = 'change_parent'
    union all
    select po.supervisory_org_id from hr_reorg_step st, s
    join position_org po on po.valid_during @> s.d
    where st.scenario_id = p_scenario and st.kind = 'move_position' and po.position_id::text = st.payload ->> 'position_id'
    union all
    -- A position a step makes a new unit's manager seat, or moves people into: its team on the date.
    select po.supervisory_org_id from hr_reorg_step st cross join s
    cross join unnest(array['manager_position_id', 'to_position_id']) k
    join position_org po on po.valid_during @> s.d and po.position_id::text = st.payload ->> k
    where st.scenario_id = p_scenario and st.payload ? k
    union all
    select a.supervisory_org_id from hr_reorg_step st, s
    cross join jsonb_array_elements_text(case when jsonb_typeof(st.payload -> 'employment_ids') = 'array'
                                              then st.payload -> 'employment_ids' else '[]' end) e(id)
    join assignment a on a.employment_id::text = e.id and a.valid_during @> s.d and upper_inf(a.recorded_during)
    where st.scenario_id = p_scenario and st.kind = 'move_people') t
$$;
do $$ begin
  execute format('alter function hr_reorg_orgs(uuid) set search_path = %I, pg_temp', current_schema());
  execute 'alter function hr_reorg_orgs(uuid) set jit = off';
end $$;
