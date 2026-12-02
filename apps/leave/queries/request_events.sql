-- HR-021: the events for one leave request, oldest first.
--   psql -d leave_demo -v request_id=<leave_request id> -f apps/leave/queries/request_events.sql
--   psql -d leave_demo -f apps/leave/queries/request_events.sql      (no id: the most recent request)
-- Run it as the database owner (or any role with BYPASSRLS): event_log and leave_request are under row-level security.
\if :{?request_id}
\else
  select id as request_id from leave_request order by created_at desc limit 1 \gset
\endif
select e.id as event_id, e.event_type, e.recorded_at, actor.public_id as actor, actor.preferred_name as actor_name,
       e.payload->>'decided_by' is not null as has_decided_by, e.payload->>'days' as days,
       e.payload->>'start_date' as start_date, e.payload->>'end_date' as end_date, e.parent_event_id
from event_log e left join person actor on actor.id = e.actor_person_id
where e.subject_type = 'leave_request' and e.subject_id = :'request_id'::uuid
order by e.id;
