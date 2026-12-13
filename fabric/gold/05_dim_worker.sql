-- One row per employment: who the person is and the facts of the employment that do not change with a move.
-- Everything that is current on the run's as_of date (job, org, location, manager, status, end date) is in
-- dim_worker_current, which a role sees only for the people in its scope today (FAB-012): a manager who can still
-- see a past team member's months must not learn where that person went next, or that they later left.
select e.id as employment_id, e.person_id, e.worker_number, p.public_id as person_public_id, p.preferred_name,
       p.work_email, e.worker_type, e.hire_date, e.original_hire_date, e.is_primary, s.date_of_birth, s.legal_sex
from core_employment e
join core_person p on p.id = e.person_id
left join core_person_statutory s on s.person_id = e.person_id
