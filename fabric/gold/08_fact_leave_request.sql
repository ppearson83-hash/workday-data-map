-- Leave requests and where they stand. month_start (the month the leave starts in) is what the dated row scope is
-- matched on (FAB-012); supervisory_org_id is the person's org on the first day of leave, so leave by organization
-- follows where the person was then, not where they are now.
select r.id as leave_request_id, r.employment_id, r.plan_code, r.start_date, r.end_date, r.days as leave_days,
       r.status as leave_status, r.reason as leave_reason,
       make_date(year(r.start_date), month(r.start_date), 1) as month_start, a.supervisory_org_id
from core_leave_request r
left join core_assignment a on a.employment_id = r.employment_id and a.recorded_during_to is null
 and a.valid_during_from <= r.start_date and (a.valid_during_to is null or a.valid_during_to > r.start_date)
