-- HR-027, migration 0015: the fields the integration engine needs from the core (INT-018 blueprint target).
--
-- 1. Preferred given and family name on person. Both are optional: when a person has not set one, every reader uses
--    the legal name part instead (legal_name->>'given', legal_name->>'family'), through person_given_name() and
--    person_family_name(). preferred_name stays the one display string.
-- 2. person_contact.home_address has a fixed key set. Any other key is refused by a check, so integrations and
--    reports never guess where a postcode lives:
--      line1, line2, line3, line4   street lines, most specific first
--      city                         town or city
--      region                       county, state or province
--      postcode                     postal code as written locally
--      country                      ISO 3166-1 alpha-2, upper case
--    Every value is a string. line1, city and country are expected on a complete address; the check does not demand
--    them, because a partly known address is still better kept than refused.

alter table person add column preferred_given_name text;
alter table person add column preferred_family_name text;
comment on column person.preferred_given_name is 'Given name the person uses. Null: use legal_name->>''given'' (person_given_name()).';
comment on column person.preferred_family_name is 'Family name the person uses. Null: use legal_name->>''family'' (person_family_name()).';

create function person_given_name(p person) returns text language sql stable
  as $$ select coalesce(nullif(btrim(p.preferred_given_name), ''), p.legal_name->>'given') $$;
create function person_family_name(p person) returns text language sql stable
  as $$ select coalesce(nullif(btrim(p.preferred_family_name), ''), p.legal_name->>'family') $$;

create function home_address_keys() returns text[] language sql immutable
  as $$ select array['line1','line2','line3','line4','city','region','postcode','country'] $$;

-- The key list is written out again here rather than calling home_address_keys(): pg_dump restores with an empty
-- search_path, and a check that calls an unqualified function would fail and drop every person_contact row.
create function home_address_ok(a jsonb) returns boolean language sql immutable as $$
  select a is null or (
    jsonb_typeof(a) = 'object'
    and not exists (select 1 from jsonb_object_keys(a) k where k <> all (array['line1','line2','line3','line4','city','region','postcode','country']))
    and not exists (select 1 from jsonb_each(a) e where jsonb_typeof(e.value) <> 'string')
    and (a->>'country' is null or a->>'country' ~ '^[A-Z]{2}$'))
$$;

alter table person_contact add constraint home_address_fixed_keys check (home_address_ok(home_address));
comment on column person_contact.home_address is
  'Home address with fixed keys line1-line4, city, region, postcode, country (ISO alpha-2). Other keys are refused (HR-027).';
