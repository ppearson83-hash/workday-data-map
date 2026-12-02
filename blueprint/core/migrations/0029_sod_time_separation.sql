-- SEC-038 shared core, migration 0029: separation of duties cannot be sidestepped by holding toxic roles on
-- different days.
--
-- * SEC-009 compared only the days on which both duties of a toxic pair are held. A security admin could schedule the
--   admin role, then a finance role, then admin again, and the check never saw both at once. Each toxic pair now has a
--   cooling-off window (sod_rule.cooling_off_days, 30 days for the delivered pairs): holding one duty within that many
--   days of the other counts as holding both, and needs a logged override like any other conflict. When the two
--   periods overlap, the conflict is the overlap, as before, so cover for a colleague on leave (one role held
--   throughout, the other for a few days) still needs an override only for those days. When they do not overlap but
--   sit within the window of each other, the conflict runs from the start of the later period's cooling-off to the
--   end of the earlier one's, inside the two periods.
-- * Nobody changes the role assignments of a position they hold, now or on any day of the change. This is refused for
--   an app session (a signed-in person, directly or through an agent); another security admin makes the change. Loads
--   and the owner are not affected. Moving a person into a position is not an app write since 0026 (hr_event, with
--   someone else's approval), and the SEC-009 assignment check still applies to it.
-- * explain_access(position, role, during) says, for a security admin, whether a role could be given to a position
--   for those dates and why not: not a security admin, the writer's own position, or the toxic pair, the dates and
--   the cooling-off window that would be breached for a named holder.
-- * Lowering a cooling-off window from the app weakens the rule, so it is refused there like switching a rule off;
--   raising it is allowed.

alter table sod_rule add column cooling_off_days int not null default 30 check (cooling_off_days between 0 and 366);
comment on column sod_rule.cooling_off_days is 'SEC-038: holding one duty of a toxic pair within this many days of the other counts as holding both.';
update sod_rule set cooling_off_days = 30 where kind = 'toxic_pair';
update sod_rule set cooling_off_days = 0 where kind <> 'toxic_pair';

-- A date range widened by d days at each finite end.
create function sod_widen(r daterange, d int) returns daterange language sql immutable as $$
  select case when d = 0 or isempty(r) then r
              else daterange(case when lower_inf(r) then null else lower(r) - d end,
                             case when upper_inf(r) then null else upper(r) + d end) end
$$;

-- The days on which two periods of duties conflict under a cooling-off window of c days: the overlap when they
-- overlap, otherwise (when they are within c days of each other) the stretch of both periods inside each other's
-- window. Empty when they are further apart.
create function sod_conflict_window(x daterange, y daterange, c int) returns daterange language sql immutable as $$
  select case when isempty(x) or isempty(y) then 'empty'::daterange
              when x && y then x * y
              when not (sod_widen(x, c) && y) then 'empty'::daterange
              else range_merge(sod_widen(x, c) * y, x * sod_widen(y, c)) end
$$;

-- Active toxic pairs a person holds at some time in p_during, with an optional extra role on their positions (for
-- explain_access, which asks before the row exists). Same rules as sod_person_violations.
create function sod_person_violations_with(p_person uuid, p_during daterange, p_extra_position uuid, p_extra_role text,
                                           p_extra_during daterange)
returns table (rule_code text, duty_a text, duty_b text, overlap daterange, cooling_off_days int)
language sql volatile security definer as $$
  with roles as (
    select ra.position_id, ra.role_code, ra.valid_during from role_assignment ra
    union all
    select p_extra_position, p_extra_role, p_extra_during where p_extra_role is not null),
  held as (
    select d.duty_code, ra.valid_during * a.valid_during as during
      from employment e
      join assignment a on a.employment_id = e.id and upper_inf(a.recorded_during)
      join roles ra on ra.position_id = a.position_id and ra.valid_during && a.valid_during
      join sod_role_duty d on d.role_code = ra.role_code
     where e.person_id = p_person and e.status in ('active', 'on_leave')
    union all
    select d.duty_code, daterange(null, null) from role_definition r join sod_role_duty d on d.role_code = r.code
     where r.implicit_scope is not null),
  pairs as (
    select r.code, r.duty_a, r.duty_b, r.cooling_off_days,
           sod_conflict_window(x.during, y.during, r.cooling_off_days) as w
      from sod_rule r
      join held x on x.duty_code = r.duty_a
      join held y on y.duty_code = r.duty_b and y.during && sod_widen(x.during, r.cooling_off_days)
     where r.active and r.kind = 'toxic_pair')
  select distinct p.code, p.duty_a, p.duty_b, p.w * p_during, p.cooling_off_days
    from pairs p
   where not isempty(p.w) and p.w && p_during
     and not exists (select 1 from sod_override o where o.rule_code = p.code and o.person_id = p_person
                                                    and o.valid_during @> (p.w * p_during))
$$;

-- The SEC-009 function keeps its signature (sod_assert_person and the override release call it) and now applies the
-- cooling-off window.
create or replace function sod_person_violations(p_person uuid, p_during daterange)
returns table (rule_code text, duty_a text, duty_b text, overlap daterange)
language sql volatile security definer as $$
  select v.rule_code, v.duty_a, v.duty_b, v.overlap from sod_person_violations_with(p_person, p_during, null, null, null) v
$$;

create or replace function sod_assert_person(p_person uuid, p_during daterange, p_what text) returns void
language plpgsql volatile security definer as $$
declare v record;
begin
  perform pg_advisory_xact_lock(hashtext('sod:person:' || p_person));
  select * into v from sod_person_violations_with(p_person, p_during, null, null, null) limit 1;
  if found then
    raise exception 'segregation of duties: % would give person % both % and % from % (rule %, held within % days of each other counts as both); it needs a logged override that covers those dates',
      p_what, p_person, v.duty_a, v.duty_b, v.overlap, v.rule_code, v.cooling_off_days using errcode = 'check_violation';
  end if;
end $$;

-- Nobody changes the roles of a position they hold. (Moving a person into a position is not an app write since 0026:
-- it goes through hr_event, approved by someone other than the requester, and the SEC-009 assignment check.)
create function sod_refuse_own_position() returns trigger language plpgsql security definer as $$
declare me uuid; r record;
begin
  if core_writer_kind() <> 'app' then
    return coalesce(new, old);
  end if;
  me := core_person_id();
  if me is null then
    return coalesce(new, old);
  end if;
  if tg_table_name = 'role_assignment' then
    for r in select * from (select old.position_id as position_id, old.valid_during as during where tg_op <> 'INSERT'
                            union all
                            select new.position_id, new.valid_during where tg_op <> 'DELETE') s loop
      if exists (select 1 from sod_position_holders(r.position_id, r.during) h where h = me)
         or exists (select 1 from sod_position_holders(r.position_id, daterange(current_date, null)) h where h = me) then
        raise exception 'segregation of duties: person % holds position % and cannot change its role assignments; another admin makes the change (SEC-038)',
          me, r.position_id using errcode = 'insufficient_privilege';
      end if;
    end loop;
    return coalesce(new, old);
  end if;
  return coalesce(new, old);
end $$;
create trigger role_assignment_not_own before insert or update or delete on role_assignment
  for each row execute function sod_refuse_own_position();

-- Lowering a cooling-off window from the app weakens the rule.
create or replace function sod_refuse_weakening() returns trigger language plpgsql security definer as $$
begin
  if core_writer_kind() <> 'app' then
    return coalesce(new, old);
  end if;
  if tg_op = 'DELETE' or tg_table_name <> 'sod_rule' then
    raise exception 'segregation of duties: % on % would weaken the rules; that is a reviewed migration, not an app change',
      lower(tg_op), tg_table_name using errcode = 'insufficient_privilege';
  end if;
  -- sod_rule update: switching on, rewording and a longer cooling-off are fine; anything else weakens or swaps the rule.
  if (old.active and not new.active) or new.duty_a is distinct from old.duty_a or new.duty_b is distinct from old.duty_b
     or new.kind is distinct from old.kind or new.code is distinct from old.code
     or new.cooling_off_days < old.cooling_off_days then
    raise exception 'segregation of duties: update on sod_rule would weaken the rules; that is a reviewed migration, not an app change'
      using errcode = 'insufficient_privilege';
  end if;
  return coalesce(new, old);
end $$;

-- explain_access for a role grant: could this role be given to this position for these dates, and if not, why.
-- Details only for a security admin session (or the owner); anyone else learns only that they cannot.
create function explain_access(p_position uuid, p_role text, p_during daterange) returns jsonb
language plpgsql stable security definer as $$
declare me uuid := core_person_id(); holder uuid; v record;
begin
  if not (core_has_role('security_admin') or core_writer_kind() = 'owner') then
    return jsonb_build_object('position', p_position, 'role', p_role, 'allowed', false, 'reason', 'not security_admin');
  end if;
  if me is not null and (exists (select 1 from sod_position_holders(p_position, p_during) h where h = me)
                         or exists (select 1 from sod_position_holders(p_position, daterange(current_date, null)) h where h = me)) then
    return jsonb_build_object('position', p_position, 'role', p_role, 'allowed', false, 'reason', 'own position',
                              'detail', 'you hold this position; another admin changes its role assignments (SEC-038)');
  end if;
  for holder in select sod_position_holders(p_position, p_during) order by 1 loop
    select * into v from sod_person_violations_with(holder, p_during, p_position, p_role, p_during) limit 1;
    if found then
      return jsonb_build_object('position', p_position, 'role', p_role, 'allowed', false, 'reason', 'toxic pair',
                                'person_id', holder, 'rule', v.rule_code, 'duty_a', v.duty_a, 'duty_b', v.duty_b,
                                'dates', v.overlap::text, 'cooling_off_days', v.cooling_off_days,
                                'detail', 'needs a logged override that covers those dates');
    end if;
  end loop;
  return jsonb_build_object('position', p_position, 'role', p_role, 'allowed', true);
end $$;

do $$ declare f text; begin
  foreach f in array array['sod_person_violations_with(uuid, daterange, uuid, text, daterange)',
                           'sod_person_violations(uuid, daterange)', 'sod_assert_person(uuid, daterange, text)',
                           'sod_refuse_own_position()', 'sod_refuse_weakening()',
                           'explain_access(uuid, text, daterange)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
revoke execute on function sod_person_violations_with(uuid, daterange, uuid, text, daterange),
  explain_access(uuid, text, daterange) from public;
grant execute on function explain_access(uuid, text, daterange) to core_app;
