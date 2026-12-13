-- SEC-011 slice 3: the retention job (docs/decisions/SEC-011-erasure-and-retention.md, decision 5).
--
-- Before: a leaver past the retention period, or a rejected candidate past theirs, stayed until a privacy officer
-- happened to look them up and run core_erase by hand. Nothing found them and nothing recorded that anyone looked.
--
-- After:
-- * retention_due(limit) lists who is past their period and held by nothing: a person all of whose employments
--   ended at least core_retention_employment_years() ago, and a denied, cancelled or rescinded hire that names no
--   existing person, rejected at least core_retention_candidate_months() ago. Each is checked with core_erase_scope,
--   the same holds an erasure applies (a live employment, an open process, an unpaid payment, version 1 history),
--   so the job never proposes what core_erase would refuse. A person who never had an employment (an emergency
--   contact) is never proposed: nothing starts their period.
--   The check costs a call per subject, so one run looks at no more than 1,000. That must not let old subjects
--   with a hold that never lifts keep newer ones from ever being looked at: the one lasting hold (events written
--   before chain text version 2, 0067) is left out in the query itself, so those subjects use none of the 1,000;
--   the other holds end by themselves (a process closes, a payment is paid). The last row of the list says how
--   many subjects were looked at and how many of them were held, and the run's event carries both, so a queue
--   that is mostly held shows in the log instead of looking like "nothing due".
-- * retention_propose_job(dry_run, batch) is the only way a scheduler uses it. It never erases. Service sessions
--   only (SEC-029): the login must be the registered account's (privacy-retention). In order:
--     - the policy must list job/propose_retention as a rule completion (rule R-RETAIN-001);
--     - core_service_gate with no rows: the account is live and holds the command, or the call is refused;
--     - a kill switch on all, the rule or the command stops it; the stop is logged and nothing is proposed;
--     - it takes at most `batch` subjects (50 by default, at most 200) that are due, not held, not in a batch still
--       waiting, and not in a batch a privacy officer denied in the last 30 days;
--     - core_service_gate with that count checks the account's and the command's row ceilings;
--     - it opens one retention_batch process with one review task for the privacy_officer role: ids, public ids
--       and the date each period ended, never a name.
--   Every call, proposing or not, appends svc.<account>.retention_run with the counts, those two included.
-- * A privacy officer decides the task in the inbox, as a person (an agent cannot decide; a service account cannot
--   decide). On approval the decision hook retention_batch_decided runs core_erase_plan and core_erase for each
--   subject as that officer, so every gate of 0067 applies again at that moment: a subject that gained a hold
--   since the proposal, the officer's own record, or one the officer acted in is skipped with the reason, and the
--   rest are erased. A denial erases nothing. Either way one retention.batch_decided event records the decision,
--   how many were erased and each skip with its reason. A skipped subject is proposed again by a later run.
-- * Deleting by rule without a person stays out until the schedule's legal bases are confirmed (the decision record).
-- No new table: the batch is the process's input (ids and dates), its outcome the event.

insert into bp_definition (bp_type, version, active, input_schema, steps) values
  ('retention_batch', 1, true,
   '{"type":"object","required":["items"],"properties":{"items":{"type":"array","items":{"type":"object","required":["kind","id"],"properties":{"kind":{"enum":["person","candidate"]},"id":{"type":"string"},"public_id":{"type":"string"},"period_ended":{"type":"string","format":"date"}}}},"proposed_by":{"type":"string"}}}',
   '[{"key":"privacy_review","type":"review","role":"privacy_officer"}]');

insert into event_reason_code (code, source, label) values
  ('retention', 'core 0070', 'Retention period ended; batch approved by a privacy officer');

-- Who is past their period and held by nothing, oldest first. Owner's rights; not granted.
create function retention_due(p_limit int default 50, p_scan int default 1000)
returns table (kind text, subject_id uuid, public_id text, period_ended date, more boolean, scanned int, held int)
language plpgsql stable security definer as $$
declare c record; s record; n int := 0; looked int := 0; kept int := 0; cut boolean := false;
begin
  for c in
    select x.kind, x.id, x.public_id, x.ended from (
      select 'person'::text as kind, p.id, p.public_id,
             (max(e.termination_date) + make_interval(years => core_retention_employment_years()))::date as ended
      from person p join employment e on e.person_id = p.id
      where not exists (select 1 from erasure_register r where r.kind = 'person' and r.subject_id = p.id)
      group by p.id, p.public_id
      having bool_and(e.status = 'terminated' and e.termination_date is not null)
         and max(e.termination_date) <= current_date - make_interval(years => core_retention_employment_years())
      union all
      select 'candidate', b.id, null,
             (coalesce(greatest((select max(t.decided_at) from bp_task t where t.bp_instance_id = b.id),
                                (select max(v.recorded_at) from event_log v where v.bp_instance_id = b.id)), b.created_at)
              + make_interval(months => core_retention_candidate_months()))::date
      from bp_instance b
      where b.bp_type = 'hire' and b.status in ('denied', 'cancelled', 'rescinded')
        and b.input -> 'request' -> 'person' ->> 'person_id' is null
        and b.input <> '{"erased": true}'::jsonb
        and not exists (select 1 from erasure_register r where r.kind = 'candidate' and r.subject_id = b.id)) x
    where x.ended <= current_date
      -- The hold that never lifts (core_erase_scope's v1_history): an event about them linked into the chain before
      -- text version 2. Left out here so such subjects do not use up the scan below. This covers events on the
      -- person, their employments and the hire itself; core_erase_scope stays the authority for the rest.
      and not exists (
        select 1 from event_log v join audit_chain a on a.log = 'event_log' and a.row_id = v.id
        where a.text_version = 1
          and case x.kind
                when 'person' then v.subject_id = x.id or v.subject_id in (select e.id from employment e where e.person_id = x.id)
                else v.bp_instance_id = x.id or v.subject_id = x.id end)
      -- Not in a batch still waiting for a decision, nor in one denied in the last 30 days.
      and not exists (
        select 1 from bp_instance q, jsonb_array_elements(q.input -> 'items') it
        where q.bp_type = 'retention_batch' and it ->> 'id' = x.id::text
          and (q.status in ('draft', 'in_progress')
               or (q.status = 'denied' and exists (select 1 from bp_task t where t.bp_instance_id = q.id
                                                    and t.decided_at > now() - interval '30 days'))))
    order by x.ended, x.id
  loop
    if looked >= p_scan or n >= p_limit then
      cut := true;
      exit;
    end if;
    looked := looked + 1;
    s := core_erase_scope(c.kind, c.id);
    if jsonb_array_length(s.holds) = 0 then
      n := n + 1;
      kind := c.kind; subject_id := c.id; public_id := c.public_id; period_ended := c.ended; more := false;
      scanned := null; held := null;
      return next;
    else
      kept := kept + 1;
    end if;
  end loop;
  -- Always a last row, with no subject: whether the list was cut, how many were looked at and how many were held.
  kind := null; subject_id := null; public_id := null; period_ended := null; more := cut; scanned := looked; held := kept;
  return next;
end $$;
comment on function retention_due(int, int) is
  'SEC-011: people and rejected candidates past their retention period with no hold (the holds of core_erase_scope), not already in a waiting or recently denied batch, oldest first. Subjects held for good by version 1 history are left out in the query. The last row has no subject: more = true when the limit or the scan cap cut the list, scanned = how many subjects were checked, held = how many of those a hold kept back. Internal to retention_propose_job.';

create function retention_propose_job(p_dry_run boolean default false, p_batch int default 50) returns jsonb
language plpgsql volatile security definer as $$
declare
  me text := core_service_account();
  cmd autonomy_command;
  off text;
  gate jsonb;
  items jsonb := '[]';
  more boolean := false;
  scanned int := 0;
  held int := 0;
  n int;
  people int;
  inst uuid;
  task uuid;
  ev bigint;
  x record;
begin
  if me is null then
    raise exception 'retention_propose_job: not a service session (connect as the registered account''s login, SEC-029)'
      using errcode = 'insufficient_privilege';
  end if;
  if p_batch is null or p_batch not between 1 and 200 then
    raise exception 'retention_propose_job: batch must be 1 to 200 subjects' using errcode = 'invalid_parameter_value';
  end if;
  select * into cmd from autonomy_command where command_id = 'job/propose_retention';
  if not found or cmd.tier <> 'rule_completed' or cmd.rule_id is null then
    raise exception 'retention_propose_job: job/propose_retention is not a rule completion in the autonomy policy (tier %)', cmd.tier
      using errcode = 'insufficient_privilege';
  end if;
  -- The account must be live and hold the command before anything is written, even a stop.
  gate := core_service_gate(cmd.command_id, 0, 0);
  if not (gate ->> 'ok')::boolean then
    raise exception 'retention_propose_job: % (%)', gate ->> 'reason', gate ->> 'code' using errcode = 'insufficient_privilege';
  end if;
  off := core_autonomy_off(cmd.command_id, cmd.rule_id, null, true);
  if off is not null then
    ev := core_service_append_event('svc.' || me || '.retention_run', 'retention_batch', null, current_date,
                                    jsonb_build_object('stopped_by', off, 'dry_run', p_dry_run));
    return jsonb_build_object('ok', false, 'code', 'SWITCHED_OFF', 'switch', off, 'account', me, 'event_id', ev);
  end if;
  -- One run at a time: two runs must not propose the same people in two batches.
  perform pg_advisory_xact_lock(hashtext('retention_propose_job'));
  for x in select * from retention_due(p_batch) loop
    if x.kind is null then                          -- the last row: the scan's own counts
      more := x.more; scanned := x.scanned; held := x.held;
    else
      items := items || jsonb_build_object('kind', x.kind, 'id', x.subject_id, 'public_id', x.public_id, 'period_ended', x.period_ended);
    end if;
  end loop;
  n := jsonb_array_length(items);
  people := (select count(*) from jsonb_array_elements(items) i where i ->> 'kind' = 'person');
  if n > 0 and not p_dry_run then
    gate := core_service_gate(cmd.command_id, n, 0);
    if not (gate ->> 'ok')::boolean then
      raise exception 'retention_propose_job: % (%)', gate ->> 'reason', gate ->> 'code' using errcode = 'insufficient_privilege';
    end if;
    insert into bp_instance (bp_type, bp_version, subject_type, subject_id, input, status, effective_date)
    values ('retention_batch', 1, 'retention_batch', null, jsonb_build_object('items', items, 'proposed_by', me),
            'in_progress', current_date)
    returning id into inst;
    insert into bp_task (bp_instance_id, step_key, step_type, assignee_role, status, summary, diff, context, waiting_on, owning_role)
    values (inst, 'privacy_review', 'review', 'privacy_officer', 'open',
            format('Retention: %s past the retention period (%s, %s). Approve to erase them, deny to keep them for now.',
                   case n when 1 then '1 record is' else n || ' records are' end,
                   case people when 1 then '1 leaver' else people || ' leavers' end,
                   case n - people when 1 then '1 rejected candidate' else (n - people) || ' rejected candidates' end),
            items,
            jsonb_build_object('label', 'Retention schedule (security/privacy/retention.csv)',
              'figures', jsonb_build_array(jsonb_build_object('label', 'Leavers', 'value', people),
                                           jsonb_build_object('label', 'Rejected candidates', 'value', n - people)),
              'result', 'On approval each record is erased under your name; one with a hold, your own, or one you acted in is skipped and stays.'),
            'approver', 'privacy_officer')
    returning id into task;
  end if;
  ev := core_service_append_event('svc.' || me || '.retention_run', 'retention_batch', inst, current_date,
          jsonb_build_object('due', n, 'people', people, 'candidates', n - people, 'proposed', case when inst is null then 0 else n end,
                             'more', more, 'scanned', scanned, 'held', held, 'dry_run', p_dry_run, 'bp_instance_id', inst));
  return jsonb_build_object('ok', true, 'account', me, 'due', n, 'people', people, 'candidates', n - people,
                            'proposed', case when inst is null then 0 else n end, 'more', more, 'scanned', scanned,
                            'held', held, 'dry_run', p_dry_run,
                            'bp_instance_id', inst, 'task_id', task, 'event_id', ev,
                            'expires_on', (select expires_on from service_account where name = me),
                            'rotate_secret_by', (select rotate_secret_by from service_account where name = me));
end $$;
comment on function retention_propose_job(boolean, int) is
  'SEC-011/SEC-029: the scheduled retention job. Proposes the people and rejected candidates past their period, at most `batch` a call, as one inbox task for a privacy officer; it never erases. Service sessions only; command job/propose_retention as a rule completion, its kill switch and ceilings; logs every call as svc.<account>.retention_run with the counts, including how many subjects were checked and how many a hold kept back.';

-- The decision hook: runs in the deciding officer's session, inside inbox_decide's transaction.
create function retention_batch_decided(p_task uuid) returns void language plpgsql volatile security definer as $$
declare
  t bp_task; i bp_instance; it jsonb; plan jsonb; done jsonb;
  erased jsonb := '[]'; skipped jsonb := '[]'; why text;
begin
  select * into t from bp_task where id = p_task;
  select * into i from bp_instance where id = t.bp_instance_id;
  if i.bp_type is distinct from 'retention_batch' or t.step_key <> 'privacy_review' then
    return;
  end if;
  if core_person_id() is null or core_via_agent() is not null or not core_has_role('privacy_officer') then
    raise exception 'retention batch: a privacy officer decides it, as a person' using errcode = 'insufficient_privilege';
  end if;
  if t.status = 'sent_back' then
    raise exception 'retention batch: approve or deny it; there is nobody to send it back to' using errcode = 'invalid_parameter_value';
  end if;
  if t.status = 'approved' then
    for it in select x from jsonb_array_elements(i.input -> 'items') x loop
      -- Each subject in its own block: a hold or a gate that refuses one leaves the others to go.
      begin
        plan := core_erase_plan(it ->> 'kind', (it ->> 'id')::uuid);
        if not (plan ->> 'erasable')::boolean then
          skipped := skipped || jsonb_build_object('kind', it ->> 'kind', 'id', it ->> 'id',
            'why', (select string_agg(h ->> 'hold', ',' order by h ->> 'hold') from jsonb_array_elements(plan -> 'holds') h));
        else
          done := core_erase(it ->> 'kind', (it ->> 'id')::uuid,
                             'Retention period ended; batch ' || i.id || ' approved by a privacy officer', plan ->> 'token');
          erased := erased || jsonb_build_object('kind', it ->> 'kind', 'id', it ->> 'id', 'erasure_id', done -> 'erasure_id');
        end if;
      exception when insufficient_privilege or no_data_found or invalid_parameter_value or check_violation then
        -- The gate's own words (they name no one): the officer's own record, one they acted in, a subject gone.
        get stacked diagnostics why = message_text;
        skipped := skipped || jsonb_build_object('kind', it ->> 'kind', 'id', it ->> 'id', 'why', left(why, 200));
      end;
    end loop;
  end if;
  perform core_append_event('retention.batch_decided', 'bp_instance', i.id, current_date,
            jsonb_build_object('decision', t.status, 'proposed', jsonb_array_length(i.input -> 'items'),
                               'erased', erased, 'skipped', skipped), null, 'retention');
end $$;
comment on function retention_batch_decided(uuid) is
  'SEC-011: the decision hook of a retention batch. On approval runs core_erase_plan and core_erase for each subject as the deciding privacy officer (every hold and gate applies again), skipping with a reason what cannot go; writes retention.batch_decided with the outcome. A denial erases nothing.';

do $$ declare f text; begin
  foreach f in array array['retention_due(int, int)', 'retention_propose_job(boolean, int)', 'retention_batch_decided(uuid)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function retention_propose_job(boolean, int) to core_service;

insert into bp_decision_hook (bp_type, step_key, handler, purpose)
values ('retention_batch', 'privacy_review', 'retention_batch_decided(uuid)',
        'SEC-011: on approval erase each subject of the batch as the deciding privacy officer, skipping what is held; record the outcome');
