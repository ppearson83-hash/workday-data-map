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
-- * Decision recorded (SEC-050, after core review): a suppressed reader (an agent, or anyone who does not see every row)
--   gets one table per call over the whole population: no filters, since a filter can fetch a complement cell on its
--   own and the total minus the shown cells then gives the hidden one; a value metric (FTE, service, pay) by one
--   dimension only; pay rounded to the nearest thousand; and the threshold counts the people the figure is over (for
--   pay, those with base pay). The day is the UTC day, and one reader's calls queue on an advisory lock.
--
-- * Decision recorded (second core review): value figures for a suppressed reader carry noise of up to 5% fixed by the
--   people in the cell, so one table on two dates no longer gives a joiner's or leaver's pay by subtraction (before,
--   within 1 to 3%); and rpt_suppress_2d audits its own output by exact elimination over every public margin (a rank
--   test), so no hidden small cell can be worked out from the row, column and grand totals, or refuses the table.
--   Fourth review: it also propagates bounds (every hidden cell holds at least 1), so a line whose total equals its
--   number of hidden cells no longer gives each of them as 1.
--
-- Residuals, accepted (design.md): headcounts on two dates still differ by the joiners and leavers (as rpt_headcount_by
-- accepts), and many calls over many dates average the noise only as far as different people sets allow; a direct database session can roll a call back to a savepoint and keep the result
-- with no log row (the text-to-SQL guard runs one SELECT, which cannot), so the budget and log are a record and a speed
-- bump, not the control; segment-scope roles cannot hold an aggregate grant yet; and an agent may still read the rows
-- its person may read through free SQL (only its aggregate path is fixed here).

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
  day date not null default (now() at time zone 'UTC')::date,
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
-- Append-only, but for aggregate_log_purge removing rows past retention (two years, as read_log).
create function core_aggregate_log_append_only() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' and current_setting('core.aggregate_log_purge', true) = 'on' and old.at < now() - interval '2 years' then
    return old;
  end if;
  raise exception 'aggregate_log is append-only' using errcode = 'insufficient_privilege';
end $$;
create function aggregate_log_purge() returns bigint language plpgsql volatile security definer as $$
declare n bigint;
begin
  perform set_config('core.aggregate_log_purge', 'on', true);
  delete from aggregate_log l where l.at < now() - interval '2 years';
  get diagnostics n = row_count;
  perform set_config('core.aggregate_log_purge', 'off', true);
  return n;
end $$;
comment on function aggregate_log_purge() is 'SEC-050: removes aggregate_log rows older than two years (read_log''s retention). Owner only (not granted).';
create trigger aggregate_log_append_only before update or delete on aggregate_log
  for each row execute function core_aggregate_log_append_only();
create trigger aggregate_log_no_truncate before truncate on aggregate_log
  for each statement execute function core_aggregate_log_append_only();

create function core_aggregate_budget() returns int language sql immutable as $$ select 200 $$;
comment on function core_aggregate_budget() is 'SEC-050: how many rpt_aggregate calls one reader may make in a day (200).';
-- The key for the noise on value figures a suppressed reader gets: random per database, read only by rpt_aggregate.
create table aggregate_noise_key (id boolean primary key default true check (id), key text not null);
insert into aggregate_noise_key (key) values (gen_random_uuid()::text || gen_random_uuid()::text);
insert into sensitivity_register (table_name, class, person_column) values ('aggregate_noise_key', 'internal', 'id');
comment on table aggregate_noise_key is 'SEC-050: one random key per database that seeds the noise on value figures for suppressed readers (rpt_aggregate). Nobody but the owner reads it. Sensitivity class: internal.';
comment on column aggregate_noise_key.id is 'Always true: one row.';
comment on column aggregate_noise_key.key is 'The random key.';
alter table aggregate_noise_key enable row level security;
alter table aggregate_noise_key force row level security;
revoke all on aggregate_noise_key from public;

create function core_aggregate_today() returns date language sql stable as $$ select (now() at time zone 'UTC')::date $$;
comment on function core_aggregate_today() is 'SEC-050: the day for rpt_aggregate''s budget and as-of, in UTC whatever the session time zone.';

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
  d1 text[]; d2 text[]; k bigint[]; hidden boolean[]; exposed boolean[];
  changed boolean; fixed boolean; g text; axis int; i int; cj int; r int; q int; pick int; best bigint; cnt int; tot bigint;
  rounds int; audits int := 0;
  cols int[]; nc int; nr int; a numeric[]; f numeric; piv int; prow int; pivcol int[]; lines text[]; la int[]; determined int;
  lo bigint[]; hi bigint[]; members int[]; rest bigint; slo bigint; shi bigint; pin_axis int; pin_line text;
begin
  if n = 0 then
    return '[]'::jsonb;
  end if;
  select array_agg(x ->> 'd1' order by o), array_agg(x ->> 'd2' order by o), array_agg((x ->> 'n')::bigint order by o)
    into d1, d2, k from jsonb_array_elements(p_cells) with ordinality t(x, o);
  hidden := array(select k[j] between 1 and p_min - 1 from generate_series(1, n) j);
  exposed := array(select false from generate_series(1, n) j);
  loop
    audits := audits + 1;
    if audits > 10 * n + 10 then
      raise exception 'rpt_aggregate: this table cannot be shown by two dimensions without giving a small group away; ask by one dimension'
        using errcode = 'insufficient_privilege';
    end if;
    -- 1. Protect each line: a row or column with hidden cells needs at least two holding at least min people.
    changed := true; rounds := 0;
    while changed and rounds < 100 loop
      changed := false; rounds := rounds + 1;
      for axis in 1 .. 2 loop
        for g in select distinct case axis when 1 then d1[j] else d2[j] end from generate_series(1, n) j loop
          select count(*), coalesce(sum(k[j]), 0) into cnt, tot from generate_series(1, n) j
           where hidden[j] and (case axis when 1 then d1[j] else d2[j] end) is not distinct from g;
          continue when cnt = 0 or (cnt >= 2 and tot >= p_min);
          pick := null; best := null;
          for i in 1 .. n loop
            if not hidden[i] and not exposed[i] and k[i] > 0 and (case axis when 1 then d1[i] else d2[i] end) is not distinct from g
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
    -- 2. Audit as an attacker would, by linear algebra: the public equations are every row and column total of at
    -- least min people (a one-dimension call shows it) and the grand total, over the hidden cells. A hidden cell is
    -- worked out exactly when its unit vector lies in the row space: in the fully reduced echelon form, its column is
    -- a pivot whose row is zero in every free column. Exact integer (fraction-free) elimination.
    cols := array(select j from generate_series(1, n) j where hidden[j] order by j);
    nc := cardinality(cols);
    exit when nc = 0;
    -- The public totals are what the one-dimension calls show: each line total that survives rpt_suppress over the
    -- line totals of its axis, and the grand total when it is not small.
    lines := '{}'; la := '{}';
    if (select sum(x) from unnest(k) x) >= p_min then
      lines := lines || ''::text; la := la || 0;
    end if;
    for axis in 1 .. 2 loop
      for g in select x ->> 'd1' from jsonb_array_elements(rpt_suppress((
                 select jsonb_agg(jsonb_build_object('d1', t.g, 'n', t.n, 'v', t.n))
                   from (select case axis when 1 then d1[j] else d2[j] end as g, sum(k[j]) as n
                           from generate_series(1, n) j group by 1) t), p_min)) x
               where not (x ->> 'suppressed')::boolean loop
        lines := lines || g; la := la || axis;
      end loop;
    end loop;
    nr := cardinality(la);
    a := array_fill(0::numeric, array[greatest(nr, 1), nc]);
    for r in 1 .. nr loop
      for q in 1 .. nc loop
        cj := cols[q];
        if la[r] = 0 or (case la[r] when 1 then d1[cj] else d2[cj] end) is not distinct from lines[r] then
          a[r][q] := 1;
        end if;
      end loop;
    end loop;
    pivcol := array_fill(0, array[greatest(nr, 1)]);
    prow := 0;
    for q in 1 .. nc loop
      exit when prow >= nr;
      piv := null;
      for r in prow + 1 .. nr loop
        if a[r][q] <> 0 then piv := r; exit; end if;
      end loop;
      continue when piv is null;
      prow := prow + 1;
      if piv <> prow then
        for i in 1 .. nc loop
          f := a[piv][i]; a[piv][i] := a[prow][i]; a[prow][i] := f;
        end loop;
      end if;
      pivcol[prow] := q;
      for r in 1 .. nr loop
        continue when r = prow or a[r][q] = 0;
        f := a[r][q];
        for i in 1 .. nc loop
          a[r][i] := a[r][i] * a[prow][q] - a[prow][i] * f;
        end loop;
        f := 0;
        for i in 1 .. nc loop
          f := gcd(f, a[r][i]);
        end loop;
        if f > 1 then
          for i in 1 .. nc loop a[r][i] := a[r][i] / f; end loop;
        end if;
      end loop;
    end loop;
    determined := null; pin_axis := null;
    for r in 1 .. prow loop
      q := pivcol[r];
      continue when exists (select 1 from generate_series(1, nc) z where z <> q and a[r][z] <> 0);
      determined := cols[q];
      exit;
    end loop;
    -- 3. Audit the bounds as well: only groups with people come back, so every hidden cell holds at least 1. Start
    -- each at [1, grand total] and tighten from each public total (its hidden part is the total less its shown
    -- cells) until nothing moves. A cell whose bounds meet is given away, although no equation solves it alone (a
    -- column of 29 hidden cells totalling 29 is 29 ones).
    if determined is null then
      lo := array(select case when hidden[j] then 1::bigint else k[j] end from generate_series(1, n) j);
      hi := array(select case when hidden[j] then (select sum(x) from unnest(k) x) else k[j] end from generate_series(1, n) j);
      changed := true; rounds := 0;
      while changed and determined is null and rounds < 200 loop
        changed := false; rounds := rounds + 1;
        for r in 1 .. nr loop
          members := array(select j from generate_series(1, n) j
                            where la[r] = 0 or (case la[r] when 1 then d1[j] else d2[j] end) is not distinct from lines[r]);
          select coalesce(sum(k[j]), 0), coalesce(sum(k[j]) filter (where not hidden[j]), 0),
                 coalesce(sum(lo[j]) filter (where hidden[j]), 0), coalesce(sum(hi[j]) filter (where hidden[j]), 0)
            into tot, rest, slo, shi from unnest(members) j;
          rest := tot - rest;  -- what the hidden cells of this line add up to
          foreach i in array members loop
            continue when not hidden[i];
            if rest - (shi - hi[i]) > lo[i] then
              lo[i] := rest - (shi - hi[i]); changed := true;
            end if;
            if rest - (slo - lo[i]) < hi[i] then
              hi[i] := rest - (slo - lo[i]); changed := true;
            end if;
            if lo[i] = hi[i] then
              determined := i; pin_axis := la[r]; pin_line := lines[r];
              exit;
            end if;
          end loop;
          exit when determined is not null;
        end loop;
      end loop;
    end if;
    exit when determined is null;
    if k[determined] >= p_min then
      -- A complement the totals give away is public anyway: show it, and never pick it again.
      hidden[determined] := false; exposed[determined] := true;
    else
      -- A small cell the totals give away: hide the smallest shown cell of the line that pinned it (bounds), else of
      -- its row, else of its column.
      pick := null;
      foreach axis in array array[coalesce(pin_axis, -1), 1, 2] loop
        continue when axis = -1;
        best := null;
        for i in 1 .. n loop
          if not hidden[i] and not exposed[i] and k[i] > 0 and i <> determined
             and (axis = 0 or (case axis when 1 then d1[i] else d2[i] end)
                              is not distinct from (case axis when 1 then d1[determined] else d2[determined] end))
             and (best is null or k[i] < best) then
            pick := i; best := k[i];
          end if;
        end loop;
        exit when pick is not null;
      end loop;
      if pick is null then
        raise exception 'rpt_aggregate: this table cannot be shown by two dimensions without giving a small group away; ask by one dimension'
          using errcode = 'insufficient_privilege';
      end if;
      hidden[pick] := true;
    end if;
  end loop;
  return (select jsonb_agg(case when hidden[o] then x || jsonb_build_object('n', null, 'v', null, 'suppressed', true)
                                else x || jsonb_build_object('suppressed', false) end order by o)
            from jsonb_array_elements(p_cells) with ordinality t(x, o));
end $$;
comment on function rpt_suppress_2d(jsonb, int) is
  'SEC-050: small-cell suppression for cells cut by two dimensions (d1, d2, n, v): every row and every column is suppressed as its own table (rpt_suppress''s rule), then audited by exact linear algebra against every public margin (row and column totals of at least min, and the grand total) until no hidden small cell can be worked out from them; refuses a table that cannot be made safe.';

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

-- The noise factor: 1 for a reader who sees every row, else 1 + u/20 with u in [-1, 1) from the key, the metric and
-- the exact people in the cell. Internal; not granted.
create function rpt_aggregate_noise(p_visible boolean, p_key text, p_metric text, p_people text) returns numeric
language sql immutable as $$
  select case when p_visible or p_people is null then 1::numeric
              else 1 + (('x' || substr(md5(p_key || '|' || p_metric || '|' || p_people), 1, 8))::bit(32)::int)::numeric / 2147483648 / 20 end
$$;

create function rpt_aggregate(p_metric text, p_dimensions text[] default '{}', p_filters jsonb default '{}',
                              p_as_of date default null)
returns table (dimension_1 text, dimension_2 text, people int, value numeric, suppressed boolean)
language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  agent text := core_via_agent();
  c jsonb := coalesce(nullif(current_setting('request.jwt.claims', true), '')::jsonb, '{}');
  dims constant text[] := array['worker_type', 'company', 'cost_center', 'location', 'supervisory_org', 'job_profile', 'pay_grade'];
  d text[] := coalesce(p_dimensions, '{}');
  f jsonb := coalesce(p_filters, '{}');
  today date := core_aggregate_today();
  as_of date := coalesce(p_as_of, core_aggregate_today());
  classes text[] := array['employment'];
  re record;
  rc record;
  rows_j jsonb;
  visible boolean := true;
  cells jsonb;
  out jsonb;
  total int;
  hid int;
  nkey text := (select k.key from aggregate_noise_key k);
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
  -- Today is the UTC day, never the session's time zone (which the caller sets).
  if as_of > today or as_of < date '2000-01-01'
     or not (as_of = today or as_of = (date_trunc('month', as_of) + interval '1 month - 1 day')::date) then
    raise exception 'rpt_aggregate: as_of is today (UTC) or the last day of a past month' using errcode = 'invalid_parameter_value';
  end if;
  if current_setting('transaction_read_only') = 'on' then
    raise exception 'rpt_aggregate: each call is logged (SEC-050), and this transaction is read-only; ask in a read-write transaction'
      using errcode = 'insufficient_privilege';
  end if;
  -- One reader's calls queue here, so concurrent calls cannot all pass the count.
  perform pg_advisory_xact_lock(hashtext('rpt_aggregate:' || me::text));
  if (select count(*) from aggregate_log l where l.reader_person_id = me and l.day = today) >= core_aggregate_budget() then
    raise exception 'rpt_aggregate: the daily budget of % calls is used up' , core_aggregate_budget() using errcode = 'program_limit_exceeded';
  end if;
  if p_metric = 'average_base_pay' or 'pay_grade' = any (d) or f ? 'pay_grade' then
    classes := classes || 'compensation'::text;
  end if;

  -- The population: people in headcount on the date (primary employments) whom the reader reaches for every class by a
  -- read grant or an aggregate grant. A person is visible when the reader may read their rows for every class.
  -- One scan of headcount, kept as a jsonb array, never in a temporary table (a caller could have made one first).
  select * into re from core_aggregate_reach('employment');
  if 'compensation' = any (classes) then
    select * into rc from core_aggregate_reach('compensation');
  else
    rc := re;                                       -- employment only: the same answer twice
  end if;
  select count(*) filter (where not x.vis),
         coalesce(jsonb_agg(jsonb_build_object(
           'worker_type', x.worker_type,
           'company', (select o.code from org_unit o where o.id = x.company_id),
           'cost_center', (select o.code from org_unit o where o.id = x.cost_center_id),
           'location', (select o.code from org_unit o where o.id = x.location_id),
           'supervisory_org', (select o.code from org_unit o where o.id = x.supervisory_org_id),
           'job_profile', (select j.code from job_profile j where j.id = x.job_profile_id),
           'pay_grade', x.pay_grade,
           'fte', x.fte, 'years', x.years_of_service, 'pay', x.annual_base_pay, 'currency', x.pay_currency,
           'pid', x.person_id)), '[]')
    into hid, rows_j
    from (select h.*,
                 (re.reads_all or h.person_id = any (re.read_ids)) and (rc.reads_all or h.person_id = any (rc.read_ids)) as vis,
                 (re.reads_all or re.agg_all or h.person_id = any (re.read_ids) or h.person_id = any (re.agg_ids))
                 and (rc.reads_all or rc.agg_all or h.person_id = any (rc.read_ids) or h.person_id = any (rc.agg_ids)) as reached
            from rpt_headcount_on(as_of, now()) h where h.is_primary) x
   where x.reached;
  visible := coalesce(hid, 0) = 0 and agent is null;

  -- A suppressed reader gets one table per question, cut by dimensions over the whole population: no filters (a filter
  -- fetches a complement cell on its own, and the total minus the shown cells then gives the hidden one), and a value
  -- metric (FTE, service, pay) by one dimension only. A value figure carries noise of up to 5% either way, fixed by
  -- the key and the exact people in the cell (asking again gives the same figure; two dates differing by one joiner
  -- give independent noise, so subtracting them no longer gives the joiner), and pay is rounded to the thousand.
  if not visible and f <> '{}'::jsonb then
    raise exception 'rpt_aggregate: filters need a reader who sees every row in the population; ask by dimension instead (SEC-050)'
      using errcode = 'insufficient_privilege';
  end if;
  if not visible and p_metric <> 'headcount' and cardinality(d) > 1 then
    raise exception 'rpt_aggregate: % takes one dimension for a reader who does not see every row (SEC-050)', p_metric
      using errcode = 'insufficient_privilege';
  end if;

  -- people is who the figure is over: everyone for headcount, those with a value for the others (pay: those with base
  -- pay), so suppression counts the people actually averaged.
  select jsonb_agg(jsonb_build_object('d1', g.d1, 'd2', g.d2, 'n', g.n, 'v', g.v) order by g.d1, g.d2)
    into cells
    from (select case when cardinality(d) >= 1 then coalesce(r ->> d[1], '(none)') end as d1,
                 case when cardinality(d) = 2 then coalesce(r ->> d[2], '(none)') end as d2,
                 case p_metric
                   when 'headcount' then count(*)
                   when 'fte' then count(r -> 'fte') filter (where jsonb_typeof(r -> 'fte') = 'number')
                   when 'length_of_service' then count(r -> 'years') filter (where jsonb_typeof(r -> 'years') = 'number')
                   else count(r -> 'pay') filter (where jsonb_typeof(r -> 'pay') = 'number')
                 end as n,
                 case p_metric
                   when 'headcount' then count(*)::numeric
                   when 'fte' then round(sum((r ->> 'fte')::numeric) * rpt_aggregate_noise(visible, nkey, p_metric,
                     string_agg(r ->> 'pid', ',' order by r ->> 'pid') filter (where jsonb_typeof(r -> 'fte') = 'number')), 2)
                   when 'length_of_service' then round(avg((r ->> 'years')::numeric) * rpt_aggregate_noise(visible, nkey, p_metric,
                     string_agg(r ->> 'pid', ',' order by r ->> 'pid') filter (where jsonb_typeof(r -> 'years') = 'number')), 2)
                   else case when count(distinct r ->> 'currency') filter (where jsonb_typeof(r -> 'pay') = 'number') = 1
                             then round(avg((r ->> 'pay')::numeric) * rpt_aggregate_noise(visible, nkey, p_metric,
                                    string_agg(r ->> 'pid', ',' order by r ->> 'pid') filter (where jsonb_typeof(r -> 'pay') = 'number')),
                                  case when visible then 0 else -3 end) end
                 end as v
            from jsonb_array_elements(rows_j) r
           where not exists (select 1 from jsonb_each_text(f) e where (r ->> e.key) is distinct from e.value)
           group by 1, 2) g;
  cells := coalesce(cells, '[]');
  select coalesce(sum((x ->> 'n')::int), 0) into total from jsonb_array_elements(cells) x;
  if visible then
    out := coalesce((select jsonb_agg(x || jsonb_build_object('suppressed', false)) from jsonb_array_elements(cells) x), '[]');
  else
    out := case when cardinality(d) = 2 then rpt_suppress_2d(cells) else rpt_suppress(cells) end;
  end if;
  select count(*) filter (where (x ->> 'suppressed')::boolean) into hid from jsonb_array_elements(out) x;

  insert into aggregate_log (day, reader_person_id, via_agent, metric, dimensions, filters, as_of, population, cells, hidden,
                             suppressed, purpose, channel)
  values (today, me, agent, p_metric, d, f, as_of, total, jsonb_array_length(out), hid, not visible,
          left(nullif(btrim(c ->> 'purpose'), ''), 200), left(nullif(btrim(c ->> 'channel'), ''), 40));

  if cardinality(d) > 0 then
    return query
      select x ->> 'd1', x ->> 'd2', (x ->> 'n')::int, (x ->> 'v')::numeric, (x ->> 'suppressed')::boolean
        from jsonb_array_elements(out) x;
  end if;
  -- The total: the whole population, shown unless it is itself small (and the reader does not see every row). Its
  -- value is the metric over everyone only with no dimension (the cells' values do not add up for averages).
  return query
    select '(total)'::text, null::text,
           case when not visible and total between 1 and core_suppression_min() - 1 then null else total end,
           case when not visible and total between 1 and core_suppression_min() - 1 then null
                when cardinality(d) = 0 then (select (x ->> 'v')::numeric from jsonb_array_elements(cells) x limit 1)
                else null end,
           not visible and total between 1 and core_suppression_min() - 1;
end $$;
comment on function rpt_aggregate(text, text[], jsonb, date) is
  'SEC-050: people figures for readers who may have totals but not rows, and for text-to-SQL questions the visible rows cannot answer. Metric: headcount, fte, length_of_service or average_base_pay. Dimensions: up to two of worker_type, company, cost_center, location, supervisory_org, job_profile, pay_grade (codes). Filters: up to three {"dimension": "code"}, only for a reader who sees every row. As-of: today (UTC) or a past month end. Unless the reader sees every row (never an agent), cells under 5 people are suppressed with complementary suppression, a value metric takes one dimension and carries up to 5% noise fixed by the people in the cell, and pay is rounded to the thousand. A (total) row follows. Each call is logged and counts toward a daily budget of 200.';

-- The calls, for security_admin, privacy_officer and the auditor (never an agent).
create function aggregate_queries(p_from date default core_aggregate_today() - 7, p_to date default core_aggregate_today())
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
-- 5. explain_access says when the only grant is aggregate (0048's function, one more answer).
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
  if chain is null and exists (select 1 from core_my_aggregate_grants(cls)) then
    return jsonb_build_object('field', p_field, 'class', cls, 'allowed', false, 'reason', 'aggregate only (rpt_aggregate)');
  end if;
  if chain is null then
    return jsonb_build_object('field', p_field, 'class', cls, 'allowed', false, 'reason', 'no grant');
  end if;
  return jsonb_build_object('field', p_field, 'class', cls, 'allowed', true, 'grants', chain);
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Pin, own and grant (create or replace drops a function's search_path).
do $$ declare f text; begin
  foreach f in array array['core_my_grants()', 'core_my_segment_grants()', 'core_my_aggregate_grants(text)',
                           'core_aggregate_log_append_only()', 'aggregate_log_purge()', 'core_aggregate_budget()', 'core_aggregate_today()', 'core_aggregate_reach(text)', 'rpt_suppress_2d(jsonb, integer)', 'rpt_aggregate_noise(boolean, text, text, text)',
                           'rpt_aggregate(text, text[], jsonb, date)', 'aggregate_queries(date, date)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
do $$ begin execute format('alter function explain_access(uuid, text) set search_path = %I, pg_temp', current_schema()); end $$;
grant execute on function rpt_aggregate(text, text[], jsonb, date), aggregate_queries(date, date) to core_app;
grant execute on function aggregate_queries(date, date), core_aggregate_today() to core_auditor;
grant execute on function core_aggregate_today() to core_app;   -- aggregate_queries' defaults call it as the caller
