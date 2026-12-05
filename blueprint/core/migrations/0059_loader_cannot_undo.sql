-- HR-031, migration 0059: a load login cannot undo HR events.
--
-- 0027's guard (widened by 0058) refuses, in a signed-in session, any event that is or that rescinds or corrects a
-- hire, job change, pay change or one-time payment unless hr_event, hr_correct or hr_rescind is writing it (the
-- hr_staffing_writing marker, never granted). A load login has no session, so it passed: core_loader may insert into
-- event_log, and a row with rescinds_event_id or corrects_event_id pointing at such an event made hr_fix_target and
-- HR-004's fold (hr_events_in_effect) treat the target as undone, although nothing went through hr_rescind or
-- hr_correct. Now the same rule holds for every login that holds core_loader or core_hr_loader: a rescind or
-- correction of those events needs the marker. Loads still write their own events (migration.snapshot and the like),
-- which point at nothing. A superuser running a migration or the seed (whose demo data includes one corrected hire)
-- is not a load login and is not affected.

create or replace function hr_staffing_event_guard() returns trigger language plpgsql security definer as $$
declare
  marked boolean := exists (select 1 from hr_staffing_writing where xact = txid_current());
  types text[] := array['worker.hired%', 'job.changed%', 'pay.changed%', 'pay.one_time_payment%'];
begin
  if marked then
    return new;
  end if;
  if core_in_session()
     and (new.event_type like any (types)
          or exists (select 1 from event_log x where x.id in (new.corrects_event_id, new.rescinds_event_id)
                     and x.event_type like any (types))) then
    raise exception 'event_log: hires and job changes are recorded by hr_event, hr_correct and hr_rescind only (pay changes and one-time payments by hr_event)'
      using errcode = 'insufficient_privilege';
  end if;
  -- HR-031: a load login (no session) never rescinds or corrects these events.
  if (new.corrects_event_id is not null or new.rescinds_event_id is not null)
     and (pg_has_role(session_user, 'core_loader', 'member') or pg_has_role(session_user, 'core_hr_loader', 'member'))
     and not coalesce((select r.rolsuper from pg_roles r where r.rolname = session_user), false)
     and exists (select 1 from event_log x where x.id in (new.corrects_event_id, new.rescinds_event_id)
                 and x.event_type like any (types)) then
    raise exception 'event_log: a load cannot rescind or correct a hire, job change or pay event; use hr_rescind or hr_correct'
      using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
do $$ begin
  execute format('alter function hr_staffing_event_guard() set search_path = %I, pg_temp', current_schema());
  execute 'revoke execute on function hr_staffing_event_guard() from public';
end $$;
