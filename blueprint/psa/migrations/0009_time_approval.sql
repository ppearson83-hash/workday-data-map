-- PSA migration 0009 (PSA-004): approving time by rule.
--
-- Submitted time (0004) is routed once a week by time_route(week): every entry is checked against the time rules in
-- time_rule (rows, not code paths: not assigned, over the planned hours, weekend, over the daily limit, closed period,
-- over the amount limit). Entries are grouped per project and approver into one psa_time_approval process with one
-- approval task in the shared inbox (HR-003), never one task per timesheet. The project manager approves; their own
-- time on their own project goes to their own manager (HR-026 resolve_approver), and nobody ever approves an entry of
-- theirs, directly or as a delegate.
--
-- Whether an entry that passes every rule completes without a person is read from time_approval_policy, which mirrors
-- the SEC-002 row psa/review_project_time in security/autonomy/commands.csv (draft_only: a person approves) and the rule
-- R-TIME-001 in rules.csv. Only when that row is rule_completed, and not switched off, does a passing entry complete by
-- the rule; it then records the rule id and version, the plain-language reason, the amount limit applied and the named
-- person exceptions go to, and is sampled for human review at the rule's rate (PSA-019 reads these fields).
--
-- An exception or a rejection shows the worker the rule's name, its reason in plain words and a corrected draft.
-- resubmit_time(entry) sends the corrected entry back in one call, linked to the original, to a person.
-- v_time_approval_evidence returns, for any approved entry, who or what approved it and on what basis.

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- The rules, as data. The check for each rule_key is in time_entry_checks(); its name, wording, version, parameters
-- and whether it runs are here, so a change of wording or limit is an update, not a deployment. While any rule is
-- switched off, nothing completes by rule (a person approves), and the amount limit is enforced whatever its row says.
CREATE TABLE time_rule (
  rule_key         text PRIMARY KEY CHECK (rule_key ~ '^TIME-[A-Z-]+$'),
  version          integer NOT NULL DEFAULT 1 CHECK (version > 0),
  name             text NOT NULL,
  reason_template  text NOT NULL,                 -- shown to the worker and the approver; {placeholders} from the facts
  advice_template  text NOT NULL,                 -- what the worker can do, with the corrected draft
  params           jsonb NOT NULL DEFAULT '{}',
  active           boolean NOT NULL DEFAULT true,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE time_rule IS 'PSA-004: deterministic time rules as rows (name, plain-language reason, advice, parameters, on or off). No model is in the decision. Workday: no catalog table (gap).';

INSERT INTO time_rule (rule_key, name, reason_template, advice_template, params) VALUES
  ('TIME-NOT-ASSIGNED', 'Not assigned to the project',
   'You are not assigned to {project}, so {approver} has to accept this time.',
   'Ask {approver} to add you to {project}, or move these hours to a project you are assigned to.', '{}'),
  ('TIME-OVER-PLANNED', 'Over the planned hours',
   '{hours_week} hours on {project} in the week of {week} is more than the {planned} hours planned for you.',
   'Resubmit with {corrected_hours} hours, or ask {approver} to raise the plan.', '{}'),
  ('TIME-WEEKEND', 'Weekend work',
   '{date} is a {day_name}, and time on a weekend needs {approver} to agree.',
   'If the work was done in the week, resubmit it on {friday}.', '{"days": [6, 7]}'),
  ('TIME-DAILY-LIMIT', 'Over the daily limit',
   '{hours_day} hours on {date} is more than your scheduled {limit} hours a day.',
   'Resubmit with {corrected_hours} hours.', '{"default_hours_per_day": 7.5}'),
  ('TIME-CLOSED-PERIOD', 'Closed period',
   '{date} is in a closed period ({period}), so the time cannot be approved there.',
   'Resubmit it on {next_open}, the first open day, as a late entry.', '{}'),
  ('TIME-NO-RATE', 'No bill rate',
   'There is no bill rate for this billable time on {project}, so its value cannot be checked against the limit.',
   'Ask {approver} to check your role and the rate card for {project}.', '{}'),
  ('TIME-AMOUNT-LIMIT', 'Over the amount limit',
   'The billable value {value} is over the {amount_limit} a rule may approve, so a person decides.',
   'Nothing to correct: {approver} decides.', '{}');

-- Time periods. A closed period takes no more approvals; correct time into an open one.
CREATE TABLE time_period (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  period_start  date NOT NULL,
  period_end    date NOT NULL,
  status        text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
  closed_at     timestamptz,
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now(),
  CHECK (period_end >= period_start),
  CHECK ((status = 'closed') = (closed_at IS NOT NULL)),
  EXCLUDE USING gist (daterange(period_start, period_end, '[]') WITH &&)
);
COMMENT ON TABLE time_period IS 'PSA-004: time periods, open or closed. Time dated in a closed period is an exception (TIME-CLOSED-PERIOD). Workday: time period (period schedule).';

-- The autonomy policy for the approval step, mirrored from security/autonomy (a test keeps them equal).
CREATE TABLE time_approval_policy (
  command_id          text PRIMARY KEY CHECK (command_id = 'psa/review_project_time'),
  tier                text NOT NULL CHECK (tier IN ('draft_only', 'rule_completed', 'human_only')),
  rule_id             text NOT NULL,
  rule_version        integer NOT NULL CHECK (rule_version > 0),
  threshold           text NOT NULL,
  amount_limit        numeric(18,2) NOT NULL CHECK (amount_limit >= 0),
  accountable_role    text NOT NULL,
  exception_route     text NOT NULL,
  review_sample_rate  numeric(4,3) NOT NULL CHECK (review_sample_rate BETWEEN 0 AND 1),
  switched_off        boolean NOT NULL DEFAULT false,   -- the rule's kill switch (AUTONOMY_OFF_R-TIME-001)
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE time_approval_policy IS 'PSA-004: the SEC-002 tier for approving time (security/autonomy/commands.csv psa/review_project_time) and rule R-TIME-001 (rules.csv). draft_only means a person approves every entry. Workday: no catalog table (gap).';
INSERT INTO time_approval_policy (command_id, tier, rule_id, rule_version, threshold, amount_limit, accountable_role,
                                  exception_route, review_sample_rate)
VALUES ('psa/review_project_time', 'draft_only', 'R-TIME-001', 1,
        'Hours per day at or under the worker''s scheduled hours, at most 40 a week, on an open project the worker is assigned to, in an open period',
        2000, 'Project Manager', 'Project time approval step: the Project Manager approves anything outside the threshold', 0.10);

-- A corrected entry points at the rejected one it replaces (at most one replacement each).
ALTER TABLE time_entry ADD COLUMN resubmits_time_entry_id uuid REFERENCES time_entry(id);
CREATE UNIQUE INDEX time_entry_resubmits_once ON time_entry (resubmits_time_entry_id) WHERE resubmits_time_entry_id IS NOT NULL;
COMMENT ON COLUMN time_entry.resubmits_time_entry_id IS 'PSA-004: the rejected entry this one corrects and replaces.';

-- One row per routed entry: how it was decided and on what basis. Written only by this migration's functions.
CREATE TABLE time_approval (
  time_entry_id        uuid PRIMARY KEY REFERENCES time_entry(id) ON DELETE CASCADE,
  bp_instance_id       uuid NOT NULL REFERENCES bp_instance(id),
  bp_task_id           uuid REFERENCES bp_task(id),          -- the step that decided it (the rule step or the approval)
  outcome              text NOT NULL CHECK (outcome IN ('waiting', 'rule_approved', 'person_approved', 'rejected')),
  checks               jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(checks) = 'array'),   -- rules that fired
  corrected            jsonb,                                -- a corrected draft the worker can resubmit
  advice               text,
  billable_value       numeric(18,2),                        -- null: billable with no bill rate (TIME-NO-RATE)
  rule_id              text,
  rule_version         integer,
  rule_reason          text,
  amount_limit         numeric(18,2),
  exception_person_id  uuid NOT NULL REFERENCES person(id),  -- the named person exceptions route to
  decided_by           uuid REFERENCES person(id),
  on_behalf_of_person_id uuid REFERENCES person(id),
  decided_at           timestamptz,
  reject_reason        text,
  sampled              boolean NOT NULL DEFAULT false,       -- picked for human review of the rule (PSA-019)
  sample_task_id       uuid REFERENCES bp_task(id),
  created_at           timestamptz NOT NULL DEFAULT now(),
  updated_at           timestamptz NOT NULL DEFAULT now(),
  CHECK (outcome <> 'rule_approved' OR (rule_id IS NOT NULL AND rule_version IS NOT NULL AND rule_reason IS NOT NULL
                                        AND amount_limit IS NOT NULL AND decided_by IS NULL AND decided_at IS NOT NULL)),
  CHECK (outcome <> 'person_approved' OR (decided_by IS NOT NULL AND decided_at IS NOT NULL AND rule_id IS NULL)),
  CHECK (outcome <> 'rejected' OR (reject_reason IS NOT NULL AND decided_at IS NOT NULL))
);
COMMENT ON TABLE time_approval IS 'PSA-004: how each routed time entry was decided: by rule R-TIME-001 (id, version, reason, amount limit, the person exceptions go to) or by a named person, or rejected with the rules that fired and a corrected draft. Workday: time block approval history (no catalog table: gap).';
CREATE INDEX time_approval_task_idx ON time_approval (bp_task_id);
CREATE INDEX time_approval_instance_idx ON time_approval (bp_instance_id);

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['time_rule', 'time_period', 'time_approval_policy', 'time_approval'] LOOP
    EXECUTE format('CREATE TRIGGER trg_%s_updated BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION set_updated_at()', t, t);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
  END LOOP;
END $$;

INSERT INTO bp_definition (bp_type, version, active, input_schema, steps) VALUES
  ('psa_time_approval', 1, true,
   '{"type":"object","required":["project_id","week_start"],"properties":{"project_id":{"type":"string","format":"uuid"},"week_start":{"type":"string","format":"date"}}}',
   '[{"key":"approve","type":"approval","role":"project_manager"}]'),
  ('psa_time_rule_review', 1, true,
   '{"type":"object","required":["rule_id","bp_instance_id"],"properties":{"rule_id":{"type":"string"},"bp_instance_id":{"type":"string","format":"uuid"}}}',
   '[{"key":"sample_review","type":"review","role":"project_manager"}]')
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------------------------------------------------
-- {key} placeholders filled from a facts object.
CREATE FUNCTION time_rule_text(p_template text, p_facts jsonb) RETURNS text
  LANGUAGE plpgsql IMMUTABLE SET search_path FROM CURRENT AS $$
DECLARE k text; v text; out text := p_template;
BEGIN
  FOR k, v IN SELECT key, value FROM jsonb_each_text(p_facts) LOOP
    out := replace(out, '{' || k || '}', coalesce(v, ''));
  END LOOP;
  RETURN out;
END $$;


-- AI-010: every column has a comment for the describe tool.
COMMENT ON COLUMN time_approval.time_entry_id IS 'The time entry this decision is for (one row per entry).';
COMMENT ON COLUMN time_approval.bp_instance_id IS 'The psa_time_approval process the entry was routed in.';
COMMENT ON COLUMN time_approval.bp_task_id IS 'The step that decided it: the approver''s inbox task, or the system step rule R-TIME-001 completed.';
COMMENT ON COLUMN time_approval.outcome IS 'waiting, rule_approved, person_approved or rejected.';
COMMENT ON COLUMN time_approval.checks IS 'The time rules that fired for the entry, each with its key, version and reason in plain words.';
COMMENT ON COLUMN time_approval.corrected IS 'A corrected draft the worker can resubmit when the entry goes back (hours, date or project fixed to pass the rules).';
COMMENT ON COLUMN time_approval.advice IS 'Plain-words advice to the worker on how to fix a returned entry.';
COMMENT ON COLUMN time_approval.billable_value IS 'Hours times the bill rate used for the amount limit; null when no rate is known (TIME-NO-RATE).';
COMMENT ON COLUMN time_approval.rule_id IS 'The autonomy rule that completed the entry (R-TIME-001) when the outcome is rule_approved.';
COMMENT ON COLUMN time_approval.rule_version IS 'The version of that rule at the time of completion.';
COMMENT ON COLUMN time_approval.rule_reason IS 'Why the rule could complete the entry, in plain words.';
COMMENT ON COLUMN time_approval.amount_limit IS 'The amount limit of the policy in force when the entry was routed.';
COMMENT ON COLUMN time_approval.exception_person_id IS 'The person who owns exceptions for this entry: the project manager, else the worker''s manager.';
COMMENT ON COLUMN time_approval.decided_by IS 'The person who decided the entry (never the worker); null for a rule completion.';
COMMENT ON COLUMN time_approval.on_behalf_of_person_id IS 'The person the decider acted for, when deciding as a delegate.';
COMMENT ON COLUMN time_approval.decided_at IS 'When the entry was approved or rejected.';
COMMENT ON COLUMN time_approval.reject_reason IS 'The reason given when the entry went back to the worker.';
COMMENT ON COLUMN time_approval.sampled IS 'True when a rule-completed entry was picked for the after-the-fact review sample.';
COMMENT ON COLUMN time_approval.sample_task_id IS 'The psa_time_rule_review task that reviews the sampled completion.';
COMMENT ON COLUMN time_approval.created_at IS 'When the row was written.';
COMMENT ON COLUMN time_approval.updated_at IS 'When the row last changed.';
COMMENT ON COLUMN time_approval_policy.command_id IS 'The autonomy command this policy row is for (psa/review_project_time).';
COMMENT ON COLUMN time_approval_policy.tier IS 'draft_only, rule_completed or human_only, as security/autonomy/commands.csv says.';
COMMENT ON COLUMN time_approval_policy.rule_id IS 'The rule that may complete the step (R-TIME-001).';
COMMENT ON COLUMN time_approval_policy.rule_version IS 'The rule version in force.';
COMMENT ON COLUMN time_approval_policy.threshold IS 'The rule''s threshold in plain words, from rules.csv.';
COMMENT ON COLUMN time_approval_policy.amount_limit IS 'The most billable value one entry may have for the rule to complete it.';
COMMENT ON COLUMN time_approval_policy.accountable_role IS 'The role accountable for the rule (Project Manager).';
COMMENT ON COLUMN time_approval_policy.exception_route IS 'Where out-of-policy entries go, in plain words.';
COMMENT ON COLUMN time_approval_policy.review_sample_rate IS 'Share of rule completions picked for review (0 to 1).';
COMMENT ON COLUMN time_approval_policy.switched_off IS 'The PSA kill switch for the rule; the core SEC-006 switch also counts (time_policy_in_force).';
COMMENT ON COLUMN time_approval_policy.created_at IS 'When the row was written.';
COMMENT ON COLUMN time_approval_policy.updated_at IS 'When the row last changed.';
COMMENT ON COLUMN time_period.id IS 'Surrogate key.';
COMMENT ON COLUMN time_period.period_start IS 'First day of the period.';
COMMENT ON COLUMN time_period.period_end IS 'Last day of the period.';
COMMENT ON COLUMN time_period.status IS 'open or closed; time dated in a closed period fails TIME-CLOSED-PERIOD.';
COMMENT ON COLUMN time_period.closed_at IS 'When the period was closed.';
COMMENT ON COLUMN time_period.created_at IS 'When the row was written.';
COMMENT ON COLUMN time_period.updated_at IS 'When the row last changed.';
COMMENT ON COLUMN time_rule.rule_key IS 'The rule''s key, such as TIME-WEEKEND.';
COMMENT ON COLUMN time_rule.version IS 'The rule version; checks record the version that fired.';
COMMENT ON COLUMN time_rule.name IS 'Short name of the rule.';
COMMENT ON COLUMN time_rule.params IS 'The rule''s parameters as JSON, such as the weekend days or hours per day.';
COMMENT ON COLUMN time_rule.reason_template IS 'The reason shown to the worker, with {placeholders} filled from the entry.';
COMMENT ON COLUMN time_rule.advice_template IS 'The advice shown to the worker, with {placeholders} filled from the entry.';
COMMENT ON COLUMN time_rule.active IS 'False switches the rule off; a fired inactive rule blocks rule completion (TIME-RULE-OFF).';
COMMENT ON COLUMN time_rule.created_at IS 'When the row was written.';
COMMENT ON COLUMN time_rule.updated_at IS 'When the row last changed.';

-- SEC-029: the route's own events name a registered built-in account (no login, no grants, never expires).
INSERT INTO service_account (name, purpose, built_in) VALUES
  ('psa_time_route', 'PSA-004: time entries completed by rule R-TIME-001 in psa.time_route; the rule and version are in the event payload', true)
ON CONFLICT (name) DO NOTHING;

-- The policy row in force: draft_only (a person approves) when the row is missing. SEC-006: the one kill switch in
-- core autonomy_switch (all, rule R-TIME-001, or any command that uses it) also counts as switched off, so turning it
-- off with core_set_autonomy_switch stops PSA rule completions from the next statement on.
CREATE FUNCTION time_policy_in_force() RETURNS time_approval_policy
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE
  p time_approval_policy;
BEGIN
  SELECT * INTO p FROM time_approval_policy WHERE command_id = 'psa/review_project_time';
  IF NOT FOUND THEN
    p := ROW('psa/review_project_time', 'draft_only', 'R-TIME-001', 1, '', 0, 'Project Manager', '', 0, true,
             now(), now())::time_approval_policy;
  END IF;
  p.switched_off := p.switched_off OR core_autonomy_off(p.command_id, p.rule_id, NULL, true) IS NOT NULL;
  RETURN p;
END $$;

-- Who approves an entry: the project manager, or the worker's own manager when the project has none or the worker is
-- the project manager (HR-026 resolve_approver, with its HR owner fallback). Never the worker: null when nobody else.
CREATE FUNCTION time_approver(p_entry uuid) RETURNS uuid
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE e time_entry; worker uuid; pm uuid; who uuid;
BEGIN
  SELECT * INTO e FROM time_entry WHERE id = p_entry;
  SELECT person_id INTO worker FROM employment WHERE id = e.employment_id;
  SELECT manager_person_id INTO pm FROM project WHERE id = e.project_id;
  IF pm IS NOT NULL AND pm <> worker THEN
    RETURN pm;
  END IF;
  BEGIN
    SELECT r.assignee_person_id INTO who FROM resolve_approver('manager', e.employment_id, worker) r LIMIT 1;
  EXCEPTION WHEN OTHERS THEN
    who := NULL;   -- top of the tree with no HR owner: nobody to route to yet
  END;
  IF who IS NULL OR who = worker THEN
    RETURN NULL;   -- left unrouted (time_route says so); never routed to the worker
  END IF;
  RETURN who;
END $$;

-- The rules for one entry: the rules that fired (name, version, plain-language reason), the facts, a corrected draft
-- and advice. Pure reads.
CREATE FUNCTION time_entry_checks(p_entry uuid, OUT checks jsonb, OUT corrected jsonb, OUT advice text,
                                  OUT billable_value numeric, OUT facts jsonb)
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE
  e time_entry; pj project; pol time_approval_policy := time_policy_in_force();
  wk date; assigned boolean; internal boolean; planned numeric; cum_proj numeric; cum_day numeric; day_limit numeric;
  closed time_period; next_open date; rate numeric; fired text[] := '{}'; r time_rule; new_hours numeric; new_date date;
  approver uuid; advices text[] := '{}';
BEGIN
  SELECT * INTO e FROM time_entry WHERE id = p_entry;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'time_entry_checks: no time entry %', p_entry USING ERRCODE = 'P0002';
  END IF;
  SELECT * INTO pj FROM project WHERE id = e.project_id;
  wk := date_trunc('week', e.work_date)::date;
  approver := time_approver(p_entry);
  internal := pj.id IS NULL OR (pj.customer_id IS NULL AND pj.billing_type = 'non_billable');
  assigned := EXISTS (SELECT 1 FROM resource_assignment ra WHERE ra.project_id = e.project_id AND ra.employment_id = e.employment_id);
  SELECT sum(al.hours) INTO planned FROM resource_allocation al JOIN resource_assignment ra ON ra.id = al.resource_assignment_id
   WHERE ra.project_id = e.project_id AND ra.employment_id = e.employment_id AND al.period_start = wk;
  -- Running totals in (date, id) order, so the excess lands on the later entries and the correction is not doubled.
  SELECT sum(x.hours) INTO cum_proj FROM time_entry x
   WHERE x.employment_id = e.employment_id AND x.project_id IS NOT DISTINCT FROM e.project_id
     AND x.work_date BETWEEN wk AND wk + 6 AND x.status IN ('submitted', 'approved')
     AND (x.work_date, x.id) <= (e.work_date, e.id);
  SELECT sum(x.hours) INTO cum_day FROM time_entry x
   WHERE x.employment_id = e.employment_id AND x.work_date = e.work_date AND x.status IN ('submitted', 'approved')
     AND x.id <= e.id;
  SELECT coalesce(wp.weekly_capacity_hours / 5, (SELECT (params->>'default_hours_per_day')::numeric FROM time_rule
                                                 WHERE rule_key = 'TIME-DAILY-LIMIT'), 7.5),
         (wp.attributes->>'bill_rate')::numeric
    INTO day_limit, rate
    FROM (SELECT 1) one LEFT JOIN worker_profile wp ON wp.employment_id = e.employment_id;
  day_limit := coalesce(day_limit, 7.5);
  -- The bill rate is the contract's: the rate card line for the entry's role (else the assignment's role) on the
  -- project's contract lines, the highest when there are several; the worker's own bill_rate only when there is none.
  -- No rate on billable time is an exception (TIME-NO-RATE), never a value of 0.
  rate := coalesce((SELECT max(rl.rate) FROM contract_line cl JOIN rate_card_line rl ON rl.rate_card_id = cl.rate_card_id
                     WHERE cl.project_id = e.project_id
                       AND rl.project_role_id = coalesce(e.project_role_id,
                             (SELECT ra.project_role_id FROM resource_assignment ra
                               WHERE ra.project_id = e.project_id AND ra.employment_id = e.employment_id
                               ORDER BY ra.created_at LIMIT 1))), rate);
  billable_value := CASE WHEN NOT e.is_billable THEN 0 WHEN rate IS NOT NULL THEN round(e.hours * rate, 2) END;
  SELECT * INTO closed FROM time_period p WHERE p.status = 'closed' AND e.work_date BETWEEN p.period_start AND p.period_end;
  IF closed.id IS NOT NULL THEN
    SELECT min(d)::date INTO next_open FROM generate_series(e.work_date, e.work_date + 400, interval '1 day') d
     WHERE NOT EXISTS (SELECT 1 FROM time_period p WHERE p.status = 'closed' AND d::date BETWEEN p.period_start AND p.period_end);
  END IF;

  new_hours := e.hours;
  new_date := e.work_date;
  IF NOT internal AND NOT assigned THEN fired := array_append(fired, 'TIME-NOT-ASSIGNED'); END IF;
  IF planned IS NOT NULL AND cum_proj > planned THEN
    fired := array_append(fired, 'TIME-OVER-PLANNED');
    new_hours := least(new_hours, greatest(0, planned - (cum_proj - e.hours)));
  END IF;
  IF extract(isodow FROM e.work_date)::int IN (SELECT jsonb_array_elements_text(params->'days')::int FROM time_rule
                                                WHERE rule_key = 'TIME-WEEKEND') THEN
    fired := array_append(fired, 'TIME-WEEKEND');
    new_date := e.work_date - (extract(isodow FROM e.work_date)::int - 5);
  END IF;
  IF cum_day > day_limit THEN
    fired := array_append(fired, 'TIME-DAILY-LIMIT');
    new_hours := least(new_hours, greatest(0, day_limit - (cum_day - e.hours)));
  END IF;
  IF closed.id IS NOT NULL THEN
    fired := array_append(fired, 'TIME-CLOSED-PERIOD');
    new_date := next_open;
  END IF;
  IF billable_value IS NULL THEN fired := array_append(fired, 'TIME-NO-RATE'); END IF;
  IF billable_value > pol.amount_limit THEN fired := array_append(fired, 'TIME-AMOUNT-LIMIT'); END IF;

  facts := jsonb_build_object(
    'project', coalesce(pj.code || ' ' || pj.name, 'no project'), 'week', wk, 'date', e.work_date,
    'day_name', trim(to_char(e.work_date, 'Day')), 'hours', e.hours, 'hours_week', coalesce(cum_proj, e.hours),
    'planned', planned, 'hours_day', coalesce(cum_day, e.hours), 'limit', round(day_limit, 2),
    'period', CASE WHEN closed.id IS NOT NULL THEN closed.period_start || ' to ' || closed.period_end END,
    'next_open', next_open, 'friday', e.work_date - (extract(isodow FROM e.work_date)::int - 5),
    'value', coalesce(billable_value::text, 'unknown'), 'amount_limit', pol.amount_limit, 'corrected_hours', new_hours,
    'approver', (SELECT preferred_name FROM person WHERE id = approver));

  checks := '[]';
  FOR r IN SELECT * FROM time_rule WHERE rule_key = ANY (fired) AND active ORDER BY rule_key LOOP
    checks := checks || jsonb_build_object('rule_key', r.rule_key, 'version', r.version, 'name', r.name,
                                           'reason', time_rule_text(r.reason_template, facts));
    advices := array_append(advices, time_rule_text(r.advice_template, facts));
  END LOOP;
  advice := nullif(array_to_string(advices, ' '), '');
  -- A rule that fired but is switched off is still on record, so the entry never counts as passing.
  IF EXISTS (SELECT 1 FROM unnest(fired) f WHERE NOT EXISTS (SELECT 1 FROM time_rule tr WHERE tr.rule_key = f AND tr.active)) THEN
    checks := checks || jsonb_build_object('rule_key', 'TIME-RULE-OFF', 'version', 1, 'name', 'Rule switched off',
                                           'reason', 'A time rule that applies to this entry is switched off, so a person decides.');
  END IF;
  -- A corrected draft when the rules that fired can be fixed by the worker; none when the project itself is wrong.
  IF jsonb_array_length(checks) > 0 AND NOT checks @> '[{"rule_key": "TIME-NOT-ASSIGNED"}]'
     AND (new_hours <> e.hours OR new_date <> e.work_date) AND new_hours > 0 THEN
    corrected := jsonb_build_object('project_code', pj.code, 'work_date', new_date, 'hours', new_hours);
  END IF;
END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- A timesheet follows its entries: submitted while any is waiting, rejected when any came back, else approved.
CREATE FUNCTION time_sheet_refresh(p_timesheet uuid, p_by uuid) RETURNS void
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE s text;
BEGIN
  IF p_timesheet IS NULL THEN RETURN; END IF;
  SELECT CASE WHEN bool_or(status = 'submitted') THEN 'submitted'
              WHEN bool_or(status = 'rejected' AND NOT EXISTS (SELECT 1 FROM time_entry r WHERE r.resubmits_time_entry_id = x.id))
                THEN 'rejected'
              WHEN bool_and(status IN ('approved', 'billed', 'rejected')) THEN 'approved' END
    INTO s FROM time_entry x WHERE x.timesheet_id = p_timesheet AND x.status <> 'draft';
  IF s IS NULL THEN RETURN; END IF;
  UPDATE timesheet SET status = s,
         approved_by_person_id = CASE WHEN s = 'approved' THEN p_by END,
         approved_at = CASE WHEN s = 'approved' THEN now() END, updated_at = now()
   WHERE id = p_timesheet AND status IS DISTINCT FROM s;
END $$;

-- The routing work set, held in a local array (never a session temp table, which a caller could create first).
CREATE TYPE time_route_row AS (entry_id uuid, project_id uuid, week date, approver uuid, worker_name text, work_date date,
                               hours numeric, checks jsonb, corrected jsonb, advice text, value numeric, rule_ok boolean);

-- Route submitted entries: per project and approver, one process with one approval task for what a person decides,
-- and a system step for what rule R-TIME-001 completes (only when the policy says rule_completed).
-- p_person_only, or an entry that resubmits a returned one: always a person.
CREATE FUNCTION time_route_entries(p_entries uuid[], p_person_only boolean DEFAULT false)
  RETURNS TABLE (bp_instance_id uuid, project_code text, approver_person_id uuid, rule_approved integer,
                 waiting integer, exceptions integer, task_id uuid)
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE
  pol time_approval_policy := time_policy_in_force();
  by_rule boolean := pol.tier = 'rule_completed' AND NOT pol.switched_off AND NOT p_person_only;
  g record; c record; inst uuid; rule_task uuid; appr_task uuid; n_rule int; n_wait int; n_exc int; ev bigint;
  diff jsonb; ctx_lines text[]; sample boolean; sample_inst uuid; sample_task uuid; reason text; work time_route_row[];
BEGIN
  -- Rule completion also needs every rule switched on.
  by_rule := by_rule AND NOT EXISTS (SELECT 1 FROM time_rule WHERE NOT active);
  SELECT coalesce(array_agg(ROW(e.id, e.project_id, date_trunc('week', e.work_date)::date, time_approver(e.id),
                                p.preferred_name, e.work_date, e.hours, k.checks, k.corrected, k.advice, k.billable_value,
                                by_rule AND jsonb_array_length(k.checks) = 0 AND e.resubmits_time_entry_id IS NULL
                                  AND k.billable_value IS NOT NULL AND k.billable_value <= pol.amount_limit)::time_route_row),
                  '{}')
    INTO work
  FROM time_entry e
  JOIN employment em ON em.id = e.employment_id JOIN person p ON p.id = em.person_id
  CROSS JOIN LATERAL time_entry_checks(e.id) k
  WHERE e.id = ANY (p_entries) AND e.status = 'submitted'
    AND NOT EXISTS (SELECT 1 FROM time_approval a WHERE a.time_entry_id = e.id);
  -- Nobody but the worker could approve these (no manager above them and no HR owner set): they wait, unrouted, and
  -- the run says so.
  FOR c IN SELECT w.entry_id FROM unnest(work) w WHERE w.approver IS NULL LOOP
    RAISE NOTICE 'time_route: entry % has no approver other than the worker; set approval_setting hr_owner_public_id', c.entry_id;
  END LOOP;
  work := ARRAY(SELECT w FROM unnest(work) w WHERE w.approver IS NOT NULL);

  FOR g IN SELECT w.project_id, w.week, w.approver, pr.code, pr.name FROM unnest(work) w
           LEFT JOIN project pr ON pr.id = w.project_id
           GROUP BY w.project_id, w.week, w.approver, pr.code, pr.name ORDER BY pr.code, w.week LOOP
    INSERT INTO bp_instance (bp_type, bp_version, subject_type, subject_id, input, status, effective_date)
    VALUES ('psa_time_approval', 1, 'project', g.project_id,
            jsonb_build_object('project_id', g.project_id, 'week_start', g.week, 'approver_person_id', g.approver),
            'in_progress', g.week)
    RETURNING id INTO inst;
    rule_task := NULL; appr_task := NULL;
    SELECT count(*) FILTER (WHERE w.rule_ok),
           count(*) FILTER (WHERE NOT w.rule_ok),
           count(*) FILTER (WHERE jsonb_array_length(w.checks) > 0)
      INTO n_rule, n_wait, n_exc
      FROM unnest(work) w
     WHERE w.project_id IS NOT DISTINCT FROM g.project_id AND w.week = g.week AND w.approver = g.approver;

    IF n_rule > 0 THEN
      reason := format('Approved by rule %s v%s, not by a person: every time rule passed (%s) and the billable value is within the limit of %s. Exceptions go to %s.',
                       pol.rule_id, pol.rule_version,
                       (SELECT string_agg(name, ', ' ORDER BY rule_key) FROM time_rule WHERE active),
                       pol.amount_limit, (SELECT preferred_name FROM person WHERE id = g.approver));
      INSERT INTO bp_task (bp_instance_id, step_key, step_type, status, decision, comment, decided_at, rule_id, rule_version,
                           summary, owning_role, waiting_on)
      VALUES (inst, 'rule', 'system', 'approved', format('approved by rule %s v%s', pol.rule_id, pol.rule_version), reason,
              now(), pol.rule_id, pol.rule_version,
              format('%s entries on %s for the week of %s approved by rule %s', n_rule, coalesce(g.code, 'no project'), g.week, pol.rule_id),
              'project_manager', 'system')
      RETURNING id INTO rule_task;
      sample := pol.review_sample_rate > 0
                AND ('x' || substr(md5(pol.rule_id || ':' || inst), 1, 8))::bit(32)::bigint / 4294967295.0 < pol.review_sample_rate;
      sample_task := NULL;
      IF sample THEN
        INSERT INTO bp_instance (bp_type, bp_version, subject_type, subject_id, input, status, effective_date)
        VALUES ('psa_time_rule_review', 1, 'project', g.project_id,
                jsonb_build_object('rule_id', pol.rule_id, 'bp_instance_id', inst), 'in_progress', g.week)
        RETURNING id INTO sample_inst;
        INSERT INTO bp_task (bp_instance_id, step_key, step_type, assignee_person_id, status, summary, owning_role, waiting_on)
        VALUES (sample_inst, 'sample_review', 'review', g.approver, 'open',
                format('Sampled for review of rule %s: %s entries on %s, week of %s', pol.rule_id, n_rule, coalesce(g.code, 'no project'), g.week),
                'project_manager', 'approver')
        RETURNING id INTO sample_task;
      END IF;
      INSERT INTO time_approval (time_entry_id, bp_instance_id, bp_task_id, outcome, checks, billable_value, rule_id,
                                 rule_version, rule_reason, amount_limit, exception_person_id, decided_at, sampled, sample_task_id)
      SELECT w.entry_id, inst, rule_task, 'rule_approved', w.checks, w.value, pol.rule_id, pol.rule_version, reason,
             pol.amount_limit, g.approver, now(), sample, sample_task
        FROM unnest(work) w
       WHERE w.project_id IS NOT DISTINCT FROM g.project_id AND w.week = g.week AND w.approver = g.approver
         AND w.rule_ok;
      UPDATE time_entry SET status = 'approved', updated_at = now()
       WHERE id IN (SELECT a.time_entry_id FROM time_approval a WHERE a.bp_task_id = rule_task);
      -- The system's event: no person acted, the rule did (named in the payload).
      INSERT INTO event_log (event_type, subject_type, subject_id, effective_date, payload, bp_instance_id, recorded_at,
                             actor_service)
      VALUES ('time.approved_by_rule', 'project', g.project_id, g.week,
              jsonb_build_object('rule_id', pol.rule_id, 'rule_version', pol.rule_version, 'entries', n_rule,
                                 'amount_limit', pol.amount_limit, 'exception_person_id', g.approver, 'sampled', sample,
                                 'bp_task_id', rule_task, 'reason', reason),
              inst, now(), 'psa_time_route')
      RETURNING id INTO ev;
    END IF;

    IF n_wait > 0 THEN
      SELECT jsonb_agg(jsonb_build_object('field', format('%s, %s', w.worker_name, w.work_date), 'before', 'submitted',
                                          'after', format('approved: %s hours%s', w.hours,
                                                          CASE WHEN jsonb_array_length(w.checks) > 0 THEN ' (exception)' ELSE '' END))
                       ORDER BY w.worker_name, w.work_date),
             array_agg(format('%s, %s: %s', w.worker_name, w.work_date,
                              (SELECT string_agg(x->>'name' || ': ' || (x->>'reason'), ' ') FROM jsonb_array_elements(w.checks) x))
                       ORDER BY w.worker_name, w.work_date) FILTER (WHERE jsonb_array_length(w.checks) > 0)
        INTO diff, ctx_lines
        FROM unnest(work) w
       WHERE w.project_id IS NOT DISTINCT FROM g.project_id AND w.week = g.week AND w.approver = g.approver
         AND NOT w.rule_ok;
      INSERT INTO bp_task (bp_instance_id, step_key, step_type, assignee_person_id, status, summary, diff, context,
                           owning_role, waiting_on, due_at)
      VALUES (inst, 'approve', 'approval', g.approver, 'open',
              format('Approve time on %s for the week of %s: %s entries, %s %s',
                     coalesce(g.code || ' ' || g.name, 'no project'), g.week, n_wait, n_exc,
                     CASE WHEN n_exc = 1 THEN 'exception' ELSE 'exceptions' END),
              diff,
              jsonb_build_object('label', 'Time rules', 'figures', jsonb_build_array(
                  jsonb_build_object('label', 'Pass every rule', 'value', n_wait - n_exc),
                  jsonb_build_object('label', 'Exceptions', 'value', n_exc),
                  jsonb_build_object('label', 'Approved by rule', 'value', n_rule)),
                'result', CASE WHEN n_exc = 0 THEN 'Every entry passes the time rules.'
                               ELSE array_to_string(ctx_lines, ' ') END),
              'project_manager', 'approver', (g.week + 9)::timestamptz)
      RETURNING id INTO appr_task;
      INSERT INTO time_approval (time_entry_id, bp_instance_id, bp_task_id, outcome, checks, corrected, advice,
                                 billable_value, exception_person_id)
      SELECT w.entry_id, inst, appr_task, 'waiting', w.checks, w.corrected, w.advice, w.value, g.approver
        FROM unnest(work) w
       WHERE w.project_id IS NOT DISTINCT FROM g.project_id AND w.week = g.week AND w.approver = g.approver
         AND NOT w.rule_ok;
    ELSE
      UPDATE bp_instance SET status = 'completed' WHERE id = inst;
    END IF;

    PERFORM time_sheet_refresh(x.timesheet_id, NULL)
       FROM (SELECT DISTINCT e.timesheet_id FROM time_entry e JOIN time_approval a ON a.time_entry_id = e.id
              WHERE a.bp_instance_id = inst) x;
    bp_instance_id := inst; project_code := g.code; approver_person_id := g.approver;
    rule_approved := n_rule; waiting := n_wait; exceptions := n_exc; task_id := appr_task;
    RETURN NEXT;
  END LOOP;
END $$;

-- The weekly run (scheduler or owner): route every submitted entry of the week that has not been routed.
CREATE FUNCTION time_route(p_week date)
  RETURNS TABLE (bp_instance_id uuid, project_code text, approver_person_id uuid, rule_approved integer,
                 waiting integer, exceptions integer, task_id uuid)
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE wk date := date_trunc('week', p_week)::date;
BEGIN
  IF NOT inbox_owner_session() THEN
    RAISE EXCEPTION 'time_route: the weekly routing runs as the system, not as a signed-in person'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN QUERY SELECT * FROM time_route_entries(
    ARRAY(SELECT e.id FROM time_entry e WHERE e.status = 'submitted' AND e.work_date BETWEEN wk AND wk + 6
            AND NOT EXISTS (SELECT 1 FROM time_approval a WHERE a.time_entry_id = e.id)));
END $$;
COMMENT ON FUNCTION time_route(date) IS 'PSA-004: route the week''s submitted time: one approval task per project and approver in the shared inbox; entries that pass every rule complete by rule R-TIME-001 only when time_approval_policy says rule_completed.';

-- ---------------------------------------------------------------------------------------------------------------
-- A decision on a time approval task, from the inbox (inbox_decide) or approve_time: applied to its waiting entries.
-- Nobody decides a task that holds their own time, directly or as a delegate.
CREATE FUNCTION time_apply_decision(p_task uuid) RETURNS void
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE kind text; own uuid; decider uuid; tk bp_task;
BEGIN
  SELECT * INTO tk FROM bp_task WHERE id = p_task;
  decider := coalesce(tk.decided_by, core_person_id());
  SELECT bp_type INTO kind FROM bp_instance WHERE id = tk.bp_instance_id;
  IF kind IS DISTINCT FROM 'psa_time_approval' OR tk.step_key <> 'approve' THEN
    RETURN;
  END IF;
  SELECT a.time_entry_id INTO own FROM time_approval a JOIN time_entry e ON e.id = a.time_entry_id
    JOIN employment em ON em.id = e.employment_id
   WHERE a.bp_task_id = tk.id AND em.person_id IN (decider, tk.on_behalf_of_person_id) LIMIT 1;
  IF own IS NOT NULL THEN
    RAISE EXCEPTION 'time approval: nobody approves their own time (entry % is yours)', own
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- Time goes back per entry, with the rule and a corrected draft, not as a whole task.
  IF tk.status = 'sent_back' THEN
    RAISE EXCEPTION 'time approval: return entries with approve_time (each with a reason), or deny the task'
      USING ERRCODE = '22023';
  END IF;
  IF tk.status = 'approved' THEN
    UPDATE time_approval SET outcome = 'person_approved', decided_by = decider,
           on_behalf_of_person_id = tk.on_behalf_of_person_id, decided_at = coalesce(tk.decided_at, now())
     WHERE bp_task_id = tk.id AND outcome = 'waiting';
    UPDATE time_entry SET status = 'approved', updated_at = now()
     WHERE id IN (SELECT time_entry_id FROM time_approval WHERE bp_task_id = tk.id AND outcome = 'person_approved');
  ELSE
    UPDATE time_approval SET outcome = 'rejected', decided_by = decider, on_behalf_of_person_id = tk.on_behalf_of_person_id,
           decided_at = coalesce(tk.decided_at, now()),
           reject_reason = coalesce(tk.comment, 'Returned by the approver.')
     WHERE bp_task_id = tk.id AND outcome = 'waiting';
    UPDATE time_entry SET status = 'rejected', updated_at = now()
     WHERE id IN (SELECT time_entry_id FROM time_approval WHERE bp_task_id = tk.id AND outcome = 'rejected')
       AND status = 'submitted';
  END IF;
  PERFORM time_sheet_refresh(x.timesheet_id, decider)
     FROM (SELECT DISTINCT e.timesheet_id FROM time_entry e JOIN time_approval a ON a.time_entry_id = e.id
            WHERE a.bp_task_id = tk.id) x;
END $$;
REVOKE EXECUTE ON FUNCTION time_apply_decision(uuid) FROM PUBLIC;
-- Called by the core's decision hook (core 0039) when a person decides the approve step: no PSA trigger on a core table.
INSERT INTO bp_decision_hook (bp_type, step_key, handler, purpose)
VALUES ('psa_time_approval', 'approve', 'time_apply_decision(uuid)',
        'PSA-004: approve or return the time entries behind the task; refuses own time and a whole-task send back')
ON CONFLICT (bp_type, step_key) DO UPDATE SET handler = EXCLUDED.handler, purpose = EXCLUDED.purpose;

-- An entry reaches approved only with a decision on record: a named person other than the worker, or the rule while the
-- policy allows it and within the amount limit. It is written as draft or submitted (history loaded by the owner as
-- source 'import' is the one exception), and once approved its hours, date, project and billable flag are fixed.
CREATE FUNCTION time_entry_approval_guard() RETURNS trigger
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE a time_approval; pol time_approval_policy := time_policy_in_force(); worker uuid;
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.status NOT IN ('draft', 'submitted') AND NOT (inbox_owner_session() AND NEW.source = 'import') THEN
      RAISE EXCEPTION 'time entry: new time is draft or submitted, not % (it is approved through time_route)', NEW.status
        USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
  END IF;
  -- Approved time does not go back: its decision would be reused. A correction is a new entry.
  IF OLD.status IN ('approved', 'billed') AND NEW.status NOT IN ('approved', 'billed') THEN
    RAISE EXCEPTION 'time entry %: approved time cannot go back to %; resubmit a corrected entry', NEW.id, NEW.status
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF OLD.status IN ('approved', 'billed')
     AND (NEW.hours, NEW.work_date, NEW.project_id, NEW.is_billable, NEW.employment_id, NEW.task_id, NEW.time_type)
         IS DISTINCT FROM (OLD.hours, OLD.work_date, OLD.project_id, OLD.is_billable, OLD.employment_id, OLD.task_id, OLD.time_type) THEN
    RAISE EXCEPTION 'time entry %: approved time cannot be changed; return it and resubmit a corrected entry', NEW.id
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NEW.status = 'approved' AND OLD.status IS DISTINCT FROM 'approved' THEN
    SELECT person_id INTO worker FROM employment WHERE id = NEW.employment_id;
    SELECT * INTO a FROM time_approval WHERE time_entry_id = NEW.id;
    IF NOT FOUND OR NOT ((a.outcome = 'person_approved' AND a.decided_by IS NOT NULL AND a.decided_by <> worker
                          AND a.on_behalf_of_person_id IS DISTINCT FROM worker)
                         OR (a.outcome = 'rule_approved' AND pol.tier = 'rule_completed' AND NOT pol.switched_off
                             AND a.rule_id = pol.rule_id AND a.rule_version = pol.rule_version
                             AND a.billable_value <= pol.amount_limit AND NEW.resubmits_time_entry_id IS NULL)) THEN
      RAISE EXCEPTION 'time entry %: approved only by a named person other than the worker, or by rule % while the policy allows it',
        NEW.id, pol.rule_id USING ERRCODE = 'insufficient_privilege';
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_time_entry_approval_guard BEFORE INSERT OR UPDATE ON time_entry
  FOR EACH ROW EXECUTE FUNCTION time_entry_approval_guard();

-- Every change to the approval policy or the rules is an event: who (or which owner session) changed what.
CREATE FUNCTION time_policy_audit() RETURNS trigger
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
BEGIN
  INSERT INTO event_log (event_type, subject_type, effective_date, payload, previous, recorded_at, actor_person_id,
                         actor_service)
  VALUES (TG_TABLE_NAME || '.' || lower(TG_OP), TG_TABLE_NAME, current_date,
          CASE WHEN TG_LEVEL = 'STATEMENT' OR TG_OP = 'DELETE' THEN '{}'::jsonb ELSE to_jsonb(NEW) END,
          CASE WHEN TG_LEVEL = 'STATEMENT' OR TG_OP = 'INSERT' THEN NULL ELSE to_jsonb(OLD) END, now(), core_person_id(),
          CASE WHEN core_person_id() IS NULL THEN 'owner' END);
  RETURN CASE WHEN TG_LEVEL = 'ROW' THEN coalesce(NEW, OLD) END;
END $$;
CREATE TRIGGER trg_time_approval_policy_audit AFTER INSERT OR UPDATE OR DELETE ON time_approval_policy
  FOR EACH ROW EXECUTE FUNCTION time_policy_audit();
CREATE TRIGGER trg_time_rule_audit AFTER INSERT OR UPDATE OR DELETE ON time_rule
  FOR EACH ROW EXECUTE FUNCTION time_policy_audit();
CREATE TRIGGER trg_time_rule_truncate_audit AFTER TRUNCATE ON time_rule
  FOR EACH STATEMENT EXECUTE FUNCTION time_policy_audit();
CREATE TRIGGER trg_time_approval_policy_truncate_audit AFTER TRUNCATE ON time_approval_policy
  FOR EACH STATEMENT EXECUTE FUNCTION time_policy_audit();

-- A session temp table can shadow a name inside owner-rights code; app sessions get none (core_app reaches PSA only
-- through the functions above).
DO $$ BEGIN
  EXECUTE format('REVOKE TEMPORARY ON DATABASE %I FROM PUBLIC', current_database());
  EXECUTE format('REVOKE TEMPORARY ON DATABASE %I FROM core_app', current_database());
  -- On Supabase the app's requests run as these roles (they inherit core_app's rights, never TEMP of their own).
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
    EXECUTE format('REVOKE TEMPORARY ON DATABASE %I FROM authenticated', current_database());
  END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
    EXECUTE format('REVOKE TEMPORARY ON DATABASE %I FROM anon', current_database());
  END IF;
END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Bulk decide, as the signed-in approver: approve every waiting entry on the tasks except those returned, each with a
-- reason. A task whose entries all come back is denied.
CREATE FUNCTION approve_time(p_tasks uuid[], p_return jsonb DEFAULT '[]', p_comment text DEFAULT NULL)
  RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); t uuid; acc record; r jsonb; ent uuid; done jsonb := '[]'; left_n int; res jsonb;
        own uuid; bad uuid;
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL THEN
    RAISE EXCEPTION 'approve_time: a signed-in person approves time, not an agent' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF jsonb_typeof(coalesce(p_return, '[]')) <> 'array' THEN
    RAISE EXCEPTION 'approve_time: returns are [{time_entry_id, reason}]' USING ERRCODE = '22023';
  END IF;
  -- Every returned entry must be waiting on one of these tasks, with a reason.
  SELECT (x->>'time_entry_id')::uuid INTO bad FROM jsonb_array_elements(coalesce(p_return, '[]')) x
   WHERE nullif(trim(x->>'reason'), '') IS NULL
      OR NOT EXISTS (SELECT 1 FROM time_approval a WHERE a.time_entry_id = (x->>'time_entry_id')::uuid
                       AND a.bp_task_id = ANY (p_tasks) AND a.outcome = 'waiting') LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'approve_time: entry % is not waiting on these tasks, or has no reason', bad USING ERRCODE = '22023';
  END IF;
  FOREACH t IN ARRAY p_tasks LOOP
    PERFORM 1 FROM bp_instance WHERE id = (SELECT bp_instance_id FROM bp_task WHERE id = t) FOR UPDATE;
    PERFORM 1 FROM bp_task WHERE id = t FOR UPDATE;
    acc := inbox_access(t, me);
    IF NOT coalesce(acc.allowed, false)
       OR NOT EXISTS (SELECT 1 FROM bp_task k JOIN bp_instance i ON i.id = k.bp_instance_id
                       WHERE k.id = t AND k.status = 'open' AND i.bp_type = 'psa_time_approval') THEN
      RAISE EXCEPTION 'approve_time: no open time approval % for you', t USING ERRCODE = 'no_data_found';
    END IF;
    SELECT a.time_entry_id INTO own FROM time_approval a JOIN time_entry e ON e.id = a.time_entry_id
      JOIN employment em ON em.id = e.employment_id
     WHERE a.bp_task_id = t AND em.person_id IN (me, acc.on_behalf_of) LIMIT 1;
    IF own IS NOT NULL THEN
      RAISE EXCEPTION 'approve_time: nobody approves their own time (entry % is yours)', own USING ERRCODE = 'insufficient_privilege';
    END IF;
    FOR r IN SELECT x FROM jsonb_array_elements(coalesce(p_return, '[]')) x LOOP
      ent := (r->>'time_entry_id')::uuid;
      UPDATE time_approval a SET outcome = 'rejected', decided_by = me, on_behalf_of_person_id = acc.on_behalf_of,
             decided_at = now(),
             reject_reason = trim(r->>'reason') || coalesce(' ' || (SELECT string_agg(c->>'name' || ': ' || (c->>'reason'), ' ')
                                                                    FROM jsonb_array_elements(a.checks) c), '')
       WHERE a.time_entry_id = ent AND a.bp_task_id = t AND a.outcome = 'waiting';
      IF FOUND THEN
        UPDATE time_entry SET status = 'rejected', updated_at = now() WHERE id = ent;
      END IF;
    END LOOP;
    SELECT count(*) INTO left_n FROM time_approval WHERE bp_task_id = t AND outcome = 'waiting';
    res := inbox_decide(t, CASE WHEN left_n > 0 THEN 'approved' ELSE 'denied' END,
                        coalesce(p_comment, CASE WHEN left_n > 0 THEN NULL ELSE 'Every entry was returned.' END));
    done := done || jsonb_build_object('task_id', t, 'decision', res->>'decision', 'approved', left_n,
                                       'returned', (SELECT count(*) FROM time_approval WHERE bp_task_id = t AND outcome = 'rejected'));
  END LOOP;
  RETURN jsonb_build_object('ok', true, 'tasks', done);
END $$;
COMMENT ON FUNCTION approve_time(uuid[], jsonb, text) IS 'PSA-004: bulk decide time approval tasks as the signed-in approver. Entries listed in p_return ([{time_entry_id, reason}]) go back to the worker with the reason and the rules that fired; the rest are approved.';

-- The signed-in worker's returned time: the rules that fired, in plain words, and the corrected draft.
CREATE FUNCTION my_returned_time()
  RETURNS TABLE (time_entry_id uuid, project_code text, work_date date, hours numeric, rules jsonb, reason text,
                 corrected jsonb, advice text, returned_by uuid, returned_at timestamptz)
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id();
BEGIN
  IF me IS NULL THEN
    RAISE EXCEPTION 'my_returned_time: no signed-in person' USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN QUERY
  SELECT e.id, p.code, e.work_date, e.hours, a.checks, a.reject_reason, a.corrected, a.advice, a.decided_by, a.decided_at
  FROM time_entry e JOIN employment em ON em.id = e.employment_id JOIN time_approval a ON a.time_entry_id = e.id
  LEFT JOIN project p ON p.id = e.project_id
  WHERE em.person_id = me AND a.outcome = 'rejected'
    AND NOT EXISTS (SELECT 1 FROM time_entry r WHERE r.resubmits_time_entry_id = e.id)
  ORDER BY e.work_date, p.code;
END $$;

-- One call: send a returned entry back, corrected (the corrected draft unless hours or date are given), linked to the
-- original, to a person.
CREATE FUNCTION resubmit_time(p_entry uuid, p_hours numeric DEFAULT NULL, p_work_date date DEFAULT NULL,
                              p_comment text DEFAULT NULL)
  RETURNS uuid LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); e time_entry; a time_approval; new_id uuid; d date; h numeric; ts uuid;
BEGIN
  IF me IS NULL THEN
    RAISE EXCEPTION 'resubmit_time: no signed-in person' USING ERRCODE = 'insufficient_privilege';
  END IF;
  SELECT x.* INTO e FROM time_entry x JOIN employment em ON em.id = x.employment_id
   WHERE x.id = p_entry AND em.person_id = me FOR UPDATE OF x;
  SELECT * INTO a FROM time_approval WHERE time_entry_id = p_entry;
  IF e.id IS NULL OR e.status <> 'rejected' OR a.outcome IS DISTINCT FROM 'rejected' THEN
    RAISE EXCEPTION 'resubmit_time: no returned entry % of yours', p_entry USING ERRCODE = 'no_data_found';
  END IF;
  IF EXISTS (SELECT 1 FROM time_entry r WHERE r.resubmits_time_entry_id = p_entry) THEN
    RAISE EXCEPTION 'resubmit_time: entry % was already resubmitted', p_entry USING ERRCODE = '22023';
  END IF;
  d := coalesce(p_work_date, (a.corrected->>'work_date')::date, e.work_date);
  h := coalesce(p_hours, (a.corrected->>'hours')::numeric, e.hours);
  SELECT id INTO ts FROM timesheet WHERE employment_id = e.employment_id AND period_start = date_trunc('week', d)::date;
  IF ts IS NULL THEN
    INSERT INTO timesheet (employment_id, period_start, period_end, status, submitted_at)
    VALUES (e.employment_id, date_trunc('week', d)::date, date_trunc('week', d)::date + 6, 'submitted', now())
    RETURNING id INTO ts;
  END IF;
  INSERT INTO time_entry (timesheet_id, employment_id, project_id, task_id, project_role_id, work_date, hours, time_type,
                          is_billable, status, comment, source, attributes, resubmits_time_entry_id)
  VALUES (ts, e.employment_id, e.project_id, e.task_id, e.project_role_id, d, h, e.time_type, e.is_billable, 'submitted',
          coalesce(p_comment, e.comment), 'manual', e.attributes, e.id)
  RETURNING id INTO new_id;
  UPDATE timesheet SET status = 'submitted', submitted_at = now(), approved_by_person_id = NULL, approved_at = NULL,
         updated_at = now() WHERE id = ts;
  PERFORM time_sheet_refresh(e.timesheet_id, NULL);
  PERFORM 1 FROM time_route_entries(ARRAY[new_id], true);
  RETURN new_id;
END $$;
COMMENT ON FUNCTION resubmit_time(uuid, numeric, date, text) IS 'PSA-004: the worker resubmits a returned entry in one call (the corrected draft by default), linked to the original; it goes to a person for approval.';

-- For any approved entry: approved by a person or by the rule, and on what basis. One query.
CREATE VIEW v_time_approval_evidence WITH (security_invoker = true) AS
SELECT e.id AS time_entry_id, e.employment_id, p.code AS project_code, e.work_date, e.hours, e.status,
       a.outcome, CASE a.outcome WHEN 'rule_approved' THEN 'rule' WHEN 'person_approved' THEN 'person' END AS approved_by_kind,
       a.rule_id, a.rule_version, a.rule_reason, a.amount_limit, a.billable_value, a.exception_person_id,
       a.decided_by, a.on_behalf_of_person_id, a.decided_at, a.checks, a.reject_reason, a.sampled, a.sample_task_id,
       a.bp_instance_id, a.bp_task_id, e.resubmits_time_entry_id
FROM time_entry e
JOIN time_approval a ON a.time_entry_id = e.id
LEFT JOIN project p ON p.id = e.project_id;
COMMENT ON VIEW v_time_approval_evidence IS 'PSA-004: one row per routed time entry with how it was decided: rule id, version, reason, amount limit and the person exceptions go to, or the named person (and on whose behalf).';

REVOKE ALL ON FUNCTION time_rule_text(text, jsonb), time_policy_in_force(), time_approver(uuid), time_entry_checks(uuid),
  time_sheet_refresh(uuid, uuid), time_route_entries(uuid[], boolean), time_route(date), time_apply_decision(uuid),
  time_entry_approval_guard(), time_policy_audit(), approve_time(uuid[], jsonb, text), my_returned_time(),
  resubmit_time(uuid, numeric, date, text) FROM public;
GRANT EXECUTE ON FUNCTION approve_time(uuid[], jsonb, text), my_returned_time(), resubmit_time(uuid, numeric, date, text)
  TO core_app;
