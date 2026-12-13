-- HR-013 slice 2, migration 0077: a candidate who is already on file is matched to that person, and a candidate's
-- application is covered by erasure and retention (SEC-011).
--
-- Matching
-- * application_receive looks for people already on file with the candidate's email (as a work email or a personal
--   email) or government id. A match is shown only to someone who may read what it rests on: the directory for a
--   work email, the contact class for a personal email, the gov_id class for a government id (which also keeps it
--   from an agent session, SEC-010). Whether the person worked here before is shown only to a reader of their
--   employment. This is HR-019's rule: an answer never varies with data the caller cannot read.
-- * A caller who can read a match is prompted before anything is written: the function returns match_required with
--   the people matched. They call again with p_match {"person_id": ...} to accept (the application goes on the
--   existing person, so a later hire adds an employment to that person, whose earlier employment stays in view) or
--   {"none": true} to say it is someone else (a new person is made and the match is kept as dismissed).
-- * A caller who cannot read a match gets exactly the answer of a candidate with no match: a new person and an
--   application. The match is kept as pending in application_match, which they cannot read. Someone who can read
--   it (HR over the matched person) sees it and decides with application_match_decide: accepting moves the
--   application to the existing person. The person row made for the candidate is then left with no application;
--   it stays hidden from the directory and a privacy officer erases it (it has no employment and no hold).
-- * A pending match does not wait unseen. Storing one opens a review in the HR inbox (process application_match, one
--   per application and person matched, about the person on file, for an HR partner who reaches them): approved
--   means the same person, denied means someone else, and the decision is the one application_match_decide makes.
--   The process has no initiator, so the recruiter who entered the application cannot read it. Until every pending
--   match of an application is decided its hire is not submitted: application_hire refuses with a sentence that
--   says HR has a check to finish and names nobody. The dry run is unchanged, so a recruiter who moves the
--   application to ready for hire sees what they would with no match.
--   The hold is on the person, not only on application_hire: an HR partner may start any hire with hr_event, and in
--   review one submitted the application's own input there while the match was pending and opened a hire of the
--   record made for the candidate. So hr_event_rules, which every hire submit passes through (hr_event and
--   application_hire), refuses the submit of a hire whose person is the provisional person of a pending match, with
--   the same sentence; and a match is not accepted while a hire of that provisional person is open, whoever opened it
--   and however, because accepting would leave a hire in flight for a record the application has just left.
-- * A rehire's dates are checked by HR-019 against the earlier employment, and a recruiter who may not read that
--   employment is told who can; so application_hire is open to anyone who may start a hire into the position's org
--   (an HR partner), still only for an application that is ready for hire and only with its offer.
--
-- Erasure and retention
-- * A candidate is a person, so they are erased as one (core_erase, kind person). 0067 finds the events about their
--   applications from the foreign key to person. This migration adds what it could not know: an open application
--   and a pending match are holds; a rejected or withdrawn application is kept core_retention_candidate_months (6,
--   security/privacy/retention.csv, candidate row) from the day it closed; and the application rows, their offers
--   (application_offer) and the match rows are deleted by the erasure. core_erase_scope and core_erase are wrapped, not copied:
--   every hold, count and step of 0067 runs as it was.

create table application_match (
  id uuid primary key default gen_random_uuid(),
  application_id uuid not null references application,
  matched_person_id uuid not null references person,
  provisional_person_id uuid not null references person,
  basis text not null check (basis in ('work_email', 'personal_email', 'government_id')),
  status text not null default 'pending' check (status in ('pending', 'accepted', 'dismissed')),
  decided_by uuid references person,
  decided_at timestamptz,
  created_at timestamptz not null default now(),
  review_instance_id uuid references bp_instance,
  unique (application_id, matched_person_id, basis),
  check (matched_person_id <> provisional_person_id),
  check ((status = 'pending') = (decided_at is null) and (status = 'pending') = (decided_by is null)));
create index application_match_matched on application_match (matched_person_id);
create index application_match_provisional on application_match (provisional_person_id);
comment on table application_match is 'HR-013 (owner: HR): a person already on file who shares an email or government id with a new candidate, one row per thing matched. Read only by someone who may read what the match rests on; decided by application_match_decide.';
comment on column application_match.id is 'Match id.';
comment on column application_match.application_id is 'The application whose candidate matched.';
comment on column application_match.matched_person_id is 'The person already on file.';
comment on column application_match.provisional_person_id is 'The person row made for the candidate when the application was entered.';
comment on column application_match.basis is 'What matched: work_email, personal_email or government_id. Never the value.';
comment on column application_match.status is 'pending, accepted (the application moved to the matched person) or dismissed (a different person).';
comment on column application_match.decided_by is 'Who accepted or dismissed it.';
comment on column application_match.decided_at is 'When it was decided.';
comment on column application_match.created_at is 'When the match was found.';
comment on column application_match.review_instance_id is 'The HR inbox review opened for a match nobody had read when it was found (process application_match). Null for a match the recruiter was shown and answered.';

-- The review of a pending match: one step for an HR partner who reaches the person on file. Its decision is applied
-- by recruit_match_task_decided (a decision hook, below).
insert into bp_definition (bp_type, version, active, input_schema, steps) values
  ('application_match', 1, true,
   '{"type":"object","required":["application_id"],"properties":{"application_id":{"type":"string"},"candidate_person_id":{"type":"string"}}}',
   '[{"key":"hr_review","type":"review","role":"hr_partner"}]');

insert into sensitivity_register (table_name, class, person_column) values ('application_match', 'employment', 'matched_person_id');

-- May the signed-in person read a match with this person on this basis? The class the matched value lives in, on a
-- person they see in the directory.
create function recruit_match_readable(p_person uuid, p_basis text) returns boolean
language plpgsql stable security definer as $$
begin
  return core_person_id() is not null
     and core_can_read(p_person, 'internal') and p_person not in (select recruit_hidden_candidates())
     and case p_basis when 'work_email' then true
                      when 'personal_email' then core_can_read(p_person, 'contact')
                      when 'government_id' then core_can_read(p_person, 'gov_id')
                      else false end;
end $$;
comment on function recruit_match_readable(uuid, text) is
  'HR-013: true when the signed-in person may read the class a match rests on (directory, contact or gov_id) for a person they see. Internal: asked about one person it would say whether they are a candidate hidden from the caller, so it is not granted.';

-- The matches the caller may read, as a set, for the read policy: ids of rows they then read, and nothing else.
create function recruit_matches() returns setof uuid language plpgsql stable security definer as $$
begin
  if core_person_id() is null then
    return;
  end if;
  return query select m.id from application_match m where recruit_match_readable(m.matched_person_id, m.basis);
end $$;
comment on function recruit_matches() is
  'HR-013: ids of the application_match rows the signed-in person may read (recruit_match_readable), for the table''s read policy.';

alter table application_match enable row level security;
alter table application_match force row level security;
revoke all on application_match from public;
grant select on application_match to core_app;
create policy application_match_read on application_match for select to core_app
  using (id in (select recruit_matches()));

-- People on file who share the email or the government id. Owner's rights; what the caller may see of it is decided
-- by recruit_match_readable. Not open to core_app.
create function recruit_match_find(p_email text, p_id_type text, p_id_value text)
returns table (person_id uuid, basis text) language sql stable security definer as $$
  select p.id, 'work_email' from person p
   where p_email is not null and lower(p.work_email) = lower(btrim(p_email))
  union
  select c.person_id, 'personal_email' from person_contact c
   where p_email is not null and lower(c.personal_email) = lower(btrim(p_email))
  union
  select i.person_id, 'government_id' from person_identity i
   where p_id_value is not null and upper(i.id_type) = upper(btrim(p_id_type))
     and upper(regexp_replace(i.id_value, '\s', '', 'g')) = upper(regexp_replace(p_id_value, '\s', '', 'g'))
$$;
comment on function recruit_match_find(text, text, text) is
  'HR-013: people on file with this work or personal email or this government id (type and value, spaces and case ignored). Internal to application_receive.';

-- The person rows made for candidates whose application moved to a matched person are candidates too. Still never
-- granted (0072): the directory policy asks recruit_visible_people, which calls this with the owner's rights.
create or replace function recruit_hidden_candidates() returns setof uuid language plpgsql stable security definer as $$
begin
  return query
    select c.person_id from (select a.person_id from application a
                             union select m.provisional_person_id from application_match m) c
    where not exists (select 1 from employment e where e.person_id = c.person_id)
      and c.person_id is distinct from core_person_id()
      and not exists (select 1 from application a where a.person_id = c.person_id
                        and a.requisition_id in (select recruit_requisitions()))
      and not core_can(c.person_id, 'internal', true);
end $$;

-- application_receive (0072's body, every branch kept) with the match step. The old two-argument form is dropped.
drop function application_receive(uuid, jsonb);
create function application_receive(p_requisition uuid, p_candidate jsonb, p_match jsonb default null) returns jsonb
language plpgsql volatile security definer as $$
declare me uuid := recruit_gate('application_receive'); r requisition; c jsonb := coalesce(p_candidate, '{}');
        per uuid; pub text; num int; aid uuid; extra text; made boolean := false;
        m jsonb := coalesce(p_match, '{}'); shown jsonb; take uuid; x record;
begin
  r := recruit_requisition_for('application_receive', p_requisition);
  if r.status <> 'posted' then
    raise exception 'application_receive: % is %; only a posted requisition takes applications', r.public_id, r.status
      using errcode = 'check_violation';
  end if;
  if jsonb_typeof(c) <> 'object' then
    raise exception 'application_receive: the candidate is an object' using errcode = 'invalid_parameter_value';
  end if;
  select string_agg(k, ', ' order by k) into extra from jsonb_object_keys(c) k
  where k not in ('person_id', 'given', 'family', 'email', 'id_type', 'id_value', 'country');
  if extra is not null then
    raise exception 'application_receive: unknown candidate field(s) %. A candidate has a name, an email and optionally a government id; pay history is never recorded.', extra
      using errcode = 'invalid_parameter_value';
  end if;
  if jsonb_typeof(m) <> 'object' or exists (select 1 from jsonb_object_keys(m) k where k not in ('person_id', 'none'))
     or (m ? 'person_id' and m ? 'none') then
    raise exception 'application_receive: the match answer is {"person_id": ...} to accept one or {"none": true} for a different person'
      using errcode = 'invalid_parameter_value';
  end if;
  if c ->> 'person_id' is not null then
    if c - 'person_id' <> '{}'::jsonb then
      raise exception 'application_receive: give person_id alone for someone already on file' using errcode = 'invalid_parameter_value';
    end if;
    select p.id, p.public_id into per, pub from person p
    where p.id::text = c ->> 'person_id' and core_can_read(p.id, 'internal')
      and p.id not in (select recruit_hidden_candidates());
    if per is null then
      raise exception 'application_receive: no person % that you may put forward', c ->> 'person_id' using errcode = 'insufficient_privilege';
    end if;
  else
    if coalesce(btrim(c ->> 'given'), '') = '' or coalesce(btrim(c ->> 'family'), '') = ''
       or coalesce(btrim(c ->> 'email'), '') !~ '^[^@[:space:]]+@[^@[:space:]]+$' then
      raise exception 'application_receive: a new candidate needs given, family and email (or person_id for someone on file)'
        using errcode = 'invalid_parameter_value';
    end if;
    if (c ->> 'id_type' is null) <> (c ->> 'id_value' is null) then
      raise exception 'application_receive: a government id needs both id_type and id_value' using errcode = 'invalid_parameter_value';
    end if;
    -- HR-013 slice 2: the matches this caller may read. Showing a government id match is a read of that class.
    select jsonb_agg(jsonb_build_object(
             'person_id', p.id, 'public_id', p.public_id, 'name', p.preferred_name, 'matched_on', f.bases,
             'former_employee', case when core_can_read(p.id, 'employment')
                                     then exists (select 1 from employment e where e.person_id = p.id and e.status = 'terminated') end,
             'employed_now', case when core_can_read(p.id, 'employment')
                                  then exists (select 1 from employment e where e.person_id = p.id
                                                 and e.status in ('pre_hire', 'active', 'on_leave')) end)
             order by p.public_id)
      into shown
    from (select f.person_id, array_agg(f.basis order by f.basis) as bases
          from recruit_match_find(c ->> 'email', c ->> 'id_type', c ->> 'id_value') f
          where recruit_match_readable(f.person_id, f.basis)
          group by f.person_id) f
    join person p on p.id = f.person_id
    where not ('government_id' = any (f.bases)) or core_log.core_note_read(p.id, 'gov_id');
    if shown is not null and m = '{}'::jsonb then
      -- Prompt: nothing is written until the caller says whether it is the same person.
      return jsonb_build_object('match_required', true, 'matches', shown,
        'next', 'Call again with p_match {"person_id": "<one of these>"} if it is the same person, or {"none": true} if not.');
    end if;
    if m ->> 'person_id' is not null then
      select (e ->> 'person_id')::uuid, e ->> 'public_id' into take, pub
      from jsonb_array_elements(coalesce(shown, '[]')) e where e ->> 'person_id' = m ->> 'person_id';
      if take is null then
        raise exception 'application_receive: % is not a match you were shown for this candidate', m ->> 'person_id'
          using errcode = 'insufficient_privilege';
      end if;
      per := take;
    else
      perform pg_advisory_xact_lock(hashtext('hr_event:numbers'));
      select coalesce(max(substring(public_id from '^P-(\d+)$')::int), 0) + 1 into num from person;
      pub := 'P-' || lpad(num::text, 6, '0');
      insert into person (public_id, preferred_name, legal_name)
      values (pub, btrim(c ->> 'given') || ' ' || btrim(c ->> 'family'),
              jsonb_build_object('given', btrim(c ->> 'given'), 'family', btrim(c ->> 'family')))
      returning id into per;
      insert into person_contact (person_id, personal_email) values (per, lower(btrim(c ->> 'email')));
      if c ->> 'id_type' is not null then
        insert into person_identity (person_id, id_type, id_value, country)
        values (per, btrim(c ->> 'id_type'), btrim(c ->> 'id_value'), nullif(upper(btrim(c ->> 'country')), ''));
      end if;
      made := true;
    end if;
  end if;
  if exists (select 1 from application a where a.requisition_id = r.id and a.person_id = per) then
    raise exception 'application_receive: % has already applied to %', pub, r.public_id using errcode = 'unique_violation';
  end if;
  insert into application (requisition_id, person_id, created_by) values (r.id, per, me) returning id into aid;
  if made then
    -- Every match, read or not: one the caller was shown and answered "none" is dismissed; the rest wait for
    -- someone who can read them. The caller's answer below is the same either way.
    for x in select f.person_id, f.basis, recruit_match_readable(f.person_id, f.basis) as seen
             from recruit_match_find(c ->> 'email', c ->> 'id_type', c ->> 'id_value') f where f.person_id <> per loop
      insert into application_match (application_id, matched_person_id, provisional_person_id, basis, status, decided_by, decided_at)
      values (aid, x.person_id, per, x.basis, case when x.seen then 'dismissed' else 'pending' end,
              case when x.seen then me end, case when x.seen then now() end);
    end loop;
    -- Somebody is told: each person matched and not yet decided gets a review in the HR inbox.
    perform recruit_match_post_review(aid, pm.matched_person_id)
    from (select distinct mm.matched_person_id from application_match mm
          where mm.application_id = aid and mm.status = 'pending') pm;
  end if;
  perform core_append_event('application.received', 'application', aid, current_date,
                            jsonb_build_object('requisition_id', r.id, 'person_id', per, 'new_person', made));
  return jsonb_build_object('application_id', aid, 'person_id', per, 'public_id', pub, 'new_person', made, 'status', 'applied');
end $$;
comment on function application_receive(uuid, jsonb, jsonb) is
  'HR-013: enters an application to a posted requisition in the recruiter''s scope. The candidate becomes a person row now, or is an existing person. When someone on file shares the email or government id and the caller may read that, nothing is written and the matches are returned for an answer (p_match); a match the caller may not read changes nothing in the answer, waits in application_match and opens a review in the HR inbox. Unknown candidate fields are refused; pay history is never recorded.';

-- Opens the HR inbox review of a pending match of an application with one person on file. The process is about the
-- person on file, so the step goes to an HR partner who reaches them (inbox_access). It has no initiator: the session
-- stamp (0012) would name the recruiter, who could then read the process and learn of a match they may not read.
create function recruit_match_post_review(p_application uuid, p_person uuid) returns uuid
language plpgsql volatile security definer as $$
declare inst uuid; cand uuid; who text;
begin
  select m.review_instance_id, m.provisional_person_id into inst, cand from application_match m
  where m.application_id = p_application and m.matched_person_id = p_person and m.status = 'pending'
  order by m.review_instance_id nulls last limit 1;
  if cand is null or inst is not null then
    return inst;
  end if;
  -- The public id, not the name: the summary then holds nothing an erasure of that person would have to find.
  select p.public_id into who from person p where p.id = p_person;
  insert into bp_instance (bp_type, bp_version, subject_type, subject_id, input, status, effective_date)
  values ('application_match', 1, 'person', p_person,
          jsonb_build_object('application_id', p_application, 'candidate_person_id', cand), 'in_progress', current_date)
  returning id into inst;
  update bp_instance set initiator_person_id = null, via_agent = null where id = inst;
  -- The ids are in the process input, which the inbox returns with the task.
  insert into bp_task (bp_instance_id, step_key, step_type, assignee_role, status, summary, waiting_on, owning_role)
  values (inst, 'hr_review', 'review', 'hr_partner', 'open',
          'A new candidate may be the person already on file as ' || who || '. Approve if it is the same person (the application moves to them); deny if it is someone else.',
          'hr_partner', 'hr_partner');
  update application_match set review_instance_id = inst
  where application_id = p_application and matched_person_id = p_person and status = 'pending';
  return inst;
end $$;
comment on function recruit_match_post_review(uuid, uuid) is
  'HR-013: opens the HR inbox review (process application_match, no initiator) of a pending match between an application''s candidate and a person on file, once. Internal to application_receive.';

-- The decision itself, for application_match_decide and for the inbox review. The caller has checked who decides.
-- p_task is the review being decided in the inbox (left to inbox_decide); every other review the decision settles is
-- closed here.
create function recruit_match_apply(p_application uuid, p_person uuid, p_accept boolean, p_task uuid default null) returns jsonb
language plpgsql volatile security definer as $$
declare me uuid := core_person_id(); a application; q requisition; settled uuid[];
begin
  select x.* into a from application x where x.id = p_application for update;
  if p_accept then
    if a.status in ('hired', 'rejected', 'withdrawn') or exists (select 1 from bp_instance b where b.id = a.hire_instance_id
                                                                    and b.status in ('draft', 'in_progress', 'approved')) then
      raise exception 'application_match_decide: the application is % or its hire has started; a match is accepted before that', a.status
        using errcode = 'check_violation';
    end if;
    -- Nor while any hire of the record made for the candidate is open, whoever started it and for whichever
    -- position: accepting moves the application to the person on file and would leave that hire making a second
    -- record of them. The decider reads the match, so the answer may say what is in the way.
    if exists (select 1 from bp_instance b
               where b.bp_type = 'hire' and b.status in ('draft', 'in_progress', 'approved')
                 and b.input -> 'request' -> 'person' ->> 'person_id' = a.person_id::text) then
      raise exception 'application_match_decide: a hire of the record made for this candidate is open; it is denied or cancelled before the match is accepted, so that the person on file is not hired as a second record'
        using errcode = 'check_violation';
    end if;
    select * into q from requisition where id = a.requisition_id;
    if exists (select 1 from application o where o.requisition_id = a.requisition_id and o.person_id = p_person) then
      raise exception 'application_match_decide: that person has already applied to %', q.public_id using errcode = 'unique_violation';
    end if;
    -- The offer, if one is recorded, follows the application to the person (application_offer's composite key).
    update application set person_id = p_person where id = a.id;
    -- The other people matched are not this candidate.
    with other as (
      update application_match set status = 'dismissed', decided_by = me, decided_at = now()
      where application_id = a.id and status = 'pending' and matched_person_id <> p_person
      returning review_instance_id)
    select array_agg(distinct o.review_instance_id) into settled from other o where o.review_instance_id is not null;
  end if;
  with mine as (
    update application_match set status = case when p_accept then 'accepted' else 'dismissed' end, decided_by = me, decided_at = now()
    where application_id = a.id and matched_person_id = p_person and status = 'pending'
    returning review_instance_id)
  select coalesce(settled, '{}') || coalesce(array_agg(distinct m.review_instance_id), '{}') into settled
  from mine m where m.review_instance_id is not null;
  -- Reviews this settles, other than the one being decided in the inbox right now, are closed: nothing is left to do.
  update bp_task t set status = 'cancelled'
  where t.bp_instance_id = any (coalesce(settled, '{}')) and t.status = 'open' and t.id is distinct from p_task;
  update bp_instance i set status = 'cancelled'
  where i.id = any (coalesce(settled, '{}')) and i.status = 'in_progress'
    and not exists (select 1 from bp_task t where t.bp_instance_id = i.id and t.id = p_task);
  perform core_append_event('application.match_decided', 'application', a.id, current_date,
                            jsonb_build_object('requisition_id', a.requisition_id, 'person_id', p_person,
                                               'provisional_person_id', a.person_id, 'accepted', p_accept));
  return jsonb_build_object('application_id', a.id, 'person_id', case when p_accept then p_person else a.person_id end,
                            'accepted', p_accept);
end $$;
comment on function recruit_match_apply(uuid, uuid, boolean, uuid) is
  'HR-013: applies a decision on a pending match: accepting moves the application (and its offer) to the person on file and dismisses the other matches, and is refused while a hire of the record made for the candidate is open; the inbox reviews it settles are closed. Internal to application_match_decide and the inbox review.';

-- Accept or dismiss a match found when the application was entered. The caller must be able to read it, and be the
-- application's recruiter or someone who may change the matched person's employment record (HR).
create function application_match_decide(p_application uuid, p_person uuid, p_accept boolean) returns jsonb
language plpgsql volatile security definer as $$
declare me uuid := recruit_gate('application_match_decide'); a application; org uuid; n int;
begin
  select x.* into a from application x where x.id = p_application for update;
  select count(*) into n from application_match m
  where m.application_id = p_application and m.matched_person_id = p_person and m.status = 'pending'
    and recruit_match_readable(m.matched_person_id, m.basis);
  select ps.supervisory_org_id into org from requisition r join "position" ps on ps.id = r.position_id where r.id = a.requisition_id;
  -- No such match, one the caller may not read and one they may not decide give the same answer.
  if a.id is null or n = 0 or p_accept is null or not (recruit_covers(org) or core_can(p_person, 'employment', true)) then
    raise exception 'application_match_decide: no pending match of application % with person % that you may decide', p_application, p_person
      using errcode = 'insufficient_privilege';
  end if;
  return recruit_match_apply(p_application, p_person, p_accept);
end $$;
comment on function application_match_decide(uuid, uuid, boolean) is
  'HR-013: accepts or dismisses a pending match between an application''s candidate and a person on file. Accepting moves the application to that person. For someone who may read the match and is the application''s recruiter or HR over the matched person; never an agent. Deciding the review in the HR inbox does the same.';

-- The inbox review decided (bp_decision_hook): approved is the same person, denied is someone else. inbox_decide has
-- checked that the decider holds the step (an HR partner who reaches the person on file, never an agent); they must
-- also be able to read what the match rests on, as application_match_decide asks.
create function recruit_match_task_decided(p_task uuid) returns void language plpgsql volatile security definer as $$
declare t bp_task; i bp_instance; app uuid;
begin
  select * into t from bp_task where id = p_task;
  select * into i from bp_instance where id = t.bp_instance_id;
  app := (i.input ->> 'application_id')::uuid;
  if t.status not in ('approved', 'denied') then
    raise exception 'application_match: approve (the same person) or deny (someone else)' using errcode = 'invalid_parameter_value';
  end if;
  if not exists (select 1 from application_match m
                 where m.application_id = app and m.matched_person_id = i.subject_id and m.status = 'pending') then
    return;                                        -- already decided with application_match_decide
  end if;
  if exists (select 1 from application_match m
             where m.application_id = app and m.matched_person_id = i.subject_id and m.status = 'pending'
               and not recruit_match_readable(m.matched_person_id, m.basis)) then
    raise exception 'application_match: this review is decided by someone who may read what the match rests on (the contact details or government ids of the person on file)'
      using errcode = 'insufficient_privilege';
  end if;
  perform recruit_match_apply(app, i.subject_id, t.status = 'approved', t.id);
end $$;
comment on function recruit_match_task_decided(uuid) is
  'HR-013: applies the decision of an application_match review from the HR inbox: approved accepts the match, denied dismisses it. Refused for a decider who may not read what the match rests on.';

-- application_hire (0072's body, every branch kept): open to whoever may start a hire into the position's org, so an
-- HR partner can make the hire of a rehire whose earlier employment the recruiter may not read. Recruiters are among
-- them (bp_action_policy), within their scope as before.
create or replace function application_hire(p_application uuid, p_dry_run boolean default true, p_reason text default null)
returns jsonb language plpgsql volatile security definer as $$
declare me uuid := core_person_id(); a application; inp jsonb; res jsonb; b bp_instance;
begin
  if me is null then
    raise exception 'application_hire: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  select x.* into a from application x join requisition q on q.id = x.requisition_id join "position" ps on ps.id = q.position_id
  where x.id = p_application
    and (recruit_covers(ps.supervisory_org_id)
         or (x.status = 'ready_for_hire' and hr_can_initiate('hire', array[ps.supervisory_org_id])))
  for update of x;
  if a.id is null then
    raise exception 'application_hire: no application % in your recruiter scope', p_application using errcode = 'insufficient_privilege';
  end if;
  if a.status <> 'ready_for_hire' then
    raise exception 'application_hire: the application is %, not ready for hire', a.status using errcode = 'check_violation';
  end if;
  inp := application_hire_input(a.id)
         || case when nullif(btrim(p_reason), '') is not null then jsonb_build_object('reason', btrim(p_reason)) else '{}'::jsonb end;
  -- The plan and the submission show the offered pay: a read of pay data, logged against the candidate (SEC-008).
  if inp is null or not core_log.core_note_read(a.person_id, 'compensation') then
    raise exception 'application_hire: you may not read the offer of this application' using errcode = 'insufficient_privilege';
  end if;
  -- hr_event_rules, not hr_event: the recruiter check of hr_event is this function's own (the application is ready,
  -- the input is its offer), and hr_event lets a recruiter submit nothing.
  if coalesce(p_dry_run, true) then
    return hr_event_rules('hire', inp, true, null);
  end if;
  select * into b from bp_instance where id = a.hire_instance_id;
  if b.status in ('draft', 'in_progress', 'approved') then
    return jsonb_build_object('dry_run', false, 'replayed', true, 'bp_instance_id', b.id, 'status', b.status);
  end if;
  -- A match waiting for HR holds the hire: hiring the person made for the candidate could make a second record of
  -- someone already on file. The refusal names nobody and says nothing of what matched. hr_event_rules (below)
  -- holds the same hire for a caller who goes to hr_event instead.
  if exists (select 1 from application_match m where m.application_id = a.id and m.status = 'pending') then
    raise exception 'application_hire: HR has a check to finish on this application before its hire is sent for approval; it is in the HR inbox, and the hire can be submitted once it is decided'
      using errcode = 'check_violation';
  end if;
  res := hr_event_rules('hire', inp, false, null);
  update application set hire_instance_id = (res ->> 'bp_instance_id')::uuid where id = a.id;
  perform core_append_event('application.hire_started', 'application', a.id, current_date,
                            jsonb_build_object('requisition_id', a.requisition_id, 'person_id', a.person_id),
                            null, null, null, (res ->> 'bp_instance_id')::uuid);
  return res;
end $$;
comment on function application_hire(uuid, boolean, text) is
  'HR-013: the hire of an application that is ready for hire, through HR-002''s hire: a dry run (the default) or the submit for approval, by its recruiter or anyone who may start a hire into the position''s org. The input is the requisition''s position and the offer''s pay and start date, and showing it is a logged read of the offer (SEC-008); a second submit while one is open returns the first, and a submit waits while a match of the candidate with a person on file is undecided. The only way a recruiter submits a hire.';

-- hr_event_rules (0072's body, every branch kept) with the hold in front. Every submit of a hire passes through here:
-- hr_event, for whoever may start a hire themselves, and application_hire. A hire of the person made for a candidate
-- whose match with someone on file is still pending is not submitted, by anyone, for any position. The dry run is
-- as it was. The sentence is application_hire's: it names nobody and says nothing of what matched.
create or replace function hr_event_rules(p_type text, p_input jsonb, p_dry_run boolean default true, p_idempotency_key text default null)
returns jsonb language plpgsql volatile security definer as $$
declare plan jsonb; ids text;
begin
  if p_type = 'hire' and not coalesce(p_dry_run, true)
     and exists (select 1 from application_match m
                 where m.status = 'pending' and m.provisional_person_id::text = p_input #>> '{person,person_id}') then
    raise exception 'hr_event: HR has a check to finish on this person''s application before a hire is sent for approval; it is in the HR inbox, and the hire can be submitted once it is decided'
      using errcode = 'check_violation';
  end if;
  -- Not for an agent (hr_event_submit refuses it as human_only) and not for a replay of a key already used (it returns
  -- the first submission, whatever the rules say now).
  if not coalesce(p_dry_run, true) and core_person_id() is not null and core_via_agent() is null
     and not exists (select 1 from hr_event_request q where q.initiator_person_id = core_person_id()
                     and q.idempotency_key = p_idempotency_key) then
    plan := hr_event_plan(p_type, p_input, core_person_id(), true);
    ids := (select string_agg(w ->> 'rule_id', ', ') from jsonb_array_elements(plan -> 'warnings') w
            where w ->> 'source' = 'HR-019' and w ->> 'severity' = 'warning');
    if ids is not null and not (plan ->> 'blocked')::boolean and coalesce(btrim(p_input ->> 'reason'), '') = '' then
      raise exception 'hr_event: give a reason (input.reason) to submit past the warnings %', ids
        using errcode = 'check_violation';
    end if;
  end if;
  return hr_event_submit(p_type, p_input, p_dry_run, p_idempotency_key);
end $$;
comment on function hr_event_rules(text, jsonb, boolean, text) is
  'HR-002 with HR-019: the dry run, or the submit that needs a reason when a people-side rule warns (hr_event as it was before 0072). HR-013: the submit of a hire is refused while a match of that person, as the record made for a candidate, with someone on file is undecided. Internal: hr_event and application_hire call it after their own checks.';

-- ---------------------------------------------------------------------------------------------------------------
-- Erasure (SEC-011). 0067's scope and erase run unchanged inside these wrappers.
alter function core_erase_scope(text, uuid) rename to core_erase_scope_base;
comment on function core_erase_scope_base(text, uuid) is
  'SEC-011: 0067''s erasure scope. core_erase_scope (0077) wraps it with a candidate''s applications.';

create function core_erase_scope(p_kind text, p_id uuid, out holds jsonb, out counts jsonb, out people uuid[],
                                 out employments uuid[], out instances uuid[], out events bigint[], out sods bigint[],
                                 out subjects uuid[], out names text[])
language plpgsql stable security definer as $$
begin
  select b.holds, b.counts, b.people, b.employments, b.instances, b.events, b.sods, b.subjects, b.names
    into holds, counts, people, employments, instances, events, sods, subjects, names
  from core_erase_scope_base(p_kind, p_id) b;
  if p_kind <> 'person' then
    return;
  end if;
  if exists (select 1 from application a where a.person_id = p_id and a.status not in ('hired', 'rejected', 'withdrawn')) then
    holds := holds || jsonb_build_object('hold', 'open_application', 'why', 'An application of theirs is still open.');
  end if;
  if exists (select 1 from application a where a.person_id = p_id and a.status in ('rejected', 'withdrawn')
               and a.closed_at > now() - make_interval(months => core_retention_candidate_months())) then
    holds := holds || jsonb_build_object('hold', 'candidate_retention',
      'why', format('A rejected or withdrawn application is kept %s months after it closed (security/privacy/retention.csv).',
                    core_retention_candidate_months()));
  end if;
  if exists (select 1 from application_match m where m.status = 'pending' and p_id in (m.matched_person_id, m.provisional_person_id)) then
    holds := holds || jsonb_build_object('hold', 'open_match', 'why', 'A possible match between them and a candidate is waiting to be decided.');
  end if;
  counts := counts || jsonb_build_object(
    'applications', (select count(*) from application a where a.person_id = p_id),
    'application_matches', (select count(*) from application_match m
                             where p_id in (m.matched_person_id, m.provisional_person_id)
                                or m.application_id in (select a.id from application a where a.person_id = p_id)));
end $$;
comment on function core_erase_scope(text, uuid) is
  'SEC-011: what an erasure of a person or a rejected candidate''s hire process would touch, and the holds that refuse it (0067), with a person''s applications and matches added: an open application or pending match holds, and a closed application is kept for the candidate retention period (HR-013). Internal to core_erase_plan and core_erase.';

alter function core_erase(text, uuid, text, text) rename to core_erase_base;
revoke execute on function core_erase_base(text, uuid, text, text) from core_app;
comment on function core_erase_base(text, uuid, text, text) is
  'SEC-011: 0067''s erasure. Called only by core_erase (0077), which also deletes the person''s applications and matches.';

create function core_erase(p_kind text, p_id uuid, p_reason text, p_token text) returns jsonb
language plpgsql volatile security definer as $$
declare res jsonb;
begin
  res := core_erase_base(p_kind, p_id, p_reason, p_token);
  if p_kind = 'person' then
    -- The applications go whole (status, dates, and the offer in application_offer), with every match that names the person. Their events were
    -- erased by 0067: it finds them from application.person_id.
    delete from application_match m
     where p_id in (m.matched_person_id, m.provisional_person_id)
        or m.application_id in (select a.id from application a where a.person_id = p_id);
    delete from application_offer o where o.person_id = p_id;
    delete from application a where a.person_id = p_id;
  end if;
  return res;
end $$;
comment on function core_erase(text, uuid, text, text) is
  'SEC-011: erases a person, or a rejected candidate''s hire process, after core_erase_plan: a privacy officer, as a person, never an agent, never their own record or one they acted in, with a reason that does not name them and the plan''s token; refused while any hold stands. Writes person.erased or candidate.erased with the counts and the erased log rows, and a row in erasure_register. A person''s applications, their offers and matches are deleted (HR-013).';

do $$ declare f text; begin
  foreach f in array array['recruit_match_readable(uuid, text)', 'recruit_matches()', 'recruit_match_find(text, text, text)',
                           'recruit_hidden_candidates()', 'recruit_match_post_review(uuid, uuid)', 'recruit_match_apply(uuid, uuid, boolean, uuid)',
                           'recruit_match_task_decided(uuid)',
                           'application_receive(uuid, jsonb, jsonb)', 'application_match_decide(uuid, uuid, boolean)',
                           'application_hire(uuid, boolean, text)', 'hr_event_rules(text, jsonb, boolean, text)',
                           'core_erase_scope(text, uuid)',
                           'core_erase(text, uuid, text, text)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
-- recruit_hidden_candidates stays ungranted (0072), and so does recruit_match_readable: the read policy asks
-- recruit_matches, which returns only rows the reader may read.
grant execute on function recruit_matches() to core_app;
grant execute on function application_receive(uuid, jsonb, jsonb), application_match_decide(uuid, uuid, boolean),
  application_hire(uuid, boolean, text), core_erase(text, uuid, text, text) to core_app;

-- The decision hook (0039): the function must exist and be SECURITY DEFINER when the row is written.
insert into bp_decision_hook (bp_type, step_key, handler, purpose) values
  ('application_match', 'hr_review', 'recruit_match_task_decided(uuid)',
   'HR-013: applies the HR review of a match between a candidate and a person on file: approved accepts it, denied dismisses it');
