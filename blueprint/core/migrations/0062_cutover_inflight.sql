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
-- * A job change goes through hr_event_plan as on submit (0026): blocked changes are re-raised; the input is stored as
--   {request, route} so hr_event_apply and its route guard hold on approval; the approver sees the same diff and checks;
--   every route step is posted as the plan assigns it. The requester must hold a role that could start the change for
--   the subject (and at any new team or position), and must not be the subject; the Workday approver must be the plan's
--   manager-step assignee, or someone they delegated to in Workday with that delegation carried in the same call.
--   Anything else is re-raised: the loader never chooses who raised or who approves a change.
-- * Segregation of duties as the inbox applies it (0020): a carried approval is never assigned to the person it is
--   about or to whoever raised it, nor to someone who has left, and a delegation meets inbox_delegate's limits (a current
--   employee, at most a year, starting within a year, and not handing the delegate a decision on their own request that
--   waits for the delegator), checked against what is open after the instances.
-- * Only change_job is carried here, and this function refuses any other process. Finance documents are re-raised by
--   cutover/load.py: staging does not yet carry draft documents, and only FIN-021's routing may start their approval.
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

-- Could this person start p_bp_type for someone in these orgs? hr_can_initiate (0026) for a named person instead of
-- the signed-in one: a role in bp_action_policy, held through a position they hold today, whose scope reaches the orgs.
create function @s.cutover_can_initiate(p_person uuid, p_bp_type text, p_orgs uuid[]) returns boolean language sql stable
security definer set search_path = pg_catalog, pg_temp as $f$
  select exists (
    select 1 from @s.employment e
    join @s.assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
    join @s.position h on h.id = a.position_id
    join @s.role_assignment ra on ra.position_id = a.position_id and ra.valid_during @> current_date and ra.scope <> 'segment'
    join @s.bp_action_policy pol on pol.role_code = ra.role_code and pol.bp_type = p_bp_type and pol.action = 'initiate'
    join @s.role_definition d on d.code = ra.role_code and d.implicit_scope is null
    where e.person_id = p_person and e.status in ('active', 'on_leave')
      and case ra.scope
            when 'all' then true
            when 'org' then coalesce(ra.org_unit_id, h.supervisory_org_id) = any(p_orgs)
            when 'org_subtree' then exists (select 1 from @s.org_closure c
                                            where c.ancestor_id = coalesce(ra.org_unit_id, h.supervisory_org_id)
                                              and c.descendant_id = any(p_orgs))
            else false end)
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
  dl uuid; de uuid; rng daterange; did bigint; plan jsonb; diff jsonb; ctx jsonb; st jsonb; tid uuid; mgr uuid; routed uuid; norm uuid; dest uuid;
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
    elsif not exists (select 1 from @s.employment e where e.id = emp and e.status in ('active', 'on_leave')) then
      why := 'the person it is about has left';
    elsif approver is null then why := 'the approver was not loaded';
    elsif not exists (select 1 from @s.employment e where e.person_id = approver and e.status in ('active', 'on_leave')) then
      why := 'the approver has left';
    elsif r->>'initiator_workday_id' is null then why := 'the extract does not name who raised it';
    elsif init is null then why := 'the requester was not loaded';
    elsif approver = subj or approver = init then why := 'the approver is the person it is about or who raised it';
    elsif init = subj then why := 'the change was raised by the person it is about';
    -- The requester must be someone who could raise this change in the blueprint (hr_event's access check, 0026).
    elsif not @s.cutover_can_initiate(init, 'change_job', array(select @s.core_person_orgs(subj))) then
      why := 'whoever raised it holds no role that could start this change';
    end if;
    -- The request, with every Workday id it names turned into the blueprint row the migration loaded. Org units, locations
    -- included, are keyed as 'organization' (the HR loader, 0047), so the org type is checked here.
    inp := jsonb_build_object('employment_id', emp, 'effective_date', coalesce(q->>'effective_date', r->>'effective_date'));
    for k, obj in select * from (values ('position', 'position'), ('job_profile', 'job_profile'),
                                        ('supervisory_org', 'organization'), ('location', 'organization')) v(k, obj) loop
      continue when not q ? k or why is not null;
      ref := @s.cutover_ref(obj, q->>k);
      if ref is not null and k in ('supervisory_org', 'location')
         and not exists (select 1 from @s.org_unit o where o.id = ref
                         and o.org_type = case k when 'location' then 'location' else 'supervisory' end) then
        ref := null;
      end if;
      if ref is null then
        why := format('the %s it names was not loaded', replace(k, '_', ' '));
      else
        inp := inp || jsonb_build_object(k || '_id', ref);
        -- Moving someone into another team or position needs initiate rights there too, as hr_event checks it.
        dest := case k when 'supervisory_org' then ref
                       when 'position' then (select x.supervisory_org_id from @s.position x where x.id = ref) end;
        if dest is not null and not @s.cutover_can_initiate(init, 'change_job', array[dest]) then
          why := 'whoever raised it holds no role that could move the person there';
        end if;
      end if;
    end loop;
    inp := inp || jsonb_strip_nulls(jsonb_build_object('fte', q->'fte', 'time_type', q->'time_type', 'pay', q->'pay', 'reason', q->'reason'));
    -- The blueprint's own checks and route, as hr_event runs them on submit (core 0026): a change they block is
    -- re-raised. The route is stored as hr_event stores it, so the apply-time guard holds, and every step (the manager
    -- step, an HR partner's grade review for pay outside the grade) goes to whoever the plan assigns it to. The access
    -- check runs above for the requester (cutover_can_initiate), since there is no signed-in session here.
    if why is null then
      begin
        plan := @s.hr_event_plan('change_job', inp, init, false);
      exception when others then
        plan := null;
      end;
      if plan is null or coalesce((plan->>'blocked')::boolean, false) then
        why := 'the blueprint''s checks refuse the change as it stands';
      elsif not exists (select 1 from jsonb_array_elements(plan->'route') x where x->>'step_key' = 'manager_approval') then
        why := 'the blueprint routes the change without a manager step';
      else
        -- The Workday approver must be who the blueprint routes the manager step to, or someone that person delegated
        -- to in Workday with the delegation carried in this same call. Any other approver is a routing difference.
        select (x->>'assignee_person_id')::uuid, (x->>'normal_assignee_person_id')::uuid into routed, norm
          from jsonb_array_elements(plan->'route') x where x->>'step_key' = 'manager_approval' limit 1;
        if routed is null then
          why := 'the blueprint finds nobody to route the manager step to';
        elsif approver is distinct from routed and approver is distinct from norm
              and not exists (select 1 from jsonb_array_elements(coalesce(p->'delegations', '[]')) g
                              where @s.cutover_ref('worker', g->>'delegator_workday_id') in (routed, norm)
                                and @s.cutover_ref('worker', g->>'delegate_workday_id') = approver
                                and (jsonb_typeof(g->'bp_types') is distinct from 'array'
                                     or g->'bp_types' ? 'change_job')) then
          why := 'the Workday approver is not who the blueprint routes the change to';
        elsif routed = subj or routed = init then
          why := 'the approver is the person it is about or who raised it';
        end if;
      end if;
    end if;
    if why is not null then
      out := out || jsonb_build_object('workday_id', wid, 'outcome', 're_raise', 'reason', why);
      continue;
    end if;
    -- What the approver sees, as hr_event shows it: each field before and after, and the checks.
    diff := (select coalesce(jsonb_agg(jsonb_build_object('field', c->>'field', 'label', c->>'label', 'before', c->'from', 'after', c->'to')), '[]')
             from jsonb_array_elements(plan->'changes') c);
    ctx := jsonb_build_object('label', 'Checks before approval',
      'figures', (select coalesce(jsonb_agg(jsonb_build_object('label', w->>'rule_id', 'value', w->>'message', 'severity', w->>'severity',
                                                               'threshold', w->'threshold')), '[]') from jsonb_array_elements(plan->'warnings') w),
      'result', case when jsonb_array_length(coalesce(plan->'warnings', '[]')) = 0 then 'No warnings'
                     else jsonb_array_length(plan->'warnings') || ' warning(s): '
                          || (select string_agg(w->>'rule_id', ', ') from jsonb_array_elements(plan->'warnings') w) end);
    insert into @s.bp_instance (id, bp_type, bp_version, subject_type, subject_id, initiator_person_id, input, status, effective_date)
    values ((r->>'id')::uuid, 'change_job', 1, 'employment', emp, init,
            jsonb_build_object('request', inp, 'route', (select jsonb_agg(x->>'step_key') from jsonb_array_elements(plan->'route') x)),
            'in_progress', (plan->>'effective_date')::date);
    insert into @s.event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service, bp_instance_id)
    values ('migration.inflight', 'employment', emp, (plan->>'effective_date')::date,
            jsonb_build_object('workday_id', wid, 'workday_kind', 'job_change'), 'load', (r->>'id')::uuid);
    for st in select x from jsonb_array_elements(plan->'route') x loop
      if st->>'step_key' = 'manager_approval' then
        tid := (t->>'id')::uuid; mgr := routed;
      else
        tid := gen_random_uuid(); mgr := (st->>'assignee_person_id')::uuid;
      end if;
      insert into @s.bp_task (id, bp_instance_id, step_key, step_type, assignee_role, assignee_person_id, status, summary,
                              diff, context, waiting_on, owning_role, normal_assignee_person_id, fallback_reason, requester_written)
      values (tid, (r->>'id')::uuid, st->>'step_key', st->>'type', case when mgr is null then st->>'role' end, mgr, 'open',
              coalesce(plan->>'summary', 'Job change') || ' (carried over from Workday at cutover)', diff, ctx,
              case when st->>'role' = 'hr_partner' then 'hr_partner' else 'approver' end, st->>'role',
              case when st->>'step_key' = 'manager_approval' then null else (st->>'normal_assignee_person_id')::uuid end,
              case when st->>'step_key' = 'manager_approval' then null else st->>'fallback_reason' end, true);
      insert into @s.load_batch_row (load_batch_id, table_name, row_key, op) values (b, 'bp_task', tid::text, 'insert');
    end loop;
    insert into @s.external_ref (system, object, external_id, internal_id) values ('workday', 'bp_instance', wid, (r->>'id')::uuid);
    insert into @s.load_batch_row (load_batch_id, table_name, row_key, op) values
      (b, 'bp_instance', r->>'id', 'insert'), (b, 'bp_instance', r->>'id', 'ref');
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
    -- bp_types is null (every process) or a non-empty array of known process types; anything else is refused, never
    -- widened to every process. cutover/inflight.py re-raises a delegation Workday scoped to some processes.
    if r ? 'bp_types' and jsonb_typeof(r->'bp_types') <> 'null'
       and (jsonb_typeof(r->'bp_types') <> 'array' or jsonb_array_length(r->'bp_types') = 0
            or exists (select 1 from jsonb_array_elements(r->'bp_types') x
                       where jsonb_typeof(x) <> 'string'
                          or not exists (select 1 from @s.bp_definition d where d.bp_type = x #>> '{}'))) then
      raise exception 'core_load_inflight: bp_types must be null (every process) or a list of known process types'
        using errcode = 'invalid_parameter_value';
    end if;
    rng := (r->>'valid_during')::daterange;
    dl := @s.cutover_ref('worker', r->>'delegator_workday_id');
    de := @s.cutover_ref('worker', r->>'delegate_workday_id');
    if dl is null or de is null then why := 'the delegator or the delegate was not loaded';
    elsif dl = de then why := 'the delegation does not name two different people';
    elsif rng is null or isempty(rng) or upper_inf(rng) or lower_inf(rng) then why := 'the delegation has no dated range';
    elsif upper(rng) - lower(rng) > 366 or lower(rng) > current_date + 365 then
      why := 'the delegation runs longer than a year or starts more than a year ahead, which the inbox does not allow';
    elsif not exists (select 1 from @s.employment e where e.person_id = de and e.status in ('active', 'on_leave')) then
      why := 'the delegate is not a current employee';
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
revoke execute on function cutover_load_batch(), cutover_ref(text, text), cutover_can_initiate(uuid, text, uuid[]),
  core_load_inflight(jsonb) from public;
grant execute on function core_load_inflight(jsonb) to core_cutover_loader;
