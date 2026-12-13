-- People who booked time to a project: the directory's view (name only), as core's worker_profile read policy allows
-- anyone signed in. No cost rate, capacity or bio.
select e.id as employment_id, p.preferred_name
from core_employment e join core_person p on p.id = e.person_id
where e.id in (select employment_id from psa_project_transaction where employment_id is not null)
