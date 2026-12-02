-- SEC-038 shared core, migration 0029: separation of duties cannot be sidestepped by holding toxic roles on
-- different days.
--
-- * SEC-009 compared only the days on which both duties of a toxic pair are held. A security admin could schedule the
--   admin role, then a finance role, then admin again, and the check never saw both at once. Each toxic pair now has a
--   cooling-off window (sod_rule.cooling_off_days, 30 days for the delivered pairs): holding one duty within that many
--   days of the other counts as holding both, and needs a logged override like any other conflict. Each duty's dates
--   are merged across role rows first, and days a logged override covers are set aside on both sides, so cover for a
--   colleague on leave (one role held throughout, the other for a few days, under an override for those days) needs
--   nothing more, while one day of override cannot waive a window around it (sod_conflict_days). Agent grants get the
--   same window.
-- * Nobody changes the role assignments of a position they are in, now, from today on or on any day of the change, on
--   any employment (a pre-hire one too). This is refused for an app session (a signed-in person, directly or through
--   an agent); another security admin makes the change. Nobody grants duties to an agent they own. From the app, role
--   history is kept: a row that started before today can only be ended from today, and new rows start today or later.
--   Loads and the owner are not affected. Moving a person into a position is not an app write since 0026 (hr_event, with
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

-- A set of dates (a multirange) widened by d days at each finite end of each of its ranges.
create function sod_widen_m(m datemultirange, d int) returns datemultirange language sql immutable as $$
  select coalesce((select range_agg(sod_widen(r, d)) from unnest(m) r), '{}'::datemultirange)
$$;

-- The dates on which a toxic pair conflicts, given the dates each duty is held (x, y), the dates logged overrides for
-- that rule cover (ov) and the cooling-off window c. Days an override covers while both duties are held are taken
-- out of both sides first; a day of one duty conflicts when the other duty is held, uncovered, within c days of it;
-- days an override covers are then not conflicts. So one day of override
-- does not waive a window around it (both sides keep their uncovered days), cover during leave needs an override
-- only for the cover (the short role's days are all covered, so the long role has nothing left to conflict with),
-- and periods split over several rows count as one.
create function sod_conflict_days(x datemultirange, y datemultirange, ov datemultirange, c int)
returns datemultirange language sql immutable as $$
  -- Only override days on which both duties are held are set aside before the window; an override over one duty's
  -- days alone does not waive the window for the other. What the overrides cover is then taken off the result.
  with o as (select ov * x * y as both_covered)
  select (((x - o.both_covered) * sod_widen_m(y - o.both_covered, c))
          + ((y - o.both_covered) * sod_widen_m(x - o.both_covered, c))) - ov
    from o
$$;

-- Active toxic pairs a person holds at some time in p_during, with an optional extra role on their positions (for
-- explain_access, which asks before the row exists). Each duty's dates are merged across rows first.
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
  duty as (
    select duty_code, range_agg(during) as m from held where not isempty(during) group by duty_code),
  pairs as (
    select r.code, r.duty_a, r.duty_b, r.cooling_off_days,
           sod_conflict_days(x.m, y.m,
                             coalesce((select range_agg(o.valid_during) from sod_override o
                                        where o.rule_code = r.code and o.person_id = p_person), '{}'::datemultirange),
                             r.cooling_off_days) as w
      from sod_rule r
      join duty x on x.duty_code = r.duty_a
      join duty y on y.duty_code = r.duty_b
     where r.active and r.kind = 'toxic_pair')
  -- A change affects the conflicts within the window of its dates, not only on them (a role from next week makes the
  -- days of the other duty this week a conflict too). Days before today are history: they were checked when they
  -- were written, so only conflict days from today on count.
  select p.code, p.duty_a, p.duty_b, range_merge(p.w * datemultirange(sod_widen(p_during, p.cooling_off_days) * daterange(current_date, null))),
         p.cooling_off_days
    from pairs p
   where p.w && (sod_widen(p_during, p.cooling_off_days) * daterange(current_date, null))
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

-- Whether a person is in a position at any time in p_during or from today on, on any employment, whatever its status
-- (a pre-hire employment for next month counts).
create function sod_person_in_position(p_person uuid, p_position uuid, p_during daterange) returns boolean
language sql stable security definer as $$
  select exists (select 1 from employment e
                   join assignment a on a.employment_id = e.id and upper_inf(a.recorded_during)
                  where e.person_id = p_person and a.position_id = p_position
                    and (a.valid_during && p_during or a.valid_during && daterange(current_date, null)))
$$;

-- Role assignments from the app: nobody changes the roles of a position they are in (SEC-038), and the past is not
-- rewritten. A row that started before today cannot be deleted, moved or backdated further; its end can be set to
-- today or later. A new row cannot start before today. History is what the cooling-off window reads, so erasing a
-- past role must not clear the way for a toxic one. (Moving a person into a position is not an app write since 0026:
-- it goes through hr_event, approved by someone other than the requester, and the SEC-009 assignment check.)
create function sod_refuse_own_position() returns trigger language plpgsql security definer as $$
declare me uuid; r record;
begin
  if core_writer_kind() <> 'app' then
    return coalesce(new, old);
  end if;
  me := core_person_id();
  if me is not null then
    for r in select * from (select old.position_id as position_id, old.valid_during as during where tg_op <> 'INSERT'
                            union all
                            select new.position_id, new.valid_during where tg_op <> 'DELETE') s loop
      if sod_person_in_position(me, r.position_id, r.during) then
        raise exception 'segregation of duties: person % is in position % and cannot change its role assignments; another admin makes the change (SEC-038)',
          me, r.position_id using errcode = 'insufficient_privilege';
      end if;
    end loop;
  end if;
  if tg_op = 'INSERT' and (lower_inf(new.valid_during) or lower(new.valid_during) < current_date) then
    raise exception 'segregation of duties: a role assignment starts today or later; a backdated one is a logged load (SEC-038)'
      using errcode = 'check_violation';
  end if;
  if tg_op = 'UPDATE' and (lower_inf(new.valid_during) or lower(new.valid_during) < current_date)
     and lower(new.valid_during) is distinct from lower(old.valid_during) then
    raise exception 'segregation of duties: a role assignment cannot be moved to start before today (SEC-038)'
      using errcode = 'check_violation';
  end if;
  if tg_op <> 'INSERT' and (lower_inf(old.valid_during) or lower(old.valid_during) < current_date) then
    if tg_op = 'DELETE' or new.position_id is distinct from old.position_id or new.role_code is distinct from old.role_code
       or new.scope is distinct from old.scope or lower(new.valid_during) is distinct from lower(old.valid_during)
       or lower_inf(new.valid_during) <> lower_inf(old.valid_during)
       or (not upper_inf(new.valid_during) and upper(new.valid_during) < current_date)
       or (not upper_inf(old.valid_during) and upper(old.valid_during) < current_date) then
      raise exception 'segregation of duties: role assignment % started before today; it keeps its past and can only be ended from today (SEC-038)',
        old.id using errcode = 'check_violation';
    end if;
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
language plpgsql volatile security definer as $$
declare me uuid := core_person_id(); holder uuid; v record;
begin
  if p_position is null or p_role is null or p_during is null or isempty(p_during) then
    raise exception 'explain_access: give a position, a role and a non-empty date range' using errcode = 'invalid_parameter_value';
  end if;
  if not (core_has_role('security_admin') or core_writer_kind() = 'owner') then
    return jsonb_build_object('position', p_position, 'role', p_role, 'allowed', false, 'reason', 'not security_admin');
  end if;
  if core_writer_kind() = 'app' and (lower_inf(p_during) or lower(p_during) < current_date) then
    return jsonb_build_object('position', p_position, 'role', p_role, 'allowed', false, 'reason', 'starts before today',
                              'detail', 'a role assignment starts today or later; a backdated one is a logged load');
  end if;
  if me is not null and sod_person_in_position(me, p_position, p_during) then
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

-- Agent grants (SEC-009) get the same cooling-off window, and nobody grants duties to an agent they own.
create or replace function sod_check_agent_duty() returns trigger language plpgsql security definer as $$
declare r record; w datemultirange;
begin
  perform pg_advisory_xact_lock(hashtext('sod:agent:' || new.agent));
  if core_writer_kind() = 'app' and new.owner_person_id = core_person_id() then
    raise exception 'segregation of duties: person % owns agent % and cannot grant it duties; another admin does (SEC-038)',
      new.owner_person_id, new.agent using errcode = 'insufficient_privilege';
  end if;
  if exists (select 1 from sod_override o where o.agent = new.agent and o.approved_by_person_id = new.owner_person_id
                                           and o.valid_during && new.valid_during) then
    raise exception 'segregation of duties: person % approved an override for agent % and cannot own its grant',
      new.owner_person_id, new.agent using errcode = 'check_violation';
  end if;
  for r in select * from sod_rule where active and kind = 'toxic_pair' loop
    w := sod_conflict_days(
           coalesce((select range_agg(g.valid_during) from sod_agent_duty g where g.agent = new.agent and g.duty_code = r.duty_a), '{}'::datemultirange),
           coalesce((select range_agg(g.valid_during) from sod_agent_duty g where g.agent = new.agent and g.duty_code = r.duty_b), '{}'::datemultirange),
           coalesce((select range_agg(o.valid_during) from sod_override o where o.agent = new.agent and o.rule_code = r.code), '{}'::datemultirange),
           r.cooling_off_days);
    if w && sod_widen(new.valid_during, r.cooling_off_days)
       or (tg_op = 'UPDATE' and w && sod_widen(old.valid_during, r.cooling_off_days)) then
      raise exception 'segregation of duties: agent % would hold both % and % (rule %, within % days counts as both); it needs a logged override',
        new.agent, r.duty_a, r.duty_b, r.code, r.cooling_off_days using errcode = 'check_violation';
    end if;
  end loop;
  return null;
end $$;
-- Every change to role assignments is in sod_audit, with the signed-in person and agent (SEC-038), so a role given
-- and taken away again on the same day still leaves a trace for the next review.
create trigger role_assignment_audit after insert or update or delete on role_assignment
  for each row execute function sod_audit_write();

-- Removing or shortening a person's override rechecks the dates its cooling-off window reaches from today, not only
-- its own dates: a past override can still be what allows a role held now.
create or replace function sod_override_release() returns trigger language plpgsql security definer as $$
declare c int; r record;
begin
  select coalesce(max(cooling_off_days), 0) into c from sod_rule where code = old.rule_code;
  if old.person_id is not null then
    perform sod_assert_person(old.person_id, sod_widen(old.valid_during, c) * daterange(current_date, null),
                              'removing or shortening override ' || old.id);
  else
    perform pg_advisory_xact_lock(hashtext('sod:agent:' || old.agent));
    for r in select * from sod_rule where active and code = old.rule_code loop
      if sod_conflict_days(
           coalesce((select range_agg(g.valid_during) from sod_agent_duty g where g.agent = old.agent and g.duty_code = r.duty_a), '{}'::datemultirange),
           coalesce((select range_agg(g.valid_during) from sod_agent_duty g where g.agent = old.agent and g.duty_code = r.duty_b), '{}'::datemultirange),
           coalesce((select range_agg(o.valid_during) from sod_override o where o.agent = old.agent and o.rule_code = r.code), '{}'::datemultirange),
           r.cooling_off_days) && (sod_widen(old.valid_during, c) * daterange(current_date, null)) then
        raise exception 'segregation of duties: agent % still holds the duties override % covers; end the grant first', old.agent, old.id
          using errcode = 'check_violation';
      end if;
    end loop;
  end if;
  return null;
end $$;

-- Removing a role row or moving its dates away can leave the other duty inside the window of the days an
-- override no longer pairs with; check the old dates too, and on delete (SEC-038 review round 3).
create or replace function sod_check_role_assignment() returns trigger language plpgsql security definer as $$
declare holder uuid; r record; v record;
begin
  -- Both positions' locks first, in a fixed order, so two opposite moves cannot deadlock.
  for r in select distinct pos from (select new.position_id as pos where tg_op <> 'DELETE'
                                     union all select old.position_id where tg_op <> 'INSERT') s order by 1 loop
    perform pg_advisory_xact_lock(hashtext('sod:position:' || r.pos));
  end loop;
  for r in select new.position_id as pos, new.valid_during as during, new.role_code as code where tg_op <> 'DELETE'
           union all select old.position_id, old.valid_during, old.role_code where tg_op <> 'INSERT' loop
    for holder in select sod_position_holders(r.pos, r.during) order by 1 loop
      if tg_op = 'DELETE' then
        -- A removal is refused only for conflict days it adds, so a person with an older conflict can still lose a role.
        perform pg_advisory_xact_lock(hashtext('sod:person:' || holder));
        for v in select * from sod_person_violations_with(holder, r.during, null, null, null) loop
          if not exists (select 1 from sod_person_violations_with(holder, r.during, old.position_id, old.role_code, old.valid_during) b
                          where b.rule_code = v.rule_code and b.overlap @> v.overlap) then
            raise exception 'segregation of duties: removing role % would leave person % with % and % from % (rule %, held within % days of each other counts as both); it needs a logged override that covers those dates',
              r.code, holder, v.duty_a, v.duty_b, v.overlap, v.rule_code, v.cooling_off_days using errcode = 'check_violation';
          end if;
        end loop;
      else
        perform sod_assert_person(holder, r.during, 'role ' || r.code);
      end if;
    end loop;
  end loop;
  return null;
end $$;
drop trigger role_assignment_sod on role_assignment;
create trigger role_assignment_sod after insert or update or delete on role_assignment
  for each row execute function sod_check_role_assignment();

do $$ declare f text; begin
  foreach f in array array['sod_person_violations_with(uuid, daterange, uuid, text, daterange)',
                           'sod_person_violations(uuid, daterange)', 'sod_assert_person(uuid, daterange, text)',
                           'sod_refuse_own_position()', 'sod_refuse_weakening()', 'sod_check_agent_duty()',
                           'sod_person_in_position(uuid, uuid, daterange)', 'sod_override_release()', 'sod_check_role_assignment()',
                           'explain_access(uuid, text, daterange)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
revoke execute on function sod_person_violations_with(uuid, daterange, uuid, text, daterange),
  sod_person_in_position(uuid, uuid, daterange),
  explain_access(uuid, text, daterange) from public;
grant execute on function explain_access(uuid, text, daterange) to core_app;
