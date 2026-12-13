-- SEC-011 slice 2: subject access export and "My data" (docs/decisions/SEC-011-erasure-and-retention.md).
--
-- Before: a person could ask for a copy of everything held about them (UK GDPR Article 15) and nothing could produce
-- it; someone would have had to know every table by heart.
--
-- After:
-- * core_subject_stores() finds the stores from the schema, never from a hand-kept list: every table, in any schema,
--   with a single-column foreign key to this schema's person or employment, every uuid column named person_id,
--   employment_id or subject_person_id even without a foreign key, and every table that hangs off one of those
--   (a checklist's items, an agent run's tool calls). A column named person_id, employment_id or subject_person_id
--   makes the row "about" the person; any other reference (decided_by, approver_person_id, set_by) only "names" them.
-- * core_subject_export_gaps() lists what discovery cannot place, one row per problem: a column of type vector whose
--   table has no subject_person_id (an embedding must say whose it is), and a uuid column whose name says person or
--   employment but that discovery does not reach. The test suite fails on any row, so a new table is covered or the
--   build is red.
-- * The export, one jsonb document:
--     - person: the person row;
--     - stores: one entry per discovered table and column. "about" entries carry the rows in full. "names" entries
--       carry only the keys of the rows (the row is about someone or something else, and may hold another person's
--       data), so the subject learns where they are named and the officer can look further;
--     - processes: the processes about them (as erasure finds them) and those processes' tasks, in full;
--     - events: event_log rows about them in full; rows where they are only the actor, or where one of their ids
--       appears in the payload or previous values, as id, type, date and role;
--     - sod_audit: rows on their records in full, rows they made as keys;
--     - read_log: reads of their record in full (the reader's id, the agent, class, purpose), their own reads of
--       others as keys;
--     - outbox: rows about them; erasures: their erasure_register rows;
--     - coverage: every store with its row count, zero included, so the reader sees what was looked at.
-- * my_data(): the signed-in person's own export. Only their own record (no argument to pass), never through an
--   agent session, and nothing is written: the read log does not record a person reading their own record.
-- * core_subject_export(person): a privacy officer's export of someone else's record, as a person, never an agent.
--   It reads compensation, bank, ID and special-category data, so it writes the read_log rows SEC-008 requires (one
--   per class, purpose subject_access_export unless the token states one) and a person.data_exported event with the
--   counts. The privacy officer role holds no class grants of its own, so the function logs the read itself rather
--   than through the policies. On the officer's own id it answers like my_data(), unlogged.
-- * An erased person's export shows what is left: the stub, job facts, emptied events and the register row.

-- ---------------------------------------------------------------------------------------------------------------
-- Tables the export reads by their own rule (below), not by discovery.
create function core_subject_fixed_stores() returns text[] language sql immutable as $$
  select array['person', 'event_log', 'sod_audit', 'outbox', 'bp_instance', 'bp_task', 'erasure_register']
$$;
comment on function core_subject_fixed_stores() is
  'SEC-011: the core tables the subject export reads by a rule of their own (subject, actor, payload, process) rather than by column discovery.';

create function core_subject_stores()
returns table (sch text, tbl text, col text, target text, role text, via_tbl text, via_col text, key_cols text[])
language sql stable security definer as $$
  with core as (select current_schema()::regnamespace as ns),
  tables as (
    select c.oid, n.nspname as sch, c.relname as tbl, n.oid = (select ns from core) as in_core,
           (select array_agg(a.attname order by x.ord) from pg_index i
              cross join lateral unnest(i.indkey::int2[]) with ordinality x (attnum, ord)
              join pg_attribute a on a.attrelid = i.indrelid and a.attnum = x.attnum
             where i.indrelid = c.oid and i.indisprimary) as key_cols
    from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where c.relkind in ('r', 'p') and not c.relispartition
      and n.nspname not in ('pg_catalog', 'information_schema') and n.nspname not like 'pg\_%'),
  fk as (
    select k.conrelid, a.attname as col, ref.relname as target
    from pg_constraint k join pg_class ref on ref.oid = k.confrelid
    join pg_attribute a on a.attrelid = k.conrelid and a.attnum = k.conkey[1]
    where k.contype = 'f' and cardinality(k.conkey) = 1
      and ref.relnamespace = (select ns from core) and ref.relname in ('person', 'employment')),
  direct as (
    -- A foreign key to person or employment, whatever the column is called.
    select t.oid, t.sch, t.tbl, fk.col, fk.target,
           case when fk.col in ('person_id', 'employment_id', 'subject_person_id') then 'about' else 'names' end as role,
           t.key_cols, t.in_core
    from fk join tables t on t.oid = fk.conrelid
    union
    -- The same three names without a foreign key (a log that must outlive its subject, a module table).
    select t.oid, t.sch, t.tbl, a.attname, case a.attname when 'employment_id' then 'employment' else 'person' end, 'about',
           t.key_cols, t.in_core
    from tables t join pg_attribute a on a.attrelid = t.oid and a.attnum > 0 and not a.attisdropped
    where a.atttypid = 'uuid'::regtype and a.attname in ('person_id', 'employment_id', 'subject_person_id')
      and not exists (select 1 from fk where fk.conrelid = t.oid and fk.col = a.attname)),
  found as (
    select * from direct d
    where not (d.in_core and d.tbl = any (core_subject_fixed_stores()))
      and not (d.in_core and d.tbl = 'employment' and d.col <> 'person_id')),
  child as (
    -- One step further: a table with a foreign key to an "about" store's one-column primary key, unless it is a
    -- store already or one of the fixed stores.
    select t.sch, t.tbl, a.attname as col, p.target, 'about' as role, p.tbl as via_tbl, p.col as via_col, t.key_cols,
           p.sch as via_sch, p.key_cols[1] as via_key
    from found p
    join pg_constraint k on k.confrelid = p.oid and k.contype = 'f' and cardinality(k.conkey) = 1
    join pg_attribute a on a.attrelid = k.conrelid and a.attnum = k.conkey[1]
    join pg_attribute pa on pa.attrelid = k.confrelid and pa.attnum = k.confkey[1]
    join tables t on t.oid = k.conrelid
    where p.role = 'about' and cardinality(p.key_cols) = 1 and pa.attname = p.key_cols[1]
      and not (p.in_core and p.tbl = 'employment')
      and not (t.in_core and t.tbl = any (core_subject_fixed_stores()))
      and not exists (select 1 from found f where f.oid = t.oid and f.role = 'about'))
  select f.sch, f.tbl, f.col, f.target, f.role, null::text, null::text, f.key_cols from found f
  union all
  select c.sch, c.tbl, c.col, c.target, c.role, c.via_sch || '.' || c.via_tbl || '.' || c.via_key, c.via_col, c.key_cols from child c
  order by 1, 2, 3, 6
$$;
comment on function core_subject_stores() is
  'SEC-011: the stores of personal data found from the schema: every table and column that references person or employment (role about: the row is the person''s; names: the row only names them), and tables that hang off an about store (via_tbl is schema.table.key of that store, via_col its person or employment column).';

-- What discovery cannot place. Any row fails the test suite.
create function core_subject_export_gaps() returns table (problem text) language sql stable security definer as $$
  with tables as (
    select c.oid, n.nspname as sch, c.relname as tbl, n.oid = current_schema()::regnamespace as in_core
    from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where c.relkind in ('r', 'p') and not c.relispartition
      and n.nspname not in ('pg_catalog', 'information_schema') and n.nspname not like 'pg\_%')
  -- An embedding is personal data about whoever the text was about: it must say who, so export and erasure find it.
  select format('%I.%I.%I is a vector column and the table has no subject_person_id', t.sch, t.tbl, a.attname)
  from tables t join pg_attribute a on a.attrelid = t.oid and a.attnum > 0 and not a.attisdropped
  join pg_type ty on ty.oid = a.atttypid
  left join pg_type el on el.oid = ty.typelem and ty.typcategory = 'A'
  left join pg_type base on base.oid = ty.typbasetype and ty.typtype = 'd'
  where 'vector' in (ty.typname, el.typname, base.typname)
    and not exists (select 1 from pg_attribute s where s.attrelid = t.oid and s.attname = 'subject_person_id'
                      and s.atttypid = 'uuid'::regtype and not s.attisdropped)
  union all
  select format('%I.%I.%I looks like a reference to a person or an employment, and the subject export does not reach it (give it a foreign key, or name it person_id, employment_id or subject_person_id)',
                t.sch, t.tbl, a.attname)
  from tables t join pg_attribute a on a.attrelid = t.oid and a.attnum > 0 and not a.attisdropped
  where t.in_core and a.atttypid = 'uuid'::regtype and a.attname ~ '(person|employment)'
    and not (t.tbl = any (core_subject_fixed_stores()))
    and not exists (select 1 from core_subject_stores() s where s.sch = t.sch and s.tbl = t.tbl and s.col = a.attname)
    and not (t.tbl = 'employment' and a.attname <> 'person_id' and exists (
               select 1 from pg_constraint k where k.conrelid = t.oid and k.contype = 'f' and k.confrelid = t.oid))
$$;
comment on function core_subject_export_gaps() is
  'SEC-011: what the subject export''s discovery cannot place: a vector column on a table without subject_person_id, or a person or employment reference in the core that discovery does not reach. Empty when all is covered; the test suite fails on any row.';

-- ---------------------------------------------------------------------------------------------------------------
-- The document. Owner's rights; the gates are my_data and core_subject_export.
create function core_subject_export_build(p_person uuid) returns jsonb language plpgsql stable security definer as $$
declare
  s record; r record; got jsonb; n bigint; keyx text; ids uuid[];
  stores jsonb := '[]'; coverage jsonb := '[]';
  about_events bigint[]; ev_about jsonb; ev_other jsonb; sod_about jsonb; sod_made jsonb;
  rl_about jsonb; rl_made jsonb; inst jsonb; tasks jsonb; ob jsonb; reg jsonb; idtexts text[];
begin
  if not exists (select 1 from person where id = p_person) then
    raise exception 'subject export: no person %', p_person using errcode = 'no_data_found';
  end if;
  s := core_erase_scope('person', p_person);      -- their employments, own rows and processes, as erasure finds them
  for r in select * from core_subject_stores() loop
    ids := case r.target when 'person' then s.people else s.employments end;
    keyx := case when r.key_cols is null then 'null::jsonb'
                 else 'jsonb_build_object(' || (select string_agg(format('%L, t.%I', k, k), ', ') from unnest(r.key_cols) k) || ')' end;
    if r.via_tbl is not null then
      execute format('select coalesce(jsonb_agg(to_jsonb(t)), ''[]'') from %I.%I t where t.%I in (select v.%I from %I.%I v where v.%I = any ($1))',
                     r.sch, r.tbl, r.col, split_part(r.via_tbl, '.', 3), split_part(r.via_tbl, '.', 1), split_part(r.via_tbl, '.', 2), r.via_col)
        into got using ids;
    elsif r.role = 'about' then
      execute format('select coalesce(jsonb_agg(to_jsonb(t)), ''[]'') from %I.%I t where t.%I = any ($1)', r.sch, r.tbl, r.col)
        into got using ids;
    else
      execute format('select coalesce(jsonb_agg(%s), ''[]'') from %I.%I t where t.%I = any ($1)', keyx, r.sch, r.tbl, r.col)
        into got using ids;
    end if;
    n := jsonb_array_length(got);
    coverage := coverage || jsonb_build_object('store', r.sch || '.' || r.tbl, 'column', r.col, 'role', r.role, 'rows', n);
    if n > 0 then
      stores := stores || jsonb_build_object('store', r.sch || '.' || r.tbl, 'column', r.col, 'role', r.role,
                                             case r.role when 'about' then 'rows' else 'keys' end, got);
    end if;
  end loop;

  -- Events: about them (their person, employments, own rows and processes), in full.
  select coalesce(array_agg(e.id), '{}'), coalesce(jsonb_agg(to_jsonb(e) order by e.id), '[]') into about_events, ev_about
  from event_log e where e.subject_id = any (s.subjects) or e.bp_instance_id = any (s.instances);
  -- Events about someone or something else that they made, or whose payload or previous values carry one of their
  -- ids: which event, what type, when and why it is listed, not its values.
  idtexts := array(select x::text from unnest(s.people || s.employments) x);
  select coalesce(jsonb_agg(jsonb_build_object('id', e.id, 'event_type', e.event_type, 'recorded_at', e.recorded_at,
           'effective_date', e.effective_date,
           'role', case when e.actor_person_id = p_person then 'actor' else 'named_in_payload' end) order by e.id), '[]')
    into ev_other
  from event_log e
  where not (e.id = any (about_events))
    and (e.actor_person_id = p_person
         or exists (select 1 from unnest(idtexts) x
                     where strpos(coalesce(e.payload::text, '') || coalesce(e.previous::text, ''), x) > 0));
  select coalesce(jsonb_agg(to_jsonb(a) order by a.id), '[]') into sod_about from sod_audit a
   where a.old_row ->> 'person_id' = p_person::text or a.new_row ->> 'person_id' = p_person::text
      or a.old_row ->> 'employment_id' = any (s.employments::text[]) or a.new_row ->> 'employment_id' = any (s.employments::text[]);
  select coalesce(jsonb_agg(jsonb_build_object('id', a.id, 'table_name', a.table_name, 'op', a.op, 'at', a.at) order by a.id), '[]')
    into sod_made from sod_audit a
   where a.actor_person_id = p_person
     and not coalesce(a.old_row ->> 'person_id' = p_person::text or a.new_row ->> 'person_id' = p_person::text
                      or a.old_row ->> 'employment_id' = any (s.employments::text[])
                      or a.new_row ->> 'employment_id' = any (s.employments::text[]), false);
  select coalesce(jsonb_agg(to_jsonb(l) order by l.id), '[]') into rl_about from read_log l where l.subject_person_id = p_person;
  select coalesce(jsonb_agg(jsonb_build_object('id', l.id, 'at', l.at, 'class', l.class) order by l.id), '[]') into rl_made
    from read_log l where l.reader_person_id = p_person and l.subject_person_id <> p_person;
  select coalesce(jsonb_agg(to_jsonb(b) order by b.created_at, b.id), '[]') into inst from bp_instance b where b.id = any (s.instances);
  select coalesce(jsonb_agg(to_jsonb(t) order by t.created_at, t.id), '[]') into tasks from bp_task t where t.bp_instance_id = any (s.instances);
  select coalesce(jsonb_agg(to_jsonb(o) order by o.id), '[]') into ob from outbox o
   where o.subject_id = any (s.subjects) or o.event_id = any (about_events);
  select coalesce(jsonb_agg(to_jsonb(x) order by x.id), '[]') into reg from erasure_register x where x.subject_id = any (s.people || s.instances);

  coverage := coverage
    || jsonb_build_object('store', 'person', 'role', 'about', 'rows', 1)
    || jsonb_build_object('store', 'bp_instance', 'role', 'about', 'rows', jsonb_array_length(inst))
    || jsonb_build_object('store', 'bp_task', 'role', 'about', 'rows', jsonb_array_length(tasks))
    || jsonb_build_object('store', 'event_log', 'role', 'about', 'rows', jsonb_array_length(ev_about))
    || jsonb_build_object('store', 'event_log', 'role', 'names', 'rows', jsonb_array_length(ev_other))
    || jsonb_build_object('store', 'sod_audit', 'role', 'about', 'rows', jsonb_array_length(sod_about))
    || jsonb_build_object('store', 'sod_audit', 'role', 'names', 'rows', jsonb_array_length(sod_made))
    || jsonb_build_object('store', 'read_log', 'role', 'about', 'rows', jsonb_array_length(rl_about))
    || jsonb_build_object('store', 'read_log', 'role', 'names', 'rows', jsonb_array_length(rl_made))
    || jsonb_build_object('store', 'outbox', 'role', 'about', 'rows', jsonb_array_length(ob))
    || jsonb_build_object('store', 'erasure_register', 'role', 'about', 'rows', jsonb_array_length(reg));
  return jsonb_build_object(
    'subject_person_id', p_person, 'generated_at', now(),
    'person', (select to_jsonb(p) from person p where p.id = p_person),
    'stores', stores,
    'processes', jsonb_build_object('instances', inst, 'tasks', tasks),
    'events', jsonb_build_object('about', ev_about, 'other', ev_other),
    'sod_audit', jsonb_build_object('about', sod_about, 'made', sod_made),
    'read_log', jsonb_build_object('about', rl_about, 'made', rl_made),
    'outbox', ob, 'erasures', reg, 'coverage', coverage,
    'gaps', (select coalesce(jsonb_agg(g.problem), '[]') from core_subject_export_gaps() g));
end $$;
comment on function core_subject_export_build(uuid) is
  'SEC-011: builds the subject access document for one person from every discovered store, the logs and their processes. Internal to my_data and core_subject_export (not granted).';

create function my_data() returns jsonb language plpgsql stable security definer as $$
declare me uuid := core_person_id();
begin
  if me is null then
    raise exception 'my_data: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'my_data: the person reads this themselves, not through an agent' using errcode = 'insufficient_privilege';
  end if;
  return core_subject_export_build(me);
end $$;
comment on function my_data() is
  'SEC-011: everything held about the signed-in person (UK GDPR Article 15): their rows in every store found from the schema, events, audit rows, reads of their record, processes, and where other records name them. Only one''s own record; never through an agent.';

create function core_subject_export(p_person uuid) returns jsonb language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  c jsonb := coalesce(nullif(current_setting('request.jwt.claims', true), '')::jsonb, '{}');
  doc jsonb; ev bigint; k text;
begin
  if me is null then
    raise exception 'subject export: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'subject export: an agent session cannot export a person''s data' using errcode = 'insufficient_privilege';
  end if;
  if p_person is null then
    raise exception 'subject export: whose?' using errcode = 'invalid_parameter_value';
  end if;
  if p_person = me then
    return core_subject_export_build(me);          -- one's own record: as my_data(), nothing to log
  end if;
  if not core_has_role('privacy_officer') then
    raise exception 'subject export: only a privacy officer exports another person''s data' using errcode = 'insufficient_privilege';
  end if;
  doc := core_subject_export_build(p_person);
  -- SEC-008: the document holds all four logged classes, so each is a logged read by this officer.
  foreach k in array array['compensation', 'bank', 'gov_id', 'special_category'] loop
    insert into read_log (reader_person_id, via_agent, subject_person_id, class, purpose, channel, task, flags)
    values (me, null, p_person, k, coalesce(left(nullif(btrim(c ->> 'purpose'), ''), 200), 'subject_access_export'),
            left(nullif(btrim(c ->> 'channel'), ''), 40), left(nullif(btrim(c ->> 'task'), ''), 200), '{}')
    on conflict do nothing;
  end loop;
  ev := core_append_event('person.data_exported', 'person', p_person, current_date,
          jsonb_build_object('stores', (select count(*) from jsonb_array_elements(doc -> 'coverage') x where (x ->> 'rows')::bigint > 0),
                             'rows', (select coalesce(sum((x ->> 'rows')::bigint), 0) from jsonb_array_elements(doc -> 'coverage') x)));
  return doc || jsonb_build_object('exported_by', me, 'event_id', ev);
end $$;
comment on function core_subject_export(uuid) is
  'SEC-011: a privacy officer''s subject access export of another person''s record (a person, never an agent). Logs a read of each logged class (SEC-008) and writes person.data_exported with counts only. On the caller''s own id it answers like my_data().';

do $$ declare f text; begin
  foreach f in array array['core_subject_fixed_stores()', 'core_subject_stores()', 'core_subject_export_gaps()',
                           'core_subject_export_build(uuid)', 'my_data()', 'core_subject_export(uuid)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function my_data(), core_subject_export(uuid) to core_app;
grant execute on function core_subject_export_gaps() to core_auditor;
