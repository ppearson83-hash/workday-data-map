-- PSA-007: the schedule engine, first slice. One generic engine (template, schedule, installment, status) that billing
-- uses first and revenue recognition reuses unchanged (Workday drives both from the same schedule template to
-- installment pattern: billing_schedule_template, billing_installment, revenue_recognition_schedule_template,
-- revenue_recognition_installment).
--
--   * A template is a list of shares, each due a number of months after the start or when a milestone is completed.
--   * generate_schedule(kind, contract line, template, start, milestones) splits the line amount by the shares to the
--     cent; the last installment takes the rounding, so the installments always sum exactly to the line amount.
--   * The engine tables carry a kind ('billing' or 'revenue') and nothing billing-specific. What a due installment
--     turns into is the only kind-specific step: a due billing installment becomes one billable row in the PSA-003 hub
--     (rate rule 'schedule'), so get_unbilled shows it and PSA-005 invoices it like time; a unique key on the billable
--     row means an installment is billed once at most. A due revenue installment waits for recognition (later slice).
--   * complete_milestone marks a milestone task complete and makes every installment waiting on it due.
--     release_due_installments makes date-based installments due through a date.
--   * amend_line_amount re-projects only the installments still scheduled (not yet due) to a new line amount, and
--     returns the before and after; it changes nothing unless p_apply is true, and then records an amendment and an
--     event.
--   * Who may: the project's manager or a billing_admin, as a signed-in person, never an agent, for live lines on an
--     approved contract of a fixed-fee or mixed project. Nothing falls due after today; back-dating a milestone more
--     than 30 days and applying an amendment are for a billing_admin who is not the project's manager (an amendment
--     changes what the customer pays). Reads go through get_schedule (people and their agents, as get_unbilled);
--     no one selects the engine tables directly.
--
-- The older billing_schedule, billing_installment, revenue_schedule and revenue_installment tables (empty, from
-- 0002) are superseded by this engine and stay only until the migration map moves to it.

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

-- ---------------------------------------------------------------------------------------------------------------
CREATE TABLE schedule_template (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code        text NOT NULL UNIQUE CHECK (code ~ '^[A-Z0-9_]{2,40}$'),
  name        text NOT NULL,
  description text,
  created_at  timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE schedule_template IS 'PSA-007: a schedule pattern for any kind of schedule (billing or revenue): its lines are the shares. Workday: billing_schedule_template, revenue_recognition_schedule_template.';
COMMENT ON COLUMN schedule_template.id IS 'Surrogate key.';
COMMENT ON COLUMN schedule_template.code IS 'Short code, such as FOUR_QUARTERLY.';
COMMENT ON COLUMN schedule_template.name IS 'Name shown to people.';
COMMENT ON COLUMN schedule_template.description IS 'What the pattern is for, in plain words.';
COMMENT ON COLUMN schedule_template.created_at IS 'When the template was added.';

CREATE TABLE schedule_template_line (
  template_id   uuid NOT NULL REFERENCES schedule_template(id),
  seq           integer NOT NULL CHECK (seq BETWEEN 1 AND 120),
  share         numeric(9,4) NOT NULL CHECK (share > 0),
  offset_months integer NOT NULL DEFAULT 0 CHECK (offset_months BETWEEN 0 AND 120),
  by_milestone  boolean NOT NULL DEFAULT false,
  label         text,
  PRIMARY KEY (template_id, seq)
);
COMMENT ON TABLE schedule_template_line IS 'PSA-007: one share of a schedule template, due a number of months after the start or on a milestone.';
COMMENT ON COLUMN schedule_template_line.template_id IS 'The template.';
COMMENT ON COLUMN schedule_template_line.seq IS 'Order of the share, from 1.';
COMMENT ON COLUMN schedule_template_line.share IS 'Relative weight of the share; amounts split by share over the sum of shares.';
COMMENT ON COLUMN schedule_template_line.offset_months IS 'Months after the schedule start that the share falls due (date-based shares).';
COMMENT ON COLUMN schedule_template_line.by_milestone IS 'True when the share falls due on a milestone being completed, not on a date.';
COMMENT ON COLUMN schedule_template_line.label IS 'Label for the installment, such as Design sign-off.';

CREATE TABLE schedule (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  kind             text NOT NULL CHECK (kind IN ('billing', 'revenue')),
  contract_line_id uuid NOT NULL REFERENCES contract_line(id),
  template_id      uuid NOT NULL REFERENCES schedule_template(id),
  total_amount     numeric(18,2) NOT NULL CHECK (total_amount >= 0),
  currency         char(3) NOT NULL,
  start_date       date NOT NULL,
  status           text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'cancelled')),
  created_by       uuid REFERENCES person(id),
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE schedule IS 'PSA-007: a schedule generated from a template for a contract line; the kind says what it schedules (billing or revenue). Workday: billing_schedule, revenue_recognition_schedule.';
COMMENT ON COLUMN schedule.id IS 'Surrogate key.';
COMMENT ON COLUMN schedule.kind IS 'What the schedule is for: billing or revenue. The engine has no other kind-specific column.';
COMMENT ON COLUMN schedule.contract_line_id IS 'The contract line the schedule spreads.';
COMMENT ON COLUMN schedule.template_id IS 'The template it was generated from.';
COMMENT ON COLUMN schedule.total_amount IS 'The amount spread; the installments always sum to it exactly.';
COMMENT ON COLUMN schedule.currency IS 'Currency of the amounts (the contract''s).';
COMMENT ON COLUMN schedule.start_date IS 'The date the template''s month offsets count from.';
COMMENT ON COLUMN schedule.status IS 'active or cancelled.';
COMMENT ON COLUMN schedule.created_by IS 'The person who generated it.';
COMMENT ON COLUMN schedule.created_at IS 'When it was generated.';
COMMENT ON COLUMN schedule.updated_at IS 'When its amount last changed.';
CREATE UNIQUE INDEX ux_schedule_line_kind ON schedule (contract_line_id, kind) WHERE status = 'active';

CREATE TABLE schedule_installment (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  schedule_id       uuid NOT NULL REFERENCES schedule(id),
  seq               integer NOT NULL,
  share             numeric(9,4) NOT NULL CHECK (share > 0),
  label             text,
  planned_date      date,
  milestone_task_id uuid REFERENCES project_task(id),
  amount            numeric(18,2) NOT NULL CHECK (amount >= 0),
  status            text NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled', 'due', 'cancelled')),
  due_date          date,
  created_at        timestamptz NOT NULL DEFAULT now(),
  updated_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (schedule_id, seq),
  CHECK (planned_date IS NOT NULL OR milestone_task_id IS NOT NULL),
  CHECK ((status = 'due') = (due_date IS NOT NULL))
);
COMMENT ON TABLE schedule_installment IS 'PSA-007: one installment of a schedule; scheduled until its date or milestone, then due. Workday: billing_installment, revenue_recognition_installment.';
COMMENT ON COLUMN schedule_installment.id IS 'Surrogate key.';
COMMENT ON COLUMN schedule_installment.schedule_id IS 'The schedule.';
COMMENT ON COLUMN schedule_installment.seq IS 'Order within the schedule, from 1.';
COMMENT ON COLUMN schedule_installment.share IS 'The template share it was cut from; re-projection keeps the proportions.';
COMMENT ON COLUMN schedule_installment.label IS 'Label from the template line.';
COMMENT ON COLUMN schedule_installment.planned_date IS 'The date it falls due (start plus the month offset), or the milestone''s planned end.';
COMMENT ON COLUMN schedule_installment.milestone_task_id IS 'The milestone task it waits for, when it falls due on a milestone.';
COMMENT ON COLUMN schedule_installment.amount IS 'The amount; changes only while scheduled (re-projection).';
COMMENT ON COLUMN schedule_installment.status IS 'scheduled, due (handed on: a billable row for billing) or cancelled.';
COMMENT ON COLUMN schedule_installment.due_date IS 'The date it became due.';
COMMENT ON COLUMN schedule_installment.created_at IS 'When it was generated.';
COMMENT ON COLUMN schedule_installment.updated_at IS 'When it last changed.';
CREATE INDEX ix_schedule_installment_milestone ON schedule_installment (milestone_task_id) WHERE milestone_task_id IS NOT NULL;

ALTER TABLE schedule_template ENABLE ROW LEVEL SECURITY;
ALTER TABLE schedule_template FORCE ROW LEVEL SECURITY;
ALTER TABLE schedule_template_line ENABLE ROW LEVEL SECURITY;
ALTER TABLE schedule_template_line FORCE ROW LEVEL SECURITY;
ALTER TABLE schedule ENABLE ROW LEVEL SECURITY;
ALTER TABLE schedule FORCE ROW LEVEL SECURITY;
ALTER TABLE schedule_installment ENABLE ROW LEVEL SECURITY;
ALTER TABLE schedule_installment FORCE ROW LEVEL SECURITY;
REVOKE ALL ON schedule_template, schedule_template_line, schedule, schedule_installment FROM core_app;

-- A milestone is complete on a date.
ALTER TABLE project_task ADD COLUMN completed_on date;
COMMENT ON COLUMN project_task.completed_on IS 'PSA-007: the date the milestone was marked complete (complete_milestone); installments waiting on it fall due.';

-- A due billing installment is one billable row, once.
ALTER TABLE billable_transaction ADD COLUMN schedule_installment_id uuid REFERENCES schedule_installment(id);
COMMENT ON COLUMN billable_transaction.schedule_installment_id IS 'PSA-007: the billing installment this row bills (fixed-fee and milestone billing); null for time.';
CREATE UNIQUE INDEX ux_btxn_installment ON billable_transaction (schedule_installment_id) WHERE schedule_installment_id IS NOT NULL;
ALTER TABLE billable_transaction DROP CONSTRAINT billable_transaction_rate_rule_check;
ALTER TABLE billable_transaction ADD CONSTRAINT billable_transaction_rate_rule_check
  CHECK (rate_rule IN ('worker_override', 'role', 'worker_default', 'none', 'not_billed', 'schedule'));
COMMENT ON COLUMN billable_transaction.rate_rule IS 'Which rule priced it: worker_override, role, worker_default, none (no rate: on hold), not_billed (do_not_bill) or schedule (a billing installment, PSA-007).';

-- The guard also fixes the installment link once written.
CREATE OR REPLACE FUNCTION billable_transaction_guard() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'billable_transaction: rows are never deleted; hold or write it off instead'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF (NEW.project_transaction_id, NEW.contract_line_id, NEW.project_id, NEW.employment_id, NEW.txn_date, NEW.quantity,
      NEW.rate, NEW.amount, NEW.currency, NEW.rate_card_line_id, NEW.rate_rule, NEW.rate_valid_from, NEW.rate_valid_to,
      NEW.priced_at, NEW.unbillable_reason, NEW.schedule_installment_id,
      CASE WHEN OLD.invoice_line_id IS NULL THEN NULL ELSE NEW.invoice_line_id END)
     IS DISTINCT FROM
     (OLD.project_transaction_id, OLD.contract_line_id, OLD.project_id, OLD.employment_id, OLD.txn_date, OLD.quantity,
      OLD.rate, OLD.amount, OLD.currency, OLD.rate_card_line_id, OLD.rate_rule, OLD.rate_valid_from, OLD.rate_valid_to,
      OLD.priced_at, OLD.unbillable_reason, OLD.schedule_installment_id, OLD.invoice_line_id) THEN
    RAISE EXCEPTION 'billable_transaction %: the priced row never changes (amount, rate, quantity, dates, reason, installment, invoice line once set)', OLD.id
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF (NEW.status IS DISTINCT FROM OLD.status OR NEW.invoice_line_id IS DISTINCT FROM OLD.invoice_line_id)
     AND current_user <> (SELECT pg_get_userbyid(c.relowner) FROM pg_class c WHERE c.oid = TG_RELID) THEN
    RAISE EXCEPTION 'billable_transaction %: % to % only through hold_billable, release_billable or write_off_billable',
      OLD.id, OLD.status, NEW.status USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END $$;

-- The installment's money and plan move only while it is still scheduled; nothing is ever deleted.
CREATE FUNCTION schedule_installment_guard() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'schedule_installment: installments are never deleted; cancel the schedule instead'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF OLD.status <> 'scheduled' AND (NEW.amount, NEW.share, NEW.planned_date, NEW.milestone_task_id, NEW.status, NEW.due_date)
       IS DISTINCT FROM (OLD.amount, OLD.share, OLD.planned_date, OLD.milestone_task_id, OLD.status, OLD.due_date) THEN
    RAISE EXCEPTION 'schedule_installment %: it is % and no longer changes', OLD.id, OLD.status
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF (NEW.schedule_id, NEW.seq) IS DISTINCT FROM (OLD.schedule_id, OLD.seq) THEN
    RAISE EXCEPTION 'schedule_installment %: schedule and sequence never change', OLD.id USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_schedule_installment_guard BEFORE UPDATE OR DELETE ON schedule_installment
  FOR EACH ROW EXECUTE FUNCTION schedule_installment_guard();
CREATE TRIGGER trg_schedule_installment_no_truncate BEFORE TRUNCATE ON schedule_installment
  FOR EACH STATEMENT EXECUTE FUNCTION billable_no_truncate();

-- Two standard templates.
WITH t AS (
  INSERT INTO schedule_template (code, name, description) VALUES
    ('FOUR_QUARTERLY', 'Four quarterly installments', 'A quarter of the amount at the start and every three months after.'),
    ('MILESTONE_30_40_30', 'Three milestones, 30/40/30', '30% at the first milestone, 40% at the second and 30% at the third.')
  RETURNING id, code)
INSERT INTO schedule_template_line (template_id, seq, share, offset_months, by_milestone, label)
SELECT t.id, l.seq, l.share, l.offset_months, l.by_milestone, l.label
  FROM t JOIN (VALUES
    ('FOUR_QUARTERLY', 1, 25, 0, false, 'Quarter 1'), ('FOUR_QUARTERLY', 2, 25, 3, false, 'Quarter 2'),
    ('FOUR_QUARTERLY', 3, 25, 6, false, 'Quarter 3'), ('FOUR_QUARTERLY', 4, 25, 9, false, 'Quarter 4'),
    ('MILESTONE_30_40_30', 1, 30, 0, true, 'Milestone 1'), ('MILESTONE_30_40_30', 2, 40, 0, true, 'Milestone 2'),
    ('MILESTONE_30_40_30', 3, 30, 0, true, 'Milestone 3')) AS l(code, seq, share, offset_months, by_milestone, label)
    ON l.code = t.code;

-- ---------------------------------------------------------------------------------------------------------------
-- The engine.

-- Split an amount by shares to the cent; the last takes the rounding, so the parts always sum to the amount.
CREATE FUNCTION schedule_split(p_amount numeric, p_shares numeric[]) RETURNS numeric[]
  LANGUAGE plpgsql IMMUTABLE SET search_path FROM CURRENT AS $$
DECLARE total numeric := (SELECT sum(s) FROM unnest(p_shares) s); parts numeric[] := '{}'; acc numeric := 0; part numeric;
BEGIN
  IF p_shares IS NULL OR cardinality(p_shares) = 0 THEN
    RETURN parts;
  END IF;
  FOR i IN 1 .. cardinality(p_shares) - 1 LOOP
    part := round(p_amount * p_shares[i] / total, 2);
    parts := parts || part;
    acc := acc + part;
  END LOOP;
  RETURN parts || (p_amount - acc);
END $$;

-- Who may run a contract line's schedules: its project's manager or a billing_admin, as a person, not an agent.
CREATE FUNCTION schedule_may(p_line uuid) RETURNS uuid
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); proj uuid;
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL THEN
    RAISE EXCEPTION 'schedules: a signed-in person does this, not an agent' USING ERRCODE = 'insufficient_privilege';
  END IF;
  SELECT project_id INTO proj FROM contract_line WHERE id = p_line;
  IF proj IS NULL OR NOT billable_may(proj, 'hold') THEN
    RAISE EXCEPTION 'schedules: only the project''s manager or a billing admin runs contract line %''s schedules', p_line
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN me;
END $$;

-- Hand a due installment on. Billing: one billable row (once, by the unique key). Revenue: waits for recognition.
CREATE FUNCTION schedule_installment_hand_on(p_installment uuid) RETURNS uuid
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE i schedule_installment; s schedule; cl contract_line; bid uuid;
BEGIN
  SELECT * INTO i FROM schedule_installment WHERE id = p_installment;
  SELECT * INTO s FROM schedule WHERE id = i.schedule_id;
  IF s.kind <> 'billing' THEN
    RETURN NULL;
  END IF;
  SELECT * INTO cl FROM contract_line WHERE id = s.contract_line_id;
  INSERT INTO billable_transaction (project_transaction_id, contract_line_id, project_id, employment_id, txn_date, quantity,
                                    rate, amount, currency, status, unbillable_reason, rate_rule, priced_at,
                                    schedule_installment_id)
  VALUES (NULL, cl.id, cl.project_id, NULL, i.due_date, NULL, NULL, i.amount, s.currency, 'unbilled', NULL, 'schedule', now(),
          i.id)
  ON CONFLICT (schedule_installment_id) WHERE schedule_installment_id IS NOT NULL DO NOTHING
  RETURNING id INTO bid;
  RETURN bid;
END $$;

-- Make one scheduled installment due on a date, and hand it on.
CREATE FUNCTION schedule_make_due(p_installment uuid, p_date date) RETURNS boolean
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
BEGIN
  UPDATE schedule_installment SET status = 'due', due_date = p_date, updated_at = now()
   WHERE id = p_installment AND status = 'scheduled'
     AND EXISTS (SELECT 1 FROM schedule s JOIN contract_line cl ON cl.id = s.contract_line_id
                   JOIN customer_contract cc ON cc.id = cl.contract_id
                  WHERE s.id = schedule_id AND s.status = 'active' AND cl.status = 'active' AND cc.status = 'approved');
  IF NOT FOUND THEN
    RETURN false;
  END IF;
  PERFORM schedule_installment_hand_on(p_installment);
  RETURN true;
END $$;

-- Generate a schedule for a contract line from a template. Milestone shares take the given milestone tasks in order.
CREATE FUNCTION generate_schedule(p_kind text, p_contract_line uuid, p_template text, p_start date,
                                  p_milestones uuid[] DEFAULT '{}') RETURNS uuid
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := schedule_may(p_contract_line); cl contract_line; cur char(3); t schedule_template; sid uuid;
        lines schedule_template_line[]; amounts numeric[]; m int := 0; task uuid; tk project_task;
BEGIN
  SELECT * INTO cl FROM contract_line WHERE id = p_contract_line;
  IF cl.status <> 'active' OR NOT EXISTS (SELECT 1 FROM customer_contract cc WHERE cc.id = cl.contract_id AND cc.status = 'approved') THEN
    RAISE EXCEPTION 'generate_schedule: line % is % or its contract is not approved; only live lines are scheduled', cl.id, cl.status
      USING ERRCODE = '22023';
  END IF;
  -- Low: a time-and-materials project already bills its hours; a fixed fee on it would bill the work twice.
  IF NOT EXISTS (SELECT 1 FROM project p WHERE p.id = cl.project_id AND p.billing_type IN ('fixed_fee', 'mixed')) THEN
    RAISE EXCEPTION 'generate_schedule: the line''s project bills by time; schedules are for fixed-fee or mixed projects'
      USING ERRCODE = '22023';
  END IF;
  IF cl.line_type NOT IN ('fixed_fee', 'milestone', 'subscription') OR cl.amount IS NULL THEN
    RAISE EXCEPTION 'generate_schedule: line % is % with amount %; only fixed-fee, milestone or subscription lines with an amount are scheduled',
      cl.id, cl.line_type, cl.amount USING ERRCODE = '22023';
  END IF;
  IF p_kind NOT IN ('billing', 'revenue') THEN
    RAISE EXCEPTION 'generate_schedule: kind is billing or revenue' USING ERRCODE = '22023';
  END IF;
  SELECT * INTO t FROM schedule_template WHERE code = p_template;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'generate_schedule: no template %', p_template USING ERRCODE = '22023';
  END IF;
  SELECT array_agg(l ORDER BY l.seq) INTO lines FROM schedule_template_line l WHERE l.template_id = t.id;
  IF (SELECT count(*) FROM unnest(lines) l WHERE l.by_milestone) <> coalesce(cardinality(p_milestones), 0) THEN
    RAISE EXCEPTION 'generate_schedule: template % needs % milestone tasks, % given', p_template,
      (SELECT count(*) FROM unnest(lines) l WHERE l.by_milestone), coalesce(cardinality(p_milestones), 0) USING ERRCODE = '22023';
  END IF;
  SELECT currency INTO cur FROM customer_contract WHERE id = cl.contract_id;
  INSERT INTO schedule (kind, contract_line_id, template_id, total_amount, currency, start_date, created_by)
  VALUES (p_kind, cl.id, t.id, cl.amount, cur, p_start, me) RETURNING id INTO sid;
  amounts := schedule_split(cl.amount, (SELECT array_agg(l.share ORDER BY l.seq) FROM unnest(lines) l));
  FOR k IN 1 .. cardinality(lines) LOOP
    task := NULL;
    IF lines[k].by_milestone THEN
      m := m + 1;
      task := p_milestones[m];
      SELECT * INTO tk FROM project_task WHERE id = task;
      IF NOT FOUND OR tk.project_id IS DISTINCT FROM cl.project_id OR NOT tk.is_milestone THEN
        RAISE EXCEPTION 'generate_schedule: % is not a milestone task on the line''s project', task USING ERRCODE = '22023';
      END IF;
    END IF;
    INSERT INTO schedule_installment (schedule_id, seq, share, label, planned_date, milestone_task_id, amount)
    VALUES (sid, lines[k].seq, lines[k].share, lines[k].label,
            CASE WHEN task IS NULL THEN (p_start + make_interval(months => lines[k].offset_months))::date ELSE tk.end_date END,
            task, amounts[k]);
  END LOOP;
  PERFORM core_insert_event('schedule.generated', 'schedule', sid, p_start,
    jsonb_build_object('kind', p_kind, 'contract_line_id', cl.id, 'project_id', cl.project_id, 'template', p_template,
                       'total_amount', cl.amount, 'currency', cur, 'installments', cardinality(lines)),
    NULL, NULL, NULL, NULL, NULL, NULL, NULL);
  -- A milestone already complete makes its installment due now.
  PERFORM schedule_make_due(i.id, pt.completed_on)
     FROM schedule_installment i JOIN project_task pt ON pt.id = i.milestone_task_id
    WHERE i.schedule_id = sid AND pt.completed_on IS NOT NULL;
  RETURN sid;
END $$;

-- Mark a milestone complete: every scheduled installment waiting on it falls due (billing: a billable row now).
CREATE FUNCTION complete_milestone(p_task uuid, p_on date DEFAULT current_date, p_reason text DEFAULT NULL) RETURNS integer
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); tk project_task; n int := 0; i record;
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL THEN
    RAISE EXCEPTION 'complete_milestone: a signed-in person does this, not an agent' USING ERRCODE = 'insufficient_privilege';
  END IF;
  SELECT * INTO tk FROM project_task WHERE id = p_task FOR UPDATE;
  IF NOT FOUND OR NOT billable_may(tk.project_id, 'hold') THEN
    RAISE EXCEPTION 'complete_milestone: only the project''s manager or a billing admin completes milestone %', p_task
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NOT tk.is_milestone THEN
    RAISE EXCEPTION 'complete_milestone: task % is not a milestone', p_task USING ERRCODE = '22023';
  END IF;
  IF tk.completed_on IS NOT NULL THEN
    RAISE EXCEPTION 'complete_milestone: % was completed on %', tk.name, tk.completed_on USING ERRCODE = '22023';
  END IF;
  IF p_on IS NULL OR p_on > current_date THEN
    RAISE EXCEPTION 'complete_milestone: a milestone is completed today or earlier, not on %', p_on USING ERRCODE = '22023';
  END IF;
  IF p_on < current_date - 30 AND NOT core_has_role('billing_admin') THEN
    RAISE EXCEPTION 'complete_milestone: back-dating more than 30 days is for a billing admin' USING ERRCODE = 'insufficient_privilege';
  END IF;
  UPDATE project_task SET completed_on = p_on, percent_complete = 100, updated_at = now() WHERE id = p_task;
  FOR i IN SELECT si.id FROM schedule_installment si WHERE si.milestone_task_id = p_task AND si.status = 'scheduled'
           ORDER BY si.id LOOP
    IF schedule_make_due(i.id, p_on) THEN
      n := n + 1;
    END IF;
  END LOOP;
  PERFORM core_insert_event('project_milestone.marked_complete', 'project_task', p_task, p_on,
    jsonb_build_object('project_id', tk.project_id, 'name', tk.name, 'installments_due', n), NULL, NULL, p_reason,
    NULL, NULL, NULL, NULL);
  RETURN n;
END $$;

-- Date-based installments of a project's schedules that fall due through a date.
CREATE FUNCTION release_due_installments(p_project uuid, p_through date DEFAULT current_date) RETURNS integer
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); n int := 0; i record;
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL OR NOT billable_may(p_project, 'hold') THEN
    RAISE EXCEPTION 'release_due_installments: the project''s manager or a billing admin, as a person'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_through IS NULL OR p_through > current_date THEN
    RAISE EXCEPTION 'release_due_installments: installments fall due through today at the latest, not %', p_through
      USING ERRCODE = '22023';
  END IF;
  FOR i IN SELECT si.id, si.planned_date FROM schedule_installment si JOIN schedule s ON s.id = si.schedule_id
             JOIN contract_line cl ON cl.id = s.contract_line_id
            WHERE cl.project_id = p_project AND s.status = 'active' AND si.status = 'scheduled'
              AND si.milestone_task_id IS NULL AND si.planned_date <= p_through
            ORDER BY si.planned_date, si.id LOOP
    IF schedule_make_due(i.id, i.planned_date) THEN
      n := n + 1;
    END IF;
  END LOOP;
  RETURN n;
END $$;

-- A contract line's schedules and installments, for the people who run them.
CREATE FUNCTION get_schedule(p_contract_line uuid)
  RETURNS TABLE (schedule_id uuid, kind text, template text, total_amount numeric, currency char(3), seq integer,
                 label text, planned_date date, milestone text, amount numeric, status text, due_date date,
                 billable_transaction_id uuid, billable_status text)
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
#variable_conflict use_column
DECLARE proj uuid;
BEGIN
  SELECT project_id INTO proj FROM contract_line WHERE id = p_contract_line;
  IF proj IS NULL OR NOT billable_may(proj, 'read') THEN
    RAISE EXCEPTION 'get_schedule: only the project''s manager or a billing admin sees contract line %''s schedules', p_contract_line
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN QUERY
    SELECT s.id, s.kind, t.code, s.total_amount, s.currency, i.seq, i.label, i.planned_date, pt.name, i.amount, i.status,
           i.due_date, b.id, b.status
      FROM schedule s JOIN schedule_template t ON t.id = s.template_id
      JOIN schedule_installment i ON i.schedule_id = s.id
      LEFT JOIN project_task pt ON pt.id = i.milestone_task_id
      LEFT JOIN billable_transaction b ON b.schedule_installment_id = i.id
     WHERE s.contract_line_id = p_contract_line AND s.status = 'active'
     ORDER BY s.kind, i.seq;
END $$;

-- Re-project a contract line's schedules to a new amount. Only installments still scheduled move; what is due stays.
-- Returns the before and after per schedule. Changes nothing unless p_apply; then records an amendment and an event.
CREATE FUNCTION amend_line_amount(p_contract_line uuid, p_new_amount numeric, p_reason text, p_apply boolean DEFAULT false)
  RETURNS jsonb
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := schedule_may(p_contract_line); cl contract_line; s schedule; fixed numeric; open_ids uuid[];
        shares numeric[]; amounts numeric[]; was jsonb; becomes jsonb; res jsonb := '[]'; ev bigint;
BEGIN
  IF p_reason IS NULL OR length(btrim(p_reason)) < 3 THEN
    RAISE EXCEPTION 'amend_line_amount: give a reason' USING ERRCODE = '22023';
  END IF;
  SELECT * INTO cl FROM contract_line WHERE id = p_contract_line FOR UPDATE;
  IF cl.line_type NOT IN ('fixed_fee', 'milestone', 'subscription') THEN
    RAISE EXCEPTION 'amend_line_amount: only fixed-fee, milestone or subscription lines are amended here, not %', cl.line_type
      USING ERRCODE = '22023';
  END IF;
  IF p_apply AND (NOT core_has_role('billing_admin')
                  OR EXISTS (SELECT 1 FROM project p WHERE p.id = cl.project_id AND p.manager_person_id = me)) THEN
    RAISE EXCEPTION 'amend_line_amount: a billing admin who is not the project''s manager applies an amendment; the manager may preview it'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_new_amount IS NULL OR p_new_amount < 0 OR p_new_amount <> round(p_new_amount, 2) THEN
    RAISE EXCEPTION 'amend_line_amount: the new amount is a non-negative amount to the cent' USING ERRCODE = '22023';
  END IF;
  FOR s IN SELECT * FROM schedule WHERE contract_line_id = cl.id AND status = 'active' ORDER BY kind FOR UPDATE LOOP
    SELECT coalesce(sum(amount) FILTER (WHERE status = 'due'), 0),
           array_agg(id ORDER BY seq) FILTER (WHERE status = 'scheduled'),
           array_agg(share ORDER BY seq) FILTER (WHERE status = 'scheduled'),
           jsonb_agg(jsonb_build_object('seq', seq, 'label', label, 'amount', amount, 'status', status) ORDER BY seq)
      INTO fixed, open_ids, shares, was
      FROM schedule_installment WHERE schedule_id = s.id;
    IF p_new_amount < fixed THEN
      RAISE EXCEPTION 'amend_line_amount: % of the % schedule is already due; the line cannot go below it', fixed, s.kind
        USING ERRCODE = '22023';
    END IF;
    IF open_ids IS NULL AND p_new_amount <> fixed THEN
      RAISE EXCEPTION 'amend_line_amount: every installment of the % schedule is due; nothing is left to re-project', s.kind
        USING ERRCODE = '22023';
    END IF;
    amounts := schedule_split(p_new_amount - fixed, shares);
    SELECT jsonb_agg(jsonb_build_object('seq', i.seq, 'label', i.label,
             'amount', CASE WHEN i.status = 'scheduled' THEN amounts[array_position(open_ids, i.id)] ELSE i.amount END,
             'status', i.status) ORDER BY i.seq)
      INTO becomes FROM schedule_installment i WHERE i.schedule_id = s.id;
    res := res || jsonb_build_object('schedule_id', s.id, 'kind', s.kind, 'from_amount', s.total_amount,
                                     'to_amount', p_new_amount, 'already_due', fixed, 'before', was, 'after', becomes);
    IF p_apply AND open_ids IS NOT NULL THEN
      UPDATE schedule_installment i SET amount = amounts[array_position(open_ids, i.id)], updated_at = now()
       WHERE i.id = ANY (open_ids);
    END IF;
    IF p_apply THEN
      UPDATE schedule SET total_amount = p_new_amount, updated_at = now() WHERE id = s.id;
    END IF;
  END LOOP;
  IF p_apply THEN
    PERFORM 1 FROM customer_contract WHERE id = cl.contract_id FOR UPDATE;
    INSERT INTO contract_amendment (contract_id, amendment_number, amendment_type, effective_date, change_amount,
                                    description, snapshot)
    VALUES (cl.contract_id,
            coalesce((SELECT max(amendment_number) FROM contract_amendment WHERE contract_id = cl.contract_id), 0) + 1,
            'line_amount', current_date, p_new_amount - coalesce(cl.amount, 0), p_reason, to_jsonb(cl));
    UPDATE contract_line SET amount = p_new_amount, updated_at = now() WHERE id = cl.id;
    ev := core_insert_event('schedule.amended', 'contract_line', cl.id, current_date,
      jsonb_build_object('project_id', cl.project_id, 'from_amount', cl.amount, 'to_amount', p_new_amount, 'schedules', res),
      jsonb_build_object('amount', cl.amount), NULL, p_reason, NULL, NULL, NULL, NULL);
  END IF;
  RETURN jsonb_build_object('contract_line_id', cl.id, 'applied', p_apply, 'from_amount', cl.amount,
                            'to_amount', p_new_amount, 'schedules', res);
END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- The hub's readers now carry installment rows too (no worker, no hours): get_unbilled gains a source column.
DROP FUNCTION get_unbilled(uuid, date);
CREATE FUNCTION get_unbilled(p_project uuid, p_through date DEFAULT current_date)
  RETURNS TABLE (billable_transaction_id uuid, txn_date date, worker_number text, hours numeric, rate numeric,
                 amount numeric, currency char(3), status text, reason text, age_days integer, source text)
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
#variable_conflict use_column
BEGIN
  IF NOT billable_may(p_project, 'read') THEN
    RAISE EXCEPTION 'get_unbilled: only the project''s manager or a billing admin sees its unbilled time'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN QUERY
    SELECT b.id, b.txn_date, em.worker_number, b.quantity, b.rate, b.amount, b.currency, b.status,
           coalesce(b.unbillable_reason, CASE WHEN si.id IS NOT NULL THEN 'Installment ' || si.seq || coalesce(': ' || si.label, '') END),
           (p_through - b.txn_date)::int, CASE WHEN si.id IS NOT NULL THEN 'installment' ELSE 'time' END
      FROM billable_transaction b LEFT JOIN employment em ON em.id = b.employment_id
      LEFT JOIN schedule_installment si ON si.id = b.schedule_installment_id
     WHERE b.project_id = p_project AND b.txn_date <= p_through AND b.status IN ('unbilled', 'on_hold')
     ORDER BY b.txn_date, em.worker_number NULLS FIRST, b.id;
END $$;

CREATE OR REPLACE FUNCTION explain_rate(p_billable uuid) RETURNS jsonb
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE b billable_transaction; res jsonb;
BEGIN
  SELECT * INTO b FROM billable_transaction WHERE id = p_billable;
  IF NOT FOUND OR NOT billable_may(b.project_id, 'read') THEN
    RAISE EXCEPTION 'explain_rate: no billable row % that you may see', p_billable USING ERRCODE = 'insufficient_privilege';
  END IF;
  SELECT jsonb_build_object(
           'billable_transaction_id', b.id, 'project', p.code, 'worker_number', em.worker_number,
           'work_date', b.txn_date, 'hours', b.quantity, 'rate', b.rate, 'amount', b.amount, 'currency', b.currency,
           'status', b.status, 'rule', b.rate_rule,
           'rule_text', CASE b.rate_rule
              WHEN 'worker_override' THEN 'The rate card line set for this worker on the project''s contract.'
              WHEN 'role' THEN 'The rate card line for the worker''s role on this project (the highest when several apply).'
              WHEN 'worker_default' THEN 'No contract rate applied, so the worker''s own default bill rate.'
              WHEN 'none' THEN 'No rate applied, so the time is on hold.'
              WHEN 'schedule' THEN 'A billing installment of the contract line''s schedule that fell due.'
              ELSE 'Not billed: ' || coalesce(b.unbillable_reason, '') END,
           'reason', b.unbillable_reason,
           'installment', CASE WHEN si.id IS NOT NULL THEN jsonb_build_object(
              'seq', si.seq, 'label', si.label, 'due_date', si.due_date, 'milestone', mt.name, 'template', st.code,
              'schedule_total', s.total_amount) END,
           'rate_card_line', CASE WHEN rl.id IS NOT NULL THEN jsonb_build_object(
              'id', rl.id, 'rate', rl.rate, 'unit', rl.unit, 'role', pr.name,
              'for_worker', rl.employment_id IS NOT NULL) END,
           'rate_card', CASE WHEN rc.id IS NOT NULL THEN jsonb_build_object(
              'id', rc.id, 'name', rc.name, 'currency', rc.currency, 'valid_from', rc.valid_from, 'valid_to', rc.valid_to) END,
           'contract_line', CASE WHEN cl.id IS NOT NULL THEN jsonb_build_object(
              'id', cl.id, 'contract_number', cc.contract_number, 'line_number', cl.line_number, 'line_type', cl.line_type,
              'start_date', cl.start_date, 'end_date', cl.end_date) END,
           'effective_from', b.rate_valid_from, 'effective_to', b.rate_valid_to,
           'check', CASE WHEN b.rate IS NOT NULL THEN
              jsonb_build_object('hours_times_rate', round(b.quantity * b.rate, 2), 'equals_amount', round(b.quantity * b.rate, 2) = b.amount) END)
    INTO res
    FROM project p LEFT JOIN employment em ON em.id = b.employment_id
    LEFT JOIN rate_card_line rl ON rl.id = b.rate_card_line_id
    LEFT JOIN project_role pr ON pr.id = rl.project_role_id
    LEFT JOIN rate_card rc ON rc.id = rl.rate_card_id
    LEFT JOIN contract_line cl ON cl.id = b.contract_line_id
    LEFT JOIN customer_contract cc ON cc.id = cl.contract_id
    LEFT JOIN schedule_installment si ON si.id = b.schedule_installment_id
    LEFT JOIN schedule s ON s.id = si.schedule_id
    LEFT JOIN schedule_template st ON st.id = s.template_id
    LEFT JOIN project_task mt ON mt.id = si.milestone_task_id
   WHERE p.id = b.project_id;
  RETURN res;
END $$;

-- The superseded tables say so.
COMMENT ON TABLE billing_schedule IS 'Superseded by schedule (kind billing, PSA-007); empty, kept until the migration map moves. Workday: billing_schedule, billing_schedule_template, billing_cycle, billing_period, prepaid_mapping.';
COMMENT ON TABLE billing_installment IS 'Superseded by schedule_installment (PSA-007); empty, kept until the migration map moves. Workday: billing_installment, billing_installment_line, milestone_source.';
COMMENT ON TABLE revenue_schedule IS 'Superseded by schedule (kind revenue, PSA-007); empty, kept until the migration map moves. Workday: revenue_recognition_schedule, revenue_recognition_schedule_template, schedule_type, revenue_treatment.';
COMMENT ON TABLE revenue_installment IS 'Superseded by schedule_installment (PSA-007); empty, kept until the migration map moves. Workday: revenue_recognition_installment + revenue_recognition_installment_line (merged), percent_complete_line, revenue_status.';

-- ---------------------------------------------------------------------------------------------------------------
REVOKE ALL ON FUNCTION schedule_installment_guard(), schedule_split(numeric, numeric[]), schedule_may(uuid),
  schedule_installment_hand_on(uuid), schedule_make_due(uuid, date), generate_schedule(text, uuid, text, date, uuid[]),
  complete_milestone(uuid, date, text), release_due_installments(uuid, date), get_schedule(uuid),
  amend_line_amount(uuid, numeric, text, boolean), get_unbilled(uuid, date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION generate_schedule(text, uuid, text, date, uuid[]), complete_milestone(uuid, date, text),
  release_due_installments(uuid, date), get_schedule(uuid), amend_line_amount(uuid, numeric, text, boolean),
  get_unbilled(uuid, date) TO core_app;
