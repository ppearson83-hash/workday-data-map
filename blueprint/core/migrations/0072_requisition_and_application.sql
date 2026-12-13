-- HR-013, migration 0072: requisitions and applications, with the accepted offer carried into Hire on one person record.
--
-- * requisition is an opening for one position. It cannot be posted without a pay range: requisition_move names the
--   parts that are missing, and a check on the table holds a posted row to it.
-- * application is one person's application to one requisition. The candidate is a person row from the first
--   application: application_receive makes the person (name in person, personal email in person_contact, a government
--   id in person_identity, each in the table of its class) or takes an existing one (an internal applicant), so the
--   hire, the employment and the application all carry that person's id and nothing is copied.
-- * No pay history. Neither table, nor person or its satellites, has a column for what a candidate earns or earned
--   elsewhere, and application_receive refuses any key it does not know (so a salary cannot ride in the input). The
--   offer is what this employer offers. blueprint/core/tests/test_requisition_application.py fails when a column
--   that looks like pay history is added.
-- * The offered pay is pay data. It sits in its own table, application_offer, of class compensation, and every read
--   of it by someone else is logged (SEC-008): the table's read policy has the 0053 shape, and the two functions that
--   show it (the hire dry run of application_move and application_hire) call the logger. A recruiter holds no
--   compensation grant, so core_log.note_read learns one more footing for this class: the offer of an application
--   the caller recruits for, or may start the hire of. The start date and the day of acceptance stay on application.
-- * The offer becomes the hire. application_move(..., 'ready_for_hire') needs an accepted offer and returns the HR-002
--   hire dry run (hr_event, with HR-019's people rules) built from the requisition's position and the offer's pay and
--   start date: nobody types them again. application_hire submits that same input. When the hire is approved and
--   applied the application becomes hired and carries the employment id.
-- * A recruiter (new role, no grant on any worker data) works the requisitions whose position sits in an org their
--   role assignment reaches (org, org_subtree or all, as every scoped role). They read applications of those
--   requisitions only; another recruiter reads none. A recruiter may start a hire (bp_action_policy), but only from
--   an application that is ready for hire, only with its offer unchanged and only through application_hire: hr_event
--   gives such a caller the dry run of exactly that input and refuses any other hire, and every submit. So the
--   one-open-hire check of application_hire cannot be stepped around.
-- * A candidate is not directory data. A person who has an application and has never had an employment is hidden
--   from the directory read every signed-in person has (a restrictive policy on person): the recruiters of their
--   requisitions, HR with write access to the directory and the person themselves still see the row. The policy
--   asks for the people the reader may see (recruit_visible_people), never for the hidden ones: the set of hidden
--   candidates is worked out inside a function core_app cannot call, so nobody can list who has applied.
--   The policy is for core_app. A service account whose grants include person reads candidate rows with the rest
--   (core_service_access is its own policy): give a job person only if it may see candidates.
-- * Every change is made by a function here and writes an event (requisition.* and application.*) that carries ids
--   and statuses, never a name or a pay figure. core_app reads the two tables and writes neither. An agent session
--   reads what its person reads and changes nothing (it may run the hire dry run, as HR-002 allows).
-- Later slice: matching a candidate to an existing person by email or government id, and erasure of a rejected
-- candidate's application (SEC-011).

-- ---------------------------------------------------------------------------------------------------------------
insert into role_definition (code, area, description) values
  ('recruiter', 'hr', 'Recruiter: requisitions and applications for positions in the orgs in scope; no worker data');
insert into bp_action_policy (bp_type, action, role_code) values ('hire', 'initiate', 'recruiter');

-- Why an application closed: codes only, so the event's reason_code stays a code (0067).
insert into event_reason_code (code, source, label) values
  ('not_selected', 'core 0072', 'Application: another candidate was chosen'),
  ('requirements_not_met', 'core 0072', 'Application: the requirements of the job were not met'),
  ('requisition_closed', 'core 0072', 'Application: the requisition closed or was cancelled'),
  ('offer_declined', 'core 0072', 'Application: the candidate declined the offer'),
  ('candidate_withdrew', 'core 0072', 'Application: the candidate withdrew');

create sequence requisition_number;

create table requisition (
  id uuid primary key default gen_random_uuid(),
  public_id text not null unique check (public_id ~ '^REQ-[0-9]{6,}$'),
  position_id uuid not null references "position",
  title text not null check (btrim(title) <> '' and char_length(title) <= 200),
  worker_type text not null default 'employee' check (worker_type in ('employee', 'contingent')),
  status text not null default 'draft' check (status in ('draft', 'posted', 'closed', 'filled', 'cancelled')),
  pay_min numeric(14,2) check (pay_min > 0),
  pay_max numeric(14,2),
  pay_currency char(3) references currency,
  pay_frequency text check (pay_frequency in ('annual','semiannual','quarterly','monthly','semimonthly','biweekly','weekly','daily','hourly')),
  target_start_date date,
  created_by uuid not null references person,
  created_at timestamptz not null default now(),
  posted_at timestamptz,
  check (pay_max is null or pay_min is null or pay_max >= pay_min),
  -- HR-013: a posted requisition has its whole pay range.
  constraint requisition_posted_has_pay_range check (status <> 'posted'
    or (pay_min is not null and pay_max is not null and pay_currency is not null and pay_frequency is not null)));
create unique index requisition_one_open_per_position on requisition (position_id) where status in ('draft', 'posted');
comment on table requisition is 'HR-013: an opening for one position (owner: HR). Cannot be posted without a pay range. Changed only by the requisition_* functions; scoped to recruiters through the position''s supervisory org.';
comment on column requisition.id is 'Requisition id.';
comment on column requisition.public_id is 'Number people quote, such as REQ-000012.';
comment on column requisition.position_id is 'The position to fill. Its supervisory org decides which recruiters reach the requisition.';
comment on column requisition.title is 'What the opening is called when posted.';
comment on column requisition.worker_type is 'employee or contingent: the worker type the hire will carry.';
comment on column requisition.status is 'draft, posted, closed (no longer taking applications), filled (a hire completed) or cancelled.';
comment on column requisition.pay_min is 'Bottom of the pay range offered. Needed to post.';
comment on column requisition.pay_max is 'Top of the pay range offered. Needed to post.';
comment on column requisition.pay_currency is 'Currency of the pay range. Needed to post.';
comment on column requisition.pay_frequency is 'What the range is per: annual, monthly, hourly and so on. Needed to post.';
comment on column requisition.target_start_date is 'When the team would like the person to start.';
comment on column requisition.created_by is 'The recruiter who opened it.';
comment on column requisition.created_at is 'When it was opened.';
comment on column requisition.posted_at is 'When it was last posted.';

create table application (
  id uuid primary key default gen_random_uuid(),
  requisition_id uuid not null references requisition,
  person_id uuid not null references person,
  status text not null default 'applied'
    check (status in ('applied', 'interview', 'offer', 'offer_accepted', 'ready_for_hire', 'hired', 'rejected', 'withdrawn')),
  offer_start_date date,
  offer_accepted_on date,
  closed_reason text check (closed_reason in ('not_selected', 'requirements_not_met', 'requisition_closed', 'offer_declined', 'candidate_withdrew')),
  closed_at timestamptz,
  hire_instance_id uuid references bp_instance,
  employment_id uuid references employment,
  created_by uuid not null references person,
  applied_at timestamptz not null default now(),
  unique (requisition_id, person_id),
  unique (id, person_id),                        -- application_offer follows the application's person
  constraint application_offer_before_later_stages check (
    status not in ('offer', 'offer_accepted', 'ready_for_hire', 'hired') or offer_start_date is not null),
  constraint application_accepted_before_hire check (
    status not in ('offer_accepted', 'ready_for_hire', 'hired') or offer_accepted_on is not null),
  constraint application_closed_has_reason check ((status in ('rejected', 'withdrawn')) = (closed_at is not null)
    and (status in ('rejected', 'withdrawn')) = (closed_reason is not null)),
  constraint application_hired_has_employment check ((status = 'hired') = (employment_id is not null)));
create index application_person on application (person_id);
comment on table application is 'HR-013: an application by one person to one requisition (owner: HR). The candidate is a person row from the first application. Holds where it stands and the dates of the offer; the pay offered is in application_offer, and there is no pay history. Changed only by the application_* functions; read by recruiters whose scope reaches the requisition.';
comment on column application.id is 'Application id.';
comment on column application.requisition_id is 'The requisition applied to.';
comment on column application.person_id is 'The candidate: the same person row the hire and the employment use.';
comment on column application.status is 'applied, interview, offer (made), offer_accepted, ready_for_hire, hired, rejected or withdrawn.';
comment on column application.offer_start_date is 'Start date offered. Becomes the hire date.';
comment on column application.offer_accepted_on is 'The day the candidate accepted the offer.';
comment on column application.closed_reason is 'Why it was rejected or withdrawn: a code, never free text about the candidate.';
comment on column application.closed_at is 'When it was rejected or withdrawn. Retention counts from here.';
comment on column application.hire_instance_id is 'The hire process started from this application (the latest, if an earlier one was denied).';
comment on column application.employment_id is 'The employment the completed hire created.';
comment on column application.created_by is 'The recruiter who entered the application.';
comment on column application.applied_at is 'When the application was entered.';

insert into sensitivity_register (table_name, class, person_column) values ('application', 'employment', 'person_id');

-- The pay offered: pay data, so a table of class compensation whose every read is logged (SEC-008). One row per
-- application, written by application_set_offer. person_id is the application's (the composite key keeps it so when
-- a match moves the application to a person already on file); the read policy logs against it.
create table application_offer (
  application_id uuid primary key,
  person_id uuid not null references person,
  amount numeric(14,2) not null check (amount > 0),
  currency char(3) not null references currency,
  frequency text not null check (frequency in ('annual','semiannual','quarterly','monthly','semimonthly','biweekly','weekly','daily','hourly')),
  recorded_by uuid not null references person,
  recorded_at timestamptz not null default now(),
  foreign key (application_id, person_id) references application (id, person_id) on update cascade);
create index application_offer_person on application_offer (person_id);
comment on table application_offer is 'HR-013: the pay this employer offers on an application (owner: HR). Pay data: class compensation, each read by someone else logged (SEC-008). Never what the candidate earns or earned elsewhere. Written only by application_set_offer; read by the recruiters of the requisition, and carried into the hire by application_hire.';
comment on column application_offer.application_id is 'The application the offer is made on.';
comment on column application_offer.person_id is 'The candidate: always the application''s person. Reads are logged against them.';
comment on column application_offer.amount is 'Pay offered by this employer for this job. Never what the candidate earns or earned elsewhere.';
comment on column application_offer.currency is 'Currency of the offer.';
comment on column application_offer.frequency is 'What the offered pay is per: annual, monthly, hourly and so on.';
comment on column application_offer.recorded_by is 'The recruiter who last recorded the offer.';
comment on column application_offer.recorded_at is 'When the offer was last recorded.';

insert into sensitivity_register (table_name, class, person_column) values ('application_offer', 'compensation', 'person_id');

-- ---------------------------------------------------------------------------------------------------------------
-- Scope. A recruiter reaches an org through a role assignment of the recruiter role (all, org or org_subtree).
create function recruit_covers(p_org uuid) returns boolean language plpgsql stable security definer as $$
begin
  return core_person_id() is not null and p_org is not null and exists (
    select 1 from core_my_roles() r
    where r.role_code = 'recruiter'
      and (r.scope = 'all'
           or (r.scope = 'org' and r.org_unit_id = p_org)
           or (r.scope = 'org_subtree'
               and exists (select 1 from org_closure c where c.ancestor_id = r.org_unit_id and c.descendant_id = p_org))));
end $$;
comment on function recruit_covers(uuid) is
  'HR-013: true when the signed-in person holds the recruiter role with a scope that reaches this supervisory org.';

-- The requisitions in the signed-in recruiter's scope, as a set: read policies ask once per statement (0050).
create function recruit_requisitions() returns setof uuid language plpgsql stable security definer as $$
begin
  if core_person_id() is null or not core_has_role('recruiter') then
    return;
  end if;
  return query
    select r.id from requisition r join "position" ps on ps.id = r.position_id
    where recruit_covers(ps.supervisory_org_id);
end $$;
comment on function recruit_requisitions() is
  'HR-013: ids of the requisitions whose position sits in an org the signed-in recruiter''s scope reaches.';

-- The applications of those requisitions, as a set, for the read policy of application_offer.
create function recruit_applications() returns setof uuid language plpgsql stable security definer as $$
begin
  return query select a.id from application a where a.requisition_id in (select recruit_requisitions());
end $$;
comment on function recruit_applications() is
  'HR-013: ids of the applications to requisitions in the signed-in recruiter''s scope (the rows they read in application).';

-- May the caller read an offer made to this person? The recruiters of the requisition, and whoever may start the
-- hire of an application that is ready for hire (they submit that pay). core_log.note_read asks, below.
create function recruit_offer_reader(p_person uuid) returns boolean language plpgsql stable security definer as $$
begin
  return core_person_id() is not null and exists (
    select 1 from application_offer o join application a on a.id = o.application_id
    join requisition q on q.id = a.requisition_id join "position" ps on ps.id = q.position_id
    where o.person_id = p_person
      and (recruit_covers(ps.supervisory_org_id)
           or (a.status = 'ready_for_hire' and hr_can_initiate('hire', array[ps.supervisory_org_id]))));
end $$;
comment on function recruit_offer_reader(uuid) is
  'HR-013: true when the signed-in person may read an offer made to this person: a recruiter of the requisition, or someone who may start the hire of an application that is ready for hire. Internal to core_log.note_read.';

-- Candidates who are not directory data for this reader: people with an application and no employment, ever, other
-- than the reader themselves, the candidates of requisitions in the reader's recruiter scope, and anyone whose
-- directory entry the reader may change (HR). Never granted: it lists exactly the people the caller may not see.
create function recruit_hidden_candidates() returns setof uuid language plpgsql stable security definer as $$
begin
  return query
    select c.person_id from (select distinct a.person_id from application a) c
    where not exists (select 1 from employment e where e.person_id = c.person_id)
      and c.person_id is distinct from core_person_id()
      and not exists (select 1 from application a where a.person_id = c.person_id
                        and a.requisition_id in (select recruit_requisitions()))
      and not core_can(c.person_id, 'internal', true);
end $$;
comment on function recruit_hidden_candidates() is
  'HR-013: people who are only candidates (an application, never an employment) and whom the signed-in person may not see: not their own row, not a candidate of a requisition in their recruiter scope, not HR who may change the directory. Internal: never granted, because it lists the people hidden from the caller.';

-- What the directory policy asks instead: the people the reader sees. Everyone the directory read (class internal)
-- gives them, less the hidden candidates. The answer holds no id the caller could not select from person anyway, so
-- calling it directly tells nobody who has applied. Once per statement, as 0050's set form.
create function recruit_visible_people() returns setof uuid language plpgsql stable security definer as $$
declare everyone boolean;
begin
  if core_person_id() is null then
    return;                                         -- no signed-in person reads no person row (person_read)
  end if;
  everyone := core_reads_all('internal');
  return query
    select p.id from person p
    where (everyone or p.id in (select core_readable_people('internal')))
      and p.id not in (select recruit_hidden_candidates());
end $$;
comment on function recruit_visible_people() is
  'HR-013: the people the signed-in person reads in the directory once candidates hidden from them are left out: the same ids a select from person gives them. The restrictive policy on person uses it, so core_app never holds the set of hidden candidates.';

alter table requisition enable row level security;
alter table requisition force row level security;
alter table application enable row level security;
alter table application force row level security;
alter table application_offer enable row level security;
alter table application_offer force row level security;
revoke all on requisition, application, application_offer from public;
revoke all on sequence requisition_number from public;
grant select on requisition, application, application_offer to core_app;
-- A posted requisition is an advert: every signed-in person reads it. Drafts and closed ones are the recruiters'.
create policy requisition_read on requisition for select to core_app
  using ((status = 'posted' and (select core_person_id()) is not null) or id in (select recruit_requisitions()));
create policy application_read on application for select to core_app
  using (requisition_id in (select recruit_requisitions()));
-- The offer is pay data: the 0053 shape exactly (one CASE, one WHEN, the logger called once), which the production
-- gate checks (0061). The recruiters of the requisition read it, and each read of a candidate's offer is logged.
create policy application_offer_read on application_offer for select to core_app
  using (case when (application_id in (select recruit_applications()))
              then core_log.core_note_read(person_id, 'compensation'::text) else false end);
create policy person_candidate_hidden on person as restrictive for select to core_app
  using (id in (select recruit_visible_people()));

-- SEC-008's logger (0053's body, every branch kept) with one more footing for pay data. It logs only a read the
-- caller may make, and until now that meant a compensation grant over the person. A recruiter has none, and a
-- candidate has no employment for a scoped grant to reach, so the read of an offer was either unlogged or refused.
-- Now, for class compensation and a person (not an employment), a caller recruit_offer_reader accepts is logged too.
-- Nothing else changes: the policies of the pay tables still decide who reads them before the logger runs, and a
-- direct call can still write only a row that is true (this caller may read that person's offer).
create or replace function core_log.note_read(p_subject uuid, p_class text, p_employment uuid) returns boolean
language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  c jsonb := coalesce(nullif(current_setting('request.jwt.claims', true), '')::jsonb, '{}');
  agent text;
  f text[] := '{}';
  k text;
  ra boolean;
  ids uuid[];
begin
  if p_subject is null or me is null or p_subject = me then
    return true;                                   -- nothing to log: no row, no person (owner, load), one's own record
  end if;
  -- Already logged for this statement: the common case when a policy runs for many rows of one person.
  perform 1 from read_log l where l.txid = txid_current() and l.statement_at = statement_timestamp()
                               and l.subject_person_id = p_subject and l.class = p_class and l.reader_person_id = me;
  if found then
    return true;
  end if;
  if current_setting('transaction_read_only') = 'on' then
    raise exception 'SEC-008: a read of % data is logged, and this transaction is read-only; read it in a read-write transaction', p_class
      using errcode = 'insufficient_privilege';
  end if;
  -- A caller who may not read it logs nothing (a forged call) and sees nothing. Who the caller reaches is worked out
  -- once per statement and class (AI-045's set form), kept in core_log.may_read for this backend, not per row.
  k := case when p_employment is null then 'p' else 'e' end;
  agent := core_via_agent();
  select m.reads_all, m.ids into ra, ids from core_log.may_read m
   where m.backend = pg_backend_pid() and m.class = p_class and m.kind = k
     and m.txid = txid_current() and m.statement_at = statement_timestamp()
     and m.reader = me and m.via_agent is not distinct from agent;
  if not found then
    ra := core_reads_all(p_class);
    ids := case when ra then '{}'::uuid[] when k = 'p' then array(select core_readable_people(p_class))
                else array(select core_readable_employments(p_class)) end;
    insert into core_log.may_read (backend, class, kind, txid, statement_at, reader, via_agent, reads_all, ids)
    values (pg_backend_pid(), p_class, k, txid_current(), statement_timestamp(), me, agent, ra, ids)
    on conflict (backend, class, kind) do update
      set txid = excluded.txid, statement_at = excluded.statement_at, reader = excluded.reader,
          via_agent = excluded.via_agent, reads_all = excluded.reads_all, ids = excluded.ids;
  end if;
  if not (ra or coalesce(case k when 'p' then p_subject else p_employment end = any (ids), false)) then
    -- HR-013 (0072): the offer made to a candidate, read by its recruiter or by whoever may start its hire.
    if not (p_class = 'compensation' and k = 'p' and recruit_offer_reader(p_subject)) then
      return false;
    end if;
  end if;
  if nullif(btrim(c ->> 'purpose'), '') is null then f := f || 'no_purpose'::text; end if;
  if agent is not null and nullif(btrim(c ->> 'task'), '') is null then f := f || 'agent_without_task'::text; end if;
  insert into read_log (reader_person_id, via_agent, subject_person_id, class, purpose, channel, task, flags)
  values (me, agent, p_subject, p_class, left(nullif(btrim(c ->> 'purpose'), ''), 200),
          left(nullif(btrim(c ->> 'channel'), ''), 40), left(nullif(btrim(c ->> 'task'), ''), 200), f)
  on conflict do nothing;
  return true;
end $$;
comment on function core_log.note_read(uuid, text, uuid) is
  'SEC-008: logs that the signed-in person (or their agent) read p_subject''s p_class data in this statement, once, if they may read it (false if not): through a grant of the class, or, for pay data, as a reader of an offer made to that person (HR-013); refuses in a read-only transaction. Called only by core_note_read and core_note_read_employment.';
do $$ begin
  execute format('alter function core_log.note_read(uuid, text, uuid) set search_path = %I, pg_temp', current_schema());
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Commands. Each is run by a signed-in recruiter whose scope reaches the requisition, never by an agent.
create function recruit_gate(p_what text) returns uuid language plpgsql stable security definer as $$
declare me uuid := core_person_id();
begin
  if me is null then
    raise exception '%: no signed-in person', p_what using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception '%: done by the recruiter, not by an agent', p_what using errcode = 'insufficient_privilege';
  end if;
  return me;
end $$;

-- The requisition, locked, when it is in the caller's scope. One refusal whether it is missing or out of scope.
create function recruit_requisition_for(p_what text, p_requisition uuid) returns requisition
language plpgsql volatile security definer as $$
declare r requisition;
begin
  select q.* into r from requisition q join "position" ps on ps.id = q.position_id
  where q.id = p_requisition and recruit_covers(ps.supervisory_org_id)
  for update of q;
  if r.id is null then
    raise exception '%: no requisition % in your recruiter scope', p_what, p_requisition using errcode = 'insufficient_privilege';
  end if;
  return r;
end $$;

create function recruit_application_for(p_what text, p_application uuid) returns application
language plpgsql volatile security definer as $$
declare a application;
begin
  select x.* into a from application x join requisition q on q.id = x.requisition_id join "position" ps on ps.id = q.position_id
  where x.id = p_application and recruit_covers(ps.supervisory_org_id)
  for update of x;
  if a.id is null then
    raise exception '%: no application % in your recruiter scope', p_what, p_application using errcode = 'insufficient_privilege';
  end if;
  return a;
end $$;

-- Which parts of the pay range a requisition still lacks, in words (null when it has them all).
create function requisition_missing_pay_range(r requisition) returns text language sql immutable as $$
  select nullif(concat_ws(', ', case when r.pay_min is null then 'the minimum (pay_min)' end,
                                case when r.pay_max is null then 'the maximum (pay_max)' end,
                                case when r.pay_currency is null then 'the currency (pay_currency)' end,
                                case when r.pay_frequency is null then 'the frequency (pay_frequency)' end), '')
$$;

create function requisition_open(p_position uuid, p_title text, p_worker_type text default 'employee',
                                 p_target_start_date date default null) returns uuid
language plpgsql volatile security definer as $$
declare me uuid := recruit_gate('requisition_open'); ps "position"; rid uuid;
begin
  select * into ps from "position" where id = p_position;
  -- An unknown position and one outside the caller's scope give the same answer.
  if ps.id is null or not recruit_covers(ps.supervisory_org_id) then
    raise exception 'requisition_open: no position % in your recruiter scope', p_position using errcode = 'insufficient_privilege';
  end if;
  if ps.status <> 'open' then
    raise exception 'requisition_open: position % is %, not open', ps.public_id, ps.status using errcode = 'check_violation';
  end if;
  if exists (select 1 from requisition q where q.position_id = ps.id and q.status in ('draft', 'posted')) then
    raise exception 'requisition_open: position % already has an open requisition', ps.public_id using errcode = 'unique_violation';
  end if;
  insert into requisition (public_id, position_id, title, worker_type, target_start_date, created_by)
  values ('REQ-' || lpad(nextval('requisition_number')::text, 6, '0'), ps.id, btrim(p_title), coalesce(p_worker_type, 'employee'),
          p_target_start_date, me)
  returning id into rid;
  perform core_append_event('requisition.opened', 'requisition', rid, current_date,
                            jsonb_build_object('position_id', ps.id, 'worker_type', coalesce(p_worker_type, 'employee')));
  return rid;
end $$;
comment on function requisition_open(uuid, text, text, date) is
  'HR-013: opens a draft requisition for an open position in the recruiter''s scope. One open requisition per position.';

create function requisition_set_pay_range(p_requisition uuid, p_min numeric, p_max numeric, p_currency text, p_frequency text)
returns void language plpgsql volatile security definer as $$
declare me uuid := recruit_gate('requisition_set_pay_range'); r requisition;
begin
  r := recruit_requisition_for('requisition_set_pay_range', p_requisition);
  if r.status not in ('draft', 'posted') then
    raise exception 'requisition_set_pay_range: % is %; only a draft or posted requisition changes', r.public_id, r.status
      using errcode = 'check_violation';
  end if;
  if p_min is null or p_max is null or p_currency is null or p_frequency is null then
    raise exception 'requisition_set_pay_range: give the minimum, the maximum, the currency and the frequency'
      using errcode = 'invalid_parameter_value';
  end if;
  if exists (select 1 from application a join application_offer o on o.application_id = a.id
             where a.requisition_id = r.id and a.status in ('offer', 'offer_accepted', 'ready_for_hire')
               and (o.currency <> upper(p_currency) or o.frequency <> p_frequency or o.amount not between p_min and p_max)) then
    raise exception 'requisition_set_pay_range: an offer already made on % would fall outside that range', r.public_id
      using errcode = 'check_violation';
  end if;
  update requisition set pay_min = p_min, pay_max = p_max, pay_currency = upper(p_currency), pay_frequency = p_frequency
  where id = r.id;
  perform core_append_event('requisition.changed', 'requisition', r.id, current_date,
                            jsonb_build_object('fields', jsonb_build_array('pay_min', 'pay_max', 'pay_currency', 'pay_frequency')));
end $$;
comment on function requisition_set_pay_range(uuid, numeric, numeric, text, text) is
  'HR-013: sets the whole pay range of a draft or posted requisition. Refused when an offer already made would fall outside it.';

create function requisition_move(p_requisition uuid, p_status text) returns jsonb
language plpgsql volatile security definer as $$
declare me uuid := recruit_gate('requisition_move'); r requisition; missing text; closed int := 0;
begin
  r := recruit_requisition_for('requisition_move', p_requisition);
  if not ((r.status = 'draft' and p_status in ('posted', 'cancelled'))
          or (r.status = 'posted' and p_status in ('closed', 'cancelled'))
          or (r.status = 'closed' and p_status in ('posted', 'cancelled'))) then
    raise exception 'requisition_move: % is %; it cannot become %', r.public_id, r.status, coalesce(p_status, '(nothing)')
      using errcode = 'check_violation';
  end if;
  if p_status = 'posted' then
    missing := requisition_missing_pay_range(r);
    if missing is not null then
      raise exception 'requisition_move: % has no pay range, so it cannot be posted: % missing. Set it with requisition_set_pay_range.',
        r.public_id, missing using errcode = 'check_violation';
    end if;
  end if;
  if p_status = 'cancelled' then
    if exists (select 1 from application a join bp_instance b on b.id = a.hire_instance_id
                where a.requisition_id = r.id and b.status in ('draft', 'in_progress', 'approved')) then
      raise exception 'requisition_move: a hire from % is waiting for approval; decide or cancel it first', r.public_id
        using errcode = 'check_violation';
    end if;
    -- Its open applications close with it, each with its own event.
    with shut as (
      update application a set status = 'rejected', closed_reason = 'requisition_closed', closed_at = now()
      where a.requisition_id = r.id and a.status not in ('hired', 'rejected', 'withdrawn')
      returning a.id, a.person_id)
    select count(*) into closed from shut s,
      lateral core_append_event('application.status_changed', 'application', s.id, current_date,
                                jsonb_build_object('requisition_id', r.id, 'person_id', s.person_id, 'to', 'rejected'),
                                null, 'requisition_closed') e;
  end if;
  update requisition set status = p_status, posted_at = case when p_status = 'posted' then now() else posted_at end
  where id = r.id;
  perform core_append_event('requisition.status_changed', 'requisition', r.id, current_date,
                            jsonb_build_object('from', r.status, 'to', p_status, 'applications_closed', closed));
  return jsonb_build_object('requisition_id', r.id, 'public_id', r.public_id, 'status', p_status, 'applications_closed', closed);
end $$;
comment on function requisition_move(uuid, text) is
  'HR-013: posts, closes, reopens or cancels a requisition. Posting needs the whole pay range and the refusal names what is missing; cancelling rejects its open applications.';

-- A new application. p_candidate is {"person_id"} for someone already on file whom the recruiter may see (an internal
-- applicant), or {"given", "family", "email"} with an optional government id {"id_type", "id_value", "country"} for
-- someone new. Any other key is refused: there is nowhere to put a salary history, by design.
create function application_receive(p_requisition uuid, p_candidate jsonb) returns jsonb
language plpgsql volatile security definer as $$
declare me uuid := recruit_gate('application_receive'); r requisition; c jsonb := coalesce(p_candidate, '{}');
        per uuid; pub text; num int; aid uuid; extra text; made boolean := false;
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
  if exists (select 1 from application a where a.requisition_id = r.id and a.person_id = per) then
    raise exception 'application_receive: % has already applied to %', pub, r.public_id using errcode = 'unique_violation';
  end if;
  insert into application (requisition_id, person_id, created_by) values (r.id, per, me) returning id into aid;
  perform core_append_event('application.received', 'application', aid, current_date,
                            jsonb_build_object('requisition_id', r.id, 'person_id', per, 'new_person', made));
  return jsonb_build_object('application_id', aid, 'person_id', per, 'public_id', pub, 'new_person', made, 'status', 'applied');
end $$;
comment on function application_receive(uuid, jsonb) is
  'HR-013: enters an application to a posted requisition in the recruiter''s scope. The candidate becomes a person row now (or is an existing person the recruiter may see). Unknown candidate fields are refused; pay history is never recorded.';

create function application_set_offer(p_application uuid, p_amount numeric, p_currency text, p_frequency text, p_start_date date)
returns void language plpgsql volatile security definer as $$
declare me uuid := recruit_gate('application_set_offer'); a application; r requisition; missing text;
begin
  a := recruit_application_for('application_set_offer', p_application);
  select * into r from requisition where id = a.requisition_id;
  if a.status not in ('applied', 'interview', 'offer') then
    raise exception 'application_set_offer: the application is %; an offer is set before it is accepted', a.status
      using errcode = 'check_violation';
  end if;
  if p_amount is null or p_currency is null or p_frequency is null or p_start_date is null then
    raise exception 'application_set_offer: an offer has an amount, a currency, a frequency and a start date'
      using errcode = 'invalid_parameter_value';
  end if;
  missing := requisition_missing_pay_range(r);
  if missing is not null then
    raise exception 'application_set_offer: % has no pay range (% missing), so no offer can be made on it', r.public_id, missing
      using errcode = 'check_violation';
  end if;
  if upper(p_currency) <> r.pay_currency or p_frequency <> r.pay_frequency or p_amount not between r.pay_min and r.pay_max then
    raise exception 'application_set_offer: the offer is outside the pay range of % (% to % % %); change the range first if it is meant',
      r.public_id, hr_money(r.pay_min), hr_money(r.pay_max), r.pay_currency, r.pay_frequency using errcode = 'check_violation';
  end if;
  insert into application_offer (application_id, person_id, amount, currency, frequency, recorded_by)
  values (a.id, a.person_id, p_amount, upper(p_currency), p_frequency, me)
  on conflict (application_id) do update
    set amount = excluded.amount, currency = excluded.currency, frequency = excluded.frequency,
        recorded_by = excluded.recorded_by, recorded_at = now();
  update application set offer_start_date = p_start_date where id = a.id;
  perform core_append_event('application.offer_recorded', 'application', a.id, current_date,
                            jsonb_build_object('requisition_id', a.requisition_id, 'person_id', a.person_id,
                                               'start_date', p_start_date));
end $$;
comment on function application_set_offer(uuid, numeric, text, text, date) is
  'HR-013: records the pay (application_offer) and start date offered, inside the requisition''s pay range. Returns nothing and the event carries no pay figure. Not for an agent (SEC-002).';

-- The hire request an application stands for: the requisition's position and worker type, the candidate's person id
-- and the offer's pay and start date. Nothing here is typed by the person who starts the hire.
create function application_hire_input(p_application uuid) returns jsonb language sql stable security definer as $$
  select jsonb_build_object(
    'person', jsonb_build_object('person_id', a.person_id),
    'position_id', r.position_id,
    'hire_date', a.offer_start_date,
    'worker_type', r.worker_type,
    'pay', jsonb_build_object('amount', o.amount, 'currency', o.currency::text, 'frequency', o.frequency))
  from application a join requisition r on r.id = a.requisition_id join application_offer o on o.application_id = a.id
  where a.id = p_application
$$;
comment on function application_hire_input(uuid) is
  'HR-013: the HR-002 hire input built from an application: position and worker type from the requisition, person from the application, pay and start date from the offer (null when no offer is recorded). Internal: its callers log the read of the offer.';

create function application_move(p_application uuid, p_status text, p_reason_code text default null, p_on date default current_date)
returns jsonb language plpgsql volatile security definer as $$
declare me uuid := recruit_gate('application_move'); a application; out jsonb;
begin
  a := recruit_application_for('application_move', p_application);
  if not ((a.status = 'applied' and p_status in ('interview', 'offer', 'rejected', 'withdrawn'))
          or (a.status = 'interview' and p_status in ('offer', 'rejected', 'withdrawn'))
          or (a.status = 'offer' and p_status in ('offer_accepted', 'rejected', 'withdrawn'))
          or (a.status = 'offer_accepted' and p_status in ('ready_for_hire', 'rejected', 'withdrawn'))
          or (a.status = 'ready_for_hire' and p_status in ('offer_accepted', 'rejected', 'withdrawn'))) then
    raise exception 'application_move: the application is %; it cannot become %', a.status, coalesce(p_status, '(nothing)')
      using errcode = 'check_violation';
  end if;
  if a.status = 'ready_for_hire' and exists (select 1 from bp_instance b where b.id = a.hire_instance_id
                                               and b.status in ('draft', 'in_progress', 'approved')) then
    raise exception 'application_move: its hire is waiting for approval; decide or cancel that first' using errcode = 'check_violation';
  end if;
  if p_status = 'offer' and not exists (select 1 from application_offer o where o.application_id = a.id) then
    raise exception 'application_move: record the offer first (application_set_offer)' using errcode = 'check_violation';
  end if;
  if p_status in ('rejected', 'withdrawn') then
    if p_reason_code is null or not ((p_status = 'rejected' and p_reason_code in ('not_selected', 'requirements_not_met', 'requisition_closed'))
                                     or (p_status = 'withdrawn' and p_reason_code in ('offer_declined', 'candidate_withdrew'))) then
      raise exception 'application_move: % needs a reason code: %', p_status,
        case p_status when 'rejected' then 'not_selected, requirements_not_met or requisition_closed'
                      else 'offer_declined or candidate_withdrew' end
        using errcode = 'invalid_parameter_value';
    end if;
  elsif p_reason_code is not null then
    raise exception 'application_move: a reason code goes with rejected or withdrawn only' using errcode = 'invalid_parameter_value';
  end if;
  if p_status = 'offer_accepted' and a.status = 'offer' and (p_on is null or p_on > current_date) then
    raise exception 'application_move: the day the offer was accepted is today or earlier' using errcode = 'invalid_parameter_value';
  end if;
  update application set status = p_status,
    offer_accepted_on = case when p_status = 'offer_accepted' and a.status = 'offer' then p_on else offer_accepted_on end,
    closed_reason = case when p_status in ('rejected', 'withdrawn') then p_reason_code end,
    closed_at = case when p_status in ('rejected', 'withdrawn') then now() end
  where id = a.id;
  perform core_append_event('application.status_changed', 'application', a.id, current_date,
                            jsonb_build_object('requisition_id', a.requisition_id, 'person_id', a.person_id,
                                               'from', a.status, 'to', p_status),
                            null, p_reason_code);
  out := jsonb_build_object('application_id', a.id, 'person_id', a.person_id, 'status', p_status);
  -- Ready for hire opens the hire dry run, from the offer as it stands. The plan shows the offered pay: a read of
  -- pay data, logged against the candidate (SEC-008).
  if p_status = 'ready_for_hire' then
    if not core_log.core_note_read(a.person_id, 'compensation') then
      raise exception 'application_move: you may not read the offer of this application' using errcode = 'insufficient_privilege';
    end if;
    out := out || jsonb_build_object('hire', hr_event_rules('hire', application_hire_input(a.id), true, null));
  end if;
  return out;
end $$;
comment on function application_move(uuid, text, text, date) is
  'HR-013: moves an application to its next status. Rejected and withdrawn need a reason code. ready_for_hire needs an accepted offer and returns the hire dry run (HR-002, with the HR-019 rules) built from the requisition and the offer; showing the offered pay there is a logged read (SEC-008).';

-- The hire of an application that is ready: the dry run again, or the submit. The input is always the offer as it
-- stands; p_reason is the only thing the recruiter adds, and only to submit past a people-rule warning (HR-019).
create function application_hire(p_application uuid, p_dry_run boolean default true, p_reason text default null)
returns jsonb language plpgsql volatile security definer as $$
declare me uuid := core_person_id(); a application; inp jsonb; res jsonb; b bp_instance;
begin
  if me is null then
    raise exception 'application_hire: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  a := recruit_application_for('application_hire', p_application);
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
  res := hr_event_rules('hire', inp, false, null);
  update application set hire_instance_id = (res ->> 'bp_instance_id')::uuid where id = a.id;
  perform core_append_event('application.hire_started', 'application', a.id, current_date,
                            jsonb_build_object('requisition_id', a.requisition_id, 'person_id', a.person_id),
                            null, null, null, (res ->> 'bp_instance_id')::uuid);
  return res;
end $$;
comment on function application_hire(uuid, boolean, text) is
  'HR-013: the hire of an application that is ready for hire, through HR-002''s hire: a dry run (the default) or the submit for approval. The input is the requisition''s position and the offer''s pay and start date, and showing it is a logged read of the offer (SEC-008); a second submit while one is open returns the first. The only way a recruiter submits a hire.';

-- When the hire started from an application is applied, the application is hired and carries the employment; the
-- requisition is filled. A denied or cancelled hire leaves the application ready for hire, to try again or step back.
create function recruit_hire_follow() returns trigger language plpgsql security definer as $$
declare a application; emp uuid;
begin
  if new.bp_type <> 'hire' or new.status <> 'completed' or old.status = 'completed' then
    return null;
  end if;
  select * into a from application x where x.hire_instance_id = new.id and x.status = 'ready_for_hire' for update;
  if a.id is null then
    return null;
  end if;
  select e.subject_id into emp from event_log e
  where e.bp_instance_id = new.id and e.event_type = 'worker.hired' order by e.id desc limit 1;
  if emp is null or (select m.person_id from employment m where m.id = emp) is distinct from a.person_id then
    raise exception 'application: the hire % did not create an employment for the application''s person', new.id
      using errcode = 'integrity_constraint_violation';
  end if;
  update application set status = 'hired', employment_id = emp where id = a.id;
  update requisition set status = 'filled' where id = a.requisition_id and status in ('posted', 'closed');
  perform core_append_event('application.status_changed', 'application', a.id, current_date,
                            jsonb_build_object('requisition_id', a.requisition_id, 'person_id', a.person_id,
                                               'from', 'ready_for_hire', 'to', 'hired', 'employment_id', emp),
                            null, null, null, new.id);
  return null;
end $$;
create trigger bp_instance_recruit_hire_follow after update of status on bp_instance
  for each row execute function recruit_hire_follow();

-- The recruiter's list: the applications of a requisition in scope with the candidate's name and how to reach them.
-- The personal email comes from person_contact for someone who is only a candidate; for a worker the recruiter sees
-- the work email, as in the directory.
create function application_list(p_requisition uuid)
returns table (application_id uuid, person_id uuid, public_id text, name text, email text, status text,
               offer_start_date date, applied_at timestamptz, employment_id uuid)
language sql stable security definer as $$
  select a.id, a.person_id, p.public_id, p.preferred_name,
         coalesce(p.work_email, case when not exists (select 1 from employment e where e.person_id = p.id)
                                     then (select c.personal_email from person_contact c where c.person_id = p.id) end),
         a.status, a.offer_start_date, a.applied_at, a.employment_id
  from application a join person p on p.id = a.person_id
  where a.requisition_id = p_requisition and a.requisition_id in (select recruit_requisitions())
  order by a.applied_at, a.id
$$;
comment on function application_list(uuid) is
  'HR-013: the applications of a requisition in the recruiter''s scope with each candidate''s name and email. Nothing for anyone else.';

-- ---------------------------------------------------------------------------------------------------------------
-- A recruiter's right to start a hire is the application's, not a general one. Someone whose only role that may
-- start a hire into the position's org is recruiter gets from hr_event the dry run of an application that is ready
-- for hire (that position and person, the offer's pay and start date exactly) and nothing else. They submit with
-- application_hire only: it holds the application's one open hire, which a direct submit with the same input and a
-- fresh idempotency key would step around. Anyone else is unaffected.
create function recruit_hire_refusal(p_input jsonb, p_dry_run boolean) returns text language plpgsql stable security definer as $$
declare org uuid;
begin
  select ps.supervisory_org_id into org from "position" ps where ps.id::text = p_input ->> 'position_id';
  -- No such position, or no recruiter reach over it: the plan gives its own answer.
  if org is null or not recruit_covers(org) then
    return null;
  end if;
  if exists (select 1 from core_my_roles() r
             join bp_action_policy p on p.role_code = r.role_code and p.bp_type = 'hire' and p.action = 'initiate'
             join role_definition d on d.code = r.role_code and d.implicit_scope is null
             where r.role_code <> 'recruiter'
               and (r.scope = 'all' or (r.scope = 'org' and r.org_unit_id = org)
                    or (r.scope = 'org_subtree' and exists (select 1 from org_closure c
                                                            where c.ancestor_id = r.org_unit_id and c.descendant_id = org)))) then
    return null;
  end if;
  if coalesce(p_dry_run, true)
     and exists (select 1 from application a join requisition q on q.id = a.requisition_id
                 where a.status = 'ready_for_hire' and q.position_id::text = p_input ->> 'position_id'
                   and (p_input - 'reason') = application_hire_input(a.id)) then
    return null;
  end if;
  return 'hr_event: a recruiter starts a hire only from an application that is ready for hire, with its offer unchanged, and submits it with application_hire';
end $$;
comment on function recruit_hire_refusal(jsonb, boolean) is
  'HR-013: why a hire is refused for someone whose only right to hire into the position''s org is the recruiter role: null for a dry run whose input matches an application that is ready for hire, or when the caller holds another role that may hire there. A submit is always refused: it goes through application_hire.';

-- hr_event (0045's body, every branch kept) in two: hr_event_rules is 0045's body, and hr_event puts the recruiter
-- check in front of it. application_hire calls hr_event_rules, having made that check for its own application.
create function hr_event_rules(p_type text, p_input jsonb, p_dry_run boolean default true, p_idempotency_key text default null)
returns jsonb language plpgsql volatile security definer as $$
declare plan jsonb; ids text;
begin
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
  'HR-002 with HR-019: the dry run, or the submit that needs a reason when a people-side rule warns (hr_event as it was before 0072). Internal: hr_event and application_hire call it after their own checks.';

create or replace function hr_event(p_type text, p_input jsonb, p_dry_run boolean default true, p_idempotency_key text default null)
returns jsonb language plpgsql volatile security definer as $$
declare refusal text;
begin
  -- HR-013 (0072): a recruiter hires only from an application that is ready for hire, and submits with application_hire.
  if p_type = 'hire' and core_person_id() is not null then
    refusal := recruit_hire_refusal(coalesce(p_input, '{}'), p_dry_run);
    if refusal is not null then
      raise exception '%', refusal using errcode = 'insufficient_privilege';
    end if;
  end if;
  return hr_event_rules(p_type, p_input, p_dry_run, p_idempotency_key);
end $$;
comment on function hr_event(text, jsonb, boolean, text) is
  'HR-002: hire or change_job. dry_run (default true) returns the diff, route and warnings (HR-019 adds the people-side rules) and writes nothing; dry_run false submits it for approval and needs a reason when a people-side rule warns. The same idempotency key returns the first submission. HR-013: a recruiter gets the dry run of an application that is ready for hire and submits with application_hire.';

-- ---------------------------------------------------------------------------------------------------------------
do $$ declare f text; begin
  foreach f in array array['recruit_covers(uuid)', 'recruit_requisitions()', 'recruit_applications()', 'recruit_offer_reader(uuid)',
                           'recruit_hidden_candidates()', 'recruit_visible_people()', 'recruit_gate(text)',
                           'recruit_requisition_for(text, uuid)', 'recruit_application_for(text, uuid)',
                           'requisition_missing_pay_range(requisition)', 'requisition_open(uuid, text, text, date)',
                           'requisition_set_pay_range(uuid, numeric, numeric, text, text)', 'requisition_move(uuid, text)',
                           'application_receive(uuid, jsonb)', 'application_set_offer(uuid, numeric, text, text, date)',
                           'application_hire_input(uuid)', 'application_move(uuid, text, text, date)',
                           'application_hire(uuid, boolean, text)', 'recruit_hire_follow()', 'application_list(uuid)',
                           'recruit_hire_refusal(jsonb, boolean)', 'hr_event_rules(text, jsonb, boolean, text)',
                           'hr_event(text, jsonb, boolean, text)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
-- The read policies call the set functions as the reader. Each returns only what that reader may read anyway;
-- recruit_hidden_candidates, which lists who is hidden from them, is not among them.
grant execute on function recruit_requisitions(), recruit_applications(), recruit_visible_people(), recruit_covers(uuid) to core_app;
grant execute on function requisition_open(uuid, text, text, date), requisition_set_pay_range(uuid, numeric, numeric, text, text),
  requisition_move(uuid, text), application_receive(uuid, jsonb), application_set_offer(uuid, numeric, text, text, date),
  application_move(uuid, text, text, date), application_hire(uuid, boolean, text), application_list(uuid),
  hr_event(text, jsonb, boolean, text) to core_app;
