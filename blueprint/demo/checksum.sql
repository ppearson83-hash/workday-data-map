-- One md5 over the demo data (AI-014): every table in the public and psa schemas, rows in a fixed order, with the
-- columns a database fills in for itself left out, so two builds from empty give the same value:
--   uuid and uuid[] columns (some are random defaults), timestamptz and tstzrange columns (when a row was written),
--   xid8 (the transaction), bigint id columns (sequence numbers depend on insert order), and id, created_at, updated_at,
--   applied_at and priced_at keys inside jsonb. What is left is the content: codes, names, dates, amounts, statuses.
create or replace function pg_temp.demo_checksum() returns text language plpgsql as $$
declare t record; cols text; h text; acc text := '';
begin
  for t in select n.nspname s, c.relname r from pg_class c join pg_namespace n on n.oid = c.relnamespace
           where c.relkind = 'r' and n.nspname in ('public', 'psa') and c.relname not like '%schema_migration'
           order by 1, 2 loop
    select string_agg(case when a.atttypid = 'jsonb'::regtype
                           then format('regexp_replace(%I::text, %L, '''', ''g'')', a.attname,
                                       '"(id|created_at|updated_at|applied_at|priced_at)": "[^"]*",? ?')
                           else format('%I', a.attname) end, ', ' order by a.attnum) into cols
    from pg_attribute a where a.attrelid = format('%I.%I', t.s, t.r)::regclass and a.attnum > 0 and not a.attisdropped
      and format_type(a.atttypid, a.atttypmod) not in ('uuid', 'uuid[]', 'timestamp with time zone', 'tstzrange', 'xid8')
      and not (a.atttypid = 'bigint'::regtype and (a.attname = 'id' or a.attname like '%\_id'));
    if cols is null then continue; end if;
    execute format('select md5(coalesce(string_agg(x, E''\n'' order by x), '''')) from (select row(%s)::text x from %I.%I) q', cols, t.s, t.r) into h;
    acc := acc || t.s || '.' || t.r || ':' || h || E'\n';
  end loop;
  return md5(acc);
end $$;
select pg_temp.demo_checksum();
