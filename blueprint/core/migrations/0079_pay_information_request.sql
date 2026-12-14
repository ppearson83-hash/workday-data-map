-- 0079: an employee asks for their pay information and gets a one-page statement, or a person's answer by a due
-- date (HR-018, slice 1).
--
-- Before: the merit worksheet (0063) shows HR the pay gap by worker category, but nothing serves the individual's
-- right under the EU pay transparency directive (2023/970, Art. 7): their own pay level and the average pay by sex
-- for their category of work of equal value (HR-017), within two months of asking.
--
-- After:
-- * me_pay_information_request(person default the caller, dry_run default true) is the request. It runs on the
--   process rails: a request_pay_information process (bp_definition), a pay_information.requested event, and a
--   pay_information.answered event naming who or what answered. Asked for anyone but the caller it returns nothing.
-- * The statement: the caller's base pay as a yearly amount, the grade range and where the pay sits in it, the
--   category, and the published average pay of women and of men in that category, with the date each figure
--   describes, the definition of pay used and the query the averages come from. No head counts are shown.
-- * The averages are published figures, not a fresh sum (pay_information_average), and are given automatically
--   only for large groups. Averages worked out on the day each person asks can be differenced: two colleagues
--   asking either side of one joiner, leaver or raise get n1 x average1 and n2 x average2, and the difference is
--   that one person's pay. Three reviews each found such a sum. So:
--   - a sex group in the category with fewer than pay_information_auto_min people (hr_event_setting; 20; distinct
--     people, primary employment) on the reference date gets no automatic average: the request goes to a person
--     in HR, who answers by hand (below). The setting can be raised, not lowered: its check refuses a value under
--     20, because the bounds measured below are for figures of 20 or more people each and say nothing of smaller
--     ones;
--   - the figures describe a fixed reference date, the last day of the month before the request
--     (pay_information_reference_date), and are stored the first time anyone in the category asks in that month;
--     everyone who asks in the month gets the same stored figures, whatever was recorded in between;
--   - a new figure is published for a sex in a category and currency only when the group's membership differs from
--     that of every figure published for it before by at least core_suppression_min() people who joined it or left
--     it; otherwise the last published figure is carried forward, with the month end it describes shown. Pay
--     changes do not count toward a new figure. An earlier version counted them, and a review probe got one
--     joiner's pay out of it: four colleagues' pay restated by one cent (or everyone given a known 3%) plus one
--     joiner made five "changes", a new figure was published, and n2 x new - n1 x old was the joiner's pay less
--     amounts the asker knew. A pay change is not a person entering or leaving the sum, and its size can be tiny
--     or known to everyone, so it hides nobody;
--   - the figures are rounded to the nearest 1000 (pay_information_round, pay_information_round_to).
--   The table keeps no person ids and no pay: each published figure carries one-way marks of who was counted,
--   salted with the row's own id, which is all the comparison needs. core_app cannot select it.
--
--   Accepted residual (measured, not removed). These steps make an estimate of one colleague's pay rough; they do
--   not make it impossible. Published figures can still be combined so that everyone but one person cancels: the
--   third review's probe took four figures F1..F4, each new under the five-person rule (groups R+x, R+B, R+B+C,
--   R+C), and n1 x F1 - n2 x F2 + n3 x F3 - n4 x F4 gave x's pay exactly when groups could be as small as five and
--   the rounding error (50 x the head counts) was a few hundred. What is left of that is the rounding alone: each
--   figure is off by up to 500, so a sum over k figures is off by up to 500 x (n1 + ... + nk), and every n is 20
--   or more. For someone who knows every head count:
--   - four figures of 20+ people (the smallest such chain is 20, 24, 29 and 24 people) give one pay only to within
--     +-48,500 at worst. The probe rerun on those groups, 20 targets with pay spread from 32,000 to 78,000, was
--     off by 6,400 on average and by up to 15,200; 4 of the 20 estimates fell within 2,500 (5% of a pay of 50,000)
--     by chance;
--   - three figures (20, 39 and 20 people: the whole group replaced) give it to within +-39,500 at worst; measured
--     10,600 off on average, up to 31,600, 3 of 20 within 2,500;
--   - for comparison, guessing that the target earns the published average was off by 9,600 on average on the
--     same people, so at this rounding the sums tell the asker about as much as the statement already does. With
--     rounding to 100 the same probes were off by 1,100 and 1,200 on average and 18 and 19 of 20 were within
--     2,500, and with 500 by 8,300 and 6,800 (2 and 6 of 20): that is why the rounding is 1000;
--   - two figures and four colleagues who joined with the target and pool their own pay (20 then 25 people): within
--     +-22,500 at worst (not measured);
--   - someone who also knows the exact pay of every other person in a figure learns the last person's pay only to
--     a window 1000 x n wide (20,000 at 20 people): a test moves the target's pay across such a window and none
--     of the four figures changes.
--   The error is not always large: it is spread between zero and the bound, and some estimates land close by
--   chance, as above. The asker cannot tell which. An estimate repeated over several independent chains of figures
--   would narrow it; each chain needs at least five joiners or leavers per figure, so that takes years of turnover
--   in one category. The rounding is an absolute step, not a share of pay: for a currency whose yearly amounts run
--   to millions it hides less, and for one where they are a few thousand it hides the average itself. A category
--   whose pay is all within a few thousand gives the target away to that extent by its average alone. And the
--   cost of the rounding is on the statement: each average is stated only to within 500.
--   Also left: a group that nobody joins or leaves keeps its figure through pay rounds, so a carried figure can be
--   old; the statement shows the month end it describes, and the person may ask HR for more. And female_as_of and
--   male_as_of tell the reader whether at least core_suppression_min() people have joined or left the group since
--   an earlier figure (a new date means they have), which is head count movement, not pay.
-- * rpt_category_pay_by_sex(date) is the documented query behind a published figure: people (one row each, their
--   primary employment), run with the caller's rights. Someone who reads pay and legal sex for the whole
--   organisation gets, rounded the same way, the figure published for that date; the statement gives the query.
-- * When either sex in the category has fewer people than pay_information_auto_min (20) on the reference date, or
--   the pay, grade currency or category needed is missing, no average is given and nothing is said about why: the
--   statement carries the caller's own figures, says a person in HR will answer and by when, and an HR partner
--   gets a to-do in the inbox due on that date (hr_pay_information_answer). The reason for routing is kept where
--   only HR reads it. HR answers by hand: it is told the figures published for the category (a group of 20 or
--   more keeps its published figure even when the other sex has none), never to give a figure for a group under
--   core_suppression_min() (SEC-010; 5), and that a figure given by hand for a group in between can be set against
--   other answers. Known limit: someone whose statement shows their pay and category but no averages can work out
--   that the reason is a group of one sex under 20 people, since the other reasons would also blank the pay or
--   the category; the statement does not say which sex or how few.
-- * Every request has a due date pay_information_due_months (hr_event_setting; 2) after it was made.
--   rpt_pay_information_open lists the open ones by days remaining, overdue first.
-- * The same question again within pay_information_repeat_days (30) returns the earlier statement. That saves a
--   repeat; it is the published figures above, not this window, that stop requests being differenced into one
--   colleague's pay.
-- * A request outlives its requester's job: Terminate (0064) cancels the processes a leaver started unless a decision
--   hook is registered for the type, which left the request with HR for ever with its process cancelled. The type
--   registers one (pay_information_no_decision), so the request and HR's to-do stay open and are answered by the due
--   date; the person reads the answer for as long as they can sign in.
-- * An agent session may preview the request (the dry run carries no pay) and nothing else: it never submits, reads
--   a statement or answers one (SEC-002).
--
-- The statement and HR's written answer are pay data (class compensation) and sit in their own table, which core_app
-- cannot select: the person reads their own through me_pay_information(), and HR never reads another's statement.
-- The task, the process input and the events carry no figures, so HR-033's pay hiding has nothing to hide here.
--
-- Erasure (SEC-011): a request and its statement are kept as written, and deleted when the person who asked is
-- erased. core_erase_scope and core_erase are wrapped, not copied, so whatever they are when this migration runs
-- still runs inside: the scope counts the person's requests, the erase deletes them with their statements. A request
-- still with HR holds the erasure as an open process. The subject export (0068) finds both tables from the schema.
--
-- Slice 2 (not here): progression criteria per category on the 'me' page, and the joint pay assessment case when a
-- category's gap reaches the configured threshold.

-- ---------------------------------------------------------------------------------------------------------------
-- Settings: months to answer, days within which a repeat returns the earlier statement, and the smallest group of
-- one sex that gets an automatic average (20 or more: the header's measured bounds hold from 20 people up).
alter table hr_event_setting drop constraint hr_event_setting_key_check;
alter table hr_event_setting add constraint hr_event_setting_key_check
  check (key in ('payroll_cutoff_day', 'pay_change_review_pct', 'one_time_payment_review_pct', 'termination_notice_days',
                 'pay_information_due_months', 'pay_information_repeat_days', 'pay_information_auto_min'));
alter table hr_event_setting drop constraint hr_event_setting_value_check;
alter table hr_event_setting add constraint hr_event_setting_value_check
  check (case key when 'payroll_cutoff_day' then value between 1 and 31
                  when 'pay_information_due_months' then value between 1 and 12
                  when 'pay_information_auto_min' then value between 20 and 1000
                  else value between 0 and 1000 end);
insert into hr_event_setting (key, value) values ('pay_information_due_months', 2), ('pay_information_repeat_days', 30),
  ('pay_information_auto_min', 20);
comment on column hr_event_setting.key is 'Setting name: payroll_cutoff_day, pay_change_review_pct, one_time_payment_review_pct, termination_notice_days, pay_information_due_months, pay_information_repeat_days or pay_information_auto_min.';
comment on column hr_event_setting.value is 'Setting value: a day of the month from 1 to 31 for payroll_cutoff_day; months from 1 to 12 for pay_information_due_months; people from 20 to 1000 for pay_information_auto_min (the smallest group of one sex in a category that gets an automatic pay average; 20 is the least the measured bound on combining published figures holds for); a whole number from 0 to 1000 for the others (percentages for the two review limits, days for termination_notice_days and pay_information_repeat_days).';

insert into bp_definition (bp_type, version, active, input_schema, steps) values
  ('request_pay_information', 1, true,
   '{"type":"object","required":["as_of","due_on"],"properties":{"as_of":{"type":"string","format":"date"},"due_on":{"type":"string","format":"date"}}}',
   '[{"key":"statement","type":"system","handler":"me_pay_information_request"},{"key":"hr_answer","type":"todo","role":"hr_partner","condition":"not_answered_automatically"}]');

-- ---------------------------------------------------------------------------------------------------------------
-- Who counts on a date: one row per person. rpt_headcount_on has a row per employment, so a person with two jobs in
-- a category would count twice toward the minimum of five and twice in the average; the primary employment is taken
-- (0048's rpt_headcount_by does the same), and where a person has several marked primary, the earliest. Runs with
-- the caller's rights.
create function pay_information_cohort(p_on date default current_date)
returns table (person_id uuid, category_code text, currency text, legal_sex text, annual_base_pay numeric)
language sql stable security invoker as $$
  select distinct on (h.person_id) h.person_id, jc.category_code, h.pay_currency::text, s.legal_sex, h.annual_base_pay
  from rpt_headcount_on(p_on) h
  join job_profile_category jc on jc.job_profile_id = h.job_profile_id and jc.valid_during @> p_on
  join person_statutory s on s.person_id = h.person_id
  where h.is_primary and h.status in ('active', 'on_leave') and h.annual_base_pay is not null
    and s.legal_sex in ('female', 'male')
  order by h.person_id, h.hire_date, h.employment_id
$$;
comment on function pay_information_cohort(date) is
  'HR-018: the people counted in the category pay averages on a date, one row per person: the primary employment, active or on leave, with base pay, a job profile in a worker category and legal sex female or male recorded. Runs with the caller''s rights, so it returns only people whose pay and legal sex the caller may read.';

-- The documented query behind the averages. Runs with the caller's rights: a reader of pay and legal sex for
-- everyone gets the organisation's figures; anyone else gets figures over the rows they may read, as in the other
-- rpt views. Not passed through rpt_suppress, on purpose: every row counted is one the caller may select one by one
-- (pay and legal sex both), so a small cell tells them nothing they cannot already read, and the person in HR who
-- answers a routed request needs the true small counts to decide what can be said. What an employee sees is never
-- this function's output but the published figures below, which have their own, larger minimum.
create function rpt_category_pay_by_sex(p_on date default current_date)
returns table (as_of date, category_code text, currency text, legal_sex text, workers int, average_annual_base_pay numeric)
language sql stable security invoker as $$
  select p_on, c.category_code, c.currency, c.legal_sex, count(distinct c.person_id)::int, round(avg(c.annual_base_pay), 2)
  from pay_information_cohort(p_on) c
  group by c.category_code, c.currency, c.legal_sex
$$;
comment on function rpt_category_pay_by_sex(date) is
  'HR-018: average base pay by legal sex for each worker category of equal value (HR-017) on a date. Pay is base pay only, as a yearly amount (rpt_annualise: the rate times its periods in a year; hourly rates times 2080 times FTE); variable pay and benefits in kind are not included. Counts people, not jobs (pay_information_cohort: the primary employment, active or on leave on the date, with base pay and a job profile in a category, and legal sex female or male recorded); one row per category, currency and sex; workers is the number of people. Runs with the caller''s rights and is not small-cell suppressed: it covers only rows the caller may read one by one, and HR needs the true counts to answer a routed request. The pay information statement never shows this output directly: it shows the figure published for a month end (pay_information_average), which is this average over everyone, rounded by pay_information_round.';

-- ---------------------------------------------------------------------------------------------------------------
-- Published averages. One row per category, currency, sex and reference date, written the first time someone in
-- the category asks in the month after that date and never changed, so everyone who asks in the month reads the same
-- figures. A row is one of three things:
--   a new figure   average and marks set, figures_from = reference_date;
--   carried        the last new figure again (figures_from is its date), because fewer than the minimum number of
--                  people joined or left since some earlier new figure;
--   none           fewer than pay_information_auto_min() people on the reference date: no average, the request goes
--                  to HR.
create table pay_information_average (
  id uuid primary key default gen_random_uuid(),
  category_code text not null,
  currency text not null,
  legal_sex text not null check (legal_sex in ('female', 'male')),
  reference_date date not null,
  average_annual_base_pay numeric(14,2),
  figures_from date,
  member_marks text[],
  published_at timestamptz not null default now(),
  unique (category_code, currency, legal_sex, reference_date),
  check ((average_annual_base_pay is null) = (figures_from is null)),
  check (figures_from <= reference_date),
  check ((member_marks is not null) = (figures_from is not distinct from reference_date)));
comment on table pay_information_average is 'HR-018 (owner: HR): the average base pay published for a worker category, currency and legal sex for a month-end reference date, as shown on pay information statements; only a group of at least pay_information_auto_min() people (20) has one. Stored once per reference date so everyone who asks in the following month reads the same figure; a new figure is published only when at least core_suppression_min() people joined or left since every earlier one (pay changes do not count), otherwise the last is carried forward. No person ids and no individual pay. core_app cannot select it.';
comment on column pay_information_average.id is 'Surrogate key; also the salt of the row''s marks.';
comment on column pay_information_average.category_code is 'The worker category (worker_category.code).';
comment on column pay_information_average.currency is 'The currency of the pay averaged.';
comment on column pay_information_average.legal_sex is 'The group: female or male (person_statutory.legal_sex of the people counted).';
comment on column pay_information_average.reference_date is 'The month end the row was published for: the last day of the month before the requests it serves.';
comment on column pay_information_average.average_annual_base_pay is 'The published average yearly base pay of the group, rounded by pay_information_round; null when the group had fewer than pay_information_auto_min() people on the reference date.';
comment on column pay_information_average.figures_from is 'The reference date the average was worked out for: the row''s own for a new figure, an earlier one when the figure is carried forward; null with no average.';
comment on column pay_information_average.member_marks is 'For a new figure: one one-way mark (md5 of this row''s id and the person id) per person counted, used only to count who joined or left before the next figure is published. Null on carried rows.';
comment on column pay_information_average.published_at is 'When the row was written: the first request from the category after the reference date.';
alter table pay_information_average enable row level security;
alter table pay_information_average force row level security;
revoke all on pay_information_average from public;

create function pay_information_reference_date(p_asked date default current_date) returns date language sql immutable as $$
  select (date_trunc('month', p_asked) - interval '1 day')::date
$$;
comment on function pay_information_reference_date(date) is 'HR-018: the date the averages on a statement asked for on p_asked describe: the last day of the month before, so everyone who asks in one month reads figures for the same date.';

-- The rounding is what bounds a sum over several published figures (the header has the measured numbers): at 100
-- a four-figure sum over groups of 20+ still came within 1,100 of one person's pay on average; at 1000, 6,400,
-- no better than guessing the average.
create function pay_information_round_to() returns int language sql immutable as $$ select 1000 $$;
comment on function pay_information_round_to() is 'HR-018: the step a published average is rounded to: 1000 of the currency. Chosen so that a sum over several published figures of 20 or more people each misses one person''s pay by thousands.';

create function pay_information_round(p_amount numeric) returns numeric language sql immutable as $$
  select round(round(p_amount, 2) / pay_information_round_to()) * pay_information_round_to()
$$;
comment on function pay_information_round(numeric) is 'HR-018: how a published average is rounded: to the nearest pay_information_round_to() (1000) of the currency.';

create function pay_information_auto_min() returns int language sql stable as $$
  select greatest(core_suppression_min(), (select value from hr_event_setting where key = 'pay_information_auto_min'))
$$;
comment on function pay_information_auto_min() is 'HR-018: the smallest group of one sex in a category (distinct people, primary employment) that gets an automatic pay average: hr_event_setting pay_information_auto_min (20; the setting''s check refuses less, since the measured bound on combining published figures is for groups of 20 or more), never under core_suppression_min(). A smaller group''s request goes to a person in HR.';

-- Publishes the figures of one category and currency for a reference date, once. Called by the request under the
-- requester's transaction; reads everyone (definer), writes only this table.
create function pay_information_publish(p_category text, p_currency text, p_ref date) returns void
language plpgsql volatile security definer as $$
declare
  k int := core_suppression_min(); auto_min int := pay_information_auto_min(); sex text; n int; mean numeric; ids uuid[];
  j pay_information_average; last pay_information_average; fresh boolean; joined int; new_id uuid;
begin
  perform pg_advisory_xact_lock(hashtext('pay_information_average:' || p_category || ':' || p_currency));
  foreach sex in array array['female', 'male'] loop
    -- Already published for this date: it stands, whatever has been recorded since.
    continue when exists (select 1 from pay_information_average a
                          where a.category_code = p_category and a.currency = p_currency and a.legal_sex = sex
                            and a.reference_date = p_ref);
    select count(*)::int, avg(c.annual_base_pay), coalesce(array_agg(c.person_id), '{}')
      into n, mean, ids
    from pay_information_cohort(p_ref) c
    where c.category_code = p_category and c.currency = p_currency and c.legal_sex = sex;
    -- A small group gets no automatic figure: with few people in each figure, a sum over several figures leaves one
    -- person's pay within a rounding error that is small too. HR answers by hand.
    if n < auto_min then
      insert into pay_information_average (category_code, currency, legal_sex, reference_date)
      values (p_category, p_currency, sex, p_ref);
      continue;
    end if;
    -- A new figure only when the group is at least k people away from every figure published before: people who
    -- joined it plus people who left it. Checked against all of them, not just the last, so that two figures
    -- published some months apart cannot differ by one person either. Pay changes of people who stayed are not
    -- counted, however many or large: a one-cent restatement or a raise everyone knows (indexation) would otherwise
    -- make up the number around a single joiner, whose pay then falls out of the two figures.
    fresh := true;
    for j in select * from pay_information_average a
             where a.category_code = p_category and a.currency = p_currency and a.legal_sex = sex
               and a.member_marks is not null and a.reference_date < p_ref loop
      select count(*) filter (where md5(j.id::text || m.person::text) <> all (j.member_marks)) into joined
      from unnest(ids) m(person);
      -- left = those marked then who are not counted now
      if joined + (cardinality(j.member_marks) - (n - joined)) < k then
        fresh := false;
        exit;
      end if;
    end loop;
    if fresh then
      new_id := gen_random_uuid();
      insert into pay_information_average (id, category_code, currency, legal_sex, reference_date, average_annual_base_pay,
                                           figures_from, member_marks)
      select new_id, p_category, p_currency, sex, p_ref, pay_information_round(mean), p_ref,
             array_agg(md5(new_id::text || m.person::text))
      from unnest(ids) m(person);
    else
      select * into last from pay_information_average a
      where a.category_code = p_category and a.currency = p_currency and a.legal_sex = sex
        and a.member_marks is not null and a.reference_date < p_ref
      order by a.reference_date desc limit 1;
      insert into pay_information_average (category_code, currency, legal_sex, reference_date, average_annual_base_pay, figures_from)
      values (p_category, p_currency, sex, p_ref, last.average_annual_base_pay, last.reference_date);
    end if;
  end loop;
end $$;
comment on function pay_information_publish(text, text, date) is 'HR-018: writes the published averages of one category and currency for a reference date if they are not there yet: for each sex a new figure (at least pay_information_auto_min() people, and at least core_suppression_min() joined or left since every earlier figure; pay changes do not count), the last figure carried forward, or none (fewer than pay_information_auto_min() people). Owner only; called by me_pay_information_request.';

-- ---------------------------------------------------------------------------------------------------------------
create table pay_information_request (
  id uuid primary key default gen_random_uuid(),
  bp_instance_id uuid not null unique references bp_instance,
  person_id uuid not null references person,
  employment_id uuid not null references employment,
  requested_at timestamptz not null default now(),
  as_of date not null,
  due_on date not null,
  status text not null check (status in ('with_hr', 'answered')),
  hr_task_id uuid references bp_task,
  answered_at timestamptz,
  answered_by_kind text check (answered_by_kind in ('automatic', 'person')),
  answered_by_person_id uuid references person,
  answer_event_id bigint references event_log,
  check (due_on > as_of),
  check ((status = 'answered') = (answered_at is not null and answered_by_kind is not null and answer_event_id is not null)),
  check ((answered_by_kind = 'person') = (answered_by_person_id is not null)));
create index pay_information_request_person on pay_information_request (person_id, requested_at desc);
create unique index pay_information_request_one_open on pay_information_request (person_id) where status = 'with_hr';
comment on table pay_information_request is 'HR-018 (owner: HR): one row per pay information request by an employee: when it was made, when the answer is due, and who or what answered. No pay figures. Written only by me_pay_information_request and hr_pay_information_answer.';
comment on column pay_information_request.id is 'Surrogate key.';
comment on column pay_information_request.bp_instance_id is 'The request_pay_information process.';
comment on column pay_information_request.person_id is 'Who asked: always the signed-in person, about themselves.';
comment on column pay_information_request.employment_id is 'Their primary employment when they asked.';
comment on column pay_information_request.requested_at is 'When the request was made.';
comment on column pay_information_request.as_of is 'The date the statement describes: the day of the request.';
comment on column pay_information_request.due_on is 'The day by which it must be answered: the request date plus hr_event_setting pay_information_due_months.';
comment on column pay_information_request.status is 'answered, or with_hr while a person in HR has it to answer.';
comment on column pay_information_request.hr_task_id is 'The inbox to-do for HR, when the request was not answered automatically.';
comment on column pay_information_request.answered_at is 'When it was answered in full.';
comment on column pay_information_request.answered_by_kind is 'automatic (the statement function) or person (someone in HR).';
comment on column pay_information_request.answered_by_person_id is 'The person in HR who answered; null for an automatic answer.';
comment on column pay_information_request.answer_event_id is 'The pay_information.answered event.';

create table pay_information_statement (
  request_id uuid primary key references pay_information_request,
  statement jsonb not null check (jsonb_typeof(statement) = 'object'),
  category_code text,
  routed_reason text check (routed_reason in ('small_cohort', 'no_base_pay', 'no_category')),
  hr_answer text check (length(btrim(hr_answer)) between 20 and 4000));
comment on table pay_information_statement is 'HR-018 (owner: HR): the statement given for a pay information request and HR''s written answer. Pay data: core_app cannot select it; the person reads their own through me_pay_information().';
comment on column pay_information_statement.request_id is 'The request.';
comment on column pay_information_statement.statement is 'The statement as given: own pay, grade range and position, category, averages by sex when shown, as-of date and the definition of pay. Class compensation.';
comment on column pay_information_statement.category_code is 'The person''s worker category on the as-of date (worker_category.code), if any.';
comment on column pay_information_statement.routed_reason is 'Why the averages were not given automatically (small_cohort, no_base_pay, no_category); null when they were. Shown to HR only, never to the person.';
comment on column pay_information_statement.hr_answer is 'What the person in HR wrote in answer. Class compensation: it may quote pay.';

alter table pay_information_request enable row level security;
alter table pay_information_request force row level security;
alter table pay_information_statement enable row level security;
alter table pay_information_statement force row level security;
revoke all on pay_information_request, pay_information_statement from public;
grant select on pay_information_request to core_app;
-- Your own requests; or, for an HR partner or HR admin, those of people whose employment record you may read.
create policy pay_information_request_read on pay_information_request for select to core_app using (
  person_id = core_person_id()
  or ((select core_has_role('hr_partner') or core_has_role('hr_admin'))
      and ((select core_reads_all('employment')) or person_id in (select core_readable_people('employment')))));

-- Rows change only inside the two functions below (a marker for their transaction, never granted), and never in a
-- load: a statement is something the system or a named person said on a day. They are deleted only by the erasure
-- of the person who asked (core_erase, at the end of this file), whose marker names that person.
create unlogged table pay_information_writing (xact bigint primary key, erasing uuid);
alter table pay_information_writing enable row level security;
revoke all on pay_information_writing from public;
comment on table pay_information_writing is 'HR-018: set by the pay information functions, and by the erasure of a person, for their own transaction; the request and statement rows refuse any other writer.';
comment on column pay_information_writing.xact is 'The transaction id.';
comment on column pay_information_writing.erasing is 'Null while a request is made or answered. During an erasure, the person being erased: the only person whose requests and statements may then be deleted, and nothing may be written.';

create function pay_information_guard() returns trigger language plpgsql security definer as $$
declare asker uuid;
begin
  if tg_op = 'DELETE' then
    -- Only the erasure of the person who asked: its marker names them, and only core_erase writes one.
    if tg_table_name = 'pay_information_request' then
      asker := old.person_id;
    else
      select r.person_id into asker from pay_information_request r where r.id = old.request_id;
    end if;
    if exists (select 1 from pay_information_writing m where m.xact = txid_current() and m.erasing = asker) then
      return old;
    end if;
    raise exception '%: a request and its statement are kept until the person who asked is erased', tg_table_name
      using errcode = 'insufficient_privilege';
  end if;
  if not exists (select 1 from pay_information_writing m where m.xact = txid_current() and m.erasing is null) then
    raise exception '%: written only by me_pay_information_request() and hr_pay_information_answer()', tg_table_name
      using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger pay_information_request_guard before insert or update or delete on pay_information_request
  for each row execute function pay_information_guard();
create trigger pay_information_statement_guard before insert or update or delete on pay_information_statement
  for each row execute function pay_information_guard();

-- The HR to-do is done only by answering: inbox_decide(task, 'done') alone would close the process with no answer.
create function pay_information_task_guard() returns trigger language plpgsql security definer as $$
begin
  if new.status is distinct from old.status and new.status = 'done' and new.step_key = 'hr_answer'
     and exists (select 1 from bp_instance i where i.id = new.bp_instance_id and i.bp_type = 'request_pay_information')
     and not exists (select 1 from pay_information_request r where r.hr_task_id = new.id and r.status = 'answered') then
    raise exception 'pay information: answer the request with hr_pay_information_answer(), which closes this task'
      using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger bp_task_pay_information_answer before update of status on bp_task
  for each row execute function pay_information_task_guard();

-- ---------------------------------------------------------------------------------------------------------------
-- What the person sees of one of their requests. The same shape whether or not it went to HR, and no reason.
create function pay_information_view(r pay_information_request) returns jsonb language sql stable security definer as $$
  select s.statement || jsonb_build_object(
    'request_id', r.id, 'status', r.status, 'requested_at', r.requested_at, 'as_of', r.as_of, 'due_on', r.due_on,
    'answered_at', r.answered_at, 'answered_by', r.answered_by_kind,
    'answered_by_name', (select p.preferred_name from person p where p.id = r.answered_by_person_id),
    'hr_answer', s.hr_answer,
    'averages_note', case when s.statement -> 'averages' <> 'null' then null
                          when r.status = 'answered' then 'A person in HR answered this part: see hr_answer.'
                          else format('A person in HR will answer this part by %s.', r.due_on) end)
  from pay_information_statement s where s.request_id = r.id
$$;
comment on function pay_information_view(pay_information_request) is 'HR-018: one request as its person sees it: the statement, the due date, who or what answered, and HR''s written answer. Never the reason it went to HR.';

create function pay_information_definition() returns text language sql immutable as $$
  select 'Base pay only, as a yearly amount: the rate times its periods in a year (an hourly rate times 2080 hours '
      || 'times FTE). Variable pay, one-time payments and benefits in kind are not included.'
$$;
comment on function pay_information_definition() is 'HR-018: the definition of pay the statement and rpt_category_pay_by_sex use, in words.';

create function me_pay_information_request(p_person uuid default null, p_dry_run boolean default true) returns jsonb
language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id(); emp uuid; r pay_information_request; due date; today date := current_date;
  own record; cat record; ref date; f_avg numeric; f_from date; m_avg numeric; m_from date; reason text; averages jsonb; stmt jsonb; inst uuid; ev bigint;
  task uuid; hr record; who person;
begin
  if me is null then
    raise exception 'me_pay_information_request: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  -- Someone else's statement: nothing, whoever asks and whether or not the person exists.
  if p_person is not null and p_person <> me then
    return null;
  end if;
  select e.id into emp from employment e where e.person_id = me and e.status in ('active', 'on_leave')
  order by e.is_primary desc, e.hire_date limit 1;
  if emp is null then
    raise exception 'me_pay_information_request: you have no current employment' using errcode = 'invalid_parameter_value';
  end if;
  due := (today + make_interval(months => (select value from hr_event_setting where key = 'pay_information_due_months')))::date;
  if coalesce(p_dry_run, true) then
    return jsonb_build_object('dry_run', true, 'as_of', today, 'due_on', due, 'pay_definition', pay_information_definition(),
      'summary', format('Ask for your pay information as of %s: your pay level, your grade range and where you sit in it, '
                        'and the average pay of women and of men in your category of work. You get a statement at once; '
                        'any part that needs a person is answered by %s.', today, due));
  end if;
  if core_via_agent() is not null then
    raise exception 'me_pay_information_request: an agent session can preview this request only; ask for it yourself on your own page'
      using errcode = 'insufficient_privilege';
  end if;
  perform pg_advisory_xact_lock(hashtext('pay_information:' || me));
  -- One open request at a time, and a repeat soon after returns the earlier statement.
  select * into r from pay_information_request x
  where x.person_id = me
    and (x.status = 'with_hr'
         or x.requested_at > now() - make_interval(days => (select value from hr_event_setting where key = 'pay_information_repeat_days')))
  order by x.requested_at desc limit 1;
  if r.id is not null then
    return pay_information_view(r) || jsonb_build_object('dry_run', false, 'repeated', true);
  end if;

  -- Own base pay today against its grade.
  select c.amount, c.currency::text currency, c.frequency, rpt_annualise(c.amount, c.frequency, a.fte) annual, c.pay_grade,
         g.currency::text grade_currency, rpt_annualise(g.min_amount, g.frequency) gmin, rpt_annualise(g.mid_amount, g.frequency) gmid,
         rpt_annualise(g.max_amount, g.frequency) gmax
    into own
  from compensation c
  left join assignment a on a.employment_id = c.employment_id and a.valid_during @> today and upper_inf(a.recorded_during)
  left join pay_grade g on g.code = c.pay_grade
  where c.employment_id = emp and c.component = 'base' and c.valid_during @> today and upper_inf(c.recorded_during);
  select x.category_code code, x.category_name as name into cat from employment_category_as_of(today) x where x.employment_id = emp;
  -- The averages are the figures published for the month end before today: stored the first time anyone in the
  -- category asks this month, and the same for everyone who asks in it.
  ref := pay_information_reference_date(today);
  if own.annual is not null and cat.code is not null then
    perform pay_information_publish(cat.code, own.currency, ref);
    select a.average_annual_base_pay, a.figures_from into f_avg, f_from from pay_information_average a
    where a.category_code = cat.code and a.currency = own.currency and a.legal_sex = 'female' and a.reference_date = ref;
    select a.average_annual_base_pay, a.figures_from into m_avg, m_from from pay_information_average a
    where a.category_code = cat.code and a.currency = own.currency and a.legal_sex = 'male' and a.reference_date = ref;
  end if;
  reason := case when own.annual is null then 'no_base_pay'
                 when cat.code is null then 'no_category'
                 when f_avg is null or m_avg is null then 'small_cohort' end;
  if reason is null then
    averages := jsonb_build_object('female', f_avg, 'male', m_avg, 'currency', own.currency,
      'as_of', ref, 'female_as_of', f_from, 'male_as_of', m_from, 'rounded_to', pay_information_round_to(),
      'note', format('Averages are published for the end of each month, only for a group of at least %s people, and rounded to '
                     'the nearest %s, so each may be up to %s away from the exact average. A figure is kept from an earlier '
                     'month end (see female_as_of and male_as_of) until at least %s people have joined the group or left it. '
                     'These steps keep an estimate of one colleague''s pay made by comparing statements rough, usually '
                     'thousands out; they do not make such an estimate impossible.',
                     pay_information_auto_min(), pay_information_round_to(), pay_information_round_to() / 2,
                     core_suppression_min()),
      'source', format('select legal_sex, pay_information_round(average_annual_base_pay) as average_annual_base_pay from rpt_category_pay_by_sex(date %L) '
                       'where category_code = %L and currency = %L and legal_sex = ''female'' union all '
                       'select legal_sex, pay_information_round(average_annual_base_pay) as average_annual_base_pay from rpt_category_pay_by_sex(date %L) '
                       'where category_code = %L and currency = %L and legal_sex = ''male''',
                       f_from, cat.code, own.currency, m_from, cat.code, own.currency));
  end if;
  stmt := jsonb_build_object(
    'title', 'Pay information statement', 'as_of', today, 'pay_definition', pay_information_definition(),
    'pay', case when own.annual is not null then jsonb_build_object('annual_base_pay', own.annual, 'currency', own.currency,
                                                                      'rate', own.amount, 'frequency', own.frequency) end,
    'grade', case when own.pay_grade is not null and own.gmin is not null then jsonb_build_object(
               'code', own.pay_grade, 'currency', own.grade_currency, 'min', own.gmin, 'mid', own.gmid, 'max', own.gmax,
               'position_in_range', case when own.currency = own.grade_currency and own.gmax > own.gmin
                                         then round((own.annual - own.gmin) / (own.gmax - own.gmin), 3) end,
               'position_note', '0 is the grade minimum, 1 the maximum.') end,
    'category', case when cat.code is not null then jsonb_build_object('code', cat.code, 'name', cat.name) end,
    'averages', averages);

  insert into pay_information_writing (xact) values (txid_current()) on conflict do nothing;
  inst := inbox_start('request_pay_information', 'person', me, jsonb_build_object('as_of', today, 'due_on', due), today);
  insert into pay_information_request (bp_instance_id, person_id, employment_id, as_of, due_on, status)
  values (inst, me, emp, today, due, 'with_hr') returning * into r;
  insert into pay_information_statement (request_id, statement, category_code, routed_reason)
  values (r.id, stmt, cat.code, reason);
  perform core_insert_event('pay_information.requested', 'person', me, today,
            jsonb_build_object('request_id', r.id, 'as_of', today, 'due_on', due), null, null, null, inst, null, null, null);
  if reason is null then
    ev := core_insert_event('pay_information.answered', 'person', me, today,
            jsonb_build_object('request_id', r.id, 'answered_by_kind', 'automatic', 'answered_by', 'me_pay_information_request (core 0079)',
                               'answered_by_person_id', null, 'answered_at', now(), 'as_of', today, 'due_on', due,
                               'averages_given', true),
            null, null, null, inst, null, null, null);
    update pay_information_request set status = 'answered', answered_at = now(), answered_by_kind = 'automatic', answer_event_id = ev
    where id = r.id returning * into r;
    update bp_instance set status = 'completed' where id = inst;
  else
    -- To an HR partner over the person (the HR owner when nobody holds the role), never the person themselves.
    select * into hr from hr_role_approver('hr_partner', array(select core_person_orgs(me)), array[me]);
    select * into who from person p where p.id = me;
    insert into bp_task (bp_instance_id, step_key, step_type, assignee_person_id, status, summary, waiting_on, owning_role,
                         due_at, fallback_reason)
    values (inst, 'hr_answer', 'todo', hr.assignee_person_id, 'open',
            format('Pay information request from %s (%s): answer by %s.', who.preferred_name, who.public_id, due),
            'hr_partner', 'hr_partner', (due + 1)::timestamp at time zone 'UTC', hr.fallback_reason)
    returning id into task;
    update pay_information_request set hr_task_id = task where id = r.id returning * into r;
  end if;
  delete from pay_information_writing where xact = txid_current();
  return pay_information_view(r) || jsonb_build_object('dry_run', false, 'repeated', false);
end $$;
comment on function me_pay_information_request(uuid, boolean) is
  'HR-018: the signed-in person asks for their own pay information (EU 2023/970 Art. 7). A dry run (the default) says what would be asked and the due date, with no pay. A submit returns the statement: own base pay as a yearly amount, the grade range and position in it, the category, and the average pay of women and of men in the category as published for the end of the month before (pay_information_average: the same figures for everyone who asks that month, only for a group of at least pay_information_auto_min() people (20), rounded to the nearest 1000, and renewed only when at least core_suppression_min() people have joined or left), with the dates and the definition of pay. When the averages cannot be given automatically (a sex under pay_information_auto_min() people, or data missing) it says a person in HR will answer and by when, and HR gets a to-do. Asked for anyone else it returns null. An agent session can only preview.';

create function me_pay_information(p_person uuid default null) returns jsonb language plpgsql stable security definer as $$
declare me uuid := core_person_id();
begin
  if me is null then
    raise exception 'me_pay_information: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if p_person is not null and p_person <> me then
    return null;
  end if;
  if core_via_agent() is not null then
    raise exception 'me_pay_information: an agent session cannot read a pay statement; open it yourself on your own page'
      using errcode = 'insufficient_privilege';
  end if;
  return (select coalesce(jsonb_agg(pay_information_view(r) order by r.requested_at desc), '[]')
          from pay_information_request r where r.person_id = me);
end $$;
comment on function me_pay_information(uuid) is 'HR-018: the signed-in person''s own pay information requests, newest first, each with its statement, due date, who or what answered and HR''s answer. Null for anyone else; refused in an agent session.';

-- ---------------------------------------------------------------------------------------------------------------
-- HR's side. May the caller answer this request: someone who may do its open to-do (the assignee or their delegate).
create function pay_information_mine_to_answer(p_request uuid) returns pay_information_request
language plpgsql stable security definer as $$
declare r pay_information_request; me uuid := core_person_id();
begin
  if me is null then
    raise exception 'pay information: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  select * into r from pay_information_request x where x.id = p_request;
  -- A request that is not yours to answer looks the same as one that does not exist.
  if r.id is null or r.status <> 'with_hr' or r.person_id = me or not (select a.allowed from inbox_access(r.hr_task_id, me) a) then
    raise exception 'pay information: no open request % for you to answer', p_request using errcode = 'no_data_found';
  end if;
  return r;
end $$;

create function hr_pay_information_request(p_request uuid) returns jsonb language plpgsql stable security definer as $$
declare
  r pay_information_request := pay_information_mine_to_answer(p_request); s pay_information_statement;
  ref date; cur text; published jsonb;
begin
  select * into s from pay_information_statement x where x.request_id = r.id;
  ref := pay_information_reference_date(r.as_of);
  cur := s.statement #>> '{pay,currency}';
  -- What is published for the category for the request's month end: the only averages an employee may be given.
  -- A row with no average is a group under pay_information_auto_min() on that date. In the person's own currency when they have
  -- pay on record, otherwise every currency published.
  select coalesce(jsonb_agg(jsonb_build_object('legal_sex', a.legal_sex, 'currency', a.currency,
                                               'average_annual_base_pay', a.average_annual_base_pay,
                                               'figures_from', a.figures_from, 'rounded_to', pay_information_round_to())
                            order by a.currency, a.legal_sex), '[]')
    into published
  from pay_information_average a
  where a.category_code = s.category_code and a.reference_date = ref and (cur is null or a.currency = cur);
  return jsonb_build_object('request_id', r.id, 'person_id', r.person_id, 'requested_at', r.requested_at, 'as_of', r.as_of,
    'due_on', r.due_on, 'days_remaining', r.due_on - current_date, 'overdue', current_date > r.due_on,
    'not_answered_automatically_because', s.routed_reason, 'category_code', s.category_code,
    'min_cohort', core_suppression_min(), 'auto_min', pay_information_auto_min(), 'pay_definition', pay_information_definition(),
    'averages_as_of', ref,
    'published', published,
    'query', format('select * from rpt_category_pay_by_sex(date %L) where category_code = %L', ref, s.category_code),
    'note', format('The person already has their own pay, grade range and position. For a group with a published average, quote only a figure listed '
            'under published, with the month end it describes (figures_from): those are the figures every colleague in the '
            'category is given, so your answer adds nothing to compare with a statement. A group with no published average '
            'has fewer than %s people (auto_min), so no figure is given automatically and that part of the answer is yours to '
            'write. Never give a figure for a group of fewer than %s people (min_cohort). For a group in between, any figure you '
            'give can be set against what colleagues were told before or are told later, and in a small group the difference '
            'can be one person''s pay: prefer words or a broad range, keep to what was said to others in the category, and when '
            'in doubt go through it in person without a figure. The query, run with your own rights (the '
            'read is logged), shows the unrounded averages and head counts so you can see why the request came to you; '
            'do not quote its output, since a fresh unrounded figure set against a published one can give away one '
            'colleague''s pay. Answer with hr_pay_information_answer().', pay_information_auto_min(), core_suppression_min()));
end $$;
comment on function hr_pay_information_request(uuid) is 'HR-018: for the person who holds its to-do: why a pay information request was not answered automatically, the category, the due date, the averages published for the category for the request''s month end (the rounded figures colleagues are given, each with the month end it describes; none for a group under pay_information_auto_min() people, which HR answers by hand) and a query for context. HR quotes the published figures, never the query''s fresh unrounded ones. No individual pay.';

create function hr_pay_information_answer(p_request uuid, p_answer text, p_dry_run boolean default true) returns jsonb
language plpgsql volatile security definer as $$
declare r pay_information_request := pay_information_mine_to_answer(p_request); me uuid := core_person_id(); ev bigint;
begin
  if length(btrim(coalesce(p_answer, ''))) not between 20 and 4000 then
    raise exception 'hr_pay_information_answer: write the answer (20 to 4000 characters)' using errcode = 'invalid_parameter_value';
  end if;
  if coalesce(p_dry_run, true) then
    return jsonb_build_object('ok', true, 'dry_run', true, 'request_id', r.id, 'due_on', r.due_on,
      'summary', format('Answer the pay information request due %s. The person will read your answer on their own page.', r.due_on));
  end if;
  if core_via_agent() is not null then
    raise exception 'hr_pay_information_answer: an agent session can preview only; the person in HR answers' using errcode = 'insufficient_privilege';
  end if;
  insert into pay_information_writing (xact) values (txid_current()) on conflict do nothing;
  update pay_information_statement set hr_answer = btrim(p_answer) where request_id = r.id;
  ev := core_insert_event('pay_information.answered', 'person', r.person_id, current_date,
          jsonb_build_object('request_id', r.id, 'answered_by_kind', 'person', 'answered_by_person_id', me,
                             'answered_by', (select p.public_id from person p where p.id = me), 'answered_at', now(),
                             'as_of', r.as_of, 'due_on', r.due_on, 'late', current_date > r.due_on),
          null, null, null, r.bp_instance_id, null, null, null);
  update pay_information_request set status = 'answered', answered_at = now(), answered_by_kind = 'person',
                                     answered_by_person_id = me, answer_event_id = ev
  where id = r.id;
  delete from pay_information_writing where xact = txid_current();
  -- Closes the to-do and, with it, the process (the inbox records who did it, and for whom when delegated).
  perform inbox_decide(r.hr_task_id, 'done', null);
  return jsonb_build_object('ok', true, 'dry_run', false, 'request_id', r.id, 'event_id', ev, 'answered_by', me,
                            'late', current_date > r.due_on);
end $$;
comment on function hr_pay_information_answer(uuid, text, boolean) is 'HR-018: the person who holds its to-do answers a pay information request in writing (dry run by default). Writes the pay_information.answered event naming them, marks the request answered and closes the to-do. Never the requester, never an agent.';

-- A request outlives its requester's job. Terminate (0064) cancels the processes a leaver started, except those of
-- a type with a decision hook; without one the process was cancelled and the request stayed with_hr for ever: never
-- answerable (the to-do was cancelled), always overdue, and blocking any later request by the same person. The hook
-- keeps the process and HR's to-do open, so the answer is still due and still given. The handler itself only refuses:
-- the to-do is closed by hr_pay_information_answer() as 'done', which calls no hook, and it is not something to
-- approve, deny or send back.
create function pay_information_no_decision(p_task uuid) returns void language plpgsql security definer as $$
begin
  raise exception 'pay information: answer the request with hr_pay_information_answer(); its to-do is not approved, denied or sent back'
    using errcode = 'insufficient_privilege';
end $$;
comment on function pay_information_no_decision(uuid) is 'HR-018: decision hook for the hr_answer step of request_pay_information. Refuses a decision (the to-do is closed only by answering). Its registration is what keeps a request open when its requester leaves: 0064 does not cancel a leaver''s processes of a type with a hook.';
do $$ begin
  execute format('alter function pay_information_no_decision(uuid) set search_path = %I, pg_temp', current_schema());
end $$;
revoke execute on function pay_information_no_decision(uuid) from public;
insert into bp_decision_hook (bp_type, step_key, handler, purpose) values
  ('request_pay_information', 'hr_answer', 'pay_information_no_decision(uuid)'::regprocedure,
   'Keeps a pay information request and its HR to-do open when the requester leaves (the answer is still due); refuses any decision on the to-do other than answering it.');

-- Open requests by days remaining, overdue first. Row security on pay_information_request applies to the reader.
create view rpt_pay_information_open with (security_invoker = true) as
select r.id as request_id, r.person_id, r.requested_at, r.as_of, r.due_on, r.due_on - current_date as days_remaining,
       current_date > r.due_on as overdue, r.hr_task_id
from pay_information_request r
where r.status = 'with_hr'
order by r.due_on, r.requested_at;
comment on view rpt_pay_information_open is 'HR-018: pay information requests waiting for a person in HR, by days remaining (overdue first), for the requests the reader may see: their own, or as an HR partner or admin those of people whose employment they read.';
comment on column rpt_pay_information_open.request_id is 'The request (pay_information_request.id).';
comment on column rpt_pay_information_open.person_id is 'Who asked.';
comment on column rpt_pay_information_open.requested_at is 'When they asked.';
comment on column rpt_pay_information_open.as_of is 'The date the statement describes.';
comment on column rpt_pay_information_open.due_on is 'The day by which it must be answered.';
comment on column rpt_pay_information_open.days_remaining is 'Days until due_on; negative when overdue.';
comment on column rpt_pay_information_open.overdue is 'True when today is past due_on.';
comment on column rpt_pay_information_open.hr_task_id is 'The inbox to-do that holds it.';
grant select on rpt_pay_information_open to core_app;

-- ---------------------------------------------------------------------------------------------------------------
-- Erasure (SEC-011). A statement holds the person's own pay and HR's free-text answer, and nothing else deleted it:
-- the guard above refused every delete, and the erasure knew nothing of these tables. The scope and the erase as
-- they stand run unchanged inside these wrappers, called by name, so it does not matter which other migrations have
-- wrapped them before this one or wrap them after it.
-- * Scope: the person's requests are counted. No hold of its own is needed: a request still with HR is an open
--   process about the person, which holds the erasure already (open_process), and a request needs an employment,
--   which holds it for core_retention_employment_years() after it ends (security/privacy/retention.csv).
-- * Erase: the person's statements and requests are deleted, statements first. Their process, its task and the
--   pay_information events are about the person and are emptied by the erasure as it stood. Requests the erased
--   person answered for others stay: they are the other person's record, and name the answerer by id only.
alter function core_erase_scope(text, uuid) rename to core_erase_scope_before_pay_information;
comment on function core_erase_scope_before_pay_information(text, uuid) is
  'SEC-011: the erasure scope as it stood before this wrap. core_erase_scope calls it and adds a person''s pay information requests.';

create function core_erase_scope(p_kind text, p_id uuid, out holds jsonb, out counts jsonb, out people uuid[],
                                 out employments uuid[], out instances uuid[], out events bigint[], out sods bigint[],
                                 out subjects uuid[], out names text[])
language plpgsql stable security definer as $$
begin
  select b.holds, b.counts, b.people, b.employments, b.instances, b.events, b.sods, b.subjects, b.names
    into holds, counts, people, employments, instances, events, sods, subjects, names
  from core_erase_scope_before_pay_information(p_kind, p_id) b;
  if p_kind <> 'person' then
    return;
  end if;
  counts := counts || jsonb_build_object('pay_information_requests',
    (select count(*) from pay_information_request r where r.person_id = p_id));
end $$;
comment on function core_erase_scope(text, uuid) is
  'SEC-011: what an erasure of a person or a rejected candidate''s hire process would touch, and the holds that refuse it, with a person''s pay information requests counted (HR-018): each goes with its statement. A request still with HR is an open process, which holds the erasure. Internal to core_erase_plan and core_erase.';

alter function core_erase(text, uuid, text, text) rename to core_erase_before_pay_information;
revoke execute on function core_erase_before_pay_information(text, uuid, text, text) from core_app;
comment on function core_erase_before_pay_information(text, uuid, text, text) is
  'SEC-011: the erasure as it stood before this wrap. Called only by core_erase, which also deletes the person''s pay information requests and statements.';

create function core_erase(p_kind text, p_id uuid, p_reason text, p_token text) returns jsonb
language plpgsql volatile security definer as $$
declare res jsonb;
begin
  res := core_erase_before_pay_information(p_kind, p_id, p_reason, p_token);
  if p_kind = 'person' then
    insert into pay_information_writing (xact, erasing) values (txid_current(), p_id)
    on conflict (xact) do update set erasing = excluded.erasing;
    delete from pay_information_statement s using pay_information_request r where r.id = s.request_id and r.person_id = p_id;
    delete from pay_information_request r where r.person_id = p_id;
    delete from pay_information_writing where xact = txid_current();
  end if;
  return res;
end $$;
comment on function core_erase(text, uuid, text, text) is
  'SEC-011: erases a person, or a rejected candidate''s hire process, after core_erase_plan: a privacy officer, as a person, never an agent, never their own record or one they acted in, with a reason that does not name them and the plan''s token; refused while any hold stands. Writes person.erased or candidate.erased with the counts and the erased log rows, and a row in erasure_register. A person''s pay information requests and statements are deleted (HR-018).';
do $$ declare f text; begin
  foreach f in array array['core_erase_scope(text, uuid)', 'core_erase(text, uuid, text, text)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function core_erase(text, uuid, text, text) to core_app;

do $$ declare f text; begin
  foreach f in array array['rpt_category_pay_by_sex(date)', 'pay_information_cohort(date)', 'pay_information_reference_date(date)',
                           'pay_information_round(numeric)', 'pay_information_round_to()', 'pay_information_auto_min()', 'pay_information_publish(text, text, date)', 'pay_information_guard()', 'pay_information_task_guard()',
                           'pay_information_view(pay_information_request)', 'pay_information_definition()',
                           'me_pay_information_request(uuid, boolean)', 'me_pay_information(uuid)',
                           'pay_information_mine_to_answer(uuid)', 'hr_pay_information_request(uuid)',
                           'hr_pay_information_answer(uuid, text, boolean)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function rpt_category_pay_by_sex(date), pay_information_cohort(date), pay_information_reference_date(date),
  pay_information_round(numeric), pay_information_round_to(), pay_information_auto_min(), pay_information_definition(), me_pay_information_request(uuid, boolean),
  me_pay_information(uuid), hr_pay_information_request(uuid), hr_pay_information_answer(uuid, text, boolean) to core_app;
