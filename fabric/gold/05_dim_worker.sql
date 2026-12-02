-- One row per employment, with the current assignment and org memberships (current = open in valid and recorded time).
with cur as (
  select a.* from core_assignment a where a.valid_during_to is null and a.recorded_during_to is null
), org as (
  select m.employment_id,
         max(case when m.org_type = 'company' then u.company_id end) as company_id,
         max(case when m.org_type = 'cost_center' then m.org_unit_id end) as cost_center_id
  from core_org_assignment m join core_org_unit u on u.id = m.org_unit_id
  where m.valid_during_to is null and m.recorded_during_to is null
  group by m.employment_id
)
select e.id as employment_id, e.person_id, e.worker_number, p.public_id as person_public_id, p.preferred_name,
       p.work_email, e.worker_type, e.status as employment_status, e.hire_date, e.original_hire_date, e.termination_date,
       e.is_primary, s.date_of_birth, s.legal_sex,
       cur.job_profile_id, cur.supervisory_org_id, cur.location_id, cur.manager_employment_id, cur.time_type, cur.fte,
       org.company_id, org.cost_center_id
from core_employment e
join core_person p on p.id = e.person_id
left join core_person_statutory s on s.person_id = e.person_id
left join cur on cur.employment_id = e.id
left join org on org.employment_id = e.id
