-- Helper for the dated row scope (FAB-012); a lakehouse table only, never in the semantic model (it lists people a
-- viewer may no longer see). One row per viewer, role, employment and month for every org grant (scope org or
-- org_subtree): the months the person sat in the org the viewer's role covers TODAY.
--   - The viewer side is current, exactly as in sec_scope: who holds which position and role assignment on the
--     run's as_of date, and today's org tree (core_org_closure keeps no history). A manager who takes over an org
--     sees its past months; one who has left it sees none of them.
--   - The person side is dated: for each month, the supervisory org of the last assignment slice that touches the
--     month (so a mover belongs to the old org up to the month before the move, and to the new org from the move
--     month on), and the other org memberships (cost centre, company, ...) the same way. No month after as_of.
--   - aged_out marks a leaver whose end date is 24 months or more before as_of: no longer shown person by person,
--     only counted (sec_hidden_month), until SEC-011 sets the retention schedule.
with m as (
  select distinct month_start, last_day(month_start) as month_end from dim_date where month_start <= {{as_of}}
), cur as (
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
), sup as (
  select employment_id, month_start, supervisory_org_id as org_unit_id from (
    select f.employment_id, f.month_start, f.supervisory_org_id,
           row_number() over (partition by f.employment_id, f.month_start order by f.valid_from desc) as rn
    from fact_assignment f) x
  where rn = 1 and supervisory_org_id is not null
), other as (
  select employment_id, month_start, org_unit_id from (
    select o.employment_id, m.month_start, o.org_unit_id,
           row_number() over (partition by o.employment_id, o.org_type, m.month_start order by o.valid_during_from desc) as rn
    from core_org_assignment o
    join m on m.month_end >= o.valid_during_from and (o.valid_during_to is null or o.valid_during_to > m.month_start)
    where o.recorded_during_to is null and o.valid_during_from <= {{as_of}}) x
  where rn = 1
), person_org as (
  select employment_id, month_start, org_unit_id from sup
  union
  select employment_id, month_start, org_unit_id from other
), dated as (
  select g.viewer_email, g.role_code, po.employment_id, po.month_start
  from grant_ g join person_org po on po.org_unit_id = g.org_unit_id where g.scope = 'org'
  union
  select g.viewer_email, g.role_code, po.employment_id, po.month_start
  from grant_ g join core_org_closure k on k.ancestor_id = g.org_unit_id
  join person_org po on po.org_unit_id = k.descendant_id where g.scope = 'org_subtree'
)
select d.viewer_email, d.role_code, d.employment_id, d.month_start,
       coalesce(e.termination_date is not null and {{add_months(e.termination_date, 24)}} <= {{as_of}}, false) as aged_out
from dated d join core_employment e on e.id = d.employment_id
