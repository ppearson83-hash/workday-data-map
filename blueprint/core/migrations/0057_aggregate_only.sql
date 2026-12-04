-- SEC-050, migration 0057: an aggregate-only grant, and people figures over it only through rpt_aggregate.
--
-- Before: SEC-010 suppresses groups under five in the built headcount report (rpt_headcount_by), but a model writing
-- its own SQL over the rpt_* views can make any total it likes, and an aggregate over a small group can single out one
-- person. Suppressing inside free SQL cannot work: any SQL text can rebuild a small group (Security, 2026-12-03).
--
-- After:
-- * role_class_grant gains a third level, 'aggregate': the holder may have totals of the class, never its rows. Every
--   row path ignores it (core_my_grants and core_my_segment_grants leave it out, and every policy, core_can,
--   core_reads_all and core_readable_people go through those), so free SQL over base tables or rpt_* views returns
--   nothing more for an aggregate grant than without it. The role workforce_analyst holds it for employment and
--   compensation; it is assigned like any role (scope all, org or org_subtree).
-- * rpt_aggregate(metric, dimensions, filters, as_of) is how an aggregate-only reader, and the text-to-SQL tool for any
--   question it cannot answer from visible rows, gets people figures. It is a definer function with a closed input:
--   metrics from rpt_metric that it knows how to compute (headcount, fte, length_of_service, average_base_pay), up to
--   two dimensions and equality filters from a fixed list (worker_type, company, cost_center, location,
--   supervisory_org, job_profile, pay_grade), and an as-of date that is today or the end of a past month. No free
--   WHERE, no person-level dimension, no special-category dimension (rpt_headcount_by keeps those).
-- * The population is the people in headcount on that date whom the reader reaches for every class the question
--   touches (employment, plus compensation for pay figures or the pay_grade dimension), by a read grant or an
--   aggregate grant. Decision recorded (SEC-050): where row security already shows the reader every person in the
--   population, nothing is suppressed, because the reader could add the rows up themselves. Otherwise every cell
--   goes through rpt_suppress (SEC-010): under five people is hidden, with complementary suppression, and a hidden
--   cell's average goes with it. The total is shown only when it is not small. An agent session is always suppressed:
--   what it reads goes into a model's context.
-- * Each call is logged in aggregate_log (reader, agent, metric, dimensions, filters, as-of, cells, how many
--   were hidden) and counts toward a daily budget per reader (core_aggregate_budget(), 200 calls). Like SEC-008's read
--   log it needs a read-write transaction. aggregate_queries(from, to) lists the calls for security_admin,
--   privacy_officer and the auditor.
--
-- Residuals, accepted (design.md): two calls that differ by one filter value can still be subtracted (the budget and
-- the log are the control, and the review can see it); segment-scope roles cannot hold an aggregate grant yet (it is
-- read from the same scopes as a read grant except segment); and an agent may still read the rows its person may read
-- through free SQL (only its aggregate path is fixed here).

-- ---------------------------------------------------------------------------------------------------------------
-- 1. The level.
alter table role_class_grant drop constraint role_class_grant_access_check;
alter table role_class_grant add constraint role_class_grant_access_check check (access in ('read', 'write', 'aggregate'));
comment on column role_class_grant.access is 'read, write or aggregate; write implies read; aggregate gives totals of the class through rpt_aggregate and never its rows (SEC-050).';

insert into role_definition (code, area, description) values
  ('workforce_analyst', 'hr', 'Totals of people figures, never rows: headcount, FTE, service and pay through rpt_aggregate (SEC-050)')
on conflict do nothing;
insert into role_class_grant values ('workforce_analyst', 'employment', 'aggregate'), ('workforce_analyst', 'compensation', 'aggregate');

-- ---------------------------------------------------------------------------------------------------------------
-- 2. Every row path leaves the aggregate level out. The two functions every read and write path goes through, with the
-- same queries as 0050 and one more condition.
create or replace function core_my_grants() returns table (role_code text, scope text, org_unit_id uuid, position_id uuid,
                                                           class text, access text)
language plpgsql stable security definer as $$
#variable_conflict use_column
begin
  return query
  select r.role_code, r.scope, r.org_unit_id, r.position_id, g.class, g.access
  from core_my_roles() r join role_class_grant g on g.role_code = r.role_code
  where g.access <> 'aggregate';
end $$;

create or replace function core_my_segment_grants() returns table (role_code text, position_id uuid, segment jsonb, class text, access text)
language plpgsql stable security definer as $$
#variable_conflict use_column
begin
  return query
  select ra.role_code, ra.position_id, ra.segment, g.class, g.access
  from employment e
  join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
  join role_assignment ra on ra.position_id = a.position_id and ra.scope = 'segment' and ra.valid_during @> current_date
  join role_class_grant g on g.role_code = ra.role_code
  where e.person_id = core_person_id() and core_person_id() is not null and e.status in ('active', 'on_leave')
    and core_segment_people(ra.segment) and g.access <> 'aggregate';
end $$;

-- The aggregate grants the signed-in person holds today (scope self, org, org_subtree or all; never through an agent
-- for a walled class, as core_reads_all).
create function core_my_aggregate_grants(p_class text) returns table (scope text, org_unit_id uuid)
language plpgsql stable security definer as $$
#variable_conflict use_column
begin
  if core_walled_class(p_class) and core_agent_session() then
    return;
  end if;
  return query
  select r.scope, r.org_unit_id
  from core_my_roles() r join role_class_grant g on g.role_code = r.role_code
  where g.class = p_class and g.access = 'aggregate' and r.scope in ('self', 'org', 'org_subtree', 'all');
end $$;
comment on function core_my_aggregate_grants(text) is
  'SEC-050: the aggregate-only grants on a class the signed-in person holds today (scope self, org, org_subtree or all). Used by rpt_aggregate only; no row path reads it.';

-- ---------------------------------------------------------------------------------------------------------------
-- 3. The log and the budget.
create table aggregate_log (
  id bigint generated by default as identity primary key,
  at timestamptz not null default now(),
  day date not null default current_date,
  reader_person_id uuid not null references person,
  via_agent text,
  metric text not null,
  dimensions text[] not null,
  filters jsonb not null,
  as_of date not null,
  population int not null,
  cells int not null,
  hidden int not null,
  suppressed boolean not null,
  purpose text,
  channel text);
create index aggregate_log_reader_day on aggregate_log (reader_person_id, day);
insert into sensitivity_register (table_name, class, person_column) values ('aggregate_log', 'internal', 'reader_person_id');
comment on table aggregate_log is 'SEC-050: one row per rpt_aggregate call: who asked, through which agent, what, and how many cells were hidden. Append-only. Sensitivity class: internal.';
comment on column aggregate_log.id is 'Row id.';
comment on column aggregate_log.at is 'When the call was made.';
comment on column aggregate_log.day is 'The day the call counts against the reader''s budget.';
comment on column aggregate_log.reader_person_id is 'The signed-in person who asked.';
comment on column aggregate_log.via_agent is 'The agent that asked for them, if any.';
comment on column aggregate_log.metric is 'The rpt_metric code asked for.';
comment on column aggregate_log.dimensions is 'The dimensions the cells were cut by.';
comment on column aggregate_log.filters is 'The equality filters as given.';
comment on column aggregate_log.as_of is 'The date the figures are for.';
comment on column aggregate_log.population is 'How many people were in the population after filters.';
comment on column aggregate_log.cells is 'How many cells came back.';
comment on column aggregate_log.hidden is 'How many cells were suppressed.';
comment on column aggregate_log.suppressed is 'Whether suppression applied at all (false when the reader sees every row).';
comment on column aggregate_log.purpose is 'The purpose the token states.';
comment on column aggregate_log.channel is 'Where the call came from (claim channel).';
alter table aggregate_log enable row level security;
alter table aggregate_log force row level security;
revoke all on aggregate_log from public;
grant select on aggregate_log to core_auditor;
create policy aggregate_log_auditor on aggregate_log for select to core_auditor using (true);
create function core_aggregate_log_append_only() returns trigger language plpgsql as $$
begin
  raise exception 'aggregate_log is append-only' using errcode = 'insufficient_privilege';
end $$;
create trigger aggregate_log_append_only before update or delete on aggregate_log
  for each row execute function core_aggregate_log_append_only();
create trigger aggregate_log_no_truncate before truncate on aggregate_log
  for each statement execute function core_aggregate_log_append_only();

create function core_aggregate_budget() returns int language sql immutable as $$ select 200 $$;
comment on function core_aggregate_budget() is 'SEC-050: how many rpt_aggregate calls one reader may make in a day (200).';

-- ---------------------------------------------------------------------------------------------------------------
-- 4. rpt_aggregate.
insert into rpt_metric (code, name, definition, formula, source, unit) values
  ('average_base_pay', 'Average base pay', 'Annual base pay averaged over the people in headcount who have base pay on the date, in one currency.', 'avg(annual_base_pay)', 'rpt_headcount_on(on, known_at)', 'ratio')
on conflict do nothing;

-- rpt_suppress for a table cut by two dimensions: each row (cells sharing d1) and each column (cells sharing d2) is a
-- table with its own total, which a one-dimension call or a filter shows. Cells of 1 to min - 1 people are hidden;
-- then, in any row or column where what is hidden could be worked out (one hidden cell, or hidden cells holding fewer
-- than min people), the smallest shown non-empty cell is hidden too, until no row or column changes. A hidden cell
-- keeps its labels; n and v become null.
create function rpt_suppress_2d(p_cells jsonb, p_min int default core_suppression_min()) returns jsonb
language plpgsql immutable as $$
declare
  n int := jsonb_array_length(coalesce(p_cells, '[]'::jsonb));
  d1 text[]; d2 text[]; k bigint[]; hidden boolean[];
  changed boolean := true; g text; axis int; i int; pick int; best bigint; cnt int; tot bigint; rounds int := 0;
begin
  if n = 0 then
    return '[]'::jsonb;
  end if;
  select array_agg(x ->> 'd1' order by o), array_agg(x ->> 'd2' order by o), array_agg((x ->> 'n')::bigint order by o)
    into d1, d2, k from jsonb_array_elements(p_cells) with ordinality t(x, o);
  hidden := array(select k[j] between 1 and p_min - 1 from generate_series(1, n) j);
  while changed and rounds < 100 loop
    changed := false; rounds := rounds + 1;
    for axis in 1 .. 2 loop
      for g in select distinct case axis when 1 then d1[j] else d2[j] end from generate_series(1, n) j loop
        select count(*), coalesce(sum(k[j]), 0) into cnt, tot from generate_series(1, n) j
         where hidden[j] and (case axis when 1 then d1[j] else d2[j] end) is not distinct from g;
        continue when cnt = 0 or (cnt >= 2 and tot >= p_min);
        pick := null; best := null;
        for i in 1 .. n loop
          if not hidden[i] and k[i] > 0 and (case axis when 1 then d1[i] else d2[i] end) is not distinct from g
             and (best is null or k[i] < best) then
            pick := i; best := k[i];
          end if;
        end loop;
        if pick is not null then
          hidden[pick] := true; changed := true;
        end if;
      end loop;
    end loop;
  end loop;
  return (select jsonb_agg(case when hidden[o] then x || jsonb_build_object('n', null, 'v', null, 'suppressed', true)
                                else x || jsonb_build_object('suppressed', false) end order by o)
            from jsonb_array_elements(p_cells) with ordinality t(x, o));
end $$;
comment on function rpt_suppress_2d(jsonb, int) is
  'SEC-050: small-cell suppression for cells cut by two dimensions (d1, d2, n, v): every row and every column is suppressed as its own table (rpt_suppress''s rule), repeated until stable.';

-- What the signed-in person reaches for a class: by read grants (scope all, or these people) and by aggregate grants
-- (scope all, or these people). Internal to rpt_aggregate; not granted.
create function core_aggregate_reach(p_class text, out reads_all boolean, out read_ids uuid[], out agg_all boolean, out agg_ids uuid[])
language plpgsql stable security definer as $$
begin
  reads_all := core_reads_all(p_class);
  read_ids := case when reads_all then '{}'::uuid[] else array(select core_readable_people(p_class)) end;
  agg_all := exists (select 1 from core_my_aggregate_grants(p_class) g where g.scope = 'all');
  agg_ids := case when agg_all then '{}'::uuid[] else array(
    select core_person_id() where exists (select 1 from core_my_aggregate_grants(p_class) g where g.scope = 'self')
    union
    select e.person_id
      from core_my_aggregate_grants(p_class) g
      join org_closure oc on oc.ancestor_id = g.org_unit_id and (g.scope = 'org_subtree' or oc.descendant_id = g.org_unit_id)
      join assignment a on a.supervisory_org_id = oc.descendant_id and a.valid_during @> current_date and upper_inf(a.recorded_during)
      join employment e on e.id = a.employment_id
     where g.scope in ('org', 'org_subtree')) end;
end $$;
comment on function core_aggregate_reach(text) is
  'SEC-050: whom the signed-in person reaches for a class, by read grants and by aggregate grants (all, or the people). Used by rpt_aggregate only.';

create function rpt_aggregate(p_metric text, p_dimensions text[] default '{}', p_filters jsonb default '{}',
                              p_as_of date default current_date)
returns table (dimension_1 text, dimension_2 text, people int, value numeric, suppressed boolean)
language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  agent text := core_via_agent();
  c jsonb := coalesce(nullif(current_setting('request.jwt.claims', true), '')::jsonb, '{}');
  dims constant text[] := array['worker_type', 'company', 'cost_center', 'location', 'supervisory_org', 'job_profile', 'pay_grade'];
  d text[] := coalesce(p_dimensions, '{}');
  f jsonb := coalesce(p_filters, '{}');
  classes text[] := array['employment'];
  re record;
  rc record;
  pop_ids uuid[];
  visible boolean := true;
  pop int;
  cells jsonb;
  out jsonb;
  total int;
  hid int;
begin
  if me is null then
    raise exception 'rpt_aggregate: sign in first' using errcode = 'insufficient_privilege';
  end if;
  if p_metric is null or p_metric not in ('headcount', 'fte', 'length_of_service', 'average_base_pay')
     or not exists (select 1 from rpt_metric m where m.code = p_metric) then
    raise exception 'rpt_aggregate: metric is one of headcount, fte, length_of_service, average_base_pay' using errcode = 'invalid_parameter_value';
  end if;
  if cardinality(d) > 2 or exists (select 1 from unnest(d) x where x is null or x <> all (dims))
     or (select count(distinct x) from unnest(d) x) <> cardinality(d) then
    raise exception 'rpt_aggregate: up to two different dimensions from %', array_to_string(dims, ', ') using errcode = 'invalid_parameter_value';
  end if;
  if jsonb_typeof(f) <> 'object' or exists (select 1 from jsonb_each(f) e where e.key <> all (dims) or jsonb_typeof(e.value) <> 'string')
     or (select count(*) from jsonb_object_keys(f)) > 3 then
    raise exception 'rpt_aggregate: filters are up to three {"dimension": "code"} from %', array_to_string(dims, ', ') using errcode = 'invalid_parameter_value';
  end if;
  if p_as_of is null or p_as_of > current_date or p_as_of < date '2000-01-01'
     or not (p_as_of = current_date or p_as_of = (date_trunc('month', p_as_of) + interval '1 month - 1 day')::date) then
    raise exception 'rpt_aggregate: as_of is today or the last day of a past month' using errcode = 'invalid_parameter_value';
  end if;
  if current_setting('transaction_read_only') = 'on' then
    raise exception 'rpt_aggregate: each call is logged (SEC-050), and this transaction is read-only; ask in a read-write transaction'
      using errcode = 'insufficient_privilege';
  end if;
  if (select count(*) from aggregate_log l where l.reader_person_id = me and l.day = current_date) >= core_aggregate_budget() then
    raise exception 'rpt_aggregate: the daily budget of % calls is used up' , core_aggregate_budget() using errcode = 'program_limit_exceeded';
  end if;
  if p_metric = 'average_base_pay' or 'pay_grade' = any (d) or f ? 'pay_grade' then
    classes := classes || 'compensation'::text;
  end if;

  -- The population: people in headcount on the date (primary employments) whom the reader reaches for every class by a
  -- read grant or an aggregate grant. A person is visible when the reader may read their rows for every class.
  -- Worked out into arrays here, never into a temporary table (a caller could have made one of the same name first).
  select * into re from core_aggregate_reach('employment');
  if 'compensation' = any (classes) then
    select * into rc from core_aggregate_reach('compensation');
  else
    rc := re;                                       -- employment only: the same answer twice
  end if;
  select count(*) filter (where not (v_e and v_c)), array_agg(x.person_id)
    into hid, pop_ids
    from (select h.person_id,
                 (re.reads_all or h.person_id = any (re.read_ids)) as v_e,
                 (rc.reads_all or h.person_id = any (rc.read_ids)) as v_c,
                 (re.reads_all or re.agg_all or h.person_id = any (re.read_ids) or h.person_id = any (re.agg_ids)) as r_e,
                 (rc.reads_all or rc.agg_all or h.person_id = any (rc.read_ids) or h.person_id = any (rc.agg_ids)) as r_c
            from rpt_headcount_on(p_as_of, now()) h where h.is_primary) x
   where x.r_e and x.r_c;
  visible := coalesce(hid, 0) = 0 and agent is null;
  pop_ids := coalesce(pop_ids, '{}');

  with h as (
    select h.*, (select o.code from org_unit o where o.id = h.company_id) as company,
           (select o.code from org_unit o where o.id = h.cost_center_id) as cost_center,
           (select o.code from org_unit o where o.id = h.location_id) as location,
           (select o.code from org_unit o where o.id = h.supervisory_org_id) as supervisory_org,
           (select j.code from job_profile j where j.id = h.job_profile_id) as job_profile
      from rpt_headcount_on(p_as_of, now()) h
     where h.is_primary and h.person_id = any (pop_ids)
  ), labelled as (
    select jsonb_build_object('worker_type', h.worker_type, 'company', h.company, 'cost_center', h.cost_center,
                              'location', h.location, 'supervisory_org', h.supervisory_org, 'job_profile', h.job_profile,
                              'pay_grade', h.pay_grade) as lab,
           h.fte, h.years_of_service, h.annual_base_pay, h.pay_currency
      from h
  ), kept as (
    select l.* from labelled l
     where not exists (select 1 from jsonb_each_text(f) e where (l.lab ->> e.key) is distinct from e.value)
  )
  select count(*)::int,
         jsonb_agg(jsonb_build_object('d1', g.d1, 'd2', g.d2, 'n', g.n, 'v', g.v) order by g.d1, g.d2)
    into pop, cells
    from (select coalesce(case when cardinality(d) >= 1 then k2.lab ->> d[1] end, case when cardinality(d) >= 1 then '(none)' end) as d1,
                 coalesce(case when cardinality(d) = 2 then k2.lab ->> d[2] end, case when cardinality(d) = 2 then '(none)' end) as d2,
                 count(*) as n,
                 case p_metric
                   when 'headcount' then count(*)::numeric
                   when 'fte' then round(sum(k2.fte), 2)
                   when 'length_of_service' then round(avg(k2.years_of_service), 2)
                   else case when count(distinct k2.pay_currency) filter (where k2.annual_base_pay is not null) = 1
                             then round(avg(k2.annual_base_pay), 0) end
                 end as v
            from kept k2 group by 1, 2) g;
  -- pop above counted groups; the population is the sum of their sizes.
  select coalesce(sum((x ->> 'n')::int), 0) into total from jsonb_array_elements(coalesce(cells, '[]')) x;
  if visible then
    out := coalesce((select jsonb_agg(x || jsonb_build_object('suppressed', false)) from jsonb_array_elements(coalesce(cells, '[]')) x), '[]');
  else
    out := case when cardinality(d) = 2 then rpt_suppress_2d(coalesce(cells, '[]')) else rpt_suppress(coalesce(cells, '[]')) end;
  end if;
  select count(*) filter (where (x ->> 'suppressed')::boolean) into hid from jsonb_array_elements(out) x;

  insert into aggregate_log (reader_person_id, via_agent, metric, dimensions, filters, as_of, population, cells, hidden,
                                      suppressed, purpose, channel)
  values (me, agent, p_metric, d, f, p_as_of, total, jsonb_array_length(out), hid, not visible,
          left(nullif(btrim(c ->> 'purpose'), ''), 200), left(nullif(btrim(c ->> 'channel'), ''), 40));

  if cardinality(d) > 0 then
    return query
      select x ->> 'd1', x ->> 'd2', (x ->> 'n')::int, (x ->> 'v')::numeric, (x ->> 'suppressed')::boolean
        from jsonb_array_elements(out) x;
  end if;
  -- The total: the whole filtered population, shown unless it is itself small (and the reader does not see every row).
  return query
    select '(total)'::text, null::text,
           case when not visible and total between 1 and core_suppression_min() - 1 then null else total end,
           case when not visible and total between 1 and core_suppression_min() - 1 then null
                when cardinality(d) = 0 then (select (x ->> 'v')::numeric from jsonb_array_elements(coalesce(cells, '[]')) x limit 1)
                else null end,
           not visible and total between 1 and core_suppression_min() - 1;
end $$;
comment on function rpt_aggregate(text, text[], jsonb, date) is
  'SEC-050: people figures for readers who may have totals but not rows, and for text-to-SQL questions the visible rows cannot answer. Metric: headcount, fte, length_of_service or average_base_pay. Dimensions: up to two of worker_type, company, cost_center, location, supervisory_org, job_profile, pay_grade (codes). Filters: up to three {"dimension": "code"}. As-of: today or a past month end. Cells under 5 people are suppressed with complementary suppression (rpt_suppress) unless the reader sees every row; an agent is always suppressed. A (total) row follows. Each call is logged and counts toward a daily budget of 200.';

-- The calls, for security_admin, privacy_officer and the auditor (never an agent).
create function aggregate_queries(p_from date default current_date - 7, p_to date default current_date)
returns table (id bigint, at timestamptz, reader_person_id uuid, via_agent text, metric text, dimensions text[], filters jsonb,
               as_of date, population int, cells int, hidden int, suppressed boolean, purpose text, channel text, calls_that_day bigint)
language plpgsql stable security definer as $$
begin
  if not (core_has_role('security_admin') or core_has_role('privacy_officer')
          or pg_catalog.pg_has_role(session_user, 'core_auditor', 'MEMBER')) or core_agent_session() then
    raise exception 'aggregate_queries: security_admin, privacy_officer or the auditor, never an agent' using errcode = 'insufficient_privilege';
  end if;
  return query
  select l.id, l.at, l.reader_person_id, l.via_agent, l.metric, l.dimensions, l.filters, l.as_of, l.population, l.cells,
         l.hidden, l.suppressed, l.purpose, l.channel,
         count(*) over (partition by l.reader_person_id, l.day)
    from aggregate_log l
   where l.day between p_from and p_to
   order by l.at, l.id;
end $$;
comment on function aggregate_queries(date, date) is
  'SEC-050: every rpt_aggregate call in the dates, with how many calls the reader made that day, for security_admin, privacy_officer or the auditor (never an agent).';

-- ---------------------------------------------------------------------------------------------------------------
-- Pin, own and grant (create or replace drops a function's search_path).
do $$ declare f text; begin
  foreach f in array array['core_my_grants()', 'core_my_segment_grants()', 'core_my_aggregate_grants(text)',
                           'core_aggregate_log_append_only()', 'core_aggregate_budget()', 'core_aggregate_reach(text)', 'rpt_suppress_2d(jsonb, integer)',
                           'rpt_aggregate(text, text[], jsonb, date)', 'aggregate_queries(date, date)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function rpt_aggregate(text, text[], jsonb, date), aggregate_queries(date, date) to core_app;
grant execute on function aggregate_queries(date, date) to core_auditor;
