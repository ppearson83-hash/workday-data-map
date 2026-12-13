-- One row per employment: its status and end date (only one that has passed: nothing dated after the run), the
-- person's statutory details, and the assignment and org memberships current on the run's as_of date (valid on that
-- date and still open in recorded time). A role sees these rows only for the people in
-- its scope today (sec_scope): past team members and leavers show here to nobody whose scope they have left.
with cur as (
  select a.* from core_assignment a
  where a.valid_during_from <= {{as_of}} and (a.valid_during_to is null or a.valid_during_to > {{as_of}})
    and a.recorded_during_to is null
), org as (
  select m.employment_id,
         max(case when m.org_type = 'company' then u.company_id end) as company_id,
         max(case when m.org_type = 'cost_center' then m.org_unit_id end) as cost_center_id
  from core_org_assignment m join core_org_unit u on u.id = m.org_unit_id
  where m.valid_during_from <= {{as_of}} and (m.valid_during_to is null or m.valid_during_to > {{as_of}})
    and m.recorded_during_to is null
  group by m.employment_id
)
select e.id as employment_id, e.status as employment_status,
       case when e.termination_date <= {{as_of}} then e.termination_date end as termination_date,
       s.date_of_birth, s.legal_sex,
       cur.job_profile_id, cur.supervisory_org_id, cur.location_id, cur.manager_employment_id, cur.time_type, cur.fte,
       org.company_id, org.cost_center_id
from core_employment e
left join core_person_statutory s on s.person_id = e.person_id
left join cur on cur.employment_id = e.id
left join org on org.employment_id = e.id
