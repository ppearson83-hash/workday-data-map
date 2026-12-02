-- AI-010 shared core, migration 0036: the target system describes itself.
-- An agent grounds its SQL and its explanations in the live database catalogue instead of prompt text that goes
-- stale. core_describe(table) reads the table and column comments from pg_catalog, the sensitivity class of every
-- column, the effective-dating rules and the keys, and leaves out every column of a class the caller cannot read on
-- anyone but themselves (a caller without a compensation grant over others never sees a pay column). A comment added in the database changes the
-- answer with no code or prompt change.
--
-- Column classes come from security/sensitivity/register.csv, loaded into catalog_column_class by the generated
-- policy file blueprint/core/policy/catalog_classes.sql on every migrate. A column with no class is never shown.
-- The core's own tables and columns get their missing comments at the end of this file; mcp/act/catalog_check.mjs
-- fails CI on any table or column with no comment or no class.

insert into sensitivity_class values ('public', 'Reference data with no personal content: codes, rules, definitions')
on conflict (code) do nothing;

create table catalog_column_class (
  table_schema text not null,
  table_name text not null,
  column_name text not null,
  class text not null references sensitivity_class,
  primary key (table_schema, table_name, column_name));
comment on table catalog_column_class is 'Sensitivity class of every column of the target schema, loaded from security/sensitivity/register.csv by blueprint/core/policy/catalog_classes.sql (owner: security). AI-010.';
comment on column catalog_column_class.table_schema is 'Schema of the table: public, or psa for the PSA area.';
comment on column catalog_column_class.table_name is 'Table name.';
comment on column catalog_column_class.column_name is 'Column name.';
comment on column catalog_column_class.class is 'Sensitivity class (sensitivity_class.code). Describe shows the column only to a caller holding a grant on it; public is shown to everyone signed in.';
alter table catalog_column_class enable row level security;
revoke all on catalog_column_class from public;

-- Replace every class row with the register's (the policy file calls this on every migrate).
create function core_load_catalog_classes(p jsonb) returns int language plpgsql security definer as $$
declare n int;
begin
  delete from catalog_column_class;
  insert into catalog_column_class (table_schema, table_name, column_name, class)
  select x ->> 0, x ->> 1, x ->> 2, x ->> 3 from jsonb_array_elements(p) x;
  get diagnostics n = row_count;
  return n;
end $$;
comment on function core_load_catalog_classes(jsonb) is 'Loads the column classes from security/sensitivity/register.csv: [[schema, table, column, class], ...]. Run by migrate.sh through the generated policy file. AI-010.';

-- Classes whose columns describe shows: public, and every class the signed-in person may read on someone other than
-- themselves (a grant with scope org, org_subtree or all). Grants on their own record only (scope self: every worker
-- reads their own pay and contact details) do not count, so a caller with no pay grant over others never sees a pay
-- column. Row access is still decided by row-level security when data is read.
create function core_catalog_classes_visible() returns setof text language sql stable security definer as $$
  select 'public' where core_person_id() is not null
  union
  select distinct class from core_my_grants() where scope is distinct from 'self'
$$;

-- Tables in the target schema: the core and module tables (public) and the PSA area (psa).
create function core_catalog_tables() returns table (table_schema text, table_name text, comment text,
                                                      columns_shown int, columns_hidden int)
language sql stable security definer as $$
  with vis as (select * from core_catalog_classes_visible() v(class)),
  cols as (
    select n.nspname::text s, c.relname::text t, c.oid, a.attname::text col,
           exists (select 1 from catalog_column_class k join vis on vis.class = k.class
                    where k.table_schema = n.nspname and k.table_name = c.relname and k.column_name = a.attname) as shown
    from pg_class c join pg_namespace n on n.oid = c.relnamespace
    join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
    where n.nspname in ('public', 'psa') and c.relkind in ('r', 'p') and not c.relispartition)
  select s, t, obj_description(oid, 'pg_class'), count(*) filter (where shown)::int, count(*) filter (where not shown)::int
  from cols where core_person_id() is not null group by s, t, oid order by s, t
$$;
comment on function core_catalog_tables() is 'Every table of the target schema with its comment and how many of its columns the caller may and may not see. Signed-in callers only. AI-010.';

-- One table: comment, columns the caller may see (name, type, nullable, default, comment, class, key and reference),
-- how many are hidden, effective dating, row security, primary key and the tables it references.
create function core_describe(p_table text) returns jsonb language plpgsql stable security definer as $$
declare
  v_schema text; v_name text; v_oid oid; v_cols jsonb; v_hidden int; v_dating jsonb; v_pk jsonb; v_refs jsonb;
  v_shown int2[];
begin
  if core_person_id() is null then
    raise exception 'core_describe: sign in first' using errcode = 'insufficient_privilege';
  end if;
  if p_table ~ '^[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*$' then
    v_schema := split_part(p_table, '.', 1); v_name := split_part(p_table, '.', 2);
  elsif p_table ~ '^[a-z_][a-z0-9_]*$' then
    v_name := p_table;
    select n.nspname into v_schema from pg_class c join pg_namespace n on n.oid = c.relnamespace
     where c.relname = v_name and n.nspname in ('public', 'psa') and c.relkind in ('r', 'p')
     order by n.nspname = 'public' desc limit 1;
  else
    raise exception 'core_describe: % is not a table name', left(p_table, 80) using errcode = 'invalid_parameter_value';
  end if;
  if v_schema is null or v_schema not in ('public', 'psa') then return null; end if;
  select c.oid into v_oid from pg_class c join pg_namespace n on n.oid = c.relnamespace
   where n.nspname = v_schema and c.relname = v_name and c.relkind in ('r', 'p');
  if v_oid is null then return null; end if;

  with vis as (select * from core_catalog_classes_visible() v(class)),
  col as (
    select a.attnum, a.attname::text as name, format_type(a.atttypid, a.atttypmod) as type, not a.attnotnull as nullable,
           pg_get_expr(d.adbin, d.adrelid) as dflt, col_description(v_oid, a.attnum) as comment, k.class,
           (vis.class is not null) as shown,
           (select format('%s.%s', rn.nspname, rc.relname) from pg_constraint f
              join pg_class rc on rc.oid = f.confrelid join pg_namespace rn on rn.oid = rc.relnamespace
             where f.conrelid = v_oid and f.contype = 'f' and f.conkey = array[a.attnum] limit 1) as refs
    from pg_attribute a
    left join pg_attrdef d on d.adrelid = a.attrelid and d.adnum = a.attnum
    left join catalog_column_class k on k.table_schema = v_schema and k.table_name = v_name and k.column_name = a.attname
    left join vis on vis.class = k.class
    where a.attrelid = v_oid and a.attnum > 0 and not a.attisdropped)
  select coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('name', name, 'type', type, 'nullable', nullable,
                    'default', dflt, 'comment', comment, 'class', class, 'references', refs)) order by attnum)
                    filter (where shown), '[]'),
         count(*) filter (where not shown),
         jsonb_strip_nulls(jsonb_build_object(
           'effective_dated', bool_or(name = 'valid_during' and type = 'daterange' and shown),
           'bitemporal', bool_or(name = 'recorded_during' and shown),
           'rule', case
             when bool_or(name = 'recorded_during' and shown) and bool_or(name = 'valid_during' and shown) then
               'Each row is true for valid_during (business dates) and was held by the database for recorded_during. Current rows: valid_during @> current_date and upper_inf(recorded_during). A change closes the old row and adds a new one; history is never updated in place.'
             when bool_or(name = 'valid_during' and shown) then
               'Each row is true for valid_during (business dates); rows for the same subject do not overlap. Current rows: valid_during @> current_date.'
             when bool_or(name = 'recorded_during' and shown) then
               'Corrections keep history: the current version has upper_inf(recorded_during).'
           end)),
         coalesce(array_agg(attnum) filter (where shown), '{}')
    into v_cols, v_hidden, v_dating, v_shown
  from col;
  -- Keys, references and dating are worked out from the shown columns only, so they never name a hidden one.

  select jsonb_agg(a.attname order by k.ord) into v_pk
    from pg_constraint p cross join unnest(p.conkey) with ordinality k(attnum, ord)
    join pg_attribute a on a.attrelid = p.conrelid and a.attnum = k.attnum
   where p.conrelid = v_oid and p.contype = 'p' and p.conkey <@ v_shown;
  select jsonb_agg(distinct format('%s.%s', rn.nspname, rc.relname)) into v_refs
    from pg_constraint f join pg_class rc on rc.oid = f.confrelid join pg_namespace rn on rn.oid = rc.relnamespace
   where f.conrelid = v_oid and f.contype = 'f' and f.conkey <@ v_shown;

  return jsonb_strip_nulls(jsonb_build_object(
    'table', format('%s.%s', v_schema, v_name),
    'comment', obj_description(v_oid, 'pg_class'),
    'columns', v_cols,
    'columns_hidden', v_hidden,
    'hidden_reason', case when v_hidden > 0 then 'Columns of a sensitivity class you cannot read for other people are left out.' end,
    'primary_key', v_pk,
    'references', v_refs,
    'dating', v_dating,
    'row_security', (select relrowsecurity from pg_class where oid = v_oid)));
end $$;
comment on function core_describe(text) is 'Describes one target-schema table from the live catalogue (comments, types, classes, keys, references, effective dating), leaving out columns of classes the caller has no grant on. Null for an unknown table. AI-010.';

-- The write commands and how each is routed (security/autonomy, loaded by the policy file): tier, rule, limits.
create function core_catalog_commands() returns table (command_id text, tier text, rule_id text, max_rows int,
  max_amount numeric, amount_limit numeric, review_sample_rate numeric, accountable_role text, kill_switch text)
language sql stable security definer as $$
  select c.command_id, c.tier, c.rule_id, c.max_rows, c.max_amount, r.amount_limit, r.review_sample_rate,
         r.accountable_role, r.kill_switch
    from autonomy_command c left join autonomy_rule r on r.rule_id = c.rule_id
   where core_person_id() is not null
   order by c.command_id
$$;
comment on function core_catalog_commands() is 'Every write command with its autonomy tier, rule and limits, as the database enforces them. Signed-in callers only. AI-010.';

-- Service accounts never get the class map (SEC-029); same list as 0032 plus catalog_column_class.
create or replace function core_service_forbidden_table(p_table text) returns boolean language sql stable security definer as $$
  select p_table like '%special_category%'
      or exists (select 1 from sensitivity_register r where r.table_name = p_table and r.class = 'special_category')
      -- Tables security/sensitivity/register.csv classes as special category (health: leave and absence reasons).
      -- blueprint/core/tests/test_service_accounts.py fails when the register names one this list misses.
      or p_table in ('leave_request', 'leave_of_absence', 'leave_idempotency', 'worker_unavailability')
      or p_table in ('service_account', 'role_assignment', 'role_definition', 'role_permission', 'sensitivity_register',
                     'sensitivity_class', 'core_schema_migration', 'load_batch', 'assignment', 'org_assignment',
                     'event_log', 'bp_task', 'bp_instance', 'bp_definition', 'agent_run', 'agent_tool_call', 'model_budget',
                     'catalog_column_class')
      -- Approval routes and decisions, process history, and bank details (a changed bank account diverts a payment).
      or p_table in ('fin_document_approval', 'fin_approval_route', 'workflow_event', 'party_bank_account')
      or p_table like '%approval%' or p_table like '%bank\_account%'
      -- Internal markers the core's own triggers set while they write (never granted to anyone).
      or p_table like '%\_writing'
      or p_table like 'sod\_%' or p_table like 'autonomy\_%'
$$;

-- ---------------------------------------------------------------------------------------------------------------
-- Pin and grant.
do $$ declare f text; begin
  foreach f in array array['core_load_catalog_classes(jsonb)', 'core_catalog_classes_visible()', 'core_catalog_tables()',
                           'core_describe(text)', 'core_catalog_commands()', 'core_service_forbidden_table(text)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
revoke execute on function core_load_catalog_classes(jsonb), core_catalog_classes_visible(), core_catalog_tables(),
  core_describe(text), core_catalog_commands() from public;
grant execute on function core_catalog_tables(), core_describe(text), core_catalog_commands() to core_app;

-- ---------------------------------------------------------------------------------------------------------------
-- AI-005: the event feed (GET /events, mcp/act/events.mjs) reads event_log in a gap-free order.
-- event_log ids come from a sequence, so a transaction still in flight can hold a lower id than one that has already
-- committed; a cursor on the id alone could move past it and miss it for good. Every row now records the id of the
-- transaction that wrote it, and the feed returns only rows written by transactions older than every transaction
-- still running (pg_snapshot_xmin), in (txid, id) order. A row that becomes visible later always sorts after the
-- cursor. Existing rows share the migration's transaction id, so they keep their id order.
alter table event_log add column txid xid8 not null default pg_current_xact_id();
comment on column event_log.txid is 'The transaction that wrote the event (server-set). The event feed orders by (txid, id) and reads only finished transactions, so its cursor never skips a late commit. AI-005.';
create index event_log_feed on event_log (txid, id);

create function core_event_log_txid() returns trigger language plpgsql security definer as $$
begin
  new.txid := pg_current_xact_id();
  -- Command events (<prefix>.drafted, .submitted, .completed) are written only by the act engine, which checks the
  -- dry-run token, the routing and the autonomy policy first. A signed-in session or a service account appending
  -- one through core_append_event would look like a real command outcome in the feed.
  if core_writer_kind() in ('app', 'service') and new.event_type ~ '\.(drafted|submitted|completed)$' then
    raise exception 'event_log: % events are written by the act engine only', new.event_type using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
do $$ begin execute format('alter function core_event_log_txid() set search_path = %I, pg_temp', current_schema()); end $$;
revoke execute on function core_event_log_txid() from public;
create trigger event_log_txid before insert on event_log for each row execute function core_event_log_txid();

-- ---------------------------------------------------------------------------------------------------------------
-- Comments for the core tables and columns that had none.
comment on column agent_run.id is 'Run id.';

comment on column approval_setting.key is 'Setting name; only hr_owner_public_id.';
comment on column approval_setting.value is 'Setting value; for hr_owner_public_id, the person.public_id of the HR owner who takes tasks past the top of the tree.';

comment on column assignment.id is 'Version id.';
comment on column assignment.employment_id is 'The employment (employment.id).';
comment on column assignment.position_id is 'The position held (position.id).';
comment on column assignment.job_profile_id is 'The job profile (job_profile.id).';
comment on column assignment.supervisory_org_id is 'The supervisory org the worker sits in (org_unit.id).';
comment on column assignment.manager_employment_id is 'The manager''s employment (employment.id): a reporting projection of the HR-026 answer from the org manager position.';
comment on column assignment.time_type is 'Full or part time (ref_code domain time_type).';
comment on column assignment.fte is 'Full-time equivalent of this assignment (1.00 is full time).';
comment on column assignment.location_id is 'The work location (org_unit.id of a location org).';
comment on column assignment.valid_during is 'Effective dates: when this is true in the business.';
comment on column assignment.recorded_during is 'When the database held this version (bitemporal); set by the server, and closed rather than changed.';
comment on column assignment.event_id is 'The event that produced this version (event_log.id).';

comment on column autonomy_agent_ceiling.agent is 'The agent name; * is the default for any agent without a row of its own.';
comment on column autonomy_agent_ceiling.max_submits_per_hour is 'Most writes the agent may make in a rolling hour.';
comment on column autonomy_agent_ceiling.max_amount_per_day is 'Most amount the agent''s writes may move in a rolling day.';

comment on column autonomy_agent_counter.agent is 'The agent name.';
comment on column autonomy_agent_counter.writes is 'Recorded writes by the agent; bumped by each one so concurrent ceiling checks conflict.';
comment on column autonomy_agent_counter.last_at is 'When the agent''s last write was recorded.';

comment on column autonomy_agent_usage.id is 'Usage row id.';
comment on column autonomy_agent_usage.agent is 'The agent that made the write.';
comment on column autonomy_agent_usage.person_id is 'The person the agent acted for.';
comment on column autonomy_agent_usage.command_id is 'The command it ran (autonomy_command.command_id).';
comment on column autonomy_agent_usage.amount is 'The amount the write moved, counted against the daily ceiling (0 when none).';
comment on column autonomy_agent_usage.at is 'When the write passed the gate.';

comment on column autonomy_command.command_id is 'The command, as kb/bp_id from commands.csv.';
comment on column autonomy_command.tier is 'Autonomy tier: draft_only, rule_completed or human_only.';
comment on column autonomy_command.family is 'The command''s family from commands.csv, such as employment or pay; null when none.';
comment on column autonomy_command.rule_id is 'The rule that may complete it (autonomy_rule.rule_id); required for rule_completed.';
comment on column autonomy_command.max_rows is 'Most rows one write may touch; null when the command declares none.';
comment on column autonomy_command.max_amount is 'Most amount one write may move; null when the command declares none.';

comment on column autonomy_rule.rule_id is 'The rule id from rules.csv, such as R-TOFF-001.';
comment on column autonomy_rule.version is 'The rule version in force; a rule completion must name it.';
comment on column autonomy_rule.amount_limit is 'The rule''s amount limit from rules.csv (0 when none).';
comment on column autonomy_rule.review_sample_rate is 'Share of the rule''s completions sampled for human review, from 0 to 1.';
comment on column autonomy_rule.accountable_role is 'The role accountable for the rule''s completions.';
comment on column autonomy_rule.kill_switch is 'Name of the rule''s kill switch in rules.csv.';

comment on column autonomy_switch.scope is 'What the switch covers: all, agent, command or rule.';
comment on column autonomy_switch.key is 'The agent, command or rule id; * for scope all.';
comment on column autonomy_switch.off is 'True stops agent writes or rule completions in this scope.';
comment on column autonomy_switch.reason is 'Why it was set (3 to 500 characters).';
comment on column autonomy_switch.set_by is 'The person who set it (person.id).';
comment on column autonomy_switch.set_at is 'When it was last set.';

comment on column bp_action_policy.bp_type is 'The process type, such as hire or change_job.';
comment on column bp_action_policy.action is 'What the role may do: initiate, correct or rescind.';
comment on column bp_action_policy.role_code is 'The role allowed, within the scope of its role assignment (role_definition.code).';

comment on column bp_definition.bp_type is 'The process type, such as hire or leave_request.';
comment on column bp_definition.version is 'Definition version; instances are pinned to one.';
comment on column bp_definition.active is 'True for the version new processes start on.';
comment on column bp_definition.input_schema is 'JSON Schema for the process input, used for API validation and the MCP tool schema.';
comment on column bp_definition.steps is 'The route: [{key, type, role, condition, ...}], type approval, subprocess, todo, integration or system.';

comment on column bp_instance.id is 'Process instance id.';
comment on column bp_instance.bp_type is 'The process type (bp_definition.bp_type).';
comment on column bp_instance.bp_version is 'The definition version it runs on (bp_definition.version).';
comment on column bp_instance.subject_type is 'What the process is about, such as employment or person.';
comment on column bp_instance.subject_id is 'Id of the subject row.';
comment on column bp_instance.initiator_person_id is 'The person who started it (person.id); set by the server from the session.';
comment on column bp_instance.via_agent is 'The agent that started it for the person; null when the person acted directly. Set by the server.';
comment on column bp_instance.input is 'The process input, as submitted.';
comment on column bp_instance.status is 'draft, in_progress, approved, completed, denied, cancelled or rescinded.';
comment on column bp_instance.effective_date is 'The business date the change takes effect.';
comment on column bp_instance.created_at is 'When it was started; set by the server.';
comment on column bp_instance.parent_instance_id is 'The process this one runs under (bp_instance.id), for a subprocess.';

comment on column bp_task.id is 'Task id.';
comment on column bp_task.bp_instance_id is 'The process (bp_instance.id).';
comment on column bp_task.step_key is 'The step''s key in the definition''s steps.';
comment on column bp_task.step_type is 'approval, todo, review, integration or system.';
comment on column bp_task.assignee_role is 'The role the step is routed to, such as manager.';
comment on column bp_task.assignee_person_id is 'The person who should act (person.id); required for an open approval with a role.';
comment on column bp_task.status is 'open, approved, denied, sent_back, done or cancelled.';
comment on column bp_task.ai_recommendation is 'An agent''s free-text pre-check, shown to the person who decides.';
comment on column bp_task.decided_by is 'The person who decided (person.id); set by the server. Null when a rule decided.';
comment on column bp_task.via_agent is 'The agent that acted on the step; set by the server, and never on a decided approval or review.';
comment on column bp_task.decision is 'The decision taken: approved, denied, sent_back or done.';
comment on column bp_task.comment is 'The decider''s comment.';
comment on column bp_task.due_at is 'When the step is due.';
comment on column bp_task.decided_at is 'When it was decided; set by the server.';
comment on column bp_task.created_at is 'When the step was posted.';
comment on column bp_task.delegation_id is 'The delegation under which it was decided (task_delegation.id); null when decided directly. HR-003.';

comment on column company.id is 'Company id.';
comment on column company.code is 'Unique company code.';
comment on column company.name is 'Company name.';
comment on column company.base_currency is 'Currency of the company''s books (currency.code).';
comment on column company.country is 'Country code (two letters).';
comment on column company.parent_id is 'The parent company in the consolidation hierarchy (company.id).';
comment on column company.valid_during is 'Effective dates: when this is true in the business.';
comment on column company.attributes is 'Other attributes as JSON.';
comment on column company.created_at is 'When the row was created.';

comment on column compensation.id is 'Version id.';
comment on column compensation.employment_id is 'The employment (employment.id).';
comment on column compensation.component is 'The pay component, such as base, allowance, bonus_target or hourly.';
comment on column compensation.amount is 'The amount, in currency per frequency.';
comment on column compensation.currency is 'Currency of amount (ISO 4217 code).';
comment on column compensation.frequency is 'annual, semiannual, quarterly, monthly, semimonthly, biweekly or weekly (pay periods), or daily or hourly (rates).';
comment on column compensation.pay_grade is 'The pay grade at the time (pay_grade.code).';
comment on column compensation.valid_during is 'Effective dates: when this is true in the business.';
comment on column compensation.recorded_during is 'When the database held this version (bitemporal); set by the server, and closed rather than changed.';
comment on column compensation.event_id is 'The event that produced this version (event_log.id).';

comment on column core_detail_restore_marker.xact is 'The transaction id (txid_current()).';
comment on column core_detail_restore_marker.target_event_id is 'The event being reversed (event_log.id).';

comment on column core_detail_writing.xact is 'The transaction id (txid_current()) writing a person.detail event.';

-- migrate.sh creates core_schema_migration before the first migration; a database built another way may not have it.
do $cm$ begin
  if to_regclass('core_schema_migration') is not null then
    execute $c$comment on table core_schema_migration is 'One row per applied migration file, created and written by migrate.sh (owner: core).'$c$;
    execute $c$comment on column core_schema_migration.version is 'The migration file name without .sql, such as 0001_reference.'$c$;
    execute $c$comment on column core_schema_migration.sha256 is 'SHA-256 of the file when applied; migrate.sh refuses to run if it changed.'$c$;
    execute $c$comment on column core_schema_migration.applied_at is 'When the migration was applied.'$c$;
  end if;
end $cm$;

comment on column currency.code is 'ISO 4217 code.';
comment on column currency.name is 'Currency name.';
comment on column currency.minor_units is 'Digits after the decimal point (2 for most currencies).';

comment on column employment.id is 'Employment id.';
comment on column employment.person_id is 'The person (person.id).';
comment on column employment.worker_number is 'Unique worker number.';
comment on column employment.worker_type is 'employee or contingent (ref_code domain worker_type).';
comment on column employment.status is 'Today''s status: pre_hire, active, on_leave or terminated. History is in employment_status.';
comment on column employment.hire_date is 'Today''s hire date: the start of the first employment_status version.';
comment on column employment.original_hire_date is 'Original hire date, for a rehire (Workday''s meaning).';
comment on column employment.termination_date is 'Today''s termination date: the last day employed.';
comment on column employment.is_primary is 'True for the person''s primary employment when they hold several.';

comment on column employment_status.id is 'Version id.';
comment on column employment_status.employment_id is 'The employment (employment.id).';
comment on column employment_status.status is 'pre_hire, active, on_leave or terminated.';
comment on column employment_status.termination_date is 'The last day employed, on a terminated version; null when not given.';
comment on column employment_status.leave_start is 'First day of leave, on an on_leave version when known.';
comment on column employment_status.leave_return is 'Day of return from leave, on an on_leave version when known.';
comment on column employment_status.valid_during is 'Effective dates: when this is true in the business.';
comment on column employment_status.recorded_during is 'When the database held this version (bitemporal); set by the server, and closed rather than changed.';
comment on column employment_status.event_id is 'The process event (event_log.id); null when the change came from a plain write to employment.';

comment on column event_detail.event_id is 'The staffing event (event_log.id).';
comment on column event_detail.employment_id is 'The employment (employment.id).';
comment on column event_detail.table_name is 'The projection it set: assignment, org_assignment or compensation.';
comment on column event_detail.row_key is 'Empty for assignment, the org_type for org_assignment, the pay component for compensation.';
comment on column event_detail.class is 'Sensitivity class of the data (sensitivity_class.code), such as employment or compensation.';
comment on column event_detail.data is 'The fields the event set from its effective date (all of them for the first version).';

comment on column event_log.id is 'Event id.';
comment on column event_log.event_type is 'What happened, such as worker.hired or job.changed.';
comment on column event_log.subject_type is 'What it is about, such as employment, person or org_unit.';
comment on column event_log.subject_id is 'Id of the subject row.';
comment on column event_log.effective_date is 'Business date the change takes effect.';
comment on column event_log.recorded_at is 'When it was recorded; set by the server, or by a logged load.';
comment on column event_log.payload is 'Event data, typed per event_type.';
comment on column event_log.previous is 'Values before the change (Workday *_previous).';
comment on column event_log.reason_code is 'Reason code for the change.';
comment on column event_log.actor_person_id is 'The signed-in person, also when an agent acted for them (person.id); set by the server.';
comment on column event_log.actor_service is 'The service account for an unattended job (service_account.name); set by the server in a service session.';
comment on column event_log.via_agent is 'The agent that acted for the person; null when the person acted directly. Set by the server.';
comment on column event_log.rationale is 'An agent''s explanation, for human review.';
comment on column event_log.bp_instance_id is 'The process it belongs to (bp_instance.id).';
comment on column event_log.parent_event_id is 'The earlier event this one follows from (event_log.id).';
comment on column event_log.corrects_event_id is 'The event this one corrects (event_log.id).';
comment on column event_log.rescinds_event_id is 'The event this one rescinds (event_log.id).';

comment on column external_ref.system is 'The external system, such as workday.';
comment on column external_ref.object is 'The kind of object in that system, such as worker or company.';
comment on column external_ref.external_id is 'The id in that system (Workday WID or reference id).';
comment on column external_ref.internal_id is 'The id of the core row.';

comment on column hr_event_request.initiator_person_id is 'The person who submitted (person.id).';
comment on column hr_event_request.idempotency_key is 'The caller''s key; the same key from the same person returns the first submission.';
comment on column hr_event_request.bp_type is 'The process type: hire or change_job.';
comment on column hr_event_request.input_hash is 'MD5 of the process type and input, to refuse a different request under the same key.';
comment on column hr_event_request.bp_instance_id is 'The process the submission started (bp_instance.id).';
comment on column hr_event_request.created_at is 'When it was submitted.';

comment on column hr_event_setting.key is 'Setting name; only payroll_cutoff_day.';
comment on column hr_event_setting.value is 'Setting value; for payroll_cutoff_day, a day of the month from 1 to 31.';

comment on column hr_event_writing.xact is 'The transaction id in which hr_event is starting a hire or job change.';

comment on column hr_staffing_writing.xact is 'The transaction id writing a staffing event.';

comment on column job_profile.id is 'Job profile id.';
comment on column job_profile.code is 'Unique job profile code.';
comment on column job_profile.title is 'Job title.';
comment on column job_profile.job_family is 'Job family.';
comment on column job_profile.management_level is 'Management level (ref_code domain management_level).';
comment on column job_profile.job_level is 'Job level.';
comment on column job_profile.pay_grade is 'The pay grade for the job (pay_grade.code).';
comment on column job_profile.attrs is 'Other attributes as JSON.';
comment on column job_profile.active is 'False when the profile is no longer used.';

comment on column leave_idempotency.person_id is 'The person who called (person.id).';
comment on column leave_idempotency.action is 'submit or decide.';
comment on column leave_idempotency.key is 'The caller''s idempotency key (8 to 200 characters).';
comment on column leave_idempotency.params is 'The arguments of the first call.';
comment on column leave_idempotency.result is 'The result returned to the first call.';
comment on column leave_idempotency.created_at is 'When the first call was made.';

comment on column leave_ledger.id is 'Line id.';
comment on column leave_ledger.employment_id is 'The employment (employment.id).';
comment on column leave_ledger.plan_code is 'The leave plan (leave_plan.code).';
comment on column leave_ledger.entry_type is 'taken, cancelled, grant, accrual, expiry or adjustment.';
comment on column leave_ledger.days is 'Days added (positive) or used (negative); never zero.';
comment on column leave_ledger.effective_date is 'The date the line counts from.';
comment on column leave_ledger.leave_request_id is 'The request, on taken and cancelled lines (leave_request.id).';
comment on column leave_ledger.bp_task_id is 'The approval task, on taken and cancelled lines (bp_task.id).';
comment on column leave_ledger.submit_event_id is 'The request event, on taken and cancelled lines (event_log.id).';
comment on column leave_ledger.decision_event_id is 'The decision event, on taken and cancelled lines (event_log.id).';
comment on column leave_ledger.created_at is 'When the line was posted.';
comment on column leave_ledger.note is 'Free-text note, such as why a late line was dated today.';
comment on column leave_ledger.event_id is 'The leave.accrued event behind a grant, accrual or expiry line (event_log.id).';

comment on column leave_plan.code is 'Plan code, such as ANNUAL.';
comment on column leave_plan.name is 'Plan name.';
comment on column leave_plan.unit is 'Unit of the balance; only day.';
comment on column leave_plan.active is 'False when the plan is no longer offered.';
comment on column leave_plan.entitlement_days is 'Days granted each calendar year. HR-005.';
comment on column leave_plan.accrual is 'How the entitlement is granted: upfront (once each calendar year) or monthly. HR-005.';
comment on column leave_plan.carryover_max is 'Most days carried into the next year; the rest expire on 1 January. Null: no cap. HR-005.';
comment on column leave_plan.carryover_expiry_months is 'Months after which carried days not taken expire (1 to 11); null: never. HR-005.';
comment on column leave_plan.starts_on is 'The rules apply from this date; earlier years are not rebuilt. HR-005.';

comment on column leave_request.id is 'Request id.';
comment on column leave_request.plan_code is 'The leave plan (leave_plan.code).';
comment on column leave_request.employment_id is 'The employment (employment.id).';
comment on column leave_request.requester_person_id is 'The person who asked (person.id).';
comment on column leave_request.approver_person_id is 'The person who decides (person.id); never the requester.';
comment on column leave_request.start_date is 'First day of leave.';
comment on column leave_request.end_date is 'Last day of leave (inclusive).';
comment on column leave_request.days is 'Weekdays from start_date to end_date inclusive.';
comment on column leave_request.reason is 'The requester''s reason.';
comment on column leave_request.status is 'submitted, approved, denied or cancelled.';
comment on column leave_request.bp_instance_id is 'The process (bp_instance.id).';
comment on column leave_request.bp_task_id is 'The approval task (bp_task.id).';
comment on column leave_request.submit_event_id is 'The request event (event_log.id).';
comment on column leave_request.decision_event_id is 'The decision event (event_log.id); null while submitted.';
comment on column leave_request.created_at is 'When it was submitted.';
comment on column leave_request.cancel_event_id is 'The cancel event (event_log.id); set only when cancelled. HR-005.';

comment on column load_batch.id is 'Batch id.';
comment on column load_batch.run_by is 'The person who ran it: name or work email.';
comment on column load_batch.run_by_person_id is 'The same person, when they are in the core (person.id).';
comment on column load_batch.source is 'The file, system or extract the rows came from.';
comment on column load_batch.db_login is 'The database login that opened the batch.';
comment on column load_batch.started_at is 'When the batch was opened.';
comment on column load_batch.finished_at is 'When the batch was closed; null while open.';
comment on column load_batch.rows_written is 'Rows the batch wrote, stamped when it is closed.';

comment on column manager_source_exception.employment_id is 'The employment (employment.id).';
comment on column manager_source_exception.reason is 'Why its assignment manager may differ from the org manager position.';
comment on column manager_source_exception.recorded_at is 'When the exception was recorded.';

comment on column org_assignment.id is 'Version id.';
comment on column org_assignment.employment_id is 'The employment (employment.id).';
comment on column org_assignment.org_unit_id is 'The org unit (org_unit.id).';
comment on column org_assignment.org_type is 'The kind of membership, such as company, cost_center, region or pay_group; one current per type.';
comment on column org_assignment.valid_during is 'Effective dates: when this is true in the business.';
comment on column org_assignment.recorded_during is 'When the database held this version (bitemporal); set by the server, and closed rather than changed.';
comment on column org_assignment.event_id is 'The event that produced this version (event_log.id).';

comment on column org_closure.ancestor_id is 'The ancestor org unit (org_unit.id).';
comment on column org_closure.descendant_id is 'The descendant org unit (org_unit.id).';
comment on column org_closure.depth is 'Levels between them (0 = the unit itself).';

comment on column org_unit.id is 'Org unit id.';
comment on column org_unit.org_type is 'supervisory, company, cost_center, region, location, pay_group, business_unit, practice, team, matrix or custom.';
comment on column org_unit.code is 'Code, unique within the org_type.';
comment on column org_unit.name is 'Org unit name.';
comment on column org_unit.company_id is 'The owning legal entity, where there is one (company.id).';
comment on column org_unit.parent_id is 'The parent org unit (org_unit.id); a cycle is refused.';
comment on column org_unit.manager_position_id is 'The manager position of the org (position.id); whoever holds it is the manager.';
comment on column org_unit.valid_during is 'Effective dates: when this is true in the business.';
comment on column org_unit.attributes is 'Other attributes as JSON.';
comment on column org_unit.created_at is 'When the row was created.';

comment on column outbox.id is 'Message id.';
comment on column outbox.topic is 'The message topic, such as provision.account or invoice.posted.';
comment on column outbox.event_id is 'The event it carries (event_log.id).';
comment on column outbox.subject_id is 'Id of the subject row.';
comment on column outbox.payload is 'Message data.';
comment on column outbox.created_at is 'When it was queued; set by the server.';
comment on column outbox.processed_at is 'When a handler processed it; null while pending.';
comment on column outbox.attempts is 'Processing attempts so far.';
comment on column outbox.last_error is 'The error from the last failed attempt.';

comment on column pay_grade.code is 'Grade code.';
comment on column pay_grade.currency is 'Currency of the range (currency.code).';
comment on column pay_grade.frequency is 'annual, semiannual, quarterly, monthly, semimonthly, biweekly, weekly, daily or hourly.';
comment on column pay_grade.min_amount is 'Bottom of the range (above 0).';
comment on column pay_grade.mid_amount is 'Midpoint of the range, used for the compa-ratio.';
comment on column pay_grade.max_amount is 'Top of the range.';

comment on column payroll_export.id is 'Export id.';
comment on column payroll_export.company_id is 'The company org unit the export covered (org_unit.id).';
comment on column payroll_export.period is 'The payroll period exported.';
comment on column payroll_export.exported_at is 'When it was sent to payroll.';
comment on column payroll_export.reference is 'Reference for the export.';

comment on column person.id is 'Person id.';
comment on column person.public_id is 'Unique public id, such as P-000123.';
comment on column person.preferred_name is 'The one display name.';
comment on column person.legal_name is 'Legal name parts: {given, family, ...}.';
comment on column person.work_email is 'Unique work email.';
comment on column person.auth_user_id is 'The identity provider''s user id (the Supabase user id); the session''s sub maps to it. Unique.';
comment on column person.created_at is 'When the row was created.';

comment on column person_contact.person_id is 'The person (person.id).';
comment on column person_contact.personal_email is 'Personal email.';
comment on column person_contact.phone is 'Phone number.';

comment on column person_identity.person_id is 'The person (person.id).';
comment on column person_identity.id_type is 'The kind of identifier; one per person and type.';
comment on column person_identity.id_value is 'The identifier.';
comment on column person_identity.country is 'Issuing country code (two letters).';

comment on column person_relationship.person_id is 'The person (person.id).';
comment on column person_relationship.related_person_id is 'The related person (person.id).';
comment on column person_relationship.rel_type is 'dependent, beneficiary or emergency_contact.';
comment on column person_relationship.valid_during is 'Effective dates; a relationship is ended, never deleted.';

comment on column position.id is 'Position id.';
comment on column position.public_id is 'Unique public id.';
comment on column position.job_profile_id is 'The job profile (job_profile.id).';
comment on column position.supervisory_org_id is 'The supervisory org the position sits in (org_unit.id).';
comment on column position.location_id is 'The work location (org_unit.id of a location org).';
comment on column position.fte is 'Full-time equivalent (1.00 is full time).';
comment on column position.status is 'open, filled, frozen or closed.';
comment on column position.valid_during is 'Effective dates: when this is true in the business.';

comment on column ref_code.domain is 'The code list, such as worker_type, time_type or term_reason.';
comment on column ref_code.code is 'Code, unique within the domain.';
comment on column ref_code.label is 'Display label.';
comment on column ref_code.attrs is 'Other attributes as JSON.';
comment on column ref_code.active is 'False when the code is no longer used.';

comment on column role_assignment.id is 'Role assignment id.';
comment on column role_assignment.position_id is 'The position that holds the role (position.id).';
comment on column role_assignment.role_code is 'The role (role_definition.code).';
comment on column role_assignment.scope is 'self, org, org_subtree or all; segment is reserved and grants nothing yet.';
comment on column role_assignment.org_unit_id is 'The org for org scopes (org_unit.id); null means the position''s own supervisory org.';
comment on column role_assignment.segment is 'Reserved for scope segment.';
comment on column role_assignment.valid_during is 'Effective dates: when this is true in the business.';

comment on table role_class_grant is 'Read or write access a role gives on a sensitivity class (owner: security). SEC-005.';
comment on column role_class_grant.role_code is 'The role (role_definition.code).';
comment on column role_class_grant.class is 'The sensitivity class (sensitivity_class.code).';
comment on column role_class_grant.access is 'read or write; write implies read.';

comment on table role_definition is 'Security roles, including the implicit employee_self and all_staff (owner: security). SEC-005.';
comment on column role_definition.code is 'Role code, such as manager or hr_partner.';
comment on column role_definition.area is 'The area that owns the role: core, hr, psa or finance.';
comment on column role_definition.implicit_scope is 'self or all when every signed-in person holds the role; null otherwise.';
comment on column role_definition.description is 'What the role is for.';

comment on table sensitivity_class is 'Sensitivity classes of personal data that roles are granted on (owner: security). SEC-005.';
comment on column sensitivity_class.code is 'Class code, such as internal, contact or gov_id.';
comment on column sensitivity_class.description is 'What data the class covers.';

comment on table sensitivity_register is 'Which table holds which sensitivity class, and the column that says whose data a row is (owner: security). SEC-005.';
comment on column sensitivity_register.table_name is 'The table.';
comment on column sensitivity_register.class is 'The sensitivity class of its data (sensitivity_class.code).';
comment on column sensitivity_register.person_column is 'The column that says whose data a row is.';

comment on column service_account.name is 'Account name; the value of event_log.actor_service.';
comment on column service_account.purpose is 'What the job does (3 to 500 characters).';
comment on column service_account.owner_person_id is 'The person who answers for the job (person.id); the review flags none.';
comment on column service_account.login_role is 'The database login the job connects as, a member of core_service; null for built-in accounts.';
comment on column service_account.commands is 'Autonomy commands the job may run (autonomy_command.command_id).';
comment on column service_account.tables is 'The only tables the job may read and write.';
comment on column service_account.max_rows is 'Most rows one gated write may touch; null: only the command''s ceiling applies.';
comment on column service_account.max_amount is 'Most amount one gated write may move; null: only the command''s ceiling applies.';
comment on column service_account.expires_on is 'Last day the account may act; required unless built in.';
comment on column service_account.rotate_secret_by is 'Date by which the login''s secret must be rotated; the review flags it when passed.';
comment on column service_account.built_in is 'True for the core''s own owner-run seeds and loads: no login, no grant, no expiry.';
comment on column service_account.last_used_at is 'When the account last acted; set by the server.';
comment on column service_account.created_at is 'When the account was registered.';

comment on column sod_agent_duty.agent is 'The agent or unattended job.';
comment on column sod_agent_duty.owner_person_id is 'The person accountable for the agent (person.id).';
comment on column sod_agent_duty.duty_code is 'The duty granted (sod_duty.code).';
comment on column sod_agent_duty.valid_during is 'Effective dates: when this is true in the business.';

comment on column sod_audit.id is 'Audit row id.';
comment on column sod_audit.table_name is 'The segregation-of-duties table changed.';
comment on column sod_audit.op is 'INSERT, UPDATE or DELETE.';
comment on column sod_audit.old_row is 'The row before the change; null for an insert.';
comment on column sod_audit.new_row is 'The row after the change; null for a delete.';
comment on column sod_audit.actor_person_id is 'The signed-in person who made the change, from the session.';
comment on column sod_audit.via_agent is 'The agent that acted for them, from the session.';
comment on column sod_audit.db_user is 'The database login that made the change.';
comment on column sod_audit.at is 'When the change was made.';

comment on column sod_duty.code is 'Duty code, such as run_payroll.';
comment on column sod_duty.description is 'What the duty lets its holder do.';

comment on column sod_override.id is 'Override id.';
comment on column sod_override.rule_code is 'The rule it waives (sod_rule.code).';
comment on column sod_override.person_id is 'The person it covers (person.id); set when agent is null.';
comment on column sod_override.agent is 'The agent it covers; set when person_id is null.';
comment on column sod_override.reason is 'Why it was approved.';
comment on column sod_override.approved_by_person_id is 'Who approved it (person.id); set by the server from the session, never the beneficiary.';
comment on column sod_override.valid_during is 'Dates it covers; bounded, at most 90 days, and can only be shortened.';
comment on column sod_override.created_at is 'When it was approved; set by the server.';

comment on column sod_role_duty.role_code is 'The role (role_definition.code).';
comment on column sod_role_duty.duty_code is 'A duty the role carries (sod_duty.code).';

comment on column sod_rule.code is 'Rule code, such as bank_and_payroll.';
comment on column sod_rule.kind is 'toxic_pair or self_approval.';
comment on column sod_rule.duty_a is 'First duty of a toxic pair (sod_duty.code).';
comment on column sod_rule.duty_b is 'Second duty of a toxic pair (sod_duty.code).';
comment on column sod_rule.description is 'What the rule forbids.';
comment on column sod_rule.active is 'False when the rule is switched off.';
comment on column sod_rule.created_at is 'When the rule was added.';

comment on column task_delegation.id is 'Delegation id.';
comment on column task_delegation.delegator_person_id is 'The person handing over their tasks (person.id).';
comment on column task_delegation.delegate_person_id is 'The person who acts for them (person.id).';
comment on column task_delegation.valid_during is 'Dates the delegation runs, inclusive; always bounded.';
comment on column task_delegation.bp_types is 'Process types it covers; null: every process type.';
comment on column task_delegation.created_at is 'When it was created.';
comment on column task_delegation.revoked_at is 'When it was revoked; null while in force.';
comment on column task_delegation.event_id is 'The inbox.delegated event (event_log.id).';
