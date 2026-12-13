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
--       carry only a reference to each row (the row is about someone or something else, and may hold another
--       person's data), so the subject learns where they are named and the officer can look further. The reference
--       is never a value of that row: of the primary key it keeps a lone surrogate id, or the columns classed
--       internal or public, and never a column that points at a person or an employment; where nothing is left it
--       is the row's number in the list. (A key such as person and category would itself be the other person's
--       special-category data.) For agent_run and its tool calls, person_id is the person the agent acted for:
--       the runs are theirs, listed in full, not records about them;
--     - processes: the processes about them (as erasure finds them) and those processes' tasks, in full;
--     - events: event_log rows about them in full; rows where they are only the actor, or where one of their ids
--       appears in the payload or previous values, as id, type, date and role;
--     - sod_audit: rows on their records in full, rows they made as keys;
--     - read_log: reads of their record in full (the reader's id, the agent, class, purpose), their own reads of
--       others as keys;
--     - outbox: rows about them; erasures: their erasure_register rows;
--     - coverage: every store with its row count, zero included, so the reader sees what was looked at.
-- * core_subject_export(person): a privacy officer's export of someone else's record, as a person, never an agent:
--   the full document, read with the owner's rights. It reads compensation, bank, ID and special-category data, so
--   it writes the read_log rows SEC-008 requires (one per class, purpose subject_access_export unless the token
--   states one) and a person.data_exported event with the counts. The privacy officer role holds no class grants of
--   its own, so the function logs the read itself rather than through the policies. An officer's own record is not
--   theirs to export in full: my_data() is, and another officer exports the rest.
-- * my_data(): the signed-in person's own copy. Only their own record (no argument to pass), never through an agent
--   session, and nothing is written. It is NOT the full document: it shows the person nothing the row rules hide
--   from them (a pay proposal still in draft, a process about them that they are not part of). So it runs with the
--   caller's rights, not the owner's:
--     - every discovered store the caller may select is read under row security, with the columns they are granted;
--     - a store the app reaches only through functions is shown when it is on a short list of the person's own
--       requests, usage and acts (core_subject_self_stores(), read by core_subject_self_closed());
--     - a "names" store whose read would be a logged read of someone else's record is not read;
--     - processes, tasks and events are those the caller can see, and an event of a process they cannot see is left
--       out; reads of their record come from me_read_log(), as on their own page;
--     - everything else (sod_audit, outbox, the erasure register, any store not readable to them) is listed under
--       withheld, without a count, and the document says the privacy officer holds the full copy.
--   A new table is therefore hidden from my_data() until its grants and row rules show it: it fails closed.
-- * An erased person's export shows what is left: the stub, job facts, emptied events and the register row.

-- ---------------------------------------------------------------------------------------------------------------
-- Tables the export reads by their own rule (below), not by discovery.
create function core_subject_fixed_stores() returns text[] language sql immutable as $$
  select array['person', 'event_log', 'sod_audit', 'outbox', 'bp_instance', 'bp_task', 'erasure_register']
$$;
comment on function core_subject_fixed_stores() is
  'SEC-011: the core tables the subject export reads by a rule of their own (subject, actor, payload, process) rather than by column discovery.';

create function core_subject_stores()
returns table (sch text, tbl text, col text, target text, role text, via_tbl text, via_col text, key_cols text[], ref_cols text[])
language sql stable security definer as $$
  with core as (select current_schema()::regnamespace as ns),
  key_col as (
    select i.indrelid as oid, i.indnkeyatts as width, a.attname, a.attnum, a.atttypid, x.ord
    from pg_index i cross join lateral unnest(i.indkey::int2[]) with ordinality x (attnum, ord)
    join pg_attribute a on a.attrelid = i.indrelid and a.attnum = x.attnum
    where i.indisprimary),
  person_ref as (
    select distinct k.conrelid as oid, u.attnum
    from pg_constraint k join pg_class ref on ref.oid = k.confrelid cross join lateral unnest(k.conkey) u (attnum)
    where k.contype = 'f' and ref.relnamespace = (select ns from core) and ref.relname in ('person', 'employment')),
  -- The key columns that may stand for the row in someone else's export: never a reference to a person or an
  -- employment; a lone uuid or integer key (a surrogate id), or a column classed internal or public.
  ref_cols as (
    select kc.oid, array_agg(kc.attname::text order by kc.ord) as ref_cols
    from key_col kc join pg_class c on c.oid = kc.oid join pg_namespace n on n.oid = c.relnamespace
    left join person_ref pr on pr.oid = kc.oid and pr.attnum = kc.attnum
    left join catalog_column_class cc on cc.table_schema = n.nspname::text and cc.table_name = c.relname::text
                                     and cc.column_name = kc.attname::text
    where pr.oid is null
      and not (kc.atttypid = 'uuid'::regtype and kc.attname ~ '(person|employment)')
      and ((kc.width = 1 and kc.atttypid in ('uuid'::regtype, 'int8'::regtype, 'int4'::regtype))
           or coalesce(cc.class in ('internal', 'public'), false))
    group by kc.oid),
  tables as (
    select c.oid, n.nspname as sch, c.relname as tbl, n.oid = (select ns from core) as in_core,
           (select array_agg(a.attname order by x.ord) from pg_index i
              cross join lateral unnest(i.indkey::int2[]) with ordinality x (attnum, ord)
              join pg_attribute a on a.attrelid = i.indrelid and a.attnum = x.attnum
             where i.indrelid = c.oid and i.indisprimary) as key_cols,
           coalesce(rc.ref_cols, '{}') as ref_cols
    from pg_class c join pg_namespace n on n.oid = c.relnamespace
    left join ref_cols rc on rc.oid = c.oid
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
           t.key_cols, t.in_core, t.ref_cols
    from fk join tables t on t.oid = fk.conrelid
    union
    -- The same three names without a foreign key (a log that must outlive its subject, a module table).
    select t.oid, t.sch, t.tbl, a.attname, case a.attname when 'employment_id' then 'employment' else 'person' end, 'about',
           t.key_cols, t.in_core, t.ref_cols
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
           p.sch as via_sch, p.key_cols[1] as via_key, t.ref_cols
    from found p
    join pg_constraint k on k.confrelid = p.oid and k.contype = 'f' and cardinality(k.conkey) = 1
    join pg_attribute a on a.attrelid = k.conrelid and a.attnum = k.conkey[1]
    join pg_attribute pa on pa.attrelid = k.confrelid and pa.attnum = k.confkey[1]
    join tables t on t.oid = k.conrelid
    where p.role = 'about' and cardinality(p.key_cols) = 1 and pa.attname = p.key_cols[1]
      and not (p.in_core and p.tbl = 'employment')
      and not (t.in_core and t.tbl = any (core_subject_fixed_stores()))
      and not exists (select 1 from found f where f.oid = t.oid and f.role = 'about'))
  select f.sch, f.tbl, f.col, f.target, f.role, null::text, null::text, f.key_cols, f.ref_cols from found f
  union all
  select c.sch, c.tbl, c.col, c.target, c.role, c.via_sch || '.' || c.via_tbl || '.' || c.via_key, c.via_col, c.key_cols, c.ref_cols from child c
  order by 1, 2, 3, 6
$$;
comment on function core_subject_stores() is
  'SEC-011: the stores of personal data found from the schema: every table and column that references person or employment (role about: the row is the person''s; names: the row only names them), and tables that hang off an about store (via_tbl is schema.table.key of that store, via_col its person or employment column). key_cols is the primary key; ref_cols the part of it a names entry may show (no person or employment reference, no classed value).';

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
-- One store's rows for a set of person or employment ids. It runs with the CALLER's rights: called from the
-- officer's builder (owner's rights) it reads everything; called from my_data() it reads what row security and the
-- column grants show the signed-in person. An "about" entry is the row, with the columns the caller may select; a
-- "names" entry is a reference to the row (p_ref_cols, or the row's number in the list when none may be shown).
create function core_subject_store_rows(p_sch text, p_tbl text, p_col text, p_role text, p_via text, p_via_col text,
                                        p_ref_cols text[], p_ids uuid[])
returns jsonb language plpgsql stable as $$
declare
  reg regclass := format('%I.%I', p_sch, p_tbl)::regclass;
  cond text; cols text; got jsonb;
begin
  cond := case when p_via is null then format('t.%I = any ($1)', p_col)
               else format('t.%I in (select v.%I from %I.%I v where v.%I = any ($1))', p_col, split_part(p_via, '.', 3),
                           split_part(p_via, '.', 1), split_part(p_via, '.', 2), p_via_col) end;
  if p_role = 'about' then
    select string_agg(format('t.%I', a.attname), ', ' order by a.attnum) into cols from pg_attribute a
     where a.attrelid = reg and a.attnum > 0 and not a.attisdropped and has_column_privilege(reg, a.attnum, 'select');
    if cols is null then
      return '[]';
    end if;
    execute format('select coalesce(jsonb_agg(to_jsonb(q)), ''[]'') from (select %s from %s t where %s) q', cols, reg, cond)
      into got using p_ids;
  else
    cols := case when coalesce(cardinality(p_ref_cols), 0) = 0 then 'jsonb_build_object(''row'', row_number() over ())'
                 else 'jsonb_build_object(' || (select string_agg(format('%L, t.%I', k, k), ', ') from unnest(p_ref_cols) k) || ')' end;
    execute format('select coalesce(jsonb_agg(q.k), ''[]'') from (select %s as k from %s t where %s) q', cols, reg, cond)
      into got using p_ids;
  end if;
  return got;
end $$;
comment on function core_subject_store_rows(text, text, text, text, text, text, text[], uuid[]) is
  'SEC-011: the rows of one discovered store for a set of person or employment ids, with the caller''s rights (security invoker): rows in full for an about store, a row reference for a names store. Used by the subject export and my_data.';

-- ---------------------------------------------------------------------------------------------------------------
-- The full document. Owner's rights; the only gate is core_subject_export (a privacy officer).
create function core_subject_export_build(p_person uuid) returns jsonb language plpgsql stable security definer as $$
declare
  s record; r record; got jsonb; n bigint;
  stores jsonb := '[]'; coverage jsonb := '[]';
  about_events bigint[]; ev_about jsonb; ev_other jsonb; sod_about jsonb; sod_made jsonb;
  rl_about jsonb; rl_made jsonb; inst jsonb; tasks jsonb; ob jsonb; reg jsonb; idtexts text[];
begin
  if not exists (select 1 from person where id = p_person) then
    raise exception 'subject export: no person %', p_person using errcode = 'no_data_found';
  end if;
  s := core_erase_scope('person', p_person);      -- their employments, own rows and processes, as erasure finds them
  for r in select * from core_subject_stores() loop
    got := core_subject_store_rows(r.sch, r.tbl, r.col, r.role, r.via_tbl, r.via_col, r.ref_cols,
                                   case r.target when 'person' then s.people else s.employments end);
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
    'subject_person_id', p_person, 'generated_at', now(), 'scope', 'full',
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
  'SEC-011: builds the full subject access document for one person from every discovered store, the logs and their processes, with the owner''s rights. Internal to core_subject_export (not granted); my_data does not use it.';

-- ---------------------------------------------------------------------------------------------------------------
-- My data: the person's own copy, with their own rights.
--
-- Core tables the app role holds no select on (they are reached through functions only, so no row rule says what a
-- person may see), whose rows about a person are that person's own requests, usage or acts and are shown to them
-- elsewhere. Anything not here and not readable to the caller is withheld from my_data(): a new such table is
-- hidden until someone decides it belongs on this list.
create function core_subject_self_stores() returns text[] language sql immutable as $$
  select array['leave_request', 'leave_ledger', 'leave_idempotency', 'read_query', 'model_budget', 'autonomy_agent_usage',
               'hr_event_request', 'aggregate_log', 'load_batch']
$$;
comment on function core_subject_self_stores() is
  'SEC-011: the core tables the app reads only through functions whose rows my_data() still shows the signed-in person: their own leave, their questions about reads, their agent budget and usage, and references to requests, report runs and loads they made.';

create function core_subject_self_closed() returns jsonb language plpgsql stable security definer as $$
declare
  me uuid := core_person_id(); emps uuid[]; r record; got jsonb; n bigint;
  stores jsonb := '[]'; coverage jsonb := '[]'; made jsonb;
begin
  if me is null then
    raise exception 'my_data: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'my_data: the person reads this themselves, not through an agent' using errcode = 'insufficient_privilege';
  end if;
  select coalesce(array_agg(e.id), '{}') into emps from employment e where e.person_id = me;
  for r in select * from core_subject_stores() x
            where x.sch = current_schema() and x.tbl = any (core_subject_self_stores()) and x.via_tbl is null loop
    got := core_subject_store_rows(r.sch, r.tbl, r.col, r.role, null, null, r.ref_cols,
                                   case r.target when 'person' then array[me] else emps end);
    n := jsonb_array_length(got);
    coverage := coverage || jsonb_build_object('store', r.sch || '.' || r.tbl, 'column', r.col, 'role', r.role, 'rows', n);
    if n > 0 then
      stores := stores || jsonb_build_object('store', r.sch || '.' || r.tbl, 'column', r.col, 'role', r.role,
                                             case r.role when 'about' then 'rows' else 'keys' end, got);
    end if;
  end loop;
  -- Their own logged reads of other people's records: which read, when, of which class; never of whom.
  select coalesce(jsonb_agg(jsonb_build_object('id', l.id, 'at', l.at, 'class', l.class) order by l.id), '[]') into made
    from read_log l where l.reader_person_id = me and l.subject_person_id <> me;
  return jsonb_build_object('stores', stores, 'coverage', coverage, 'read_made', made);
end $$;
comment on function core_subject_self_closed() is
  'SEC-011: for my_data(): the signed-in person''s own rows in the stores of core_subject_self_stores() and a reference to each logged read they made. Takes no person; never through an agent.';

create function my_data() returns jsonb language plpgsql stable as $$
declare
  me uuid := core_person_id();
  r record; reg regclass; via regclass; got jsonb; n bigint; closed jsonb;
  emps uuid[]; own uuid[] := '{}'; inst_ids uuid[] := '{}'; about_events bigint[] := '{}'; idtexts text[];
  stores jsonb := '[]'; coverage jsonb := '[]'; withheld jsonb := '[]';
  me_row jsonb; inst jsonb := '[]'; tasks jsonb := '[]'; ev_about jsonb := '[]'; ev_other jsonb := '[]'; rl_about jsonb;
  fixed text;
begin
  if me is null then
    raise exception 'my_data: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'my_data: the person reads this themselves, not through an agent' using errcode = 'insufficient_privilege';
  end if;
  -- The whole point is to read with the person's own rights. A role that row security does not bind (the owner, a
  -- definer function calling this) would be shown everything, so it is shown nothing.
  if not (row_security_active('person'::regclass) and row_security_active('bp_instance'::regclass)
          and row_security_active('event_log'::regclass)) then
    raise exception 'my_data: runs as the signed-in person under row security, not as %', current_user
      using errcode = 'insufficient_privilege';
  end if;
  closed := core_subject_self_closed();
  select coalesce(array_agg(e.id), '{}') into emps from employment e where e.person_id = me;

  for r in select * from core_subject_stores() loop
    continue when r.sch = current_schema() and r.tbl = any (core_subject_self_stores());   -- in closed, above
    reg := format('%I.%I', r.sch, r.tbl)::regclass;
    via := case when r.via_tbl is not null
                then format('%I.%I', split_part(r.via_tbl, '.', 1), split_part(r.via_tbl, '.', 2))::regclass end;
    if not has_schema_privilege(r.sch, 'usage') or not has_column_privilege(reg, r.col, 'select')
       or (via is not null and not (has_column_privilege(via, split_part(r.via_tbl, '.', 3), 'select')
                                    and has_column_privilege(via, r.via_col, 'select')))
       -- A row that only names them is about someone else: where reading it is a logged read of that person's
       -- record (SEC-008), my_data does not read it at all.
       or (r.role = 'names' and exists (select 1 from pg_policy p where p.polrelid = reg and p.polcmd in ('r', '*')
                                           and pg_get_expr(p.polqual, p.polrelid) ~ 'core_note_read')) then
      withheld := withheld || jsonb_build_object('store', r.sch || '.' || r.tbl, 'column', r.col, 'role', r.role);
      continue;
    end if;
    got := core_subject_store_rows(r.sch, r.tbl, r.col, r.role, r.via_tbl, r.via_col, r.ref_cols,
                                   case r.target when 'person' then array[me] else emps end);
    n := jsonb_array_length(got);
    coverage := coverage || jsonb_build_object('store', r.sch || '.' || r.tbl, 'column', r.col, 'role', r.role, 'rows', n);
    if n > 0 then
      stores := stores || jsonb_build_object('store', r.sch || '.' || r.tbl, 'column', r.col, 'role', r.role,
                                             case r.role when 'about' then 'rows' else 'keys' end, got);
    end if;
  end loop;
  stores := stores || (closed -> 'stores');
  coverage := coverage || (closed -> 'coverage');
  -- The ids of their own rows (a leave request, a bank account): events and processes are filed under them.
  select coalesce(array_agg(distinct (x ->> 'id')::uuid), '{}') into own
    from jsonb_array_elements(stores) st cross join lateral jsonb_array_elements(st -> 'rows') x
   where st ->> 'role' = 'about' and x ->> 'id' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$';

  if has_table_privilege('person'::regclass, 'select') then
    select to_jsonb(p) into me_row from person p where p.id = me;
    coverage := coverage || jsonb_build_object('store', 'person', 'role', 'about', 'rows', (me_row is not null)::int);
  else
    withheld := withheld || jsonb_build_object('store', 'person', 'role', 'about');
  end if;
  -- Processes about them that they can see (row security: ones they started or hold a step in), and their tasks.
  if has_table_privilege('bp_instance'::regclass, 'select') and has_table_privilege('bp_task'::regclass, 'select') then
    select coalesce(array_agg(b.id), '{}'), coalesce(jsonb_agg(to_jsonb(b) order by b.created_at, b.id), '[]') into inst_ids, inst
      from bp_instance b
     where b.subject_id = any (array[me] || emps || own)
        or b.input -> 'request' ->> 'employment_id' = any (emps::text[])
        or b.input -> 'request' -> 'person' ->> 'person_id' = me::text;
    select coalesce(jsonb_agg(to_jsonb(t) order by t.created_at, t.id), '[]') into tasks from bp_task t where t.bp_instance_id = any (inst_ids);
    coverage := coverage || jsonb_build_object('store', 'bp_instance', 'role', 'about', 'rows', jsonb_array_length(inst))
                         || jsonb_build_object('store', 'bp_task', 'role', 'about', 'rows', jsonb_array_length(tasks));
  else
    withheld := withheld || jsonb_build_object('store', 'bp_instance', 'role', 'about') || jsonb_build_object('store', 'bp_task', 'role', 'about');
  end if;
  -- Events they can read. One that belongs to a process they cannot see is left out, whatever its subject: the
  -- process is hidden from them, so what it recorded is too.
  if has_table_privilege('event_log'::regclass, 'select') and has_table_privilege('bp_instance'::regclass, 'select') then
    select coalesce(array_agg(e.id), '{}'), coalesce(jsonb_agg(to_jsonb(e) order by e.id), '[]') into about_events, ev_about
      from event_log e
     where (e.subject_id = any (array[me] || emps || own || inst_ids) or e.bp_instance_id = any (inst_ids))
       and (e.bp_instance_id is null or exists (select 1 from bp_instance b where b.id = e.bp_instance_id));
    idtexts := array(select x::text from unnest(array[me] || emps) x);
    select coalesce(jsonb_agg(jsonb_build_object('id', e.id, 'event_type', e.event_type, 'recorded_at', e.recorded_at,
             'effective_date', e.effective_date,
             'role', case when e.actor_person_id = me then 'actor' else 'named_in_payload' end) order by e.id), '[]')
      into ev_other
      from event_log e
     where not (e.id = any (about_events))
       and (e.bp_instance_id is null or exists (select 1 from bp_instance b where b.id = e.bp_instance_id))
       and (e.actor_person_id = me
            or exists (select 1 from unnest(idtexts) x
                        where strpos(coalesce(e.payload::text, '') || coalesce(e.previous::text, ''), x) > 0));
    coverage := coverage || jsonb_build_object('store', 'event_log', 'role', 'about', 'rows', jsonb_array_length(ev_about))
                         || jsonb_build_object('store', 'event_log', 'role', 'names', 'rows', jsonb_array_length(ev_other));
  else
    withheld := withheld || jsonb_build_object('store', 'event_log', 'role', 'about');
  end if;
  -- Who read their pay, bank, ID or special-category data: as their own page shows it.
  select coalesce(jsonb_agg(to_jsonb(l) order by l.id), '[]') into rl_about from me_read_log('-infinity'::date) l;
  coverage := coverage || jsonb_build_object('store', 'read_log', 'role', 'about', 'rows', jsonb_array_length(rl_about))
                       || jsonb_build_object('store', 'read_log', 'role', 'names', 'rows', jsonb_array_length(closed -> 'read_made'));
  foreach fixed in array array['sod_audit', 'outbox', 'erasure_register'] loop
    withheld := withheld || jsonb_build_object('store', fixed, 'role', 'about');
  end loop;
  return jsonb_build_object(
    'subject_person_id', me, 'generated_at', now(), 'scope', 'self_service',
    'note', 'This is what you can see about yourself in the system: your rows in every store you may read, and the '
            || 'processes and events you can see. Stores listed under withheld are not shown here, and a store that '
            || 'is shown may hold rows you cannot see yet (a decision still being made, for example). The privacy '
            || 'officer can produce the full copy on request.',
    'person', me_row,
    'stores', stores,
    'processes', jsonb_build_object('instances', inst, 'tasks', tasks),
    'events', jsonb_build_object('about', ev_about, 'other', ev_other),
    'read_log', jsonb_build_object('about', rl_about, 'made', closed -> 'read_made'),
    'withheld', withheld, 'coverage', coverage,
    'gaps', (select coalesce(jsonb_agg(g.problem), '[]') from core_subject_export_gaps() g));
end $$;
comment on function my_data() is
  'SEC-011: the signed-in person''s own copy of what is held about them (UK GDPR Article 15), read with their own rights (security invoker): rows in the stores they may read under row security, the processes and events they can see, reads of their record, and where other records name them. Nothing a row rule hides from them is shown; such stores are listed under withheld and the privacy officer holds the full copy. Only one''s own record; never through an agent; writes nothing.';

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
    -- The full document shows what the row rules hide from its subject (an open process about them, a draft pay
    -- proposal), so nobody produces their own, a privacy officer included.
    raise exception 'subject export: your own data is my_data(); another privacy officer exports your full record'
      using errcode = 'insufficient_privilege';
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
  'SEC-011: a privacy officer''s full subject access export of another person''s record (a person, never an agent). Logs a read of each logged class (SEC-008) and writes person.data_exported with counts only. Refused on the caller''s own id: that is my_data().';

do $$ declare f text; begin
  foreach f in array array['core_subject_fixed_stores()', 'core_subject_stores()', 'core_subject_export_gaps()',
                           'core_subject_store_rows(text, text, text, text, text, text, text[], uuid[])',
                           'core_subject_export_build(uuid)', 'core_subject_self_stores()', 'core_subject_self_closed()',
                           'my_data()', 'core_subject_export(uuid)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
-- my_data() runs as the caller, so the caller needs what it calls: the store list and the gap list (schema facts,
-- no rows), the row reader (it reads with the caller's own rights) and the two self-service helpers.
grant execute on function my_data(), core_subject_export(uuid), core_subject_stores(), core_subject_export_gaps(),
  core_subject_store_rows(text, text, text, text, text, text, text[], uuid[]), core_subject_self_stores(),
  core_subject_self_closed(), core_subject_fixed_stores() to core_app;
grant execute on function core_subject_export_gaps() to core_auditor;
