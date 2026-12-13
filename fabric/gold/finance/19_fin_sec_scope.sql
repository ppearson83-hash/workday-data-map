-- Row-level security bridge for the Finance model (FAB-004): which companies each signed-in person may see under each
-- finance role. As in sec_scope: whoever holds a position today (active or on leave) holds its role assignments, judged
-- on the run's as_of date. Scope all = every company. As in core's fin_controls_company, only a company-type org unit
-- gives a company ("a cost centre inside the company is not enough"): org = the company of the assignment's org unit
-- when that unit is a company; org_subtree = every company-type unit at or below it. A supervisory org, cost centre or
-- team (or a null org unit, which means the position's supervisory org) gives none, and self and segment give none.
-- Only roles whose core area is finance are used: the Finance model has no other roles.
-- Cost centres (FAB-011): a grant on a cost_center-type unit (org), or on a unit with cost centres at or below it
-- (org_subtree), gives that cost centre's code within its company. Those rows carry cost_center; a company row has
-- none. The model shows a cost-centre row only that centre's journal lines (and the company's dimension rows).
with cur as (
  select a.employment_id, a.position_id from core_assignment a
  where a.valid_during_from <= {{as_of}} and (a.valid_during_to is null or a.valid_during_to > {{as_of}})
    and a.recorded_during_to is null
), holder as (
  select cur.position_id, pos.supervisory_org_id, lower(p.work_email) as viewer_email
  from cur join core_employment e on e.id = cur.employment_id join core_person p on p.id = e.person_id
  join core_position pos on pos.id = cur.position_id
  where p.work_email is not null and e.status in ('active', 'on_leave')
), grant_ as (
  select h.viewer_email, r.role_code, r.scope, coalesce(r.org_unit_id, h.supervisory_org_id) as org_unit_id
  from core_role_assignment r join holder h on h.position_id = r.position_id
  join core_role_definition d on d.code = r.role_code and d.area = 'finance'
  where r.valid_during_from <= {{as_of}} and (r.valid_during_to is null or r.valid_during_to > {{as_of}})
), all_scope as (
  select g.viewer_email, g.role_code, c.id as company_id from grant_ g cross join core_company c where g.scope = 'all'
), org_scope as (
  select g.viewer_email, g.role_code, u.company_id
  from grant_ g join core_org_unit u on u.id = g.org_unit_id where g.scope = 'org' and u.org_type = 'company'
), subtree_scope as (
  select g.viewer_email, g.role_code, u.company_id
  from grant_ g join core_org_closure k on k.ancestor_id = g.org_unit_id join core_org_unit u on u.id = k.descendant_id
  where g.scope = 'org_subtree' and u.org_type = 'company'
  union
  select g.viewer_email, g.role_code, u.company_id
  from grant_ g join core_org_unit u on u.id = g.org_unit_id where g.scope = 'org_subtree' and u.org_type = 'company'
), cc_scope as (
  select g.viewer_email, g.role_code, u.company_id, u.code as cost_center
  from grant_ g join core_org_unit u on u.id = g.org_unit_id where g.scope in ('org', 'org_subtree') and u.org_type = 'cost_center'
  union
  select g.viewer_email, g.role_code, u.company_id, u.code
  from grant_ g join core_org_closure k on k.ancestor_id = g.org_unit_id join core_org_unit u on u.id = k.descendant_id
  where g.scope = 'org_subtree' and u.org_type = 'cost_center'
)
select distinct viewer_email, role_code, company_id, cast(null as string) as cost_center from (
  select * from all_scope union all select * from org_scope union all select * from subtree_scope) s
where company_id is not null
union
select viewer_email, role_code, company_id, cost_center from cc_scope
where company_id is not null and cost_center is not null
