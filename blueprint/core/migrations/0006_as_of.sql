-- HR-001 shared core, migration 0006: as-of queries and the current worker view (design "Effective dating and as-of queries").
-- SQL-standard function bodies (begin atomic) bind table names when created, so they work whatever the caller's search_path.

-- "What was this employment's assignment on a business date, as the database believed it at a moment?"
-- known_at defaults to now(): "as we know it today". Pass an earlier timestamp for "as we believed it then".
create function assignment_as_of(p_employment_id uuid, p_on date default current_date, p_known_at timestamptz default now())
returns setof assignment language sql stable
begin atomic
  select * from assignment
  where employment_id = p_employment_id and valid_during @> p_on and recorded_during @> p_known_at
  order by id;
end;
comment on function assignment_as_of(uuid, date, timestamptz) is 'Bitemporal lookup: the assignment valid on p_on as recorded at p_known_at.';

-- Every employment with its assignment on a business date, as known at a moment.
create function worker_as_of(p_on date default current_date, p_known_at timestamptz default now())
returns table (employment_id uuid, person_id uuid, worker_number text, worker_type text, status text,
               hire_date date, termination_date date, is_primary boolean,
               position_id uuid, job_profile_id uuid, supervisory_org_id uuid, manager_employment_id uuid,
               location_id uuid, fte numeric, assignment_id bigint)
language sql stable
begin atomic
  select e.id, e.person_id, e.worker_number, e.worker_type, e.status, e.hire_date, e.termination_date, e.is_primary,
         a.position_id, a.job_profile_id, a.supervisory_org_id, a.manager_employment_id, a.location_id, a.fte, a.id
  from employment e
  left join assignment a on a.employment_id = e.id and a.valid_during @> p_on and a.recorded_during @> p_known_at;
end;
comment on function worker_as_of(date, timestamptz) is 'All employments with the assignment valid on p_on as recorded at p_known_at. Employment fields (status, termination_date) are today''s values: employment is not bitemporal.';

create view worker_current with (security_invoker = true) as
select e.*, a.position_id, a.job_profile_id, a.supervisory_org_id, a.manager_employment_id, a.location_id, a.fte
from employment e
left join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during);
comment on view worker_current is 'Every employment with its assignment today, as known now.';
