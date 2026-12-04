-- INT-042 shared core, migration 0060: a worker's business title on the employment.
--
-- Before: the blueprint had job_profile.title (the title of the job) but nowhere for the title a worker shows on
-- their profile, so a migration from Workday dropped businessTitle (the stager listed it under cannot_map) and a
-- target such as Salesforce Contact.Title stayed empty.
--
-- After: employment.business_title holds it, at most 255 characters, null when Workday has none. It is in class
-- employment like the rest of the row, so whoever may read the employment row reads it, managers included. It is
-- plain work identity and carries no personal detail beyond that.
alter table employment add column business_title text check (char_length(business_title) <= 255);
comment on column employment.business_title is 'The title the worker shows on their profile. Null when none is recorded.';

-- The HR loader may write the title too: the allowlist from 0047, with business_title added to employment.
create or replace function @s.hr_load_columns(p_table text) returns text[] language sql immutable
set search_path = pg_catalog, pg_temp as $f$
  select case p_table
    when 'company' then array['code', 'name', 'base_currency', 'country', 'parent_id', 'valid_during', 'attributes']
    when 'org_unit' then array['org_type', 'code', 'name', 'company_id', 'parent_id', 'manager_position_id', 'valid_during', 'attributes']
    when 'job_profile' then array['code', 'title', 'job_family', 'management_level', 'job_level', 'pay_grade', 'attrs', 'active']
    when 'position' then array['public_id', 'job_profile_id', 'supervisory_org_id', 'location_id', 'fte', 'status', 'valid_during']
    when 'person' then array['public_id', 'preferred_name', 'legal_name', 'work_email', 'preferred_given_name', 'preferred_family_name']
    when 'employment' then array['person_id', 'worker_number', 'worker_type', 'status', 'hire_date', 'original_hire_date',
                                 'termination_date', 'is_primary', 'business_title']
    when 'currency' then array['name', 'minor_units']
    when 'pay_grade' then array['currency', 'frequency', 'min_amount', 'mid_amount', 'max_amount']
    when 'assignment' then array['employment_id', 'position_id', 'job_profile_id', 'supervisory_org_id', 'manager_employment_id',
                                 'time_type', 'fte', 'location_id', 'valid_during']
    when 'org_assignment' then array['employment_id', 'org_unit_id', 'org_type', 'valid_during']
    when 'compensation' then array['employment_id', 'component', 'amount', 'currency', 'frequency', 'pay_grade', 'valid_during']
  end
$f$;
