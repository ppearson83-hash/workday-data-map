-- PSA-016 synthetic fixture: the Workday ids the recorded payloads (fixture/payloads) refer to, on rows the core seed
-- already has, as the HR load (HR-008) leaves them for a real tenant. All made up; nothing here is tenant data.
--   company DEMO-UK and workers W00001-W00003 (persons); worker b0b...09 is deliberately in no target.
insert into external_ref (system, object, external_id, internal_id)
select 'workday', 'company', 'c0a10000000000000000000000000002', id from company where code = 'DEMO-UK'
union all
select 'workday', 'worker', 'b0b000000000000000000000000000' || right(e.worker_number, 2), e.person_id
  from employment e where e.worker_number in ('W00001', 'W00002', 'W00003')
on conflict do nothing;
