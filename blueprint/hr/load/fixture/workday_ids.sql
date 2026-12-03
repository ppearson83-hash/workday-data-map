-- HR-008 synthetic fixture: give every seeded row the loader reads a made-up Workday id (32 hex digits, as Workday
-- prints a WID) in external_ref, as the engine's external_ref extract (INT-019, INT-034) does for a real tenant.
-- The ids are md5 of a fixed prefix and the row id, so every build gives the same ids. Nothing here is tenant data.
insert into external_ref (system, object, external_id, internal_id)
select 'workday', o, md5('wd:' || o || ':' || id), id from (
  select 'company' o, id from company
  union all select 'organization', id from org_unit
  union all select 'job_profile', id from job_profile
  union all select 'position', id from position
  union all select 'worker', id from person
  union all select 'employment', id from employment) x
on conflict do nothing;
