-- Assignment history as known now (open in recorded time): one row per valid-time slice. Headcount reads this.
select a.id as assignment_id, a.employment_id, a.position_id, a.job_profile_id, a.supervisory_org_id, a.location_id,
       a.time_type, a.fte, a.valid_during_from as valid_from, a.valid_during_to as valid_to
from core_assignment a
where a.recorded_during_to is null
