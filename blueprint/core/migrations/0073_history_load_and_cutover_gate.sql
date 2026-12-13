-- HR-015, migration 0073: load HR history as events, and a cutover gate per domain.
--
-- Before: the HR-008 loader brought the versions of assignment, org assignment and compensation that a staging run
-- holds, but hung all of them on one migration.snapshot event dated the day of the run, and it brought no time off.
-- Nothing in the database said whether a domain was ready to cut over.
--
-- After:
-- * hr_load_history(table, group, rows) is hr_load_replace (0047) for a history load: the open versions of one group
--   are closed in recorded time and the staged versions inserted, each pointing at a migration.history event of the
--   batch whose effective date is the day that version started. One event per employment and date, shared by the
--   three tables and by time off.
-- * hr_load_leave(employment, plan, lines) brings the leave ledger of one employment and plan to the source's, date
--   by date. A date with no line yet gets the source's lines (grant, accrual and expiry keep their type; anything
--   else arrives as an adjustment, because taken and cancelled lines need a request here). A date that already has
--   lines gets one adjustment for the difference, so a second run with the same extract writes nothing, and a line
--   the target posted by itself before the load is not counted twice. The ledger stays append-only. Until absence is
--   cut over the source is the master: a line the target has and the source does not is reversed by the next sync.
-- * leave_ledger_date_late_lines (0030) leaves a migrated line on its own date. It used to move any adjustment dated
--   before a posted plan line to today, which would put migrated history on the day of the load.
-- * cutover_reconciliation, cutover_difference and cutover_signoff: what each reconciliation of a domain (core_hr,
--   absence, compensation) found, and who signed off which difference, when and why. Append-only. They hold the
--   metric and the key of each line that differs, never a figure: the figures are in the reconciliation report in
--   the private store, whose sha256 the row keeps.
-- * cutover_record() stores a reconciliation (the HR loader login or the owner; blueprint/hr/load/reconcile.py
--   --record). cutover_sign_off() signs one difference off: a signed-in HR admin for the whole company, never an
--   agent, never someone who ran an HR load, with a reason of 10 to 500 characters. cutover_gate() says open or
--   closed per domain: closed until the domain was reconciled, when its latest reconciliation compared no line,
--   while any difference of that reconciliation is not signed off, and again as soon as an HR load writes rows the
--   reconciliation did not see.
-- * "Did not see" is by load batch, not by clock. A batch's finished_at is the start of the load's transaction, so
--   a load that began before a reconciliation was recorded and committed after it would look older than the
--   reconciliation. Instead the reconciliation keeps the highest load batch that had written rows when the target
--   was read (cutover_load_mark(), read in the same statement as the target totals and passed to cutover_record),
--   and the gate is closed while a later batch with rows exists. HR loads run one at a time (load.py holds the
--   'hr-load' advisory lock from before it opens its batch until it commits), so batches commit in id order.
--   cutover_record refuses while that lock is held or any load batch is open, and refuses a mark higher than the
--   batches that exist. Recording an old report again cannot open the gate: its mark is older than the loads since.
--
-- Residuals (blueprint/hr/load/README.md): the reconciliation is worked out by the script and recorded by the
-- loader login, so the gate is evidence someone recorded, not proof (as SEC-014's gate_evidence is); a sign-off
-- holds for one reconciliation only, so the last sync before cutover is reconciled and signed again. The gate
-- reports and blocks nothing: in particular hr_load_leave still reverses a line the target posted by itself after
-- absence is cut over, because nothing here records that a domain was cut over. Refusing the leave sync (and the
-- history load) for a domain that is cut over is a later item; until then the HR loader login is retired, or its
-- core_hr_loader grant revoked, at cutover.

-- ---------------------------------------------------------------------------------------------------------------
-- History events and versions.
-- The three hr_load_* functions of this migration follow 0047's rule for what the HR loader login may call: SECURITY
-- DEFINER with search_path pg_catalog, pg_temp and every name schema-qualified. Written with @s for the quoted schema
-- and @n for its name as a literal, filled in below (as 0047 does). The triggers on the tables they write pin their
-- own search_path (0047 and the migrations of those tables; leave_ledger_date_late_lines at the end of this file).
do $migration$
declare
  body text := $body$
create function @s.hr_load_history_event(p_batch bigint, p_employment uuid, p_on date) returns bigint
language plpgsql volatile security definer
set search_path = pg_catalog, pg_temp as $f$
declare ev bigint;
begin
  select e.id into ev from @s.event_log e
   where e.load_batch_id = p_batch and e.event_type = 'migration.history' and e.subject_type = 'employment'
     and e.subject_id = p_employment and e.effective_date = p_on;
  if ev is null then
    insert into @s.event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service, load_batch_id)
    values ('migration.history', 'employment', p_employment, p_on,
            jsonb_build_object('source', 'staging', 'run_id', nullif(current_setting('hr_load.run_id', true), '')),
            'load', p_batch)
    returning id into ev;
  end if;
  return ev;
end $f$;

create function @s.hr_load_history(p_table text, p_group jsonb, p_rows jsonb) returns int
language plpgsql volatile security definer
set search_path = pg_catalog, pg_temp as $f$
declare
  b bigint := @s.hr_load_batch();
  allowed text[] := @s.hr_load_columns(p_table);
  grp text[] := case p_table when 'assignment' then array['employment_id'] when 'org_assignment' then array['employment_id', 'org_type']
                             when 'compensation' then array['employment_id', 'component'] end;
  emp uuid := (p_group ->> 'employment_id')::uuid;
  bad text[];
  closed bigint[];
begin
  if grp is null then
    raise exception 'hr_load_history: % is not a versioned table a load writes', p_table using errcode = 'insufficient_privilege';
  end if;
  if (select coalesce(array_agg(k order by k), '{}') from jsonb_object_keys(p_group) k) <> (select array_agg(g order by g) from unnest(grp) g) then
    raise exception 'hr_load_history: % is grouped by %', p_table, grp using errcode = 'invalid_parameter_value';
  end if;
  select array_agg(distinct k) into bad from jsonb_array_elements(p_rows) r, jsonb_object_keys(r) k where k <> all (allowed);
  if bad is not null then
    raise exception 'hr_load_history: % takes no column %', p_table, bad using errcode = 'insufficient_privilege';
  end if;
  if exists (select 1 from jsonb_array_elements(p_rows) r, unnest(grp) g where r -> g is distinct from p_group -> g) then
    raise exception 'hr_load_history: every row must belong to the group' using errcode = 'invalid_parameter_value';
  end if;
  if not @s.hr_load_in_scope('employment', emp, b) then
    raise exception 'hr_load_history: employment % has no Workday id and was not loaded by this batch', emp
      using errcode = 'insufficient_privilege';
  end if;
  perform @s.hr_load_check_refs(p_table, r, b) from jsonb_array_elements(p_rows) r;
  execute format('with c as (update %I.%I t set recorded_during = tstzrange(lower(t.recorded_during), now()) '
                 'where upper_inf(t.recorded_during) and %s returning t.id) select array_agg(id) from c', @n, p_table,
                 (select string_agg(format('t.%I = (select v.%I from jsonb_populate_record(null::%I.%I, $1) v)', g, g, @n, p_table), ' and ')
                  from unnest(grp) g))
    into closed using p_group;
  insert into @s.load_batch_row (load_batch_id, table_name, row_key, op)
  select b, p_table, c::text, 'close' from unnest(closed) c;
  -- Each version points at the history event of the day it started (a version with no start: the day of the load).
  execute format('insert into %I.%I (%s, event_id, load_batch_id) '
                 'select %s, %I.hr_load_history_event($2, $3, coalesce(lower(v.valid_during), current_date)), $2 '
                 'from jsonb_populate_recordset(null::%I.%I, $1) v order by lower(v.valid_during) nulls first', @n, p_table,
                 (select string_agg(format('%I', c), ', ') from unnest(allowed) c),
                 (select string_agg(format('v.%I', c), ', ') from unnest(allowed) c), @n, @n, p_table)
    using p_rows, b, emp;
  return coalesce(cardinality(closed), 0);
exception when others then
  -- As 0047: a definer's error DETAIL would show the whole failing row; re-raise without it.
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
comment on function hr_load_history(text, jsonb, jsonb) is
  'HR-015: replace the open versions of one group (assignment, org_assignment or compensation of an employment in the migration''s scope) with the staged ones, each on a migration.history event dated the day the version started. The HR loader login, inside its open load batch. Returns how many versions it closed.';

-- ---------------------------------------------------------------------------------------------------------------
-- Time off: a migrated line keeps its date.
create or replace function leave_ledger_date_late_lines() returns trigger language plpgsql security definer as $$
declare last_rule date;
begin
  -- HR-015: a line a history load brings is dated as the source dated it.
  if new.event_id is not null and exists (select 1 from event_log e where e.id = new.event_id and e.event_type = 'migration.history') then
    return new;
  end if;
  if new.entry_type in ('taken', 'cancelled', 'adjustment') then
    select max(l.effective_date) into last_rule from leave_ledger l
    where l.employment_id = new.employment_id and l.plan_code = new.plan_code and l.leave_request_id is null
      and l.entry_type in ('grant', 'accrual', 'expiry') and l.effective_date <= current_date;
    if last_rule is not null and new.effective_date < last_rule then
      new.note := coalesce(new.note || ' ', '') || format('(dated %s, after the plan lines already posted on %s)', new.effective_date, last_rule);
      new.effective_date := current_date;
    end if;
  end if;
  return new;
end $$;

-- As the history functions above: 0047's rule.
do $migration$
declare
  body text := $body$
create function @s.hr_load_leave(p_employment uuid, p_plan text, p_lines jsonb) returns int
language plpgsql volatile security definer
set search_path = pg_catalog, pg_temp as $f$
declare
  b bigint := @s.hr_load_batch();
  n int;
  total int := 0;
begin
  if not @s.hr_load_in_scope('employment', p_employment, b) then
    raise exception 'hr_load_leave: employment % has no Workday id and was not loaded by this batch', p_employment
      using errcode = 'insufficient_privilege';
  end if;
  if not exists (select 1 from @s.leave_plan p where p.code = p_plan) then
    raise exception 'hr_load_leave: the target has no leave plan %', p_plan using errcode = 'foreign_key_violation';
  end if;
  if jsonb_typeof(p_lines) is distinct from 'array' or exists (
       select 1 from jsonb_array_elements(p_lines) l
        where jsonb_typeof(l) <> 'object' or (l ->> 'effective_date') is null or (l ->> 'days') is null
           or coalesce(l ->> 'entry_type', '') not in ('taken', 'cancelled', 'grant', 'accrual', 'expiry', 'adjustment')) then
    raise exception 'hr_load_leave: each line gives entry_type, days and effective_date' using errcode = 'invalid_parameter_value';
  end if;
  perform pg_advisory_xact_lock(hashtext('leave:' || p_employment::text || ':' || p_plan));
  -- 1. Dates that already have lines here (an earlier load's, or the target's own): one adjustment for the difference.
  with want as (select (l ->> 'effective_date')::date as d, sum((l ->> 'days')::numeric) as days
                  from jsonb_array_elements(p_lines) l group by 1),
       have as (select g.effective_date as d, sum(g.days) as days from @s.leave_ledger g
                 where g.employment_id = p_employment and g.plan_code = p_plan group by 1),
       ins as (insert into @s.leave_ledger (employment_id, plan_code, entry_type, days, effective_date, note, event_id)
               select p_employment, p_plan, 'adjustment', coalesce(w.days, 0) - h.days, h.d,
                      format('Migrated: the source shows %s for this date', coalesce(w.days, 0)),
                      @s.hr_load_history_event(b, p_employment, h.d)
                 from have h left join want w on w.d = h.d
                where coalesce(w.days, 0) <> h.days
               returning id),
       logged as (insert into @s.load_batch_row (load_batch_id, table_name, row_key, op)
                  select b, 'leave_ledger', i.id::text, 'insert' from ins i returning 1)
  select count(*) into n from logged;
  total := total + n;
  -- 2. Dates with no line here: the source's lines. Plan lines keep their type; the rest arrive as adjustments.
  with want as (select (l ->> 'effective_date')::date as d,
                       case when l ->> 'entry_type' in ('grant', 'accrual', 'expiry') then l ->> 'entry_type' else 'adjustment' end as t,
                       sum((l ->> 'days')::numeric) as days,
                       string_agg(distinct l ->> 'entry_type', ', ' order by l ->> 'entry_type') as source_types
                  from jsonb_array_elements(p_lines) l group by 1, 2),
       ins as (insert into @s.leave_ledger (employment_id, plan_code, entry_type, days, effective_date, note, event_id)
               select p_employment, p_plan, w.t, w.days, w.d, 'Migrated from the source system (' || w.source_types || ')',
                      @s.hr_load_history_event(b, p_employment, w.d)
                 from want w
                where w.days <> 0 and not exists (select 1 from @s.leave_ledger g where g.employment_id = p_employment
                                                   and g.plan_code = p_plan and g.effective_date = w.d)
               returning id),
       logged as (insert into @s.load_batch_row (load_batch_id, table_name, row_key, op)
                  select b, 'leave_ledger', i.id::text, 'insert' from ins i returning 1)
  select count(*) into n from logged;
  return total + n;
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
comment on function hr_load_leave(uuid, text, jsonb) is
  'HR-015: bring one employment''s leave ledger for a plan to the source''s, date by date, on migration.history events: the source''s lines where the date has none, one adjustment for the difference where it has. Append-only; a second call with the same lines writes nothing. The HR loader login, inside its open load batch. Returns the lines written.';

-- ---------------------------------------------------------------------------------------------------------------
-- The cutover gate.
create table cutover_reconciliation (
  id bigint generated by default as identity primary key,
  domain text not null check (domain in ('core_hr', 'absence', 'compensation')),
  run_id text not null check (run_id ~ '^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$'),
  as_of date not null,
  lines int not null check (lines >= 0),
  report_sha256 text not null check (report_sha256 ~ '^[0-9a-f]{64}$'),
  seen_load_batch bigint references load_batch,
  recorded_at timestamptz not null default now(),
  recorded_by text not null default session_user
);
create index cutover_reconciliation_domain on cutover_reconciliation (domain, id desc);
comment on table cutover_reconciliation is 'HR-015: one row each time a cutover domain (core_hr, absence, compensation) was reconciled against the source: the staging run, its date, how many lines were compared and the hash of the report. Append-only; written by cutover_record(). Sensitivity class: internal.';
comment on column cutover_reconciliation.id is 'Sequence. The latest row of a domain is the one its gate reads.';
comment on column cutover_reconciliation.domain is 'core_hr (headcount and FTE), absence (time-off balances) or compensation (base pay).';
comment on column cutover_reconciliation.run_id is 'The staging run that was reconciled.';
comment on column cutover_reconciliation.as_of is 'The date both sides were counted for.';
comment on column cutover_reconciliation.lines is 'How many lines of this domain were compared, matching ones included. A reconciliation that compared none leaves the gate closed.';
comment on column cutover_reconciliation.report_sha256 is 'sha256 of the reconciliation.json this row was recorded from; the report with the figures stays in the private store.';
comment on column cutover_reconciliation.seen_load_batch is 'The highest load batch that had written rows when the target side was read (cutover_load_mark()); null when no load had written any. The gate is closed while a later batch with rows exists.';
comment on column cutover_reconciliation.recorded_at is 'When it was recorded (set by the server).';
comment on column cutover_reconciliation.recorded_by is 'The login that recorded it (set by the server).';

create table cutover_difference (
  id bigint generated by default as identity primary key,
  reconciliation_id bigint not null references cutover_reconciliation,
  metric text not null check (metric ~ '^[a-z][a-z0-9_]{0,62}$'),
  key text not null check (length(key) between 1 and 200),
  unique (reconciliation_id, metric, key)
);
comment on table cutover_difference is 'HR-015: each line of a cutover reconciliation where source and target differ, by metric and key (a Workday id, a grade and currency, or an employment''s Workday id and a leave plan). No figures. Append-only. Sensitivity class: internal.';
comment on column cutover_difference.id is 'Sequence; what cutover_sign_off() takes.';
comment on column cutover_difference.reconciliation_id is 'The reconciliation that found it.';
comment on column cutover_difference.metric is 'The metric of the line, as the reconciliation report names it.';
comment on column cutover_difference.key is 'The key of the line: a Workday id or a grade and currency, never a name.';

create table cutover_signoff (
  id bigint generated by default as identity primary key,
  difference_id bigint not null unique references cutover_difference,
  signed_by uuid not null references person,
  signed_on date not null default current_date,
  reason text not null check (length(reason) between 10 and 500),
  signed_at timestamptz not null default now(),
  event_id bigint not null references event_log
);
comment on table cutover_signoff is 'HR-015: a named person accepting one cutover difference, with the date and the reason. Append-only; written by cutover_sign_off(). Sensitivity class: internal (no personal data beyond who signed).';
comment on column cutover_signoff.id is 'Sequence.';
comment on column cutover_signoff.difference_id is 'The difference signed off; one sign-off each.';
comment on column cutover_signoff.signed_by is 'The signed-in person who signed (an HR admin for the whole company, never an agent).';
comment on column cutover_signoff.signed_on is 'The date of the sign-off (set by the server).';
comment on column cutover_signoff.reason is 'Why the difference is accepted, 10 to 500 characters.';
comment on column cutover_signoff.signed_at is 'When it was signed (set by the server).';
comment on column cutover_signoff.event_id is 'The cutover.signed_off event that puts the sign-off in the audit chain.';

insert into sensitivity_register (table_name, class, person_column) values
  ('cutover_reconciliation', 'internal', 'id'),
  ('cutover_difference', 'internal', 'id'),
  ('cutover_signoff', 'internal', 'signed_by');

-- Forced row security and no policy for the application: it reads and writes through the functions below only. The
-- auditor (SEC-007) reads all three.
alter table cutover_reconciliation enable row level security;
alter table cutover_reconciliation force row level security;
alter table cutover_difference enable row level security;
alter table cutover_difference force row level security;
alter table cutover_signoff enable row level security;
alter table cutover_signoff force row level security;
revoke all on cutover_reconciliation, cutover_difference, cutover_signoff from public;
create policy cutover_reconciliation_auditor on cutover_reconciliation for select to core_auditor using (true);
create policy cutover_difference_auditor on cutover_difference for select to core_auditor using (true);
create policy cutover_signoff_auditor on cutover_signoff for select to core_auditor using (true);
grant select on cutover_reconciliation, cutover_difference, cutover_signoff to core_auditor;

create function cutover_append_only() returns trigger language plpgsql security invoker as $$
begin
  raise exception '% is append-only', tg_table_name using errcode = 'insufficient_privilege';
end $$;
create trigger cutover_reconciliation_append_only before update or delete on cutover_reconciliation
  for each row execute function cutover_append_only();
create trigger cutover_reconciliation_no_truncate before truncate on cutover_reconciliation
  for each statement execute function cutover_append_only();
create trigger cutover_difference_append_only before update or delete on cutover_difference
  for each row execute function cutover_append_only();
create trigger cutover_difference_no_truncate before truncate on cutover_difference
  for each statement execute function cutover_append_only();
create trigger cutover_signoff_append_only before update or delete on cutover_signoff
  for each row execute function cutover_append_only();
create trigger cutover_signoff_no_truncate before truncate on cutover_signoff
  for each statement execute function cutover_append_only();

-- Who may see the gate and its differences: the owner, the auditor, the HR loader login, and a signed-in HR admin
-- for the whole company.
create function cutover_may_read() returns boolean language sql stable security definer as $$
  select case core_writer_kind()
    when 'owner' then true
    when 'auditor' then true
    when 'loader' then pg_has_role(session_user, 'core_hr_loader', 'member')
    when 'app' then exists (select 1 from core_my_roles() r where r.role_code = 'hr_admin' and r.scope = 'all')
    else false end
$$;

-- The highest load batch that has written rows. A reconciliation reads it in the same statement as the target
-- totals (one snapshot), so it names exactly the loads those totals include.
create function cutover_load_mark() returns bigint language plpgsql stable security definer as $$
begin
  if not cutover_may_read() then
    raise exception 'cutover_load_mark: only an HR admin for the whole company, the auditor or the HR loader reads the gate'
      using errcode = 'insufficient_privilege';
  end if;
  return (select max(w.load_batch_id) from load_batch_row w);
end $$;
comment on function cutover_load_mark() is
  'HR-015: the highest load batch that has written rows, or null. reconcile.py reads it with the target totals and passes it to cutover_record, so the gate can tell a load the reconciliation did not see.';

create function cutover_record(p_domain text, p_run_id text, p_as_of date, p_lines int, p_differences jsonb, p_report_sha256 text,
                               p_seen_load_batch bigint)
returns bigint language plpgsql volatile security definer as $$
declare kind text := core_writer_kind(); rid bigint; n int; open_batch bigint; top bigint;
begin
  if not (kind = 'owner' or (kind = 'loader' and pg_has_role(session_user, 'core_hr_loader', 'member'))) then
    raise exception 'cutover_record: % is not an HR loader (grant core_hr_loader to the login that reconciles)', session_user
      using errcode = 'insufficient_privilege';
  end if;
  if jsonb_typeof(p_differences) is distinct from 'array' or exists (
       select 1 from jsonb_array_elements(p_differences) x
        where jsonb_typeof(x) <> 'object' or (x ->> 'metric') is null or (x ->> 'key') is null) then
    raise exception 'cutover_record: differences is a list of {metric, key}' using errcode = 'invalid_parameter_value';
  end if;
  -- Not while a load is under way. load.py holds this lock from before it opens its batch until it commits (its
  -- batch is not visible here before that); a batch opened by hand and left open shows in load_batch. Holding the
  -- lock to the end of this transaction also keeps a load from starting until the reconciliation is recorded.
  if not pg_try_advisory_xact_lock(hashtext('hr-load')) then
    raise exception 'cutover_record: an HR load is running; reconcile again when it has finished'
      using errcode = 'object_not_in_prerequisite_state';
  end if;
  select min(b.id) into open_batch from load_batch b where b.finished_at is null;
  if open_batch is not null then
    raise exception 'cutover_record: load batch % is open; close it (core_close_load_batch), then reconcile again', open_batch
      using errcode = 'object_not_in_prerequisite_state';
  end if;
  select max(w.load_batch_id) into top from load_batch_row w;
  if p_seen_load_batch is not null and (top is null or p_seen_load_batch > top) then
    raise exception 'cutover_record: no load batch % has written rows', p_seen_load_batch using errcode = 'invalid_parameter_value';
  end if;
  insert into cutover_reconciliation (domain, run_id, as_of, lines, report_sha256, seen_load_batch)
  values (p_domain, p_run_id, p_as_of, p_lines, p_report_sha256, p_seen_load_batch) returning id into rid;
  insert into cutover_difference (reconciliation_id, metric, key)
  select distinct rid, x ->> 'metric', x ->> 'key' from jsonb_array_elements(p_differences) x;
  get diagnostics n = row_count;
  insert into event_log (event_type, subject_type, effective_date, payload, actor_service)
  values ('cutover.reconciled', 'cutover', p_as_of,
          jsonb_build_object('domain', p_domain, 'reconciliation_id', rid, 'run_id', p_run_id, 'lines', p_lines,
                             'differences', n, 'report_sha256', p_report_sha256, 'seen_load_batch', p_seen_load_batch), 'load');
  return rid;
end $$;
comment on function cutover_record(text, text, date, int, jsonb, text, bigint) is
  'HR-015: record one reconciliation of a cutover domain: the run, its date, the lines compared, the metric and key of each line that differs, the hash of the report, and the highest load batch that had written rows when the target was read (cutover_load_mark()). The HR loader login or the owner (reconcile.py --record). Refused while an HR load is running or a load batch is open. Writes a cutover.reconciled event.';

create function cutover_gate()
returns table (domain text, state text, reason text, reconciliation_id bigint, run_id text, as_of date,
               differences int, signed_off int, unexplained int)
language plpgsql stable security definer as $$
#variable_conflict use_column
begin
  if not cutover_may_read() then
    raise exception 'cutover_gate: only an HR admin for the whole company, the auditor or the HR loader reads the gate'
      using errcode = 'insufficient_privilege';
  end if;
  return query
  with d(domain) as (values ('core_hr'), ('absence'), ('compensation')),
       last as (select distinct on (r.domain) r.* from cutover_reconciliation r order by r.domain, r.id desc),
       n as (select x.reconciliation_id, count(*)::int as differences, count(s.id)::int as signed_off
               from cutover_difference x left join cutover_signoff s on s.difference_id = x.id group by 1),
       -- The last HR load that wrote anything (a sync that found nothing to change writes no row). Compared by
       -- batch id with what the reconciliation saw, never by time: finished_at is when the load's transaction
       -- began, which can be before a reconciliation that did not see its rows.
       loaded as (select max(w.load_batch_id) as batch from load_batch_row w)
  select d.domain,
         case when l.id is null or loaded.batch > coalesce(l.seen_load_batch, 0) or l.lines = 0
                or coalesce(n.differences, 0) > coalesce(n.signed_off, 0)
              then 'closed' else 'open' end,
         case when l.id is null then 'not reconciled yet'
              when loaded.batch > coalesce(l.seen_load_batch, 0) then 'an HR load wrote rows after the last reconciliation: reconcile again'
              when l.lines = 0 then 'nothing reconciled: the last reconciliation compared no lines'
              when coalesce(n.differences, 0) > coalesce(n.signed_off, 0)
                then format('%s of %s differences not signed off', n.differences - n.signed_off, n.differences)
              when coalesce(n.differences, 0) = 0 then 'reconciled with no difference'
              else format('reconciled: %s differences, each signed off', n.differences) end,
         l.id, l.run_id, l.as_of, coalesce(n.differences, 0), coalesce(n.signed_off, 0),
         coalesce(n.differences, 0) - coalesce(n.signed_off, 0)
    from d left join last l on l.domain = d.domain left join n on n.reconciliation_id = l.id cross join loaded
   order by d.domain;
end $$;
comment on function cutover_gate() is
  'HR-015: the cutover gate per domain (core_hr, absence, compensation): open or closed, why, and the counts behind it. Closed until the domain was reconciled, when its latest reconciliation compared no line, while a difference of that reconciliation is not signed off, and when an HR load wrote rows that reconciliation did not see (a load batch later than its seen_load_batch).';

create function cutover_differences(p_domain text)
returns table (difference_id bigint, reconciliation_id bigint, metric text, key text, signed_by uuid, signed_on date, reason text)
language plpgsql stable security definer as $$
#variable_conflict use_column
begin
  if not cutover_may_read() then
    raise exception 'cutover_differences: only an HR admin for the whole company, the auditor or the HR loader reads the gate'
      using errcode = 'insufficient_privilege';
  end if;
  return query
  select x.id, x.reconciliation_id, x.metric, x.key, s.signed_by, s.signed_on, s.reason
    from cutover_difference x left join cutover_signoff s on s.difference_id = x.id
   where x.reconciliation_id = (select max(r.id) from cutover_reconciliation r where r.domain = p_domain)
   order by x.metric, x.key;
end $$;
comment on function cutover_differences(text) is
  'HR-015: the differences of a domain''s latest reconciliation, by metric and key, each with its sign-off (person, date, reason) when it has one. The figures are in the reconciliation report.';

create function cutover_sign_off(p_difference bigint, p_reason text) returns bigint
language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  why text := nullif(btrim(p_reason), '');
  d record;
  ev bigint;
  sid bigint;
begin
  if me is null then
    raise exception 'cutover_sign_off: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'cutover_sign_off: an agent session cannot sign off a difference' using errcode = 'insufficient_privilege';
  end if;
  if not exists (select 1 from core_my_roles() r where r.role_code = 'hr_admin' and r.scope = 'all') then
    raise exception 'cutover_sign_off: only an HR admin for the whole company signs off a difference' using errcode = 'insufficient_privilege';
  end if;
  if exists (select 1 from load_batch b where b.run_by_person_id = me
              and exists (select 1 from load_batch_row w where w.load_batch_id = b.id)) then
    raise exception 'cutover_sign_off: you ran an HR load; another HR admin signs off its differences' using errcode = 'insufficient_privilege';
  end if;
  select x.id, x.metric, r.domain, r.id as reconciliation_id,
         (select max(r2.id) from cutover_reconciliation r2 where r2.domain = r.domain) as latest
    into d from cutover_difference x join cutover_reconciliation r on r.id = x.reconciliation_id where x.id = p_difference;
  if d.id is null then
    raise exception 'cutover_sign_off: no difference %', p_difference using errcode = 'no_data_found';
  end if;
  if d.reconciliation_id <> d.latest then
    raise exception 'cutover_sign_off: difference % is from an earlier reconciliation of %; sign the latest one', p_difference, d.domain
      using errcode = 'check_violation';
  end if;
  if why is null or length(why) not between 10 and 500 then
    raise exception 'cutover_sign_off: give a reason of 10 to 500 characters' using errcode = 'invalid_parameter_value';
  end if;
  if exists (select 1 from cutover_signoff s where s.difference_id = p_difference) then
    raise exception 'cutover_sign_off: difference % is already signed off', p_difference using errcode = 'unique_violation';
  end if;
  insert into event_log (event_type, subject_type, payload, actor_person_id)
  values ('cutover.signed_off', 'cutover',
          jsonb_build_object('domain', d.domain, 'reconciliation_id', d.reconciliation_id, 'difference_id', d.id, 'metric', d.metric), me)
  returning id into ev;
  insert into cutover_signoff (difference_id, signed_by, reason, event_id) values (p_difference, me, why, ev)
  returning id into sid;
  return sid;
end $$;
comment on function cutover_sign_off(bigint, text) is
  'HR-015: sign off one difference of a domain''s latest reconciliation, with a reason of 10 to 500 characters. A signed-in HR admin for the whole company; never an agent, never someone who ran an HR load. Stores the person, the date and the reason and writes a cutover.signed_off event.';

-- The hr_load_* functions above carry their own search_path (pg_catalog, pg_temp); the rest are pinned to the schema.
do $$ declare f text; begin
  foreach f in array array['leave_ledger_date_late_lines()', 'cutover_append_only()', 'cutover_may_read()', 'cutover_load_mark()',
      'cutover_record(text, text, date, int, jsonb, text, bigint)', 'cutover_gate()', 'cutover_differences(text)',
      'cutover_sign_off(bigint, text)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
  foreach f in array array['hr_load_history_event(bigint, uuid, date)', 'hr_load_history(text, jsonb, jsonb)',
      'hr_load_leave(uuid, text, jsonb)'] loop
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function hr_load_history(text, jsonb, jsonb), hr_load_leave(uuid, text, jsonb),
  cutover_record(text, text, date, int, jsonb, text, bigint) to core_hr_loader;
grant execute on function cutover_gate(), cutover_differences(text), cutover_load_mark() to core_hr_loader, core_auditor, core_app;
grant execute on function cutover_sign_off(bigint, text) to core_app;
