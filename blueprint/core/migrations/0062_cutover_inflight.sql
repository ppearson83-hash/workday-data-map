-- INT-026 shared core, migration 0062: carry the approvals and delegations still open in Workday at cutover into the
-- one approvals inbox, through a least-privilege login.
--
-- Before: cutover/inflight.py (INT-026 slice 1) listed every open item per manager and wrote the rows a carried item
-- becomes (landing.json, in the private store), but nothing could load them; a carried job change or delegation had to
-- be raised again by hand.
--
-- After: a login granted core_loader and core_cutover_loader (and nothing above them) loads them with
-- core_load_inflight(), modelled on HR-028 (0047):
-- * core_cutover_loader holds no table rights. core_load_inflight is SECURITY DEFINER with search_path pg_catalog,
--   pg_temp and every name schema-qualified; it needs a loader session with an open load batch it owns, and writes
--   one load_batch_row record per row (insert, ref).
-- * People, employments and the positions, job profiles, organisations and locations a job change names are found by
--   their Workday ids in external_ref, so only rows the migration loaded can be pointed at. An item whose people or
--   targets were not loaded is not written: it comes back as re_raise with the reason, and the cutover list says so.
-- * Segregation of duties as the inbox applies it (0020): a carried approval is never assigned to the person it is
--   about or to whoever raised it, and a delegation is refused when it would hand the delegate a decision on their own
--   request that waits for the delegator (inbox_delegate's rule), checked against what is open after the instances.
-- * Only change_job is carried here. Finance documents go through the Finance module's loader function, which routes
--   them by line dimensions as FIN-021 does (blueprint/finance/schema.sql); this function refuses any other process.
-- * Reruns are idempotent: an instance already named by its Workday id, or a delegation already loaded from the same
--   Workday id, comes back as already_loaded.
-- * Errors carry SQLSTATE, message and constraint name only, never the DETAIL with the failing row.
-- No table grows and no data is rewritten (upgrade_growth.csv unchanged).

do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'core_cutover_loader') then
    create role core_cutover_loader nologin;
  end if;
end $$;

do $migration$
declare
  body text := $body$

-- The caller's open batch, or an error. A cutover loader login that is a loader writer, or the owner (synthetic runs).
create function @s.cutover_load_batch() returns bigint language plpgsql stable security definer
set search_path = pg_catalog, pg_temp as $f$
declare b bigint := @s.core_current_load_batch();
begin
  if not ((pg_has_role(session_user, 'core_cutover_loader', 'member') and @s.core_writer_kind() = 'loader')
          or @s.core_writer_kind() = 'owner') then
    raise exception 'core_load_inflight: % is not a cutover loader (grant core_cutover_loader to the login that runs it)', session_user
      using errcode = 'insufficient_privilege';
  end if;
  if b is null then
    raise exception 'core_load_inflight: open a load batch first (core_open_load_batch)' using errcode = 'insufficient_privilege';
  end if;
  return b;
end $f$;

-- A row the migration loaded, by its Workday id: null when there is none.
create function @s.cutover_ref(p_object text, p_workday_id text) returns uuid language sql stable security definer
set search_path = pg_catalog, pg_temp as $f$
  select r.internal_id from @s.external_ref r where r.system = 'workday' and r.object = p_object and r.external_id = p_workday_id
$f$;

-- Carry job changes and delegations. p: {"instances": [{id, bp_type, bp_version, workday_id, subject_workday_id,
-- initiator_workday_id, effective_date, request, task: {id, step_key, assignee_role, owning_role, assignee_workday_id}}],
-- "delegations": [{id_key, delegator_workday_id, delegate_workday_id, valid_during, bp_types}]}.
-- Returns {"results": [{workday_id, outcome: loaded | already_loaded | re_raise, reason}]}.
create function @s.core_load_inflight(p jsonb) returns jsonb language plpgsql volatile security definer
set search_path = pg_catalog, pg_temp as $f$
declare
  b bigint := @s.cutover_load_batch();
  r jsonb; t jsonb; q jsonb; out jsonb := '[]'; why text; wid text;
  emp uuid; subj uuid; init uuid; approver uuid; inp jsonb; k text; obj text; ref uuid; ev bigint;
  dl uuid; de uuid; rng daterange; did bigint;
begin
  if jsonb_typeof(p) is distinct from 'object' then
    raise exception 'core_load_inflight: the plan is not an object' using errcode = 'invalid_parameter_value';
  end if;
  for r in select * from jsonb_array_elements(coalesce(p->'instances', '[]')) loop
    wid := r->>'workday_id'; t := r->'task'; q := coalesce(r->'request', '{}'); why := null;
    if coalesce(wid, '') = '' or jsonb_typeof(t) is distinct from 'object' or jsonb_typeof(q) <> 'object' then
      raise exception 'core_load_inflight: an instance needs its Workday id, its task and its request' using errcode = 'invalid_parameter_value';
    end if;
    if r->>'bp_type' is distinct from 'change_job' or (r->>'bp_version')::int is distinct from 1 then
      raise exception 'core_load_inflight: only change_job is carried here' using errcode = 'invalid_parameter_value';
    end if;
    if @s.cutover_ref('bp_instance', wid) is not null then
      out := out || jsonb_build_object('workday_id', wid, 'outcome', 'already_loaded');
      continue;
    end if;
    emp := @s.cutover_ref('employment', r->>'subject_workday_id');
    approver := @s.cutover_ref('worker', t->>'assignee_workday_id');
    init := @s.cutover_ref('worker', r->>'initiator_workday_id');
    subj := (select e.person_id from @s.employment e where e.id = emp);
    if emp is null then why := 'the employment was not loaded';
    elsif approver is null then why := 'the approver was not loaded';
    elsif r->>'initiator_workday_id' is not null and init is null then why := 'the requester was not loaded';
    elsif approver = subj or approver = init then why := 'the approver is the person it is about or who raised it';
    end if;
    -- The request, with every Workday id it names turned into the blueprint row the migration loaded.
    inp := jsonb_build_object('employment_id', emp, 'effective_date', coalesce(q->>'effective_date', r->>'effective_date'));
    for k, obj in select * from (values ('position', 'position'), ('job_profile', 'job_profile'),
                                        ('supervisory_org', 'organization'), ('location', 'location')) v(k, obj) loop
      continue when not q ? k or why is not null;
      ref := @s.cutover_ref(obj, q->>k);
      if ref is null then
        why := format('the %s it names was not loaded', replace(k, '_', ' '));
      else
        inp := inp || jsonb_build_object(k || '_id', ref);
      end if;
    end loop;
    inp := inp || jsonb_strip_nulls(jsonb_build_object('fte', q->'fte', 'time_type', q->'time_type', 'pay', q->'pay', 'reason', q->'reason'));
    if why is not null then
      out := out || jsonb_build_object('workday_id', wid, 'outcome', 're_raise', 'reason', why);
      continue;
    end if;
    insert into @s.bp_instance (id, bp_type, bp_version, subject_type, subject_id, initiator_person_id, input, status, effective_date)
    values ((r->>'id')::uuid, 'change_job', 1, 'employment', emp, init, inp, 'in_progress', (inp->>'effective_date')::date);
    insert into @s.event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service, bp_instance_id)
    values ('migration.inflight', 'employment', emp, (inp->>'effective_date')::date,
            jsonb_build_object('workday_id', wid, 'workday_kind', 'job_change'), 'load', (r->>'id')::uuid);
    insert into @s.bp_task (id, bp_instance_id, step_key, step_type, assignee_role, assignee_person_id, status, summary,
                            waiting_on, owning_role)
    values ((t->>'id')::uuid, (r->>'id')::uuid, 'manager_approval', 'approval', 'manager', approver, 'open',
            'Job change carried over from Workday at cutover', 'approver', 'manager');
    insert into @s.external_ref (system, object, external_id, internal_id) values ('workday', 'bp_instance', wid, (r->>'id')::uuid);
    insert into @s.load_batch_row (load_batch_id, table_name, row_key, op) values
      (b, 'bp_instance', r->>'id', 'insert'), (b, 'bp_task', t->>'id', 'insert'), (b, 'bp_instance', r->>'id', 'ref');
    out := out || jsonb_build_object('workday_id', wid, 'outcome', 'loaded');
  end loop;

  for r in select * from jsonb_array_elements(coalesce(p->'delegations', '[]')) loop
    wid := r->>'id_key'; why := null;
    if coalesce(wid, '') = '' then
      raise exception 'core_load_inflight: a delegation needs its Workday id' using errcode = 'invalid_parameter_value';
    end if;
    if exists (select 1 from @s.event_log e where e.event_type = 'inbox.delegated' and e.load_batch_id is not null
               and e.payload->>'workday_id' = wid) then
      out := out || jsonb_build_object('workday_id', wid, 'outcome', 'already_loaded');
      continue;
    end if;
    rng := (r->>'valid_during')::daterange;
    dl := @s.cutover_ref('worker', r->>'delegator_workday_id');
    de := @s.cutover_ref('worker', r->>'delegate_workday_id');
    if dl is null or de is null then why := 'the delegator or the delegate was not loaded';
    elsif dl = de then why := 'the delegation does not name two different people';
    elsif rng is null or isempty(rng) or upper_inf(rng) or lower_inf(rng) then why := 'the delegation has no dated range';
    elsif exists (select 1 from @s.bp_task x join @s.bp_instance i on i.id = x.bp_instance_id
                  where x.assignee_person_id = dl and x.status = 'open' and x.step_type in ('approval', 'review')
                    and (i.initiator_person_id = de or @s.inbox_subject_person(i.id) = de)) then
      why := 'the delegate has a request waiting for the delegator';
    end if;
    if why is not null then
      out := out || jsonb_build_object('workday_id', wid, 'outcome', 're_raise', 'reason', why);
      continue;
    end if;
    insert into @s.event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service)
    values ('inbox.delegated', 'person', dl, lower(rng),
            jsonb_build_object('delegate', de, 'from', lower(rng), 'to', upper(rng) - 1, 'bp_types', r->'bp_types',
                               'workday_id', wid), 'load')
    returning id into ev;
    insert into @s.task_delegation (delegator_person_id, delegate_person_id, valid_during, bp_types, event_id)
    values (dl, de, rng, (select array_agg(x) from jsonb_array_elements_text(case when jsonb_typeof(r->'bp_types') = 'array'
                                                                                then r->'bp_types' end) x), ev)
    returning id into did;
    insert into @s.load_batch_row (load_batch_id, table_name, row_key, op) values (b, 'task_delegation', did::text, 'insert');
    out := out || jsonb_build_object('workday_id', wid, 'outcome', 'loaded');
  end loop;
  return jsonb_build_object('results', out);
exception when others then
  declare st text; cn text; msg text;
  begin
    get stacked diagnostics st = returned_sqlstate, cn = constraint_name, msg = message_text;
    raise exception using errcode = st, message = msg, constraint = coalesce(cn, '');
  end;
end $f$;
$body$;
begin
  execute replace(replace(body, '@s', quote_ident(current_schema())), '@n', quote_literal(current_schema()));
end $migration$;

comment on function core_load_inflight(jsonb) is 'INT-026: carry the job changes and delegations still open in Workday at cutover into the approvals inbox, under an open load batch, by a cutover loader login.';
revoke execute on function cutover_load_batch(), cutover_ref(text, text), core_load_inflight(jsonb) from public;
grant execute on function core_load_inflight(jsonb) to core_cutover_loader;
