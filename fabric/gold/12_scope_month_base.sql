-- Helper for the dated row scope (FAB-012); a lakehouse table only, never in the semantic model (it lists people a
-- viewer may no longer see). One row per viewer, role, assignment slice and month for every org grant (scope org or
-- org_subtree): the slice-months a person spent in the org the viewer's role covers TODAY.
--   - The viewer side is current, exactly as in sec_scope: who holds which position and role assignment on the
--     run's as_of date, and today's org tree (core_org_closure keeps no history). A manager who takes over an org
--     sees its past months; one who has left it sees none of them.
--   - The person side is dated, row by row of fact_assignment: a slice-month belongs to the slice's own supervisory
--     org, and to the other org memberships (cost centre, company, ...) the person held on the last day the row
--     covers. A mover's rows up to the move day are the old org's and the rows from it the new org's, also inside
--     the month of the move. No month after as_of.
--   - aged_out marks a leaver whose end date is 24 months or more before as_of: no longer shown person by person,
--     only counted (sec_hidden_month), until SEC-011 sets the retention schedule.
with cur as (
  select a.employment_id, a.position_id, a.supervisory_org_id from core_assignment a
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
  where r.valid_during_from <= {{as_of}} and (r.valid_during_to is null or r.valid_during_to > {{as_of}})
    and r.scope in ('org', 'org_subtree')
), piece as (
  select f.assignment_id, f.employment_id, f.month_start, f.supervisory_org_id,
         case when f.valid_to is null then {{as_of}} else {{date_add(f.valid_to, -1)}} end as last_day
  from fact_assignment f
), person_org as (
  select assignment_id, employment_id, month_start, supervisory_org_id as org_unit_id
  from piece where supervisory_org_id is not null
  union
  select p.assignment_id, p.employment_id, p.month_start, o.org_unit_id
  from piece p join core_org_assignment o on o.employment_id = p.employment_id and o.recorded_during_to is null
   and o.valid_during_from <= p.last_day and (o.valid_during_to is null or o.valid_during_to > p.last_day)
), dated as (
  select g.viewer_email, g.role_code, po.employment_id, po.assignment_id, po.month_start
  from grant_ g join person_org po on po.org_unit_id = g.org_unit_id where g.scope = 'org'
  union
  select g.viewer_email, g.role_code, po.employment_id, po.assignment_id, po.month_start
  from grant_ g join core_org_closure k on k.ancestor_id = g.org_unit_id
  join person_org po on po.org_unit_id = k.descendant_id where g.scope = 'org_subtree'
)
select d.viewer_email, d.role_code, d.employment_id, d.assignment_id, d.month_start,
       d.assignment_id * 1000000 + year(d.month_start) * 100 + month(d.month_start) as slice_month_key,
       coalesce(e.termination_date is not null and {{add_months(e.termination_date, 24)}} <= {{as_of}}, false) as aged_out
from dated d join core_employment e on e.id = d.employment_id
