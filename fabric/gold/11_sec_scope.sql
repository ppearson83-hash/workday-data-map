-- Row-level security bridge: which employments each signed-in person may see under each role. It mirrors
-- core_access_chain in blueprint/core/migrations/0009: whoever holds a position today holds its role assignments;
-- scope self = your own record, org = people in that org, org_subtree = that org and everything below it, all =
-- everyone, segment = nothing yet; a null org_unit_id means the position's own supervisory org (position table). employee_self
-- (scope self) is implicit for everyone. As in core_my_roles, only an active or on-leave employment holds a
-- position. Everything is judged on the run's as_of date, so a grant that ends later still applies until the next
-- load: rerun the load at least daily where that matters. Power BI roles filter dim_worker and dim_worker_current to
-- employment_id IN this table for LOWER(USERPRINCIPALNAME()) and the role's code (fabric/build.py writes the roles).
-- full_history (FAB-012) is true where the grant is not tied to an org (self, all): such a viewer sees every month
-- of the person in the dated tables. An org grant gives only the months in sec_scope_month.
with cur as (
  select a.employment_id, a.position_id, a.supervisory_org_id from core_assignment a
  where a.valid_during_from <= {{as_of}} and (a.valid_during_to is null or a.valid_during_to > {{as_of}})
    and a.recorded_during_to is null
), person_org as (
  select cur.employment_id, cur.supervisory_org_id as org_unit_id from cur
  union
  select m.employment_id, m.org_unit_id from core_org_assignment m
  where m.valid_during_from <= {{as_of}} and (m.valid_during_to is null or m.valid_during_to > {{as_of}})
    and m.recorded_during_to is null
), holder as (
  select cur.position_id, pos.supervisory_org_id, e.person_id, lower(p.work_email) as viewer_email
  from cur join core_employment e on e.id = cur.employment_id join core_person p on p.id = e.person_id
  join core_position pos on pos.id = cur.position_id
  where p.work_email is not null and e.status in ('active', 'on_leave')
), grant_ as (
  select h.viewer_email, h.person_id as viewer_person_id, r.role_code, r.scope,
         coalesce(r.org_unit_id, h.supervisory_org_id) as org_unit_id
  from core_role_assignment r join holder h on h.position_id = r.position_id
  where r.valid_during_from <= {{as_of}} and (r.valid_during_to is null or r.valid_during_to > {{as_of}})
), self_scope as (
  select lower(p.work_email) as viewer_email, 'employee_self' as role_code, e.id as employment_id, true as full_history
  from core_employment e join core_person p on p.id = e.person_id where p.work_email is not null
), all_scope as (
  select g.viewer_email, g.role_code, e.id as employment_id, true as full_history
  from grant_ g cross join core_employment e where g.scope = 'all'
), own_scope as (
  select g.viewer_email, g.role_code, e.id as employment_id, true as full_history
  from grant_ g join core_employment e on e.person_id = g.viewer_person_id where g.scope = 'self'
), org_scope as (
  select g.viewer_email, g.role_code, po.employment_id, false as full_history
  from grant_ g join person_org po on po.org_unit_id = g.org_unit_id where g.scope = 'org'
), subtree_scope as (
  select g.viewer_email, g.role_code, po.employment_id, false as full_history
  from grant_ g join core_org_closure k on k.ancestor_id = g.org_unit_id
  join person_org po on po.org_unit_id = k.descendant_id where g.scope = 'org_subtree'
)
select viewer_email, role_code, employment_id, bool_or(full_history) as full_history from (
  select * from self_scope union all select * from all_scope union all select * from own_scope
  union all select * from org_scope union all select * from subtree_scope) s
group by viewer_email, role_code, employment_id
