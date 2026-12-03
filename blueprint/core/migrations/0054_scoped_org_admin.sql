-- HR-029: an HR admin sets up only the teams and positions in their scope.
--
-- 0009 let any hr_admin insert or update any org unit and any position, whatever the scope on their role. An HR
-- admin scoped to one branch could rename, re-parent or add units anywhere, and move positions into or out of other
-- branches, around HR-014's rule that a structure change needs rights over every org it touches. Now:
--   - an HR admin with scope all may set up anything, as before;
--   - an HR admin scoped to an org (scope org) or a branch (scope org_subtree) may change a unit inside it and keep
--     or put it under a parent inside it, add a unit under a parent inside it, and add or change a position whose
--     team is inside it (before and after the change);
--   - a scoped admin writes supervisory teams only (a company, cost center, location or other org type needs scope
--     all), names a manager seat only from a team they cover, and gives a position no location, its old one or a
--     location unit;
--   - a unit with no parent (a top-level org, a project team, a location or company) needs scope all.
-- Each check reads the tree as the statement found it, so a scoped admin adds a parent and its child in two
-- statements, not one.
-- Job profiles stay with any HR admin: the job catalogue belongs to no org. Segment-scoped HR admins already hold
-- no org role here (core_my_roles leaves segment rows out).

create function core_hr_admin_covers(p_org uuid) returns boolean language sql stable security definer as $$
  select core_person_id() is not null and exists (
    select 1 from core_my_roles() r
    where r.role_code = 'hr_admin'
      and (r.scope = 'all'
           or (p_org is not null and r.scope = 'org' and r.org_unit_id = p_org)
           or (p_org is not null and r.scope = 'org_subtree'
               and exists (select 1 from org_closure c where c.ancestor_id = r.org_unit_id and c.descendant_id = p_org))))
$$;
comment on function core_hr_admin_covers(uuid) is
  'HR-029: does the signed-in person hold hr_admin with scope all, or with an org or branch scope that covers this org (null = scope all only).';
do $$ begin
  execute format('alter function core_hr_admin_covers(uuid) set search_path = %I, pg_temp', current_schema());
end $$;
revoke all on function core_hr_admin_covers(uuid) from public;
grant execute on function core_hr_admin_covers(uuid) to core_app;

-- Is this org unit row (as inserted, or as it would be after an update) one the signed-in admin may write? Scope all:
-- anything. Otherwise: a supervisory team (it was one and stays one) that they cover, under a parent they cover or
-- the parent it already had, with no manager seat, the seat it already had, or a seat whose team they cover (the
-- seat decides who approves for the team, as in HR-014's scope check). The stored values are read as the statement
-- found them (stable function: the tree before this statement).
create function core_org_unit_write_ok(o org_unit, p_insert boolean) returns boolean
language sql stable security definer as $$
  with cur as (select x.* from org_unit x where not p_insert and x.id = o.id)
  select core_hr_admin_covers(null) or (
    core_person_id() is not null
    and o.org_type = 'supervisory'
    and case when p_insert then core_hr_admin_covers(o.parent_id) and not exists (select 1 from org_unit x where x.id = o.id)
             else core_hr_admin_covers(o.id)
                  and exists (select 1 from cur where cur.org_type = 'supervisory')
                  and ((select cur.parent_id from cur) is not distinct from o.parent_id or core_hr_admin_covers(o.parent_id)) end
    and (o.manager_position_id is null
         or (not p_insert and (select cur.manager_position_id from cur) is not distinct from o.manager_position_id)
         or core_hr_admin_covers((select p.supervisory_org_id from "position" p where p.id = o.manager_position_id))))
$$;
comment on function core_org_unit_write_ok(org_unit, boolean) is 'HR-029: may the signed-in HR admin insert or update this org unit row.';

-- The same for a position: a team they cover before and after, and no location, the one it had, or a location unit.
create function core_position_write_ok(o "position", p_insert boolean) returns boolean
language sql stable security definer as $$
  with cur as (select x.* from "position" x where not p_insert and x.id = o.id)
  select core_hr_admin_covers(null) or (
    core_person_id() is not null
    and core_hr_admin_covers(o.supervisory_org_id)
    and (p_insert or core_hr_admin_covers((select cur.supervisory_org_id from cur)))
    and (o.location_id is null
         or (not p_insert and (select cur.location_id from cur) is not distinct from o.location_id)
         or exists (select 1 from org_unit l where l.id = o.location_id and l.org_type = 'location')))
$$;
comment on function core_position_write_ok("position", boolean) is 'HR-029: may the signed-in HR admin insert or update this position row.';

do $$ declare f text; begin
  foreach f in array array['core_org_unit_write_ok(org_unit, boolean)', 'core_position_write_ok("position", boolean)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke all on function %s from public', f);
    execute format('grant execute on function %s to core_app', f);
  end loop;
end $$;

drop policy org_unit_insert on org_unit;
drop policy org_unit_update on org_unit;
drop policy position_insert on "position";
drop policy position_update on "position";

-- USING: the row is the admin's as it stands. WITH CHECK: the row as written passes the rules above.
create policy org_unit_insert on org_unit for insert to core_app
  with check (core_org_unit_write_ok(org_unit, true));
create policy org_unit_update on org_unit for update to core_app
  using (core_hr_admin_covers(id))
  with check (core_org_unit_write_ok(org_unit, false));
create policy position_insert on "position" for insert to core_app
  with check (core_position_write_ok("position", true));
create policy position_update on "position" for update to core_app
  using (core_hr_admin_covers(supervisory_org_id))
  with check (core_position_write_ok("position", false));
