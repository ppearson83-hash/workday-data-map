-- HR-012 slice 2, migration 0063: the merit cycle, a worksheet per org that becomes bulk draft pay changes.
--
-- A manager, HR partner or HR admin opens a cycle for an org and an effective date (merit_cycle_open). It holds one
-- line per person in the org subtree with base pay in the cycle's currency (merit_line), leaving out the opener and
-- anyone whose pay the opener may not see. The opener types proposed amounts (merit_line_set); the worksheet
-- (merit_worksheet) shows each line as HR-012 slice 1's plan does: pay against the grade, the rise, compa-ratio and
-- the warnings. merit_cycle_budget shows the budget, the proposed spend and what remains; merit_cycle_summary shows
-- the effect by HR-017 worker category, with small cohorts suppressed (SEC-010). Nothing about anyone's pay changes
-- while the cycle is a draft.
--
-- Submitting is a process, compensation_review, on HR-002's rails: hr_event('compensation_review', {cycle_id,
-- override_reason}, dry_run, key). The dry run checks every changed line with request_compensation_change's own rules
-- (hr_pay_plan, reason 'merit'): who may change that person's pay, never one's own, the grade, the review limit. It
-- refuses a cycle over budget, or with no budget, unless the submitter records an override reason, and it refuses a
-- reciprocal pair (a line for someone whose own open cycle has a line for the submitter) and a line for anyone who
-- would approve the cycle. The route: the opener's manager, then an HR partner when any line needs the pay review or
-- the budget was overridden. On approval each changed line becomes one pay.changed event (reason merit, the cycle's
-- process as its bp_instance, so its approvers are on record) with its compensation rows, as a single pay change is.
--
-- The budget comes from Finance through a hook (merit_budget_hook): the core never reads fin_* tables, since the
-- Finance schema loads after it. With no hook, or no budget for the org, the budget is unknown and submitting needs
-- an override.

-- ---------------------------------------------------------------------------------------------------------------
-- The cycle and its lines.
create table merit_cycle (
  id uuid primary key default gen_random_uuid(),
  org_unit_id uuid not null references org_unit,
  effective_date date not null,
  currency char(3) not null references currency,
  opened_by uuid not null references person,
  opened_at timestamptz not null default now(),
  status text not null default 'open' check (status in ('open', 'submitted', 'approved', 'denied', 'cancelled')),
  bp_instance_id uuid references bp_instance,
  budget numeric(16,2) check (budget is null or budget <> 'NaN'),
  budget_source text check (budget_source is null or length(budget_source) between 1 and 200),
  spend numeric(16,2) check (spend is null or spend <> 'NaN'),
  override_reason text check (override_reason is null or length(btrim(override_reason)) between 3 and 500),
  override_by uuid references person);
create unique index merit_cycle_one_live on merit_cycle (org_unit_id, effective_date) where status in ('open', 'submitted');
comment on table merit_cycle is 'A merit cycle (HR-012): one org, one effective date and currency, opened by one person. Its lines are drafts until the compensation_review process it is submitted through is approved. Written only by the merit_* functions and hr_event.';
comment on column merit_cycle.id is 'Cycle id.';
comment on column merit_cycle.org_unit_id is 'The org whose subtree the cycle covers.';
comment on column merit_cycle.effective_date is 'The date the merit increases take effect.';
comment on column merit_cycle.currency is 'The currency of the base pay the cycle covers (ISO 4217).';
comment on column merit_cycle.opened_by is 'The person who opened it; only they edit and submit it.';
comment on column merit_cycle.opened_at is 'When it was opened.';
comment on column merit_cycle.status is 'open (being edited), submitted (waiting for approval), approved (applied), denied or cancelled.';
comment on column merit_cycle.bp_instance_id is 'The compensation_review process it was submitted through.';
comment on column merit_cycle.budget is 'The merit budget for the org at submission (from merit_budget_hook), annual, in the cycle currency; null when unknown.';
comment on column merit_cycle.budget_source is 'Where the budget came from (the hook function), or why there is none.';
comment on column merit_cycle.spend is 'The proposed annual spend at submission: the sum of the annualised increases.';
comment on column merit_cycle.override_reason is 'Why the cycle was submitted over budget or with no budget, as the submitter recorded it.';
comment on column merit_cycle.override_by is 'Who recorded the override (the submitter).';

create table merit_line (
  cycle_id uuid not null references merit_cycle,
  employment_id uuid not null references employment,
  proposed_amount numeric(14,2) check (proposed_amount is null or (proposed_amount > 0 and proposed_amount <> 'NaN')),
  note text check (note is null or length(note) <= 500),
  set_by uuid references person,
  set_at timestamptz,
  event_id bigint references event_log,
  primary key (cycle_id, employment_id));
create index merit_line_employment on merit_line (employment_id);
comment on table merit_line is 'One person in a merit cycle (HR-012; class: compensation): the proposed new annual base pay, null for no change. Becomes a pay.changed event when the cycle is approved.';
comment on column merit_line.cycle_id is 'The cycle.';
comment on column merit_line.employment_id is 'The employment whose base pay is proposed.';
comment on column merit_line.proposed_amount is 'The proposed base pay from the cycle''s effective date, in the cycle currency and the current pay frequency; null for no change.';
comment on column merit_line.note is 'The opener''s note on the proposal.';
comment on column merit_line.set_by is 'Who last set the proposal (the opener).';
comment on column merit_line.set_at is 'When the proposal was last set.';
comment on column merit_line.event_id is 'The pay.changed event the approved line became.';

-- Finance fills the budget: one row naming a function (org uuid, effective date, currency text) returning numeric,
-- the annual merit budget for that org, or null when there is none. Owner only, like bp_decision_hook.
create table merit_budget_hook (
  id boolean primary key default true check (id),
  handler regprocedure not null,
  purpose text not null check (length(purpose) between 3 and 500),
  created_at timestamptz not null default now());
comment on table merit_budget_hook is 'HR-012: the module function that gives the merit budget for an org (Finance, FIN-014). One row; owner only.';
comment on column merit_budget_hook.id is 'Always true: there is one hook.';
comment on column merit_budget_hook.handler is 'The function: (uuid org, date effective date, text currency) returns numeric, SECURITY DEFINER.';
comment on column merit_budget_hook.purpose is 'What the budget is, in plain words.';
comment on column merit_budget_hook.created_at is 'When the hook was registered.';

create function merit_budget_hook_check() returns trigger language plpgsql as $$
begin
  if not exists (select 1 from pg_proc p where p.oid = new.handler and p.pronargs = 3
                 and p.proargtypes[0] = 'uuid'::regtype and p.proargtypes[1] = 'date'::regtype
                 and p.proargtypes[2] = 'text'::regtype and p.prorettype = 'numeric'::regtype and p.prosecdef) then
    raise exception 'merit_budget_hook: % must take (uuid, date, text), return numeric and be SECURITY DEFINER', new.handler
      using errcode = '22023';
  end if;
  return new;
end $$;
create trigger merit_budget_hook_check before insert or update on merit_budget_hook
  for each row execute function merit_budget_hook_check();

insert into sensitivity_register (table_name, class, person_column) values ('merit_line', 'compensation', 'employment_id');

-- The process: the opener's manager, then an HR partner when the pay review applies, then the commit.
insert into bp_definition (bp_type, version, active, input_schema, steps) values
  ('compensation_review', 1, true,
   '{"type":"object","required":["cycle_id"],"properties":{"cycle_id":{"type":"string"},"override_reason":{"type":"string"},"reason":{"type":"string"}}}',
   '[{"key":"manager_approval","type":"approval","role":"manager"},{"key":"pay_review","type":"approval","role":"hr_partner","condition":"pay_review"},{"key":"commit","type":"system","handler":"hr_event_apply"}]');
insert into bp_action_policy (bp_type, action, role_code) values
  ('compensation_review', 'initiate', 'manager'), ('compensation_review', 'initiate', 'hr_partner'),
  ('compensation_review', 'initiate', 'hr_admin');

-- ---------------------------------------------------------------------------------------------------------------
-- Access. A cycle is seen by its opener, by whoever holds compensation_review's initiate role over its org, and by
-- the people its process asks to decide. A line is pay: read under the compensation grant (AI-045 set form), and each
-- read is logged (SEC-008). Nobody writes either table directly.
create function merit_cycle_visible(p_cycle uuid) returns boolean language sql stable security definer as $$
  select exists (
    select 1 from merit_cycle c
    where c.id = p_cycle and core_person_id() is not null
      and (c.opened_by = core_person_id()
           or hr_can_initiate('compensation_review', array[c.org_unit_id])
           or exists (select 1 from bp_task t where t.bp_instance_id = c.bp_instance_id
                      and core_person_id() in (t.assignee_person_id, t.decided_by))))
$$;
comment on function merit_cycle_visible(uuid) is 'HR-012: whether the signed-in person may see a merit cycle: its opener, an initiator of compensation_review over its org, or a decider of its process.';

alter table merit_cycle enable row level security;
alter table merit_cycle force row level security;
alter table merit_line enable row level security;
alter table merit_line force row level security;
alter table merit_budget_hook enable row level security;
alter table merit_budget_hook force row level security;
revoke all on merit_cycle, merit_line, merit_budget_hook from public;
grant select on merit_line to core_app;
-- The budget and spend columns are pay totals: read through merit_cycle_budget, which shows them only to a reader of
-- every line.
grant select (id, org_unit_id, effective_date, currency, opened_by, opened_at, status, bp_instance_id, override_reason,
              override_by) on merit_cycle to core_app;
create policy merit_cycle_read on merit_cycle for select to core_app using (merit_cycle_visible(id));
create policy merit_line_read on merit_line for select to core_app
  -- One WHEN, as SEC-008 and the SEC-014 gate require; the first condition hides a worker's own draft line.
  using (case when (not coalesce((select e.person_id from employment e where e.id = employment_id) = core_person_id() and event_id is null, false))
                   and ((employment_id is not null and (select core_reads_all('compensation')))
                        or employment_id in (select core_readable_employments('compensation')))
              then core_log.core_note_read_employment(employment_id, 'compensation'::text) else false end);

-- ---------------------------------------------------------------------------------------------------------------
-- Helpers.
create function merit_annual_factor(p_frequency text) returns numeric language sql immutable as $$
  select case p_frequency when 'annual' then 1 when 'semiannual' then 2 when 'quarterly' then 4 when 'monthly' then 12
                          when 'semimonthly' then 24 when 'biweekly' then 26 when 'weekly' then 52 end::numeric
$$;
comment on function merit_annual_factor(text) is 'HR-012: periods in a year for a pay frequency; null for daily and hourly, which a merit cycle leaves out.';

-- The opener's cycle, locked, or an error that does not say whether the cycle exists.
create function merit_my_open_cycle(p_cycle uuid) returns merit_cycle language plpgsql volatile security definer as $$
declare c merit_cycle;
begin
  if core_person_id() is null then
    raise exception 'merit: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'merit: a merit cycle is edited by the person, not by an agent (human_only); an agent may read the worksheet'
      using errcode = 'insufficient_privilege';
  end if;
  select * into c from merit_cycle where id = p_cycle for update;
  if c.id is null or c.opened_by <> core_person_id() then
    raise exception 'merit: no merit cycle % of yours', p_cycle using errcode = 'insufficient_privilege';
  end if;
  if c.status <> 'open' then
    raise exception 'merit: cycle % is %, so it can no longer be changed', p_cycle, c.status using errcode = 'invalid_parameter_value';
  end if;
  return c;
end $$;

-- Someone whose own open or submitted cycle has a line for p_person, or whose cycle approved in the last twelve months
-- changed p_person's pay, or who requested a pay change, a one-time payment or a job change with pay for p_person in that
-- time (pending or approved): a line for them in p_person's cycle, or a pay change by p_person for them, would let two people
-- raise each other's pay, at once or one after the other.
create function merit_reciprocal(p_person uuid, p_subject uuid) returns boolean language sql stable security definer as $$
  select exists (
    select 1 from merit_cycle c join merit_line l on l.cycle_id = c.id join employment e on e.id = l.employment_id
    where c.opened_by = p_subject and e.person_id = p_person
      and (c.status in ('open', 'submitted')
           or (c.status = 'approved' and l.event_id is not null and c.opened_at > now() - interval '12 months')))
  or exists (
    select 1 from bp_instance i join employment e on e.id = (i.input -> 'request' ->> 'employment_id')::uuid
    where i.initiator_person_id = p_subject and e.person_id = p_person
      and (i.bp_type in ('request_compensation_change', 'request_one_time_payment')
           or (i.bp_type = 'change_job' and jsonb_typeof(i.input -> 'request' -> 'pay') = 'object'))
      and i.status in ('in_progress', 'approved', 'completed') and i.created_at > now() - interval '12 months')
$$;

-- The merit budget for an org from the hook: (amount, source).
create function merit_budget(p_org uuid, p_effective date, p_currency text, out amount numeric, out source text)
language plpgsql stable security definer as $$
declare h regprocedure; nsp name; fn name;
begin
  select k.handler into h from merit_budget_hook k;
  if h is null then
    source := 'no budget hook: Finance has not registered one';
    return;
  end if;
  select n.nspname, p.proname into nsp, fn from pg_proc p join pg_namespace n on n.oid = p.pronamespace where p.oid = h;
  if fn is null then
    source := 'the budget hook function no longer exists';
    return;
  end if;
  execute format('select %I.%I($1, $2, $3)', nsp, fn) into amount using p_org, p_effective, p_currency;
  source := nsp || '.' || fn || case when amount is null then ': no budget for this org' else '' end;
end $$;
comment on function merit_budget(uuid, date, text) is 'HR-012: the annual merit budget for an org from merit_budget_hook (Finance), and where it came from; amount null when unknown.';

-- One line as a request_compensation_change input.
create function merit_line_input(c merit_cycle, l merit_line, p_amount numeric) returns jsonb language sql immutable as $$
  select jsonb_build_object('employment_id', l.employment_id, 'effective_date', c.effective_date, 'component', 'base',
                            'pay', jsonb_build_object('amount', p_amount, 'currency', c.currency), 'reason_code', 'merit')
$$;

-- ---------------------------------------------------------------------------------------------------------------
-- Open a cycle: one line per person in the org subtree with base pay in the currency on the effective date.
create function merit_cycle_open(p_org uuid, p_effective date, p_currency text default null) returns uuid
language plpgsql volatile security definer as $$
declare me uuid := core_person_id(); ccy text; cid uuid; n int;
begin
  if me is null then
    raise exception 'merit: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'merit: a merit cycle is opened by the person, not by an agent (human_only)' using errcode = 'insufficient_privilege';
  end if;
  if p_org is null or not exists (select 1 from org_unit where id = p_org)
     or not hr_can_initiate('compensation_review', array[p_org]) then
    raise exception 'merit: no org % where you may run a merit cycle', p_org using errcode = 'insufficient_privilege';
  end if;
  if p_effective is null then
    raise exception 'merit: the effective date is required' using errcode = 'invalid_parameter_value';
  end if;
  -- The currency most of the org is paid in, unless one is named.
  ccy := hr_pay_currency(coalesce(p_currency, (
    select c.currency from assignment a join org_closure x on x.descendant_id = a.supervisory_org_id and x.ancestor_id = p_org
      join compensation c on c.employment_id = a.employment_id and c.component = 'base' and c.valid_during @> p_effective
                         and upper_inf(c.recorded_during)
    where a.valid_during @> p_effective and upper_inf(a.recorded_during)
    group by c.currency order by count(*) desc, c.currency limit 1)));
  perform pg_advisory_xact_lock(hashtext('merit:' || p_org || ':' || p_effective));
  if exists (select 1 from merit_cycle where org_unit_id = p_org and effective_date = p_effective and status in ('open', 'submitted')) then
    raise exception 'merit: there is already a merit cycle for this org on %', p_effective using errcode = 'unique_violation';
  end if;
  insert into merit_cycle (org_unit_id, effective_date, currency, opened_by) values (p_org, p_effective, ccy, me)
  returning id into cid;
  -- Never the opener; never anyone whose pay the opener may not see or whose own open cycle has a line for the opener;
  -- only pay that can be annualised.
  insert into merit_line (cycle_id, employment_id)
  select distinct cid, e.id
  from assignment a
  join org_closure x on x.descendant_id = a.supervisory_org_id and x.ancestor_id = p_org
  join employment e on e.id = a.employment_id and e.status = 'active'
  join compensation c on c.employment_id = e.id and c.component = 'base' and c.valid_during @> p_effective
                     and upper_inf(c.recorded_during) and c.currency = ccy and merit_annual_factor(c.frequency) is not null
  where a.valid_during @> p_effective and upper_inf(a.recorded_during)
    and e.person_id <> me
    and core_can_employment(e.id, 'compensation')
    and not merit_reciprocal(me, e.person_id);
  get diagnostics n = row_count;
  if n = 0 then
    raise exception 'merit: nobody in this org has base pay in % on % that you may change', ccy, p_effective
      using errcode = 'invalid_parameter_value';
  end if;
  return cid;
end $$;
comment on function merit_cycle_open(uuid, date, text) is
  'HR-012: open a merit cycle for an org subtree on an effective date (currency: the one most of the org is paid in, unless named). One line per person with base pay in that currency whose pay you may see, never yourself. Returns the cycle id.';

-- Set or clear one proposal (null: no change for this person).
create function merit_line_set(p_cycle uuid, p_employment uuid, p_amount numeric, p_note text default null) returns jsonb
language plpgsql volatile security definer as $$
declare c merit_cycle; l merit_line; amt numeric;
begin
  c := merit_my_open_cycle(p_cycle);
  select * into l from merit_line where cycle_id = c.id and employment_id = p_employment for update;
  if l.cycle_id is null then
    raise exception 'merit: employment % is not in this cycle', p_employment using errcode = 'invalid_parameter_value';
  end if;
  amt := case when p_amount is not null then hr_pay_amount(p_amount::text, 'amount') end;
  update merit_line set proposed_amount = amt, note = nullif(btrim(p_note), ''), set_by = core_person_id(), set_at = now()
  where cycle_id = c.id and employment_id = p_employment;
  return (select to_jsonb(w) from merit_worksheet(c.id) w where w.employment_id = p_employment);
end $$;
comment on function merit_line_set(uuid, uuid, numeric, text) is
  'HR-012: set the proposed base pay of one person in your open merit cycle (null for no change), with an optional note. Returns the worksheet row.';

create function merit_cycle_cancel(p_cycle uuid) returns void language plpgsql volatile security definer as $$
declare c merit_cycle;
begin
  c := merit_my_open_cycle(p_cycle);
  update merit_cycle set status = 'cancelled' where id = c.id;
end $$;
comment on function merit_cycle_cancel(uuid) is 'HR-012: cancel your open merit cycle; nothing was applied.';

-- ---------------------------------------------------------------------------------------------------------------
-- The worksheet: one row per line whose pay you may read, as request_compensation_change's plan sees it. A cycle you
-- may not see gives no rows. Every row read is logged (SEC-008).
create function merit_worksheet(p_cycle uuid)
returns table (employment_id uuid, person_id uuid, name text, public_id text, worker_number text, team text, job text,
               worker_category text, grade text, grade_min numeric, grade_max numeric, currency text, frequency text,
               current_amount numeric, proposed_amount numeric, change_pct numeric, compa_ratio numeric,
               outside_grade boolean, review_reasons jsonb, warnings jsonb, blocked boolean, note text, event_id bigint)
language plpgsql stable security definer as $$
declare c merit_cycle; l merit_line; plan jsonb; cur numeric; changed boolean;
begin
  select * into c from merit_cycle m where m.id = p_cycle;
  if c.id is null or not merit_cycle_visible(c.id) then
    return;
  end if;
  for l in select m.* from merit_line m join employment e on e.id = m.employment_id join person p on p.id = e.person_id
           where m.cycle_id = c.id order by p.public_id loop
    if not core_can_employment(l.employment_id, 'compensation') then
      continue;
    end if;
    perform core_log.core_note_read_employment(l.employment_id, 'compensation');
    select x.amount into cur from compensation x where x.employment_id = l.employment_id and x.component = 'base'
      and x.valid_during @> c.effective_date and upper_inf(x.recorded_during);
    changed := l.proposed_amount is not null and l.proposed_amount is distinct from cur;
    plan := hr_pay_plan('request_compensation_change', merit_line_input(c, l, coalesce(l.proposed_amount, cur, 1)), c.opened_by, false);
    employment_id := l.employment_id;
    person_id := (plan -> 'person' ->> 'person_id')::uuid;
    name := plan -> 'person' ->> 'name';
    public_id := plan -> 'person' ->> 'public_id';
    worker_number := plan -> 'person' ->> 'worker_number';
    team := plan -> 'person' ->> 'team';
    select j.title, wc.code into job, worker_category
    from assignment a join job_profile j on j.id = a.job_profile_id
    left join job_profile_category jc on jc.job_profile_id = j.id and jc.valid_during @> c.effective_date
    left join worker_category wc on wc.code = jc.category_code and wc.valid_during @> c.effective_date
    where a.employment_id = l.employment_id and a.valid_during @> c.effective_date and upper_inf(a.recorded_during);
    grade := plan -> 'pay' ->> 'grade';
    grade_min := (plan -> 'pay' ->> 'min')::numeric;
    grade_max := (plan -> 'pay' ->> 'max')::numeric;
    currency := plan -> 'pay' ->> 'currency';
    frequency := plan -> 'pay' ->> 'frequency';
    current_amount := cur;
    proposed_amount := l.proposed_amount;
    change_pct := case when changed then (plan -> 'pay' ->> 'change_pct')::numeric end;
    compa_ratio := (plan -> 'pay' ->> 'compa_ratio')::numeric;
    outside_grade := coalesce((plan -> 'pay' ->> 'outside_grade')::boolean, false);
    review_reasons := case when changed then plan -> 'pay' -> 'review_reasons' else '[]' end;
    -- An unchanged line is not a change, so "nothing would change" is not a warning on the worksheet.
    warnings := (select coalesce(jsonb_agg(w), '[]') from jsonb_array_elements(plan -> 'warnings') w
                 where w ->> 'rule_id' <> 'HR-012-NO-REVIEWER'
                   and (changed or w ->> 'rule_id' not in ('HR-012-NO-CHANGE', 'HR-012-PAY-DECREASE', 'HR-012-INCREASE-OVER-LIMIT')));
    blocked := changed and exists (select 1 from jsonb_array_elements(warnings) w where w ->> 'severity' = 'error');
    note := l.note;
    event_id := l.event_id;
    return next;
  end loop;
end $$;
comment on function merit_worksheet(uuid) is
  'HR-012: the merit worksheet, one row per person whose pay you may read: current and proposed base pay, the rise, the grade range, compa-ratio, out-of-grade flag, why an HR partner would review it, and the warnings. Empty for a cycle you may not see. Each row read is logged (SEC-008).';

-- Budget, proposed spend and what remains, over the lines whose pay you may read.
create function merit_cycle_budget(p_cycle uuid) returns jsonb language plpgsql stable security definer as $$
declare c merit_cycle; b_amount numeric; b_source text; spend numeric := 0; lines int := 0; seen int := 0; changed int := 0; r record;
begin
  select * into c from merit_cycle m where m.id = p_cycle;
  if c.id is null or not merit_cycle_visible(c.id) then
    return null;
  end if;
  for r in select l.employment_id, l.proposed_amount, x.amount, x.frequency
           from merit_line l
           left join compensation x on x.employment_id = l.employment_id and x.component = 'base'
                                   and x.valid_during @> c.effective_date and upper_inf(x.recorded_during)
           where l.cycle_id = c.id loop
    lines := lines + 1;
    if not core_can_employment(r.employment_id, 'compensation') then
      continue;
    end if;
    perform core_log.core_note_read_employment(r.employment_id, 'compensation');
    seen := seen + 1;
    if r.proposed_amount is not null and r.proposed_amount is distinct from r.amount then
      changed := changed + 1;
      spend := spend + (r.proposed_amount - coalesce(r.amount, 0)) * coalesce(merit_annual_factor(r.frequency), 0);
    end if;
  end loop;
  if c.status = 'open' then
    select x.amount, x.source into b_amount, b_source from merit_budget(c.org_unit_id, c.effective_date, c.currency) x;
  else
    b_amount := c.budget; b_source := c.budget_source;
  end if;
  -- Budget and spend are pay totals: only for a reader who may read every line (a one-line cycle's spend is a raise).
  if seen < lines then
    return jsonb_build_object('cycle_id', c.id, 'status', c.status, 'currency', c.currency, 'effective_date', c.effective_date,
      'budget', null, 'budget_source', null, 'spend', null, 'remaining', null, 'over_budget', null, 'partial', true,
      'lines', lines, 'lines_counted', seen, 'lines_changed', changed, 'override_reason', c.override_reason);
  end if;
  return jsonb_build_object('cycle_id', c.id, 'status', c.status, 'currency', c.currency, 'effective_date', c.effective_date,
    'budget', round(b_amount, 2), 'budget_source', b_source, 'spend', round(spend, 2), 'partial', false,
    'remaining', round(b_amount - spend, 2), 'over_budget', b_amount is null or spend > b_amount,
    'lines', lines, 'lines_counted', seen, 'lines_changed', changed,
    'override_reason', c.override_reason);
end $$;
comment on function merit_cycle_budget(uuid) is
  'HR-012: the merit budget of a cycle''s org (from Finance''s hook while open; as recorded at submission after), the proposed annual spend over the lines whose pay you may read, and what remains. Null for a cycle you may not see.';

-- ---------------------------------------------------------------------------------------------------------------
-- The pay-gap impact summary by HR-017 worker category (grade alone is not the comparator). Only lines whose pay you
-- may read count, so every figure is one you could add up from rows you see; the sex split also needs the statutory
-- grant (legal sex) for every person counted, otherwise it is left out. Small cohorts are suppressed all the same
-- (SEC-010, rpt_suppress): a category under core_suppression_min, and a sex within a category, with the cells
-- needed so that none can be worked out from the total.
create function merit_cycle_summary(p_cycle uuid) returns jsonb language plpgsql stable security definer as $$
declare
  c merit_cycle; rows_ jsonb; cats jsonb := '[]'; out jsonb := '[]'; cat record; sexes jsonb; cell jsonb;
  with_sex boolean; counted int; f jsonb; m jsonb;
begin
  select * into c from merit_cycle x where x.id = p_cycle;
  if c.id is null or not merit_cycle_visible(c.id) then
    return null;
  end if;
  -- One row per line whose pay you may read (each read logged): category, legal sex, annual pay now and proposed.
  select coalesce(jsonb_agg(jsonb_build_object('category', coalesce(wc.code, '(none)'), 'sex', coalesce(s.legal_sex, 'not_known'),
                                               'cur', x.amount * merit_annual_factor(x.frequency),
                                               'prop', coalesce(l.proposed_amount, x.amount) * merit_annual_factor(x.frequency))), '[]')
    into rows_
  from merit_line l
  join employment e on e.id = l.employment_id
  join compensation x on x.employment_id = l.employment_id and x.component = 'base' and x.valid_during @> c.effective_date
                     and upper_inf(x.recorded_during)
  left join assignment a on a.employment_id = l.employment_id and a.valid_during @> c.effective_date and upper_inf(a.recorded_during)
  left join job_profile_category jc on jc.job_profile_id = a.job_profile_id and jc.valid_during @> c.effective_date
  left join worker_category wc on wc.code = jc.category_code and wc.valid_during @> c.effective_date
  left join person_statutory s on s.person_id = e.person_id
  where l.cycle_id = c.id
    and case when core_can_employment(l.employment_id, 'compensation')
             then core_log.core_note_read_employment(l.employment_id, 'compensation') is not null else false end;
  counted := jsonb_array_length(rows_);
  -- The sex split needs legal sex readable for every person counted.
  with_sex := counted > 0 and not exists (
    select 1 from merit_line l join employment e on e.id = l.employment_id
    where l.cycle_id = c.id and core_can_employment(l.employment_id, 'compensation') and not core_can(e.person_id, 'statutory'));

  for cat in select r ->> 'category' category, count(*) n, avg((r ->> 'cur')::numeric) cur, avg((r ->> 'prop')::numeric) prop
             from jsonb_array_elements(rows_) r group by 1 order by 1 loop
    cats := cats || jsonb_build_object('category', cat.category, 'n', cat.n, 'average_current', round(cat.cur, 0),
                                       'average_proposed', round(cat.prop, 0),
                                       'average_rise_pct', round((cat.prop - cat.cur) / nullif(cat.cur, 0) * 100, 1));
  end loop;
  for cell in select x from jsonb_array_elements(rpt_suppress(cats)) x loop
    if with_sex and not (cell ->> 'suppressed')::boolean then
      sexes := rpt_suppress((select coalesce(jsonb_agg(jsonb_build_object('sex', q.sex, 'n', q.n, 'average_current', round(q.cur, 0),
                                                                           'average_proposed', round(q.prop, 0)) order by q.sex), '[]')
                             from (select r ->> 'sex' sex, count(*) n, avg((r ->> 'cur')::numeric) cur, avg((r ->> 'prop')::numeric) prop
                                   from jsonb_array_elements(rows_) r where r ->> 'category' = cell ->> 'category' group by 1) q));
      select x into f from jsonb_array_elements(sexes) x where x ->> 'sex' = 'female' and not (x ->> 'suppressed')::boolean;
      select x into m from jsonb_array_elements(sexes) x where x ->> 'sex' = 'male' and not (x ->> 'suppressed')::boolean;
      -- The gap as the EU directive states it: (men's average - women's average) / men's average.
      cell := cell || jsonb_build_object('by_sex', sexes,
        'gap_current_pct', round(((m ->> 'average_current')::numeric - (f ->> 'average_current')::numeric)
                                 / nullif((m ->> 'average_current')::numeric, 0) * 100, 1),
        'gap_proposed_pct', round(((m ->> 'average_proposed')::numeric - (f ->> 'average_proposed')::numeric)
                                  / nullif((m ->> 'average_proposed')::numeric, 0) * 100, 1));
      f := null; m := null;
    end if;
    out := out || jsonb_build_array(cell);
  end loop;
  return jsonb_build_object('cycle_id', c.id, 'currency', c.currency, 'annual', true, 'lines_counted', counted,
    'lines', (select count(*) from merit_line where cycle_id = c.id), 'by_sex_shown', with_sex,
    'by_sex_note', case when not with_sex then 'The split by sex needs the statutory grant for everyone counted.' end,
    'min_cohort', core_suppression_min(), 'categories', out);
end $$;
comment on function merit_cycle_summary(uuid) is
  'HR-012: the pay-gap impact of a merit cycle by worker category of equal value (HR-017): people, average annual pay now and proposed, the average rise, and, for a reader with the statutory grant for everyone counted, the same by legal sex with the gap before and after. Cohorts under core_suppression_min are suppressed (SEC-010). Only lines whose pay you may read count. Null for a cycle you may not see.';

-- ---------------------------------------------------------------------------------------------------------------
-- HR-012 slice 1's plan (0058), unchanged but for one thing: when no HR partner other than the requester, the person
-- paid and the first approver can review, it adds the error HR-012-NO-REVIEWER instead of raising. A merit line is
-- checked with this plan, and its own one-line route is not used (the cycle has its route), so the worksheet and the
-- cycle plan drop that rule for a line.
create or replace function hr_pay_plan(p_type text, p_input jsonb, p_initiator uuid, p_check_access boolean)
returns jsonb language plpgsql stable security definer as $$
declare
  inp jsonb := coalesce(p_input, '{}');
  v int; d date; emp employment; per person; cur assignment; j job_profile; g pay_grade; comp compensation; base compensation;
  rsn pay_change_reason; comp_key text; amt numeric; ccy text; freq text; outside boolean := false; pct numeric;
  limit_pct int; cutoff int; annual numeric; orgs uuid[]; org_name text; who text; summary text; label text;
  warns jsonb := '[]'; changes jsonb := '[]'; route jsonb := '[]'; review jsonb := '[]'; st jsonb; a record; person_json jsonb;
  approvers uuid[];
begin
  if p_type not in ('request_compensation_change', 'request_one_time_payment') then
    raise exception 'hr_event: % is not a pay process', p_type using errcode = 'invalid_parameter_value';
  end if;
  if p_initiator is null then
    raise exception 'hr_event: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  select max(version) into v from bp_definition where bp_type = p_type and active;
  select value into cutoff from hr_event_setting where key = 'payroll_cutoff_day';
  select value into limit_pct from hr_event_setting
  where key = case p_type when 'request_compensation_change' then 'pay_change_review_pct' else 'one_time_payment_review_pct' end;

  -- An employment whose pay you may not change looks the same as one that does not exist. Starting it needs the
  -- initiate role over the person's orgs and the compensation grant over the person: nobody proposes pay they may not see.
  select * into emp from employment where id = (inp ->> 'employment_id')::uuid;
  if emp.id is null or (p_check_access and (emp.person_id = p_initiator
       or not hr_can_initiate(p_type, array(select core_person_orgs(emp.person_id)))
       or not core_can_employment(emp.id, 'compensation'))) then
    raise exception 'hr_event: no employment % whose pay you may change', inp ->> 'employment_id'
      using errcode = 'insufficient_privilege';
  end if;
  -- The plan returns the person's current pay (amount, change, grade range): a read of their compensation that the
  -- SEC-008 log records, as a table read would be. Re-planning at approval (p_check_access false) is not a read.
  if p_check_access then
    perform core_log.core_note_read_employment(emp.id, 'compensation');
  end if;
  d := (inp ->> case p_type when 'request_one_time_payment' then 'payment_date' else 'effective_date' end)::date;
  if d is null then
    raise exception 'hr_event: % is required', case p_type when 'request_one_time_payment' then 'payment_date' else 'effective_date' end
      using errcode = 'invalid_parameter_value';
  end if;
  select * into rsn from pay_change_reason r where r.code = inp ->> 'reason_code' and r.active and p_type = any (r.applies_to);
  if rsn.code is null then
    raise exception 'hr_event: reason_code must be one of %',
      (select string_agg(r.code, ', ' order by r.code) from pay_change_reason r where r.active and p_type = any (r.applies_to))
      using errcode = 'invalid_parameter_value';
  end if;
  select * into per from person where id = emp.person_id;
  orgs := array(select core_person_orgs(emp.person_id));
  select * into cur from assignment x where x.employment_id = emp.id and x.valid_during @> d and upper_inf(x.recorded_during);
  if cur.id is null then
    warns := warns || hr_rule('HR-012-NO-ASSIGNMENT', null, 'error', jsonb_build_object('date', d),
                              'There is no job on ' || d || ' to pay (before the hire date, or after the employment ended).');
  end if;
  if emp.hire_date is not null and d < emp.hire_date then
    warns := warns || hr_rule('HR-012-BEFORE-HIRE', 'DQ-01', 'error', jsonb_build_object('hire_date', emp.hire_date),
                              'The date is before the hire date ' || emp.hire_date || '.');
  end if;
  -- 0063: two people do not raise each other's pay, by pay changes or merit cycles in either order.
  if merit_reciprocal(p_initiator, emp.person_id) then
    warns := warns || hr_rule('HR-012-RECIPROCAL', null, 'error', '{}',
                              per.preferred_name || ' has proposed or made a pay change for you in the last twelve months, so the two of you may not raise each other''s pay; ask someone else to propose it.');
  end if;
  select * into j from job_profile where id = cur.job_profile_id;
  select * into g from pay_grade where code = j.pay_grade;
  select * into base from compensation c where c.employment_id = emp.id and c.component = 'base'
    and c.valid_during @> d and upper_inf(c.recorded_during);

  if p_type = 'request_compensation_change' then
    comp_key := coalesce(nullif(btrim(inp ->> 'component'), ''), 'base');
    if comp_key not in ('base', 'allowance', 'bonus_target', 'hourly') then
      raise exception 'hr_event: component is base, allowance, bonus_target or hourly' using errcode = 'invalid_parameter_value';
    end if;
    amt := hr_pay_amount(inp -> 'pay' ->> 'amount', 'pay.amount');
    select * into comp from compensation c where c.employment_id = emp.id and c.component = comp_key
      and c.valid_during @> d and upper_inf(c.recorded_during);
    if exists (select 1 from compensation c where c.employment_id = emp.id and c.component = comp_key
               and upper_inf(c.recorded_during) and lower(c.valid_during) > d) then
      warns := warns || hr_rule('HR-012-PLANNED-PAY', null, 'error', jsonb_build_object('date', d),
                                'A later change to this pay is already planned. Change or rescind it first.');
    end if;
    ccy := hr_pay_currency(coalesce(inp -> 'pay' ->> 'currency', comp.currency, case when comp_key = 'base' then g.currency end, base.currency));
    freq := coalesce(inp -> 'pay' ->> 'frequency', comp.frequency, case when comp_key = 'base' then g.frequency end,
                     case when comp_key = 'hourly' then 'hourly' else 'annual' end);
    if freq not in ('annual','semiannual','quarterly','monthly','semimonthly','biweekly','weekly','daily','hourly') then
      raise exception 'hr_event: pay.frequency % is not a pay frequency', freq using errcode = 'invalid_parameter_value';
    end if;
    if comp.id is not null and amt = comp.amount and ccy = comp.currency and freq = comp.frequency then
      warns := warns || hr_rule('HR-012-NO-CHANGE', null, 'error', '{}', 'Nothing would change.');
    end if;
    -- Base pay against the grade of the job held on the date.
    if comp_key = 'base' then
      if g.code is null then
        warns := warns || hr_rule('HR-012-NO-GRADE', 'RW-03', 'info', '{}',
                                  'Job ' || coalesce(j.title, '?') || ' has no pay grade, so pay is not checked against a range.');
      elsif g.currency <> ccy or g.frequency <> freq then
        review := review || '"grade_not_comparable"'::jsonb;
        warns := warns || hr_rule('HR-012-GRADE-NOT-COMPARABLE', 'RW-03', 'warning',
                                  jsonb_build_object('grade', g.code, 'currency', g.currency, 'frequency', g.frequency),
                                  'Grade ' || g.code || ' is in ' || g.currency || ' ' || g.frequency || '; pay is ' || ccy || ' ' || freq
                                  || ', so it cannot be checked against the range: an HR partner also approves.');
      elsif amt > g.max_amount or amt < g.min_amount then
        outside := true;
        review := review || '"outside_grade"'::jsonb;
        warns := warns || hr_rule('HR-012-PAY-OUTSIDE-GRADE', 'RW-03', 'warning',
                                  jsonb_build_object('grade', g.code, 'min', g.min_amount, 'max', g.max_amount, 'currency', g.currency,
                                                     'frequency', g.frequency),
                                  'Pay ' || hr_money(amt) || ' ' || ccy || ' is '
                                  || case when amt > g.max_amount then 'above the maximum ' || hr_money(g.max_amount)
                                          else 'below the minimum ' || hr_money(g.min_amount) end
                                  || ' of grade ' || g.code || ': an HR partner also approves.');
      end if;
    end if;
    -- Against the current amount of the same component.
    if comp.id is null or comp.currency <> ccy or comp.frequency <> freq then
      review := review || '"not_comparable"'::jsonb;
      warns := warns || hr_rule('HR-012-NOT-COMPARABLE', null, 'warning',
                                jsonb_build_object('component', comp_key, 'limit_pct', limit_pct),
                                case when comp.id is null then 'There is no current ' || replace(comp_key, '_', ' ') || ' pay to compare with'
                                     else 'The current ' || replace(comp_key, '_', ' ') || ' pay is in ' || comp.currency || ' ' || comp.frequency end
                                || ', so the size of the change cannot be checked: an HR partner also approves.');
    elsif amt <> comp.amount then
      pct := round((amt - comp.amount) / comp.amount * 100, 1);
      if pct < 0 then
        review := review || '"decrease"'::jsonb;
        warns := warns || hr_rule('HR-012-PAY-DECREASE', null, 'warning', jsonb_build_object('change_pct', pct),
                                  'Pay goes down by ' || abs(pct) || '%: an HR partner also approves. Check the person has agreed in writing.');
      elsif pct > limit_pct then
        review := review || '"increase_over_limit"'::jsonb;
        warns := warns || hr_rule('HR-012-INCREASE-OVER-LIMIT', null, 'warning',
                                  jsonb_build_object('change_pct', pct, 'limit_pct', limit_pct),
                                  'A rise of ' || pct || '% is above the ' || limit_pct || '% limit: an HR partner also approves.');
      end if;
    end if;
    label := case comp_key when 'base' then 'Base pay' when 'allowance' then 'Allowance' when 'bonus_target' then 'Bonus target'
                           else 'Hourly rate' end;
    if comp.id is null or amt is distinct from comp.amount or ccy is distinct from comp.currency or freq is distinct from comp.frequency then
      changes := jsonb_build_array(jsonb_build_object('field', 'pay', 'label', label,
        'from', case when comp.id is not null then hr_money(comp.amount) || ' ' || comp.currency || ' ' || comp.frequency end,
        'to', hr_money(amt) || ' ' || ccy || ' ' || freq || coalesce(' (' || case when pct > 0 then '+' else '' end || pct || '%)', '')));
    end if;
  else
    amt := hr_pay_amount(inp ->> 'amount', 'amount');
    ccy := hr_pay_currency(coalesce(inp ->> 'currency', base.currency, g.currency));
    annual := base.amount * case base.frequency when 'annual' then 1 when 'semiannual' then 2 when 'quarterly' then 4
                                                when 'monthly' then 12 when 'semimonthly' then 24 when 'biweekly' then 26
                                                when 'weekly' then 52 end;
    if annual is null or base.currency <> ccy then
      review := review || '"not_comparable"'::jsonb;
      warns := warns || hr_rule('HR-012-NOT-COMPARABLE', null, 'warning', jsonb_build_object('limit_pct', limit_pct),
                                'There is no annual base pay in ' || ccy || ' to compare with, so the size of the payment cannot be checked: an HR partner also approves.');
    else
      pct := round(amt / annual * 100, 1);
      if pct > limit_pct then
        review := review || '"payment_over_limit"'::jsonb;
        warns := warns || hr_rule('HR-012-PAYMENT-OVER-LIMIT', null, 'warning',
                                  jsonb_build_object('pct_of_annual_base', pct, 'limit_pct', limit_pct),
                                  'The payment is ' || pct || '% of annual base pay, above the ' || limit_pct || '% limit: an HR partner also approves.');
      end if;
    end if;
    if exists (select 1 from one_time_payment o where o.employment_id = emp.id and o.pay_date = d and o.amount = amt
               and o.reason_code = rsn.code and upper_inf(o.recorded_during)) then
      warns := warns || hr_rule('HR-012-POSSIBLE-DUPLICATE', null, 'warning', '{}',
                                'The same payment, for the same reason on the same date, has already been made.');
    end if;
    changes := jsonb_build_array(jsonb_build_object('field', 'one_time_payment', 'label', 'One-time payment (' || rsn.label || ')',
      'from', null, 'to', hr_money(amt) || ' ' || ccy || coalesce(' (' || pct || '% of annual base pay)', '')));
  end if;

  -- Dates, as for a job change.
  if d < current_date then
    warns := warns || hr_rule('HR-002-BACKDATED', null, 'warning', jsonb_build_object('today', current_date),
                              'Back-dated: effective ' || d || ', before today. Payroll may need a retro adjustment.');
  end if;
  if d <= (date_trunc('month', current_date) + interval '1 month - 1 day')::date
     and extract(day from current_date) > cutoff then
    warns := warns || hr_rule('HR-002-AFTER-CUTOFF', null, 'warning', jsonb_build_object('payroll_cutoff_day', cutoff),
                              'Past this month''s payroll cut-off (day ' || cutoff || '): the change reaches pay next month.');
  end if;

  -- The approval route, from the definition: the pay review step only when a reason for it was found.
  for st in select x from bp_definition dd, jsonb_array_elements(dd.steps) x
            where dd.bp_type = p_type and dd.version = v and x ->> 'type' in ('approval', 'review') loop
    if st ->> 'condition' is not null and not (st ->> 'condition' = 'pay_review' and jsonb_array_length(review) > 0) then
      continue;
    end if;
    if st ->> 'role' = 'manager' then
      select * into a from resolve_approver('manager', emp.id, p_initiator, current_date) limit 1;
      approvers := array_append(approvers, a.assignee_person_id);
      route := route || jsonb_build_object('step_key', st ->> 'key', 'type', st ->> 'type', 'role', 'manager',
        'assignee_person_id', a.assignee_person_id,
        'assignee', (select preferred_name || ' (' || public_id || ')' from person where id = a.assignee_person_id),
        'normal_assignee_person_id', a.normal_assignee_person_id, 'fallback_reason', a.fallback_reason);
    else
      -- The review is a second person: never the requester, the person paid, or the manager who approves first. When
      -- nobody else holds the role, the plan says so and is blocked (0063: it used to raise, which also stopped a merit
      -- worksheet from showing the line).
      begin
        select * into a from hr_role_approver(st ->> 'role', orgs,
                                             array_remove(array[p_initiator, per.id] || coalesce(approvers, '{}'), null)) limit 1;
      exception when invalid_parameter_value then
        warns := warns || hr_rule('HR-012-NO-REVIEWER', null, 'error', jsonb_build_object('role', st ->> 'role'),
                                  'Nobody other than the requester, the person paid and the manager approving holds the '
                                  || replace(st ->> 'role', '_', ' ') || ' role for this person, so the pay review cannot be posted.');
        continue;
      end;
      route := route || jsonb_build_object('step_key', st ->> 'key', 'type', st ->> 'type', 'role', st ->> 'role',
        'assignee_person_id', a.assignee_person_id,
        'assignee', (select preferred_name || ' (' || public_id || ', ' || replace(st ->> 'role', '_', ' ') || ')'
                     from person where id = a.assignee_person_id),
        'fallback_reason', a.fallback_reason, 'because', review);
    end if;
  end loop;

  org_name := (select name from org_unit where id = cur.supervisory_org_id);
  person_json := jsonb_build_object('person_id', per.id, 'name', per.preferred_name, 'public_id', per.public_id,
                                    'worker_number', emp.worker_number, 'employment_id', emp.id, 'team', org_name);
  who := per.preferred_name || ' (' || per.public_id || coalesce(', ' || emp.worker_number, '') || ', ' || coalesce(org_name, 'no team') || ')';
  summary := case p_type when 'request_compensation_change' then 'Change pay for ' else 'One-time payment to ' end
    || who || case p_type when 'request_compensation_change' then ' from ' else ' on ' end || to_char(d, 'FMDD Mon YYYY') || ': '
    || coalesce((select string_agg(c ->> 'label' || ' ' || coalesce(c ->> 'from', '-') || ' -> ' || coalesce(c ->> 'to', '-'), '; ')
                 from jsonb_array_elements(changes) c), 'no change')
    || '. Reason: ' || rsn.label
    || '. Approval: ' || coalesce((select string_agg(r ->> 'assignee', ', then ') from jsonb_array_elements(route) r), 'none')
    || case when exists (select 1 from jsonb_array_elements(warns) w where w ->> 'severity' <> 'info')
            then '. Warnings: ' || (select string_agg(w ->> 'rule_id', ', ') from jsonb_array_elements(warns) w where w ->> 'severity' <> 'info')
            else '' end || '.';

  return jsonb_build_object(
    'bp_type', p_type, 'bp_version', v, 'effective_date', d, 'person', person_json, 'summary', summary,
    'changes', changes, 'reason_code', rsn.code,
    'before', null,
    'after', jsonb_build_object('supervisory_org_id', cur.supervisory_org_id, 'position_id', cur.position_id,
                                'job_profile_id', cur.job_profile_id),
    'pay', jsonb_build_object(
             'component', coalesce(comp_key, 'one_time_payment'), 'amount', amt, 'currency', ccy, 'frequency', freq,
             'changing', true, 'current_amount', comp.amount, 'change_pct', pct,
             'grade', case when comp_key = 'base' then g.code end,
             'min', case when comp_key = 'base' then g.min_amount end, 'mid', case when comp_key = 'base' then g.mid_amount end,
             'max', case when comp_key = 'base' then g.max_amount end,
             'compa_ratio', case when comp_key = 'base' and g.code is not null and g.currency = ccy and g.frequency = freq
                                 then round(amt / g.mid_amount, 3) end,
             'outside_grade', outside, 'review_reasons', review, 'review_limit_pct', limit_pct),
    'route', route, 'warnings', warns,
    'blocked', exists (select 1 from jsonb_array_elements(warns) w where w ->> 'severity' = 'error'),
    'requires_approval', jsonb_array_length(route) > 0);
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- compensation_review on hr_event: plan, submit, apply.
create function merit_review_plan(p_input jsonb, p_initiator uuid, p_check_access boolean)
returns jsonb language plpgsql stable security definer as $$
declare
  inp jsonb := coalesce(p_input, '{}'); v int; c merit_cycle; l merit_line; lp jsonb; cur compensation;
  warns jsonb := '[]'; changes jsonb := '[]'; review jsonb := '[]'; route jsonb := '[]'; st jsonb; a record;
  approvers uuid[]; subjects uuid[]; my_emp uuid; b_amount numeric; b_source text; spend numeric := 0; n_changed int := 0; who text;
  ovr text := nullif(btrim(inp ->> 'override_reason'), ''); summary text;
begin
  if p_initiator is null then
    raise exception 'hr_event: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  select max(version) into v from bp_definition where bp_type = 'compensation_review' and active;
  select * into c from merit_cycle where id = (inp ->> 'cycle_id')::uuid;
  -- Only the opener submits their open cycle; anything else looks like no cycle.
  if c.id is null or (p_check_access and (c.opened_by <> p_initiator or c.status <> 'open'
                                          or not hr_can_initiate('compensation_review', array[c.org_unit_id]))) then
    raise exception 'hr_event: no open merit cycle % of yours', inp ->> 'cycle_id' using errcode = 'insufficient_privilege';
  end if;

  -- Every changed line through request_compensation_change's own plan, as the opener asked for it.
  for l in select x.* from merit_line x join employment e on e.id = x.employment_id join person p on p.id = e.person_id
           where x.cycle_id = c.id and x.proposed_amount is not null order by p.public_id loop
    select * into cur from compensation x where x.employment_id = l.employment_id and x.component = 'base'
      and x.valid_during @> c.effective_date and upper_inf(x.recorded_during);
    if l.proposed_amount = cur.amount then
      continue;
    end if;
    lp := hr_pay_plan('request_compensation_change', merit_line_input(c, l, l.proposed_amount), c.opened_by, p_check_access);
    n_changed := n_changed + 1;
    who := lp -> 'person' ->> 'name' || ' (' || (lp -> 'person' ->> 'public_id') || ')';
    changes := changes || jsonb_build_object('employment_id', l.employment_id, 'person', lp -> 'person',
                                             'field', 'pay', 'label', 'Base pay: ' || who,
                                             'from', lp -> 'changes' -> 0 -> 'from', 'to', lp -> 'changes' -> 0 -> 'to',
                                             'change_pct', lp -> 'pay' -> 'change_pct', 'review_reasons', lp -> 'pay' -> 'review_reasons');
    warns := warns || (select coalesce(jsonb_agg(w || jsonb_build_object('employment_id', l.employment_id,
                                                                         'message', who || ': ' || (w ->> 'message'))), '[]')
                       from jsonb_array_elements(lp -> 'warnings') w where w ->> 'rule_id' not in ('HR-012-NO-REVIEWER', 'HR-012-RECIPROCAL'));
    review := review || (select coalesce(jsonb_agg(distinct r), '[]') from jsonb_array_elements(lp -> 'pay' -> 'review_reasons') r
                         where not review @> jsonb_build_array(r));
    spend := spend + (l.proposed_amount - coalesce(cur.amount, 0)) * coalesce(merit_annual_factor(cur.frequency), 0);
    subjects := array_append(subjects, (lp -> 'person' ->> 'person_id')::uuid);
    if merit_reciprocal(c.opened_by, (lp -> 'person' ->> 'person_id')::uuid) then
      warns := warns || hr_rule('HR-012-RECIPROCAL', null, 'error', jsonb_build_object('employment_id', l.employment_id),
                                who || ' has a merit cycle of their own with a line for you: two people may not raise each other''s pay. Clear this line.');
    end if;
  end loop;
  if n_changed = 0 then
    warns := warns || hr_rule('HR-012-NO-CHANGE', null, 'error', '{}', 'No line proposes a change.');
  end if;

  -- The budget: Finance's figure while open; at approval the one recorded at submission.
  if c.status = 'open' then
    select x.amount, x.source into b_amount, b_source from merit_budget(c.org_unit_id, c.effective_date, c.currency) x;
  else
    b_amount := c.budget; b_source := c.budget_source;
    ovr := coalesce(ovr, c.override_reason);
  end if;
  if b_amount is null or spend > b_amount then
    if ovr is null then
      warns := warns || hr_rule('HR-012-OVER-BUDGET', 'FIN-014', 'error',
                                jsonb_build_object('budget', b_amount, 'spend', round(spend, 2), 'currency', c.currency),
                                case when b_amount is null then 'There is no merit budget for this org (' || b_source || ')'
                                     else 'The proposed spend ' || hr_money(spend) || ' ' || c.currency || ' is over the budget '
                                          || hr_money(b_amount) end
                                || ': give override_reason to submit anyway; an HR partner then also approves.');
    else
      if length(ovr) < 3 or length(ovr) > 500 then
        raise exception 'hr_event: override_reason is 3 to 500 characters' using errcode = 'invalid_parameter_value';
      end if;
      review := review || '"over_budget"'::jsonb;
      warns := warns || hr_rule('HR-012-OVER-BUDGET', 'FIN-014', 'warning',
                                jsonb_build_object('budget', b_amount, 'spend', round(spend, 2), 'currency', c.currency,
                                                   'override_reason', ovr),
                                case when b_amount is null then 'No merit budget' else 'Over budget by '
                                     || hr_money(spend - b_amount) || ' ' || c.currency end
                                || ', overridden: ' || ovr || '. An HR partner also approves.');
    end if;
  end if;

  -- The route: the opener's manager, then an HR partner when any line or the budget needs the pay review. Nobody in
  -- the cycle approves it.
  select e.id into my_emp from employment e
    join assignment x on x.employment_id = e.id and x.valid_during @> current_date and upper_inf(x.recorded_during)
  where e.person_id = c.opened_by and e.status = 'active' order by e.hire_date limit 1;
  for st in select x from bp_definition dd, jsonb_array_elements(dd.steps) x
            where dd.bp_type = 'compensation_review' and dd.version = v and x ->> 'type' in ('approval', 'review') loop
    if st ->> 'condition' is not null and not (st ->> 'condition' = 'pay_review' and jsonb_array_length(review) > 0) then
      continue;
    end if;
    if st ->> 'role' = 'manager' then
      if my_emp is null then
        raise exception 'hr_event: you have no current job, so there is no manager to approve your merit cycle'
          using errcode = 'invalid_parameter_value';
      end if;
      select * into a from resolve_approver('manager', my_emp, c.opened_by, current_date) limit 1;
      approvers := array_append(approvers, a.assignee_person_id);
      route := route || jsonb_build_object('step_key', st ->> 'key', 'type', st ->> 'type', 'role', 'manager',
        'assignee_person_id', a.assignee_person_id,
        'assignee', (select preferred_name || ' (' || public_id || ')' from person where id = a.assignee_person_id),
        'normal_assignee_person_id', a.normal_assignee_person_id, 'fallback_reason', a.fallback_reason);
    else
      begin
        select * into a from hr_role_approver(st ->> 'role', array[c.org_unit_id],
                                             array_remove(array[c.opened_by] || coalesce(approvers, '{}') || coalesce(subjects, '{}'), null)) limit 1;
      exception when invalid_parameter_value then
        warns := warns || hr_rule('HR-012-NO-REVIEWER', null, 'error', '{}',
                                  'Nobody can review this cycle as ' || replace(st ->> 'role', '_', ' ')
                                  || ' who is not its opener, its approver or someone it changes.');
        continue;
      end;
      approvers := array_append(approvers, a.assignee_person_id);
      route := route || jsonb_build_object('step_key', st ->> 'key', 'type', st ->> 'type', 'role', st ->> 'role',
        'assignee_person_id', a.assignee_person_id,
        'assignee', (select preferred_name || ' (' || public_id || ', ' || replace(st ->> 'role', '_', ' ') || ')'
                     from person where id = a.assignee_person_id),
        'fallback_reason', a.fallback_reason, 'because', review);
    end if;
  end loop;
  if exists (select 1 from unnest(approvers) p where p = any (subjects)) then
    warns := warns || hr_rule('HR-012-APPROVER-IN-CYCLE', null, 'error', '{}',
      (select string_agg(preferred_name || ' (' || public_id || ')', ', ') from person where id = any (approvers) and id = any (subjects))
      || ' approves this cycle and has a line in it. Clear that line and propose it separately.');
  end if;

  summary := 'Merit cycle for ' || (select name from org_unit where id = c.org_unit_id) || ' from '
    || to_char(c.effective_date, 'FMDD Mon YYYY') || ': ' || n_changed || ' pay change' || case when n_changed = 1 then '' else 's' end
    || ', annual spend ' || hr_money(spend) || ' ' || c.currency
    || coalesce(' against a budget of ' || hr_money(b_amount), ' with no budget')
    || '. Reason: Merit increase'
    || '. Approval: ' || coalesce((select string_agg(r ->> 'assignee', ', then ') from jsonb_array_elements(route) r), 'none')
    || case when exists (select 1 from jsonb_array_elements(warns) w where w ->> 'severity' <> 'info')
            then '. Warnings: ' || (select string_agg(distinct w ->> 'rule_id', ', ') from jsonb_array_elements(warns) w where w ->> 'severity' <> 'info')
            else '' end || '.';

  return jsonb_build_object(
    'bp_type', 'compensation_review', 'bp_version', v, 'effective_date', c.effective_date, 'person', null,
    'cycle_id', c.id, 'org_unit_id', c.org_unit_id, 'summary', summary, 'changes', changes, 'reason_code', 'merit',
    'before', null, 'after', null,
    'pay', jsonb_build_object('currency', c.currency, 'budget', round(b_amount, 2), 'budget_source', b_source,
                              'spend', round(spend, 2), 'remaining', round(b_amount - spend, 2),
                              'lines_changed', n_changed, 'review_reasons', review, 'override_reason', ovr),
    'route', route, 'warnings', warns,
    'blocked', exists (select 1 from jsonb_array_elements(warns) w where w ->> 'severity' = 'error'),
    'requires_approval', jsonb_array_length(route) > 0);
end $$;
comment on function merit_review_plan(jsonb, uuid, boolean) is
  'HR-012: the plan of a merit cycle submission: every changed line through request_compensation_change''s plan, the budget check, the route and the warnings. Writes nothing.';

create function merit_review_submit(p_input jsonb, p_dry_run boolean, p_idempotency_key text)
returns jsonb language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id(); plan jsonb; req hr_event_request; h text; inst uuid; r jsonb; summary text; diff jsonb;
  ctx jsonb; who uuid; c merit_cycle;
begin
  if me is null then
    raise exception 'hr_event: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if coalesce(p_dry_run, true) then
    return hr_event_plan('compensation_review', p_input, me, true) || jsonb_build_object('dry_run', true);
  end if;
  if core_via_agent() is not null then
    raise exception 'hr_event: compensation_review is submitted by the person, not by an agent (human_only); a dry run is allowed'
      using errcode = 'insufficient_privilege';
  end if;
  -- A replay returns the first submission before anything is checked again (the cycle is no longer open by then).
  h := md5('compensation_review:' || coalesce(p_input, '{}')::text);
  if p_idempotency_key is not null then
    perform pg_advisory_xact_lock(hashtext('hr_event:' || me || ':' || p_idempotency_key));
    select * into req from hr_event_request where initiator_person_id = me and idempotency_key = p_idempotency_key;
    if found then
      if req.bp_type <> 'compensation_review' or req.input_hash <> h then
        raise exception 'hr_event: idempotency key % was already used for a different request', p_idempotency_key
          using errcode = 'unique_violation';
      end if;
      return jsonb_build_object('dry_run', false, 'replayed', true, 'bp_instance_id', req.bp_instance_id,
                                'status', (select status from bp_instance where id = req.bp_instance_id));
    end if;
  end if;
  select * into c from merit_cycle where id = (p_input ->> 'cycle_id')::uuid for update;
  plan := hr_event_plan('compensation_review', p_input, me, true);
  if (plan ->> 'blocked')::boolean then
    raise exception 'hr_event: cannot submit: %',
      (select string_agg(w ->> 'message', ' ') from jsonb_array_elements(plan -> 'warnings') w where w ->> 'severity' = 'error')
      using errcode = 'check_violation';
  end if;
  insert into hr_event_writing (xact) values (txid_current()) on conflict do nothing;
  inst := inbox_start('compensation_review', null, null,
                      jsonb_build_object('request', p_input,
                                         'route', (select coalesce(jsonb_agg(x ->> 'step_key'), '[]') from jsonb_array_elements(plan -> 'route') x)),
                      (plan ->> 'effective_date')::date);
  -- The task carries no amounts or percentages: an approver or a delegate reads pay through merit_worksheet, under their
  -- own grant and logged (SEC-008). The task shows who changes and which checks fired.
  summary := 'Merit cycle for ' || (select name from org_unit where id = c.org_unit_id) || ' from '
    || to_char(c.effective_date, 'FMDD Mon YYYY') || ': ' || (plan -> 'pay' ->> 'lines_changed') || ' pay change(s)'
    || case when plan -> 'pay' ->> 'override_reason' is not null then ', over budget or without one (override given)' else '' end
    || '. Open the worksheet to see the amounts you may read.';
  diff := (select coalesce(jsonb_agg(jsonb_build_object('field', x ->> 'field', 'label', x ->> 'label', 'before', null,
                                                        'after', 'changes (see the worksheet)')), '[]')
           from jsonb_array_elements(plan -> 'changes') x);
  ctx := jsonb_build_object('label', 'Checks before approval',
    'figures', (select coalesce(jsonb_agg(jsonb_build_object('label', w ->> 'rule_id',
                                                             'value', coalesce((select p.preferred_name || ' (' || p.public_id || ')'
                                                                                from employment e join person p on p.id = e.person_id
                                                                                where e.id = (w ->> 'employment_id')::uuid), 'the cycle'),
                                                             'severity', w ->> 'severity')), '[]')
                from jsonb_array_elements(plan -> 'warnings') w),
    'result', case when jsonb_array_length(plan -> 'warnings') = 0 then 'No warnings'
                   else jsonb_array_length(plan -> 'warnings') || ' warning(s)' end);
  for r in select x from jsonb_array_elements(plan -> 'route') x loop
    who := (r ->> 'assignee_person_id')::uuid;
    insert into bp_task (bp_instance_id, step_key, step_type, assignee_role, assignee_person_id, status, summary, diff,
                         context, waiting_on, owning_role, normal_assignee_person_id, fallback_reason, requester_written)
    values (inst, r ->> 'step_key', r ->> 'type', case when who is null then r ->> 'role' end, who, 'open', summary, diff,
            ctx, case when r ->> 'role' = 'hr_partner' then 'hr_partner' else 'approver' end, r ->> 'role',
            (r ->> 'normal_assignee_person_id')::uuid, r ->> 'fallback_reason', true);
  end loop;
  delete from hr_event_writing where xact = txid_current();
  update merit_cycle set status = 'submitted', bp_instance_id = inst,
         budget = (plan -> 'pay' ->> 'budget')::numeric, budget_source = left(plan -> 'pay' ->> 'budget_source', 200),
         spend = (plan -> 'pay' ->> 'spend')::numeric,
         override_reason = plan -> 'pay' ->> 'override_reason',
         override_by = case when plan -> 'pay' ->> 'override_reason' is not null then me end
  where id = (p_input ->> 'cycle_id')::uuid;
  if p_idempotency_key is not null then
    insert into hr_event_request (initiator_person_id, idempotency_key, bp_type, input_hash, bp_instance_id)
    values (me, p_idempotency_key, 'compensation_review', h, inst);
  end if;
  return plan || jsonb_build_object('dry_run', false, 'replayed', false, 'bp_instance_id', inst,
                                    'status', (select status from bp_instance where id = inst));
end $$;
comment on function merit_review_submit(jsonb, boolean, text) is
  'HR-012: the dry run and submit of a merit cycle (compensation_review). Called through hr_event.';

-- Apply an approved cycle: one pay.changed event per changed line, with its compensation rows.
-- The process has no subject (it is about many people), so the inbox's own checks cannot see who is in it: whoever
-- decides a step, and whoever they decide for, must not be a person whose line the cycle changes. This holds for a
-- delegate too, whenever the delegation was made.
create function merit_decider_in_cycle(p_cycle uuid, p_decider uuid, p_on_behalf uuid) returns boolean
language sql stable security definer as $$
  select exists (select 1 from merit_line l join employment e on e.id = l.employment_id
                 where l.cycle_id = p_cycle and l.proposed_amount is not null and e.person_id in (p_decider, p_on_behalf))
$$;

create function merit_task_decider_check() returns trigger language plpgsql security definer as $$
declare c uuid;
begin
  if new.status is not distinct from old.status or new.status not in ('approved', 'denied', 'sent_back') then
    return new;
  end if;
  select m.id into c from merit_cycle m join bp_instance i on i.id = m.bp_instance_id
  where i.id = new.bp_instance_id and i.bp_type = 'compensation_review';
  if c is not null and merit_decider_in_cycle(c, new.decided_by, new.on_behalf_of_person_id) then
    raise exception 'merit: you cannot decide a merit cycle that changes your own pay (or that of the person you act for)'
      using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger bp_task_merit_decider before update of status on bp_task
  for each row execute function merit_task_decider_check();

create function merit_review_apply(i bp_instance) returns bigint language plpgsql volatile security definer as $$
declare
  c merit_cycle; plan jsonb; lp jsonb; l merit_line; ev bigint; comp compensation; last_ev bigint;
begin
  select * into c from merit_cycle where id = (i.input -> 'request' ->> 'cycle_id')::uuid for update;
  if c.id is null or c.status <> 'submitted' or c.bp_instance_id is distinct from i.id then
    raise exception 'hr_event: the merit cycle of this review is not waiting for it' using errcode = 'check_violation';
  end if;
  if exists (select 1 from bp_task t where t.bp_instance_id = i.id and t.status = 'approved'
             and merit_decider_in_cycle(c.id, t.decided_by, t.on_behalf_of_person_id)) then
    raise exception 'hr_event: a person whose pay this cycle changes approved it' using errcode = 'insufficient_privilege';
  end if;
  plan := hr_event_plan('compensation_review', i.input -> 'request', i.initiator_person_id, false);
  if (plan ->> 'blocked')::boolean then
    raise exception 'hr_event: the approved merit cycle can no longer be applied: %',
      (select string_agg(w ->> 'message', ' ') from jsonb_array_elements(plan -> 'warnings') w where w ->> 'severity' = 'error')
      using errcode = 'check_violation';
  end if;
  if exists (select 1 from jsonb_array_elements(plan -> 'route') r where not (i.input -> 'route') ? (r ->> 'step_key')) then
    raise exception 'hr_event: the approval route of this merit cycle has changed since it was submitted (pay against the grade or the review limit); submit it again'
      using errcode = 'check_violation';
  end if;
  for l in select x.* from merit_line x where x.cycle_id = c.id and x.proposed_amount is not null
           order by x.employment_id loop
    perform pg_advisory_xact_lock(hashtext('hr_rebuild:' || l.employment_id));
    select * into comp from compensation x where x.employment_id = l.employment_id and x.component = 'base'
      and x.valid_during @> c.effective_date and upper_inf(x.recorded_during) for update;
    if l.proposed_amount = comp.amount then
      continue;
    end if;
    lp := hr_pay_plan('request_compensation_change', merit_line_input(c, l, l.proposed_amount), c.opened_by, false);
    ev := core_insert_event('pay.changed', 'employment', l.employment_id, c.effective_date,
            jsonb_build_object('fields', jsonb_build_array('pay'), 'component', 'base', 'reason_code', 'merit',
                               'review', lp -> 'pay' -> 'review_reasons', 'merit_cycle_id', c.id,
                               'warnings', (select coalesce(jsonb_agg(w ->> 'rule_id'), '[]') from jsonb_array_elements(lp -> 'warnings') w)),
            null, 'merit', l.note, i.id, null, null, null);
    if comp.id is not null then
      update compensation set recorded_during = tstzrange(lower(recorded_during), now()) where id = comp.id;
      if lower(comp.valid_during) < c.effective_date then
        insert into compensation (employment_id, component, amount, currency, frequency, pay_grade, valid_during, event_id)
        values (comp.employment_id, 'base', comp.amount, comp.currency, comp.frequency, comp.pay_grade,
                daterange(lower(comp.valid_during), c.effective_date), comp.event_id);
      end if;
    end if;
    insert into compensation (employment_id, component, amount, currency, frequency, pay_grade, valid_during, event_id)
    values (l.employment_id, 'base', (lp -> 'pay' ->> 'amount')::numeric, lp -> 'pay' ->> 'currency', lp -> 'pay' ->> 'frequency',
            coalesce(lp -> 'pay' ->> 'grade', comp.pay_grade),
            daterange(c.effective_date, case when comp.id is not null then upper(comp.valid_during) end), ev);
    update merit_line set event_id = ev where cycle_id = c.id and employment_id = l.employment_id;
    last_ev := ev;
  end loop;
  update merit_cycle set status = 'approved' where id = c.id;
  return last_ev;
end $$;
comment on function merit_review_apply(bp_instance) is
  'HR-012: apply an approved merit cycle: one pay.changed event (reason merit, the cycle''s process as its bp_instance) and its compensation rows per changed line.';

-- ---------------------------------------------------------------------------------------------------------------
-- The dispatchers (0058) learn compensation_review.
-- A job change that sets pay is a pay change too: the reciprocity rule (HR-012-RECIPROCAL) blocks it like a pay change.
create function hr_event_plan_reciprocal(p_type text, p_input jsonb, p_initiator uuid, p_plan jsonb)
returns jsonb language plpgsql stable security definer as $$
declare subj uuid; ids text; warns jsonb;
begin
  if p_type <> 'change_job' or coalesce(jsonb_typeof(p_input -> 'pay'), '') <> 'object' or p_initiator is null then
    return p_plan;
  end if;
  select e.person_id into subj from employment e where e.id = (p_input ->> 'employment_id')::uuid;
  if subj is null or not merit_reciprocal(p_initiator, subj) then
    return p_plan;
  end if;
  warns := coalesce(p_plan -> 'warnings', '[]') || jsonb_build_array(hr_rule('HR-012-RECIPROCAL', null, 'error', '{}',
             'This person has proposed or made a pay change for you in the last twelve months, so the two of you may not raise each other''s pay; ask someone else to propose the new pay.'));
  ids := (select string_agg(w ->> 'rule_id', ', ') from jsonb_array_elements(warns) w where w ->> 'severity' <> 'info');
  return p_plan || jsonb_build_object('warnings', warns, 'blocked', true,
    'summary', regexp_replace(p_plan ->> 'summary', '(\. Warnings: [A-Z0-9, -]+)?\.$', '') || '. Warnings: ' || ids || '.');
end $$;
comment on function hr_event_plan_reciprocal(text, jsonb, uuid, jsonb) is
  'HR-012: adds HR-012-RECIPROCAL to a change_job plan that sets pay for someone who proposed or made a pay change for the initiator.';

create or replace function hr_event_plan_base(p_type text, p_input jsonb, p_initiator uuid, p_check_access boolean)
returns jsonb language sql stable security definer as $$
  select case when p_type in ('request_compensation_change', 'request_one_time_payment')
              then hr_pay_plan(p_type, p_input, p_initiator, p_check_access)
              when p_type = 'compensation_review' then merit_review_plan(p_input, p_initiator, p_check_access)
              else hr_event_plan_reciprocal(p_type, p_input, p_initiator,
                                            hr_event_plan_staffing(p_type, p_input, p_initiator, p_check_access)) end
$$;
comment on function hr_event_plan_base(text, jsonb, uuid, boolean) is 'HR-002 and HR-012: the plan of an HR event, by type (hr_event_plan_staffing, hr_pay_plan or merit_review_plan). HR-019 wraps it as hr_event_plan.';

create or replace function hr_event_submit(p_type text, p_input jsonb, p_dry_run boolean, p_idempotency_key text)
returns jsonb language plpgsql volatile security definer as $$
begin
  if p_type in ('request_compensation_change', 'request_one_time_payment') then
    return hr_pay_submit(p_type, p_input, p_dry_run, p_idempotency_key);
  end if;
  if p_type = 'compensation_review' then
    return merit_review_submit(p_input, p_dry_run, p_idempotency_key);
  end if;
  return hr_event_submit_staffing(p_type, p_input, p_dry_run, p_idempotency_key);
end $$;

create or replace function hr_event_apply(i bp_instance) returns bigint language plpgsql volatile security definer as $$
begin
  if i.bp_type in ('request_compensation_change', 'request_one_time_payment') then
    return hr_pay_apply(i);
  end if;
  if i.bp_type = 'compensation_review' then
    return merit_review_apply(i);
  end if;
  return hr_event_apply_staffing(i);
end $$;

-- The guard (0058): compensation_review is started with hr_event() only.
create or replace function hr_event_guard() returns trigger language plpgsql security definer as $$
declare typ text;
begin
  if not core_in_session() or exists (select 1 from hr_event_writing where xact = txid_current()) then
    return new;
  end if;
  if tg_table_name = 'bp_instance' then
    typ := new.bp_type;
  else
    select bp_type into typ from bp_instance where id = new.bp_instance_id;
  end if;
  if typ is null or typ not in ('hire', 'change_job', 'reorganization', 'request_compensation_change', 'request_one_time_payment',
                                'compensation_review') then
    return new;
  end if;
  -- The inbox's own send-back flow: the to-do it creates for the requester, and the step asked again after it.
  if tg_table_name = 'bp_task' then
    if (new.step_key like '%:resubmit' and new.step_type = 'todo')
       or exists (select 1 from bp_task x where x.bp_instance_id = new.bp_instance_id
                  and x.step_key = new.step_key || ':resubmit' and x.status = 'done') then
      return new;
    end if;
  end if;
  raise exception '% is started with %, which checks who may start it and posts its approvals', typ,
    case when typ = 'reorganization' then 'hr_reorg_submit()' else 'hr_event()' end
    using errcode = 'insufficient_privilege';
end $$;

-- A task decided (0058): a merit cycle completes the same way.
create or replace function hr_event_task_decided() returns trigger language plpgsql security definer as $$
declare i bp_instance;
begin
  if new.status is not distinct from old.status or new.status <> 'approved' then
    return null;
  end if;
  select * into i from bp_instance where id = new.bp_instance_id for update;
  if i.bp_type not in ('hire', 'change_job', 'request_compensation_change', 'request_one_time_payment', 'compensation_review')
     or i.status <> 'in_progress' then
    return null;
  end if;
  if exists (select 1 from bp_task where bp_instance_id = i.id and status = 'open') then
    return null;
  end if;
  if exists (select 1 from jsonb_array_elements_text(i.input -> 'route') k
             where not exists (select 1 from bp_task x where x.bp_instance_id = i.id and x.step_key = k and x.status = 'approved')) then
    return null;
  end if;
  update bp_instance set status = 'approved' where id = i.id;
  return null;
end $$;

-- Approved (0058): a merit cycle is applied with the staffing marker set; each line takes its worker's rebuild lock in
-- merit_review_apply. A cycle whose process ends any other way (denied, cancelled, rescinded) is closed as denied.
create or replace function hr_event_instance_approved() returns trigger language plpgsql security definer as $$
declare ev bigint;
begin
  if new.bp_type not in ('hire', 'change_job', 'request_compensation_change', 'request_one_time_payment', 'compensation_review')
     or new.status is not distinct from old.status then
    return new;
  end if;
  if old.status = 'completed' then
    new.status := 'completed';
    return new;
  end if;
  if new.bp_type = 'compensation_review' and new.status in ('denied', 'cancelled', 'rescinded') then
    update merit_cycle set status = 'denied' where bp_instance_id = new.id and status = 'submitted';
    return new;
  end if;
  if new.status = 'approved' then
    if new.bp_type not in ('hire', 'compensation_review') then
      perform pg_advisory_xact_lock(hashtext('hr_rebuild:' || (new.input -> 'request' ->> 'employment_id')));
    end if;
    insert into hr_staffing_writing (xact) values (txid_current()) on conflict do nothing;
    ev := hr_event_apply(new);
    delete from hr_staffing_writing where xact = txid_current();
    new.status := 'completed';
    if new.subject_id is null and new.bp_type <> 'compensation_review' then
      new.subject_type := 'employment';
      new.subject_id := (select subject_id from event_log where id = ev);
    end if;
  end if;
  return new;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
do $$ declare f text; begin
  foreach f in array array['merit_budget_hook_check()', 'merit_cycle_visible(uuid)', 'merit_annual_factor(text)',
                           'merit_my_open_cycle(uuid)', 'merit_reciprocal(uuid, uuid)', 'merit_budget(uuid, date, text)',
                           'merit_line_input(merit_cycle, merit_line, numeric)', 'merit_cycle_open(uuid, date, text)',
                           'merit_line_set(uuid, uuid, numeric, text)', 'merit_cycle_cancel(uuid)', 'merit_worksheet(uuid)',
                           'merit_cycle_budget(uuid)', 'merit_cycle_summary(uuid)', 'merit_review_plan(jsonb, uuid, boolean)',
                           'merit_review_submit(jsonb, boolean, text)', 'merit_review_apply(bp_instance)',
                           'merit_decider_in_cycle(uuid, uuid, uuid)', 'merit_task_decider_check()',
                           'hr_pay_plan(text, jsonb, uuid, boolean)', 'hr_event_plan_reciprocal(text, jsonb, uuid, jsonb)',
                           'hr_event_plan_base(text, jsonb, uuid, boolean)', 'hr_event_submit(text, jsonb, boolean, text)',
                           'hr_event_apply(bp_instance)', 'hr_event_guard()', 'hr_event_task_decided()',
                           'hr_event_instance_approved()'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function merit_cycle_open(uuid, date, text), merit_line_set(uuid, uuid, numeric, text),
  merit_cycle_cancel(uuid), merit_worksheet(uuid), merit_cycle_budget(uuid), merit_cycle_summary(uuid) to core_app;
-- RLS on merit_cycle calls this as the reader.
grant execute on function merit_cycle_visible(uuid) to core_app;
