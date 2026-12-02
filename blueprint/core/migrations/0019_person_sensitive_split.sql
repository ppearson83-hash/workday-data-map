-- SEC-031 shared core, migration 0019: person_sensitive is split by who needs it.
--
-- Before: date of birth, gender, ethnicity and disability sat in one special_category table, so payroll (which needs
-- date of birth and legal sex every month for pay, pensions and statutory returns) would need the special-category
-- grant, which opens ethnicity, disability and gender identity too.
--
-- After:
-- * person_statutory (class statutory): date of birth and legal sex, one row per person. Payroll reads it.
-- * person_special_category (class special_category): one row per person and category (ethnicity, disability,
--   gender_identity). Legal sex and gender identity are separate fields in separate tables.
-- * Every value says who declared it (declared_by, set from the session), when (declared_at), and where it came from
--   (statutory: source) or why it is held (special category: purpose), and a special-category answer may be
--   "prefer not to say". Every insert and change is copied to an append-only history table.
-- * person_sensitive is dropped after its rows are moved. Its 'gender' value (trimmed, any case) becomes legal sex
--   when it is female/f, male/m or x; a decline or blank (not_declared, unknown, ...) records nothing; any other value
--   becomes a gender_identity answer, and legal sex is then not_known. A declined ethnicity becomes "prefer not to
--   say"; a blank ethnicity or a JSON null disability is no answer.

insert into sensitivity_class values
  ('statutory', 'Date of birth and legal sex: needed by payroll, pensions and statutory reporting');
update sensitivity_class set description = 'GDPR special category: ethnicity, disability, gender identity'
 where code = 'special_category';

create table person_statutory (                -- class: statutory
  person_id uuid primary key references person,
  date_of_birth date,
  legal_sex text not null default 'not_known' check (legal_sex in ('female', 'male', 'x', 'not_known')),
  source text not null default 'self' check (source in ('self', 'hr', 'document', 'load')),
  declared_by uuid references person,
  declared_via_agent text,
  declared_at timestamptz not null default now());
comment on table person_statutory is 'Date of birth and legal sex (owner: HR). Sensitivity class: statutory. SEC-031.';
comment on column person_statutory.person_id is 'The person.';
comment on column person_statutory.date_of_birth is 'Date of birth.';
comment on column person_statutory.legal_sex is 'Sex as recorded on legal documents (female, male, x where the jurisdiction allows it, not_known). Not gender identity, which is special category.';
comment on column person_statutory.source is 'Where the value came from: self, hr, document (checked against a document) or load (set by the server for a write with no session, and refused in one).';
comment on column person_statutory.declared_via_agent is 'The agent that recorded it for declared_by (from the session; null when the person acted directly).';
comment on column person_statutory.declared_by is 'Who recorded the current values (from the session; null for loads).';
comment on column person_statutory.declared_at is 'When the current values were recorded.';

create table person_special_category (         -- class: special_category
  person_id uuid not null references person,
  category text not null check (category in ('ethnicity', 'disability', 'gender_identity')),
  value jsonb,
  prefer_not_to_say boolean not null default false,
  purpose text not null check (purpose in ('equality_monitoring', 'reasonable_adjustment', 'statutory_reporting')),
  declared_by uuid references person,
  declared_via_agent text,
  declared_at timestamptz not null default now(),
  primary key (person_id, category),
  check (prefer_not_to_say = (value is null)));
comment on table person_special_category is 'Ethnicity, disability and gender identity, one row per person and category (owner: HR). Sensitivity class: special_category. SEC-031.';
comment on column person_special_category.person_id is 'The person.';
comment on column person_special_category.category is 'ethnicity, disability or gender_identity.';
comment on column person_special_category.value is 'The answer (null when prefer_not_to_say).';
comment on column person_special_category.prefer_not_to_say is 'The person chose not to answer; value is then null.';
comment on column person_special_category.purpose is 'Why it is held: equality_monitoring, reasonable_adjustment or statutory_reporting.';
comment on column person_special_category.declared_by is 'Who recorded the answer (from the session; null for loads).';
comment on column person_special_category.declared_at is 'When the answer was recorded.';
comment on column person_special_category.declared_via_agent is 'The agent that recorded it for declared_by (from the session; null when the person acted directly).';

-- History: every version, append-only, for both tables.
create table person_statutory_history (
  id bigint generated by default as identity primary key,
  person_id uuid not null references person,
  date_of_birth date, legal_sex text not null, source text not null,
  declared_by uuid references person, declared_via_agent text, declared_at timestamptz not null,
  change text not null check (change in ('insert', 'update')),
  recorded_at timestamptz not null default now());
comment on table person_statutory_history is 'Every version of person_statutory, append-only (owner: HR). Sensitivity class: statutory. SEC-031.';
create table person_special_category_history (
  id bigint generated by default as identity primary key,
  person_id uuid not null references person,
  category text not null, value jsonb, prefer_not_to_say boolean not null, purpose text not null,
  declared_by uuid references person, declared_via_agent text, declared_at timestamptz not null,
  change text not null check (change in ('insert', 'update')),
  recorded_at timestamptz not null default now());
comment on table person_special_category_history is 'Every version of person_special_category, append-only (owner: HR). Sensitivity class: special_category. SEC-031.';
do $$ declare t text; c text; begin
  for t, c in select * from (values
      ('person_statutory_history', 'person_id'), ('person_statutory_history', 'date_of_birth'), ('person_statutory_history', 'legal_sex'),
      ('person_statutory_history', 'source'), ('person_statutory_history', 'declared_by'), ('person_statutory_history', 'declared_at'),
      ('person_statutory_history', 'declared_via_agent'), ('person_special_category_history', 'declared_via_agent'),
      ('person_statutory_history', 'change'), ('person_statutory_history', 'recorded_at'), ('person_statutory_history', 'id'),
      ('person_special_category_history', 'person_id'), ('person_special_category_history', 'category'),
      ('person_special_category_history', 'value'), ('person_special_category_history', 'prefer_not_to_say'),
      ('person_special_category_history', 'purpose'), ('person_special_category_history', 'declared_by'),
      ('person_special_category_history', 'declared_at'), ('person_special_category_history', 'change'),
      ('person_special_category_history', 'recorded_at'), ('person_special_category_history', 'id')) v loop
    execute format('comment on column %I.%I is %L', t, c, 'As in the live table, at this version; change and recorded_at say which write made it.');
  end loop;
end $$;
create index person_statutory_history_person on person_statutory_history (person_id, recorded_at);
create index person_special_category_history_person on person_special_category_history (person_id, category, recorded_at);

-- Who declared it, through which agent and when come from the session (SEC-028). A write with no session is a load:
-- it keeps what it brings, and a statutory row it inserts says source 'load'. A row never moves to another person or
-- category (that would leave the old one's history looking current); correct it with a new row instead.
create function core_declared_stamp() returns trigger language plpgsql security definer as $$
begin
  if tg_op = 'UPDATE' and (new.person_id is distinct from old.person_id
      or to_jsonb(new) ->> 'category' is distinct from to_jsonb(old) ->> 'category') then
    raise exception '%: a row cannot move to another person or category', tg_table_name using errcode = 'check_violation';
  end if;
  if not core_in_session() then
    if tg_op = 'INSERT' and tg_table_name = 'person_statutory' then
      new.source := 'load';
    end if;
    return new;
  end if;
  new.declared_by := core_person_id();
  if new.declared_by is null then
    raise exception '%: the signed-in token names no person', tg_table_name using errcode = 'insufficient_privilege';
  end if;
  new.declared_via_agent := core_via_agent();
  new.declared_at := now();
  if tg_table_name <> 'person_statutory' then
    return new;
  end if;
  if new.source = 'load' then
    if tg_op = 'INSERT' or old.source is distinct from 'load' then
      raise exception 'person_statutory: source load is for loads with no session' using errcode = 'check_violation';
    end if;
    -- A change to a loaded row that leaves source alone: it now comes from whoever made the change.
    new.source := case when new.declared_by = new.person_id then 'self' else 'hr' end;
  end if;
  return new;
end $$;
create trigger person_statutory_stamp before insert or update on person_statutory
  for each row execute function core_declared_stamp();
create trigger person_special_category_stamp before insert or update on person_special_category
  for each row execute function core_declared_stamp();

create function core_person_statutory_keep() returns trigger language plpgsql security definer as $$
begin
  insert into person_statutory_history (person_id, date_of_birth, legal_sex, source, declared_by, declared_via_agent, declared_at, change)
  values (new.person_id, new.date_of_birth, new.legal_sex, new.source, new.declared_by, new.declared_via_agent, new.declared_at, lower(tg_op));
  return null;
end $$;
create function core_person_special_category_keep() returns trigger language plpgsql security definer as $$
begin
  insert into person_special_category_history (person_id, category, value, prefer_not_to_say, purpose, declared_by, declared_via_agent, declared_at, change)
  values (new.person_id, new.category, new.value, new.prefer_not_to_say, new.purpose, new.declared_by, new.declared_via_agent, new.declared_at, lower(tg_op));
  return null;
end $$;
create trigger person_statutory_keep after insert or update on person_statutory
  for each row execute function core_person_statutory_keep();
create trigger person_special_category_keep after insert or update on person_special_category
  for each row execute function core_person_special_category_keep();
-- The history tables only grow, for every role, the owner included (as event_log).
create function core_history_append_only() returns trigger language plpgsql as $$
begin
  raise exception '% is append-only: % is not allowed', tg_table_name, tg_op using errcode = 'insufficient_privilege';
end $$;
do $$ declare t text; begin
  foreach t in array array['person_statutory_history', 'person_special_category_history'] loop
    execute format('create trigger %I before update or delete on %I for each row execute function core_history_append_only()', t || '_no_change', t);
    execute format('create trigger %I before truncate on %I for each statement execute function core_history_append_only()', t || '_no_truncate', t);
  end loop;
end $$;
-- The live tables keep 0008's no-delete; a "prefer not to say" or a correction is an update, kept in history.

-- Move the existing rows (a load: no session, so declared_by stays null and source is 'load').
-- No temporary tables: some loaders run each statement on its own, outside one transaction.
insert into person_statutory (person_id, date_of_birth, legal_sex)
with m as (
  select person_id, date_of_birth, nullif(btrim(gender), '') as gender_raw, lower(nullif(btrim(gender), '')) as g,
         nullif(btrim(ethnicity), '') as ethnicity,
         case when jsonb_typeof(disability) = 'null' then null else disability end as disability
    from person_sensitive)
select person_id, date_of_birth,
       case when g in ('female', 'f') then 'female' when g in ('male', 'm') then 'male' when g = 'x' then 'x' else 'not_known' end
  from m;
-- Values that say the person did not answer, for gender and ethnicity alike: array['not_declared', 'not declared', 'not_disclosed', 'not disclosed', 'undisclosed', 'declined', 'declined to state', 'prefer not to say', 'prefer_not_to_say', 'unknown', 'not_known', 'not known', 'n/a', 'u'].
insert into person_special_category (person_id, category, value, prefer_not_to_say, purpose)
with m as (
  select person_id, date_of_birth, nullif(btrim(gender), '') as gender_raw, lower(nullif(btrim(gender), '')) as g,
         nullif(btrim(ethnicity), '') as ethnicity,
         case when jsonb_typeof(disability) = 'null' then null else disability end as disability
    from person_sensitive),
declined as (select unnest(array['not_declared', 'not declared', 'not_disclosed', 'not disclosed', 'undisclosed', 'declined', 'declined to state', 'prefer not to say', 'prefer_not_to_say', 'unknown', 'not_known', 'not known', 'n/a', 'u']) as v)
select person_id, 'gender_identity', to_jsonb(gender_raw), false, 'equality_monitoring' from m
 where g is not null and g not in ('female', 'f', 'male', 'm', 'x') and g not in (select v from declined)
union all
select person_id, 'ethnicity', case when lower(ethnicity) in (select v from declined) then null else to_jsonb(ethnicity) end,
       lower(ethnicity) in (select v from declined), 'equality_monitoring'
  from m where ethnicity is not null
union all
select person_id, 'disability', disability, false, 'reasonable_adjustment' from m where disability is not null;
drop table person_sensitive;

-- Register and access (SEC-005): the classes, then deny by default, then the policies.
delete from sensitivity_register where table_name = 'person_sensitive';
insert into sensitivity_register values
  ('person_statutory', 'statutory', 'person_id'),
  ('person_statutory_history', 'statutory', 'person_id'),
  ('person_special_category', 'special_category', 'person_id'),
  ('person_special_category_history', 'special_category', 'person_id');
insert into role_class_grant values
  ('employee_self', 'statutory', 'read'),       -- changes to date of birth or legal sex go through HR, with a document
  ('hr_partner', 'statutory', 'write'),
  ('hr_admin', 'statutory', 'write'),
  ('payroll_admin', 'statutory', 'read');

grant select, insert, update on person_statutory, person_special_category to core_app;
grant select on person_statutory_history, person_special_category_history to core_app;
do $$ declare t text; c text; begin
  for t, c in select * from (values ('person_statutory', 'statutory'), ('person_special_category', 'special_category'),
                                    ('person_statutory_history', 'statutory'), ('person_special_category_history', 'special_category')) v loop
    execute format('alter table %I enable row level security', t);
    execute format('alter table %I force row level security', t);
    execute format('create policy %I on %I for select to core_app using (core_can(person_id, %L))', t || '_read', t, c);
  end loop;
  for t, c in select * from (values ('person_statutory', 'statutory'), ('person_special_category', 'special_category')) v loop
    execute format('create policy %I on %I for insert to core_app with check (core_can(person_id, %L, true))', t || '_insert', t, c);
    execute format('create policy %I on %I for update to core_app using (core_can(person_id, %L, true)) with check (core_can(person_id, %L, true))', t || '_update', t, c, c);
  end loop;
end $$;

-- Pin the new functions to this schema, temp last; none is callable on its own.
do $$ declare f text; begin
  foreach f in array array['core_declared_stamp()', 'core_person_statutory_keep()', 'core_person_special_category_keep()',
                           'core_history_append_only()'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
revoke execute on function core_declared_stamp(), core_person_statutory_keep(), core_person_special_category_keep(),
  core_history_append_only() from public;
