-- SEC-010: wall special-category, bank and ID data off from models, and suppress small cells in aggregates.
--
-- The wall
-- * Three classes are walled: special_category, bank and gov_id (core_walled_class). An agent session never reads
--   or writes them, whatever the person it acts for may do: what an agent reads goes into a model's context, and
--   from there into prompts, traces and answers. A person reads them through their own session, as before.
-- * An agent session is one whose token names an agent (core_via_agent(), the via_agent claim the tool layer puts
--   in the token it mints for an agent, SEC-028), or one signed in with a login that is a member of core_agent.
--   The second does not depend on anything the session can set: a tool layer that connects as a core_agent login
--   is walled even if its claims were changed. The claim itself is as trustworthy as the identity it travels with
--   (core_person_id() reads the same claims; the API layer sets them and a client cannot), so a session that could
--   remove via_agent could equally become someone else.
-- * The wall sits in core_can and core_can_read, which every read and write policy on the walled tables uses and
--   every walled command checks (core_detail_writer, person_set_bank_account). So it holds for every table and
--   function that goes through them; blueprint/core/tests/test_model_wall.py fails on a security definer function
--   open to core_app that reads a walled table without one of them, unless it is on the reviewed list there.
-- * The leave reason is free text a person may fill with health details (register: special_category). The
--   approver and the requester still read it; an agent session gets null from leave_my_requests and
--   leave_my_approvals, and leave_reason(request) refuses it with SQLSTATE 42501 and the message 'walled'. A new
--   leave process keeps the reason out of bp_instance.input (which everyone involved in the process reads) and out
--   of the leave.requested event's payload; this migration removes it from the inputs already there. Events are
--   append-only, so leave.requested events already written keep it, and an agent session cannot read them.
--
-- Small cells
-- * core_suppression_min() is 5: a count below it is never shown, and nor is anything computed from it (an average,
--   a sum, a share). rpt_suppress(cells) applies that to one table of cells that share a total, and then suppresses
--   further cells (the smallest first) until no suppressed cell can be worked out from the total and the cells that
--   are shown: at least two cells are suppressed, together holding at least the minimum, or every cell is.
-- * rpt_headcount_by(dimension, on) is headcount by one dimension (worker type, company, cost center, location,
--   supervisory org, job profile, pay grade, or a special category such as category:ethnicity), through
--   rpt_suppress, with the reader's own rights. One dimension per call and the whole population the reader can see,
--   so no two reports differ by a filter; the total is shown only when it is not itself small.

-- core_agent: a login for an agent tool layer is a member of this role (and so of core_app). Every session it opens
-- is walled from the special_category, bank and gov_id classes, whatever its claims say. Roles are cluster-wide, so
-- another database may have made it already; then only a missing grant is added (an owner that is not a superuser
-- has no admin option on a role someone else made, so nothing else is touched).
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'core_agent') then
    create role core_agent nologin;
  end if;
  if not pg_has_role('core_agent', 'core_app', 'MEMBER') then
    grant core_app to core_agent;
  end if;
end $$;

create function core_walled_class(p_class text) returns boolean language sql immutable as $$
  select p_class in ('special_category', 'bank', 'gov_id')
$$;
comment on function core_walled_class(text) is
  'SEC-010: true for the classes an agent session never reads or writes: special_category, bank, gov_id.';

-- core_via_agent (0012) names the agent from the token. A core_agent login is an agent whatever its token says, so it
-- now also answers for one: every refusal written against core_via_agent() (bank changes and erasure, inbox
-- decisions and delegation, corrections, leave cancel, self-service changes, the autonomy switch) covers it too.
-- MEMBER, not USAGE: a NOINHERIT login, or one granted core_agent WITH INHERIT FALSE (the Supabase authenticator
-- pattern), is still a member.
create or replace function core_via_agent() returns text language sql stable as $$
  select coalesce(
    nullif(coalesce(nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'via_agent',
                    nullif(current_setting('request.jwt.claim.via_agent', true), '')), ''),
    case when pg_catalog.pg_has_role(session_user, 'core_agent', 'MEMBER')
              and not coalesce((select r.rolsuper from pg_catalog.pg_roles r where r.rolname = session_user), false)
         then 'core_agent:' || session_user end)
$$;
comment on function core_via_agent() is
  'The agent acting for the signed-in person: the via_agent claim of the verified token, else core_agent:<login> when the login is a member of core_agent (SEC-010); null when the person acts directly. SEC-028.';

create function core_agent_session() returns boolean language sql stable security definer as $$
  select core_via_agent() is not null
$$;
comment on function core_agent_session() is
  'SEC-010: true when an agent acts in this session: the token names an agent (via_agent), or the login is a member of core_agent (which no setting in the session can change).';

-- core_can (0009) and core_can_read (0040), with the wall in front.
create or replace function core_can(p_person uuid, p_class text, p_write boolean default false) returns boolean
language sql stable security definer as $$
  select p_person is not null
     and not (core_walled_class(p_class) and core_agent_session())
     and exists (select 1 from core_access_chain(p_person, p_class, p_write))
$$;
create or replace function core_can_read(p_person uuid, p_class text, p_write boolean default false) returns boolean
language plpgsql stable security definer as $$
begin
  if core_walled_class(p_class) and core_agent_session() then
    return false;                                   -- SEC-010: walled from agents, segment roles included
  end if;
  if core_can(p_person, p_class, p_write) then
    return true;
  end if;
  if p_write or p_person is null then
    return false;                                   -- a segment role never writes
  end if;
  return exists (select 1 from core_my_segment_grants() s
                 where s.class = p_class and core_segment_match(p_person, s.segment));
end $$;

-- core_bank_writer (0042): the agent refusal comes first, so an agent is still sent to the self-service page rather
-- than told it has no grant (the wall, in core_detail_writer, would refuse it anyway).
create or replace function core_bank_writer(p_person uuid, p_from date, p_what text) returns void language plpgsql stable
security definer as $$
begin
  if core_agent_session() then
    raise exception '%: an agent session cannot change bank details; the person does it themselves on the self-service page (/me/bank)', p_what
      using errcode = 'insufficient_privilege';
  end if;
  perform core_detail_writer(p_person, 'bank', p_what);
  if p_from is null or p_from < current_date then
    raise exception '%: the change starts today or later', p_what using errcode = 'invalid_parameter_value';
  end if;
end $$;

-- core_mask_account (0042): an agent session sees that an account exists, not its last four digits.
create or replace function core_mask_account(p_iban text, p_account_no text) returns text language sql stable as $$
  select case when coalesce(p_iban, p_account_no) is null then null
              when core_agent_session() then '••••'
              else '•••• ' || right(regexp_replace(coalesce(p_iban, p_account_no), '\s', '', 'g'), 4) end
$$;

-- explain_access (0040) says so, rather than listing grants the agent cannot use.
create or replace function explain_access(p_person uuid, p_field text) returns jsonb language plpgsql stable security definer as $$
declare
  t text := split_part(p_field, '.', 1);
  cls text;
  chain jsonb;
begin
  if core_person_id() is null or not exists (select 1 from person where id = p_person) or not core_can_read(p_person, 'internal') then
    return jsonb_build_object('field', p_field, 'allowed', false, 'reason', 'person not visible');
  end if;
  select class into cls from sensitivity_register where table_name = t;
  if cls is null then
    return jsonb_build_object('field', p_field, 'allowed', false, 'reason', 'no grant', 'detail', 'table not in sensitivity_register');
  end if;
  if core_walled_class(cls) and core_agent_session() then
    return jsonb_build_object('field', p_field, 'class', cls, 'allowed', false, 'reason', 'walled from agent sessions (SEC-010)');
  end if;
  select jsonb_agg(jsonb_build_object('role', c.role_code, 'scope', c.scope, 'org_unit_id', c.org_unit_id,
                                      'position_id', c.position_id, 'access', c.access) order by c.role_code)
    into chain from core_read_chain(p_person, cls) c;
  if chain is null then
    return jsonb_build_object('field', p_field, 'class', cls, 'allowed', false, 'reason', 'no grant');
  end if;
  return jsonb_build_object('field', p_field, 'class', cls, 'allowed', true, 'grants', chain);
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- The leave reason.
create or replace function leave_my_requests()
returns table (leave_request_id uuid, plan_code text, start_date date, end_date date, days numeric, reason text,
               status text, approver_name text, decided_at timestamptz, decision_comment text, created_at timestamptz)
language sql stable security definer as $$
  select r.id, r.plan_code, r.start_date, r.end_date, r.days,
         case when core_agent_session() then null else r.reason end,
         r.status, ap.preferred_name, t.decided_at, t.comment, r.created_at
  from leave_request r
  join person ap on ap.id = r.approver_person_id
  join bp_task t on t.id = r.bp_task_id
  where r.requester_person_id = leave_actor()
  order by r.created_at desc
$$;
create or replace function leave_my_approvals()
returns table (bp_task_id uuid, leave_request_id uuid, requester_name text, requester_public_id text, start_date date,
               end_date date, days numeric, reason text, task_status text, available_days numeric,
               created_at timestamptz, decided_at timestamptz)
language sql stable security definer as $$
  select t.id, r.id, rp.preferred_name, rp.public_id, r.start_date, r.end_date, r.days,
         case when core_agent_session() then null else r.reason end,
         t.status, (leave_balance_of(r.employment_id, r.plan_code) ->> 'available')::numeric, r.created_at, t.decided_at
  from bp_task t
  join leave_request r on r.bp_task_id = t.id
  join person rp on rp.id = r.requester_person_id
  where t.assignee_person_id = leave_actor() and r.requester_person_id <> leave_actor()
  order by (t.status = 'open') desc, coalesce(t.decided_at, r.created_at) desc
  limit 50
$$;

create function leave_reason(p_leave_request uuid) returns text language plpgsql stable security definer as $$
declare r leave_request; me uuid := leave_actor();
begin
  if core_agent_session() then
    raise exception 'walled' using errcode = 'insufficient_privilege',
      detail = 'SEC-010: a leave reason is special-category data and is never given to an agent.',
      hint = 'Ask the person, or open the request yourself.';
  end if;
  select * into r from leave_request where id = p_leave_request;
  if not found or me is null or me not in (r.requester_person_id, r.approver_person_id) then
    raise exception 'leave_reason: no such request for you' using errcode = 'insufficient_privilege';
  end if;
  return r.reason;
end $$;
comment on function leave_reason(uuid) is
  'SEC-010: the reason on a leave request, for its requester or approver. An agent session is refused (42501, walled).';

-- A leave process's input and its leave.requested event no longer carry the reason (leave_request.reason does).
create function core_leave_reason_out_input() returns trigger language plpgsql as $$
begin
  if new.bp_type = 'leave_request' then
    new.input := new.input - 'reason';
  end if;
  return new;
end $$;
comment on function core_leave_reason_out_input() is
  'SEC-010: keeps the free-text leave reason (special_category) out of a leave process''s bp_instance.input.';
create function core_leave_reason_out_event() returns trigger language plpgsql as $$
begin
  if new.event_type = 'leave.requested' then
    new.payload := new.payload - 'reason';
  end if;
  return new;
end $$;
comment on function core_leave_reason_out_event() is
  'SEC-010: keeps the free-text leave reason (special_category) out of the leave.requested event payload.';
create trigger bp_instance_aa_leave_reason_out before insert on bp_instance
  for each row execute function core_leave_reason_out_input();
create trigger event_log_aa_leave_reason_out before insert on event_log
  for each row execute function core_leave_reason_out_event();
update bp_instance set input = input - 'reason' where bp_type = 'leave_request' and input ? 'reason';

-- leave.requested events written before this migration still hold the reason: an agent session cannot read them.
alter policy event_log_read on event_log using (
  ((actor_person_id = core_person_id())
   or (subject_type = 'employment' and core_can_employment_read(subject_id, 'employment'))
   or (subject_type = 'person' and core_can_read(subject_id, 'employment')))
  and not (event_type = 'leave.requested' and payload ? 'reason' and core_agent_session()));

-- ---------------------------------------------------------------------------------------------------------------
-- Small cells.
create function core_suppression_min() returns int language sql immutable as $$ select 5 $$;
comment on function core_suppression_min() is
  'SEC-010: the smallest count a report may show (5). Smaller counts, and anything computed from them, are suppressed.';

create function rpt_suppress(p_cells jsonb, p_min int default core_suppression_min()) returns jsonb
language plpgsql immutable as $$
declare
  cells jsonb := coalesce(p_cells, '[]'::jsonb);
  n int := jsonb_array_length(coalesce(p_cells, '[]'::jsonb));
  hidden boolean[] := array_fill(false, array[greatest(n, 1)]);
  cnt int; total_hidden bigint; pick int; i int; v bigint; best bigint; out jsonb := '[]'::jsonb; c jsonb;
begin
  if jsonb_typeof(cells) <> 'array' then
    raise exception 'rpt_suppress: cells must be a JSON array of objects with a count n' using errcode = 'invalid_parameter_value';
  end if;
  for i in 1 .. n loop
    v := (cells -> (i - 1) ->> 'n')::bigint;
    if v is null or v < 0 then
      raise exception 'rpt_suppress: every cell needs a count n of zero or more' using errcode = 'invalid_parameter_value';
    end if;
    hidden[i] := v > 0 and v < p_min;               -- primary: 1 to min - 1 people
  end loop;
  -- Secondary: while what is hidden could be worked out from the total (one hidden cell) or is itself small,
  -- hide the next smallest non-empty cell. Ends when two or more are hidden holding at least p_min, or all are.
  loop
    select count(*), coalesce(sum((cells -> (k - 1) ->> 'n')::bigint), 0) into cnt, total_hidden
      from generate_subscripts(hidden, 1) k where k <= n and hidden[k];
    exit when cnt = 0 or (cnt >= 2 and total_hidden >= p_min);
    pick := null; best := null;
    for i in 1 .. n loop
      v := (cells -> (i - 1) ->> 'n')::bigint;
      if not hidden[i] and v > 0 and (best is null or v < best) then
        pick := i; best := v;
      end if;
    end loop;
    exit when pick is null;                         -- nothing left to hide: every non-empty cell is hidden
    hidden[pick] := true;
  end loop;
  for i in 1 .. n loop
    c := cells -> (i - 1);
    if hidden[i] then
      -- the count and every other number in the cell go; the cell's labels stay
      select coalesce(jsonb_object_agg(e.key, case when jsonb_typeof(e.value) = 'number' then 'null'::jsonb else e.value end), '{}')
        into c from jsonb_each(c) e;
      c := c || jsonb_build_object('n', null, 'suppressed', true);
    else
      c := c || jsonb_build_object('suppressed', false);
    end if;
    out := out || jsonb_build_array(c);
  end loop;
  return out;
end $$;
comment on function rpt_suppress(jsonb, int) is
  'SEC-010: suppresses the cells of one table that share a total. Input: a JSON array of objects, each with a count n (and any labels and numbers). A cell with 1 to p_min - 1 people is suppressed, then the smallest further cells until at least two are suppressed holding at least p_min, or all are. A suppressed cell keeps its labels; n and every other number become null, and suppressed is true.';

create function rpt_headcount_by(p_dimension text, p_on date default current_date)
returns table (dimension text, cell text, people int, suppressed boolean)
language plpgsql stable security invoker as $$
declare
  cat text; cells jsonb; total int;
begin
  if p_dimension like 'category:%' then
    cat := substr(p_dimension, 10);
  elsif p_dimension not in ('worker_type', 'company', 'cost_center', 'location', 'supervisory_org', 'job_profile',
                            'pay_grade') then
    raise exception 'rpt_headcount_by: % is not a reporting dimension', p_dimension using errcode = 'invalid_parameter_value';
  end if;
  -- One row per person: the primary employment counted on p_on, as known now, read with the reader's rights.
  with h as (
    select x.* from rpt_headcount_on(p_on, now()) x where x.is_primary
  ), labelled as (
    select case p_dimension
             when 'worker_type' then h.worker_type
             when 'company' then h.company_id::text
             when 'cost_center' then h.cost_center_id::text
             when 'location' then h.location_id::text
             when 'supervisory_org' then h.supervisory_org_id::text
             when 'job_profile' then h.job_profile_id::text
             when 'pay_grade' then h.pay_grade
             else (select case when s.prefer_not_to_say then 'prefer not to say' else s.value #>> '{}' end
                     from person_special_category s where s.person_id = h.person_id and s.category = cat)
           end as lbl
    from h
  )
  select jsonb_agg(jsonb_build_object('cell', coalesce(l.lbl, '(none)'), 'n', l.k) order by coalesce(l.lbl, '(none)')),
         sum(l.k)::int
    into cells, total
    from (select z.lbl, count(*) as k from labelled z group by z.lbl) l;
  return query
    select p_dimension, x ->> 'cell', (x ->> 'n')::int, (x ->> 'suppressed')::boolean
      from jsonb_array_elements(rpt_suppress(cells)) x;
  -- The total: shown unless it is itself small (it then says how few people there are in all).
  return query select p_dimension, '(total)'::text,
                      case when coalesce(total, 0) between 1 and core_suppression_min() - 1 then null else coalesce(total, 0) end,
                      coalesce(total, 0) between 1 and core_suppression_min() - 1;
end $$;
comment on function rpt_headcount_by(text, date) is
  'SEC-010: headcount (people, primary employments) on p_on by one dimension, with small cells suppressed (rpt_suppress) and a (total) row. Dimensions: worker_type, company, cost_center, location, supervisory_org, job_profile, pay_grade, or category:<special category> (the person''s value, or prefer not to say, or (none) where the reader cannot see one). Reader''s own rights.';

-- ---------------------------------------------------------------------------------------------------------------
-- Pin, own and grant.
do $$ declare f text; begin
  foreach f in array array['core_walled_class(text)', 'core_via_agent()', 'core_agent_session()', 'core_can(uuid, text, boolean)',
                           'core_can_read(uuid, text, boolean)', 'leave_my_requests()', 'leave_my_approvals()',
                           'leave_reason(uuid)', 'core_leave_reason_out_input()', 'core_leave_reason_out_event()', 'core_suppression_min()',
                           'rpt_suppress(jsonb, integer)', 'rpt_headcount_by(text, date)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
do $$ begin
  execute format('alter function explain_access(uuid, text) set search_path = %I, pg_temp', current_schema());
  execute format('alter function core_bank_writer(uuid, date, text) set search_path = %I, pg_temp', current_schema());
  execute format('alter function core_mask_account(text, text) set search_path = %I, pg_temp', current_schema());
end $$;
grant execute on function core_walled_class(text), core_agent_session(), core_can(uuid, text, boolean),
  core_can_read(uuid, text, boolean), leave_my_requests(), leave_my_approvals(), leave_reason(uuid),
  core_suppression_min(), rpt_suppress(jsonb, integer), rpt_headcount_by(text, date) to core_app;
