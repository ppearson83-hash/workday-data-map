-- Job profiles.
select j.id as job_profile_id, j.code as job_code, j.title as job_title, j.job_family, j.management_level, j.job_level,
       j.pay_grade, j.active as job_active
from core_job_profile j
