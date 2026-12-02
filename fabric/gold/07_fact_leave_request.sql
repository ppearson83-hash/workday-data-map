-- Leave requests and where they stand.
select r.id as leave_request_id, r.employment_id, r.plan_code, r.start_date, r.end_date, r.days as leave_days,
       r.status as leave_status, r.reason as leave_reason
from core_leave_request r
