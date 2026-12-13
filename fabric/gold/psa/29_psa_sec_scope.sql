-- Row-level security bridge for the PSA model (FAB-005): which projects each signed-in person may see as a project
-- manager. It mirrors runs_project in blueprint/psa/migrations/0010_access_policies.sql: the project's own manager
-- (project.manager_person_id), a resource manager (staffing_role, practice-wide: every project), and a holder of the
-- core project_manager role whose scope reaches the project's org (all; org = project.org_unit_id; org_subtree = that
-- org or below). A person signs in only through an active or on-leave employment with a work email. Role grants are
-- judged on the run's as_of date, as in sec_scope. Other PSA roles (billing_admin) get no rows here: default deny.
with signed_in as (
  select distinct p.id as person_id, lower(p.work_email) as viewer_email
  from core_person p join core_employment e on e.person_id = p.id
  where p.work_email is not null and e.status in ('active', 'on_leave')
), cur as (
  select a.employment_id, a.position_id from core_assignment a
  where a.valid_during_from <= {{as_of}} and (a.valid_during_to is null or a.valid_during_to > {{as_of}})
    and a.recorded_during_to is null
), holder as (
  select cur.position_id, pos.supervisory_org_id, s.viewer_email
  from cur join core_employment e on e.id = cur.employment_id join signed_in s on s.person_id = e.person_id
  join core_position pos on pos.id = cur.position_id
  where e.status in ('active', 'on_leave')
), grant_ as (
  select h.viewer_email, r.scope, coalesce(r.org_unit_id, h.supervisory_org_id) as org_unit_id
  from core_role_assignment r join holder h on h.position_id = r.position_id
  where r.role_code = 'project_manager'
    and r.valid_during_from <= {{as_of}} and (r.valid_during_to is null or r.valid_during_to > {{as_of}})
), runs as (
  select s.viewer_email, p.id as project_id from psa_project p join signed_in s on s.person_id = p.manager_person_id
  union
  select s.viewer_email, p.id from psa_staffing_role r join signed_in s on s.person_id = r.person_id
  cross join psa_project p where r.role = 'resource_manager'
  union
  select g.viewer_email, p.id from grant_ g cross join psa_project p where g.scope = 'all'
  union
  select g.viewer_email, p.id from grant_ g join psa_project p on p.org_unit_id = g.org_unit_id where g.scope = 'org'
  union
  select g.viewer_email, p.id from grant_ g join core_org_closure k on k.ancestor_id = g.org_unit_id
  join psa_project p on p.org_unit_id = k.descendant_id where g.scope = 'org_subtree'
  union
  select g.viewer_email, p.id from grant_ g join psa_project p on p.org_unit_id = g.org_unit_id where g.scope = 'org_subtree'
)
select distinct viewer_email, 'project_manager' as role_code, project_id from runs
