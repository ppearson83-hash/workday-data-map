-- PSA migration 0019 (PSA-008): recognise revenue on the schedule engine, with a contract asset and liability
-- roll-forward. Billing and revenue are separate books on the same contract line: billing is the invoices (PSA-005),
-- revenue is the approved recognitions below, and neither changes the other.
--
-- How a line recognises (contract_line.revenue_treatment):
--   * straight_line: the line amount spread by days from start_date to end_date. Its kind 'revenue' schedule on the
--     PSA-007 engine has one installment per calendar month (template STRAIGHT_LINE_MONTHLY, share = days in the
--     month), made at the first recognition unless the line already has an active revenue schedule (activation makes
--     one from attributes.revenue_template); a period recognises the installments planned in it.
--   * milestone: the revenue schedule's installments that fell due (milestone completed, or date reached) by the end
--     of the period. A milestone line with no revenue schedule is skipped and says so.
--   * as_delivered (time and materials): the priced value of time on the line delivered by the end of the period
--     (billable rows from time, unbilled, held or invoiced, not written off), whatever has been billed. A rate change
--     that starts a new line (PSA-014) recognises on that line from its date.
--   * percent_complete: the line amount times the project's percent complete, actual to date over EAC (PSA-009
--     forecast_figures at standard cost, so no pay is read), on cost or on hours (attributes.percent_complete_basis,
--     cost by default), capped at 100%. Every percent-complete line of a project takes the project's percent of its
--     own amount. The inputs are kept with the result.
--   * as_billed and manual (and no treatment): not recognised here; revenue is what was billed.
--   For as_delivered and percent_complete the engine schedule (template PER_PERIOD) gets one installment per
--   approved period with a positive amount; a percent-complete catch-down (EAC up) is a negative recognition with no
--   installment.
--
-- Commands:
--   * recognize_revenue(contract, period end, apply): drafts one recognition per line for the calendar month that
--     holds the date: the amount is the cumulative figure to the month end less what earlier periods recognised.
--     Dry run by default. A revenue_accountant or billing_admin, or their agent for a dry run only. The period must
--     have ended, must not be closed in Finance, and no later period of the contract may already be approved.
--   * decide_revenue(contract, period end, approve, reason): a human revenue_accountant who drafted none of the
--     period's recognitions approves or rejects all of them. Approval moves the recognised installments out of
--     'scheduled' (so an amendment cannot re-project recognised revenue), works out each line's contract asset or
--     liability, and writes one revenue.recognized event and outbox message in the FIN-007 envelope carrying the
--     reclassification journal: invoices already posted billing to revenue, so the journal moves the difference
--     between what was billed and what was recognised into the contract asset or liability. Either Finance's
--     intake (FIN-007, built-in ledger) or an external ledger posts it.
--   * get_revenue_rollforward(contract, from, to): per line and month, opening, billed, recognised and closing, with
--     closing split into contract asset (recognised ahead of billing, an unbilled receivable) and contract liability
--     (billed ahead, deferred revenue), and a difference column that is opening + recognised - billed - closing.
--
-- Contract asset and liability are worked out per contract line, as the roll-forward reports them; IFRS 15 presents
-- them net per contract, which is the contract total of the same report.

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

ALTER TABLE contract_line DROP CONSTRAINT contract_line_revenue_treatment_check;
ALTER TABLE contract_line ADD CONSTRAINT contract_line_revenue_treatment_check
  CHECK (revenue_treatment IN ('as_billed', 'as_delivered', 'straight_line', 'percent_complete', 'milestone', 'manual'));
COMMENT ON COLUMN contract_line.revenue_treatment IS 'How the line recognises revenue (PSA-008): as_delivered (time at bill rates as worked), straight_line (amount by days from start to end), percent_complete (amount times actual over EAC), milestone (revenue schedule installments as they fall due), as_billed or manual (not recognised by PSA).';

INSERT INTO role_definition (code, area, description) VALUES
  ('revenue_accountant', 'finance', 'Approves revenue recognition for customer contracts (PSA-008)')
ON CONFLICT DO NOTHING;
INSERT INTO sod_duty (code, description) VALUES ('approve_revenue', 'Approve revenue recognition') ON CONFLICT DO NOTHING;
INSERT INTO sod_role_duty (role_code, duty_code) VALUES ('revenue_accountant', 'approve_revenue') ON CONFLICT DO NOTHING;
-- Rates price as-delivered revenue directly: whoever sets a rate card does not approve the revenue it makes.
INSERT INTO sod_rule (code, kind, duty_a, duty_b, description) VALUES
  ('rate_card_and_revenue', 'toxic_pair', 'create_rate_card', 'approve_revenue', 'Create a rate card and approve the revenue it prices')
ON CONFLICT DO NOTHING;

WITH t AS (
  INSERT INTO schedule_template (code, name, description) VALUES
    ('STRAIGHT_LINE_MONTHLY', 'Straight line, monthly', 'PSA-008: one revenue installment per calendar month from the line''s start to its end, weighted by days.'),
    ('PER_PERIOD', 'One installment per recognised period', 'PSA-008: time and materials or percent complete; each approved period with revenue adds one installment.')
  RETURNING id)
INSERT INTO schedule_template_line (template_id, seq, share, offset_months, by_milestone, label)
SELECT t.id, 1, 1, 0, false, 'Period' FROM t;

CREATE TABLE revenue_recognition (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  contract_line_id  uuid NOT NULL REFERENCES contract_line(id),
  period_start      date NOT NULL,
  period_end        date NOT NULL,
  method            text NOT NULL CHECK (method IN ('straight_line', 'milestone', 'as_delivered', 'percent_complete')),
  amount            numeric(18,2) NOT NULL,
  cumulative        numeric(18,2) NOT NULL,
  inputs            jsonb NOT NULL DEFAULT '{}',
  installment_ids   uuid[] NOT NULL DEFAULT '{}',
  status            text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'approved', 'rejected')),
  drafted_by        uuid NOT NULL REFERENCES person(id),
  drafted_via_agent text,
  drafted_at        timestamptz NOT NULL DEFAULT now(),
  decided_by        uuid REFERENCES person(id),
  decided_at        timestamptz,
  decision_reason   text,
  billed_to_date    numeric(18,2),
  net_to_date       numeric(18,2),
  batch_id          uuid,
  event_id          bigint,
  CHECK (period_end >= period_start),
  CHECK ((status = 'draft') = (decided_at IS NULL)),
  CHECK ((status = 'approved') = (net_to_date IS NOT NULL))
);
COMMENT ON TABLE revenue_recognition IS 'PSA-008: revenue recognised on a contract line for one period: drafted by recognize_revenue, approved or rejected by a revenue accountant (decide_revenue). Approved rows are the revenue book. Workday: revenue_recognition_installment, revenue_recognition_installment_line, percent_complete_line.';
COMMENT ON COLUMN revenue_recognition.id IS 'Surrogate key.';
COMMENT ON COLUMN revenue_recognition.contract_line_id IS 'The contract line.';
COMMENT ON COLUMN revenue_recognition.period_start IS 'First day of the period (a calendar month).';
COMMENT ON COLUMN revenue_recognition.period_end IS 'Last day of the period.';
COMMENT ON COLUMN revenue_recognition.method IS 'straight_line, milestone, as_delivered or percent_complete (the line treatment it used).';
COMMENT ON COLUMN revenue_recognition.amount IS 'Revenue for the period; negative for a percent-complete catch-down.';
COMMENT ON COLUMN revenue_recognition.cumulative IS 'Revenue recognised on the line through the period end, this period included.';
COMMENT ON COLUMN revenue_recognition.inputs IS 'The figures the amount came from: days, installments, delivered value, or cost or hours to date against EAC with the percent.';
COMMENT ON COLUMN revenue_recognition.installment_ids IS 'The revenue schedule installments this period recognises.';
COMMENT ON COLUMN revenue_recognition.status IS 'draft, approved (revenue) or rejected.';
COMMENT ON COLUMN revenue_recognition.drafted_by IS 'The person who drafted it, or whose agent did.';
COMMENT ON COLUMN revenue_recognition.drafted_via_agent IS 'The agent that drafted it, if one did.';
COMMENT ON COLUMN revenue_recognition.drafted_at IS 'When it was drafted.';
COMMENT ON COLUMN revenue_recognition.decided_by IS 'The revenue accountant who approved or rejected it.';
COMMENT ON COLUMN revenue_recognition.decided_at IS 'When it was approved or rejected.';
COMMENT ON COLUMN revenue_recognition.decision_reason IS 'Why it was rejected, or a note on approval.';
COMMENT ON COLUMN revenue_recognition.billed_to_date IS 'Billed on the line through the period end, at approval.';
COMMENT ON COLUMN revenue_recognition.net_to_date IS 'Cumulative revenue less billed to date at approval: above zero a contract asset, below zero a contract liability.';
COMMENT ON COLUMN revenue_recognition.batch_id IS 'The approval it was part of (one per contract and period); the id of the revenue.recognized document.';
COMMENT ON COLUMN revenue_recognition.event_id IS 'The revenue.recognized event that carried the journal, when the period moved the ledger.';
CREATE UNIQUE INDEX ux_revenue_recognition_period ON revenue_recognition (contract_line_id, period_end) WHERE status <> 'rejected';
CREATE INDEX ix_revenue_recognition_batch ON revenue_recognition (batch_id) WHERE batch_id IS NOT NULL;

-- Drafted figures never change; a draft is decided once, and a decided row never changes or goes away (an approved
-- row is stamped once with the event that carried its journal).
CREATE FUNCTION revenue_recognition_guard() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'revenue_recognition: rows are never deleted; reject a draft instead' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF OLD.status <> 'draft' AND NOT (OLD.status = 'approved' AND OLD.event_id IS NULL AND NEW.event_id IS NOT NULL
                                   AND (to_jsonb(NEW) - 'event_id') = (to_jsonb(OLD) - 'event_id')) THEN
    RAISE EXCEPTION 'revenue_recognition %: it is % and no longer changes', OLD.id, OLD.status USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF (NEW.contract_line_id, NEW.period_start, NEW.period_end, NEW.method, NEW.amount, NEW.cumulative, NEW.inputs,
      NEW.drafted_by, NEW.drafted_via_agent, NEW.drafted_at)
     IS DISTINCT FROM
     (OLD.contract_line_id, OLD.period_start, OLD.period_end, OLD.method, OLD.amount, OLD.cumulative, OLD.inputs,
      OLD.drafted_by, OLD.drafted_via_agent, OLD.drafted_at) THEN
    RAISE EXCEPTION 'revenue_recognition %: drafted figures never change; reject it and draft again', OLD.id
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_revenue_recognition_guard BEFORE UPDATE OR DELETE ON revenue_recognition
  FOR EACH ROW EXECUTE FUNCTION revenue_recognition_guard();
CREATE TRIGGER trg_revenue_recognition_no_truncate BEFORE TRUNCATE ON revenue_recognition
  FOR EACH STATEMENT EXECUTE FUNCTION billable_no_truncate();

ALTER TABLE revenue_recognition ENABLE ROW LEVEL SECURITY;
ALTER TABLE revenue_recognition FORCE ROW LEVEL SECURITY;
REVOKE ALL ON revenue_recognition FROM core_app;

-- ---------------------------------------------------------------------------------------------------------------
-- Who may. draft: a revenue accountant or billing admin (an agent dry-runs only, checked by the command). approve:
-- a revenue accountant, as a person. read: those, an invoice approver, or the manager of every project on the contract.
CREATE FUNCTION revenue_may(p_contract uuid, p_what text) RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT core_person_id() IS NOT NULL AND EXISTS (SELECT 1 FROM customer_contract WHERE id = p_contract) AND CASE p_what
    WHEN 'approve' THEN core_via_agent() IS NULL AND core_has_role('revenue_accountant')
    WHEN 'draft' THEN core_has_role('revenue_accountant') OR core_has_role('billing_admin')
    ELSE core_has_role('revenue_accountant') OR core_has_role('billing_admin') OR core_has_role('invoice_approver')
         OR (EXISTS (SELECT 1 FROM contract_line WHERE contract_id = p_contract AND project_id IS NOT NULL)
             AND NOT EXISTS (SELECT 1 FROM contract_line cl JOIN project p ON p.id = cl.project_id
                              WHERE cl.contract_id = p_contract AND p.manager_person_id IS DISTINCT FROM core_person_id()))
  END
$$;

-- Billed on a line through a date: approved invoice lines, voids (reversal invoices) counted negative on their date.
CREATE FUNCTION revenue_billed(p_line uuid, p_through date) RETURNS numeric
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT coalesce(sum(l.amount), 0)::numeric(18,2)
    FROM invoice_line l JOIN invoice i ON i.id = l.invoice_id
   WHERE l.contract_line_id = p_line AND i.status IN ('approved', 'credited') AND i.invoice_date <= p_through
$$;

-- The calendar month holding a date, and the checks every recognition command makes on it.
CREATE FUNCTION revenue_period_check(p_contract uuid, p_date date, OUT period_start date, OUT period_end date)
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE cc customer_contract; st text; ps date; pe date;
BEGIN
  IF p_date IS NULL THEN
    RAISE EXCEPTION 'revenue: give a date in the period' USING ERRCODE = '22023';
  END IF;
  ps := date_trunc('month', p_date)::date;
  pe := (ps + interval '1 month' - interval '1 day')::date;
  IF pe >= (now() AT TIME ZONE 'UTC')::date THEN
    RAISE EXCEPTION 'revenue: the period to % has not ended yet', pe USING ERRCODE = '22023';
  END IF;
  SELECT * INTO cc FROM customer_contract WHERE id = p_contract;
  -- Finance's period status, when Finance runs beside PSA in this database (an external ledger refuses for itself).
  IF to_regclass('fiscal_period') IS NOT NULL THEN
    EXECUTE 'SELECT status FROM fiscal_period WHERE company_id = $1 AND $2 BETWEEN starts_on AND ends_on'
       INTO st USING cc.company_id, pe;
    IF st IN ('closing', 'closed') THEN
      RAISE EXCEPTION 'revenue: the period to % is % in Finance; recognise in an open period', pe, st
        USING ERRCODE = '22023';
    END IF;
  END IF;
  IF EXISTS (SELECT 1 FROM revenue_recognition r JOIN contract_line cl ON cl.id = r.contract_line_id
              WHERE cl.contract_id = p_contract AND r.status = 'approved' AND r.period_end > pe) THEN
    RAISE EXCEPTION 'revenue: a later period of this contract is already recognised; the period to % is closed for it', pe
      USING ERRCODE = '22023';
  END IF;
  period_start := ps;
  period_end := pe;
END $$;

-- The line's active revenue schedule; for a straight-line line with none, make the monthly one.
CREATE FUNCTION revenue_schedule_for(p_line contract_line, p_me uuid, p_make boolean) RETURNS uuid
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE sid uuid; cur char(3); shares numeric[] := '{}'; dates date[] := '{}'; parts numeric[]; m date; a date; b date;
BEGIN
  SELECT id INTO sid FROM schedule WHERE contract_line_id = p_line.id AND kind = 'revenue' AND status = 'active';
  IF sid IS NOT NULL OR NOT p_make THEN
    RETURN sid;
  END IF;
  SELECT currency INTO cur FROM customer_contract WHERE id = p_line.contract_id;
  IF p_line.revenue_treatment = 'straight_line' THEN
    m := date_trunc('month', p_line.start_date)::date;
    WHILE m <= p_line.end_date LOOP
      a := greatest(m, p_line.start_date);
      b := least((m + interval '1 month' - interval '1 day')::date, p_line.end_date);
      shares := shares || (b - a + 1)::numeric;
      dates := dates || b;
      m := (m + interval '1 month')::date;
    END LOOP;
    INSERT INTO schedule (kind, contract_line_id, template_id, total_amount, currency, start_date, created_by)
    VALUES ('revenue', p_line.id, (SELECT id FROM schedule_template WHERE code = 'STRAIGHT_LINE_MONTHLY'), p_line.amount, cur,
            p_line.start_date, p_me)
    RETURNING id INTO sid;
    parts := schedule_split(p_line.amount, shares);
    INSERT INTO schedule_installment (schedule_id, seq, share, label, planned_date, amount)
    SELECT sid, k, shares[k], to_char(dates[k], 'Mon YYYY'), dates[k], parts[k] FROM generate_subscripts(shares, 1) k;
  ELSE
    INSERT INTO schedule (kind, contract_line_id, template_id, total_amount, currency, start_date, created_by)
    VALUES ('revenue', p_line.id, (SELECT id FROM schedule_template WHERE code = 'PER_PERIOD'), 0, cur,
            coalesce(p_line.start_date, current_date), p_me)
    RETURNING id INTO sid;
  END IF;
  RETURN sid;
END $$;

-- One line's recognition for a period: {method, cumulative, amount, inputs, installment_ids} or {skipped: reason}.
CREATE FUNCTION revenue_line_figures(p_line contract_line, p_start date, p_end date) RETURNS jsonb
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE prior numeric; cum numeric; ids uuid[]; sid uuid; inputs jsonb; f jsonb; basis text; done numeric; total numeric;
        pct numeric; n_days int; d_days int;
BEGIN
  IF p_line.revenue_treatment IS NULL OR p_line.revenue_treatment IN ('as_billed', 'manual') THEN
    RETURN jsonb_build_object('skipped', 'revenue is ' || coalesce(p_line.revenue_treatment, 'not set') || ', not recognised here');
  END IF;
  IF EXISTS (SELECT 1 FROM revenue_recognition WHERE contract_line_id = p_line.id AND period_end = p_end AND status <> 'rejected') THEN
    RETURN jsonb_build_object('skipped', 'already drafted or recognised for this period');
  END IF;
  IF EXISTS (SELECT 1 FROM revenue_recognition WHERE contract_line_id = p_line.id AND period_end < p_end AND status = 'draft') THEN
    RETURN jsonb_build_object('skipped', 'an earlier period is still a draft; approve or reject it first');
  END IF;
  SELECT coalesce(sum(amount), 0) INTO prior FROM revenue_recognition
   WHERE contract_line_id = p_line.id AND period_end < p_end AND status = 'approved';
  CASE p_line.revenue_treatment
  WHEN 'straight_line', 'milestone' THEN
    IF p_line.revenue_treatment = 'straight_line'
       AND (p_line.amount IS NULL OR p_line.start_date IS NULL OR p_line.end_date IS NULL) THEN
      RETURN jsonb_build_object('skipped', 'a straight-line line needs an amount, a start date and an end date');
    END IF;
    SELECT id INTO sid FROM schedule WHERE contract_line_id = p_line.id AND kind = 'revenue' AND status = 'active';
    IF sid IS NULL AND p_line.revenue_treatment = 'milestone' THEN
      RETURN jsonb_build_object('skipped', 'a milestone line needs a revenue schedule (attributes.revenue_template at activation)');
    END IF;
    IF sid IS NULL THEN
      -- The monthly schedule is made when the draft is applied; until then work out the same figure by days.
      n_days := p_line.end_date - p_line.start_date + 1;
      d_days := greatest(0, least(p_end, p_line.end_date) - p_line.start_date + 1);
      cum := CASE WHEN d_days >= n_days THEN p_line.amount ELSE round(p_line.amount * d_days / n_days, 2) END;
      ids := '{}';
      inputs := jsonb_build_object('line_amount', p_line.amount, 'start_date', p_line.start_date, 'end_date', p_line.end_date,
                                   'days_in_line', n_days, 'days_to_period_end', d_days, 'schedule', 'made when applied');
    ELSE
      SELECT coalesce(array_agg(i.id ORDER BY i.seq), '{}'),
             coalesce(sum(i.amount), 0)
        INTO ids, cum
        FROM schedule_installment i
       WHERE i.schedule_id = sid AND i.status <> 'cancelled'
         AND NOT EXISTS (SELECT 1 FROM revenue_recognition r WHERE r.contract_line_id = p_line.id AND r.status <> 'rejected'
                            AND i.id = ANY (r.installment_ids))
         AND ((i.status = 'due' AND i.due_date <= p_end)
              OR (i.status = 'scheduled' AND i.milestone_task_id IS NULL AND i.planned_date <= p_end));
      cum := prior + cum;
      inputs := jsonb_build_object('schedule_id', sid, 'installments', cardinality(ids),
                                   'installment_amount', cum - prior, 'line_amount', p_line.amount);
    END IF;
  WHEN 'as_delivered' THEN
    SELECT coalesce(sum(b.amount), 0), count(*) INTO cum, n_days
      FROM billable_transaction b
     WHERE b.contract_line_id = p_line.id AND b.project_transaction_id IS NOT NULL AND b.txn_date <= p_end
       AND b.status IN ('unbilled', 'on_hold', 'invoiced');
    ids := '{}';
    inputs := jsonb_build_object('delivered_to_date', cum, 'time_rows', n_days, 'through', p_end);
  WHEN 'percent_complete' THEN
    IF p_line.amount IS NULL OR p_line.project_id IS NULL THEN
      RETURN jsonb_build_object('skipped', 'a percent-complete line needs an amount and a project');
    END IF;
    basis := coalesce(p_line.attributes ->> 'percent_complete_basis', 'cost');
    IF basis NOT IN ('cost', 'hours') THEN
      RETURN jsonb_build_object('skipped', 'percent_complete_basis is cost or hours');
    END IF;
    f := forecast_figures(p_line.project_id, p_end, 'standard', forecast_plan(p_line.project_id, p_end));
    done := (f -> 'actual' ->> basis)::numeric;
    total := (f -> 'eac' ->> basis)::numeric;
    IF coalesce(total, 0) <= 0 THEN
      RETURN jsonb_build_object('skipped', 'the project has no EAC ' || basis || ' yet');
    END IF;
    pct := least(1, done / total);
    cum := round(p_line.amount * pct, 2);
    ids := '{}';
    inputs := jsonb_build_object('basis', basis, 'cost_basis', 'standard', 'actual_to_date', done, 'eac', total,
                                 'percent_complete', round(100 * pct, 2), 'line_amount', p_line.amount, 'as_of', p_end,
                                 'allocation', 'each percent-complete line of the project takes the project''s percent of its own amount');
  END CASE;
  RETURN jsonb_build_object('method', p_line.revenue_treatment, 'prior', prior, 'cumulative', cum, 'amount', cum - prior,
                            'inputs', inputs, 'installment_ids', to_jsonb(ids));
END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Draft the recognitions of a contract for the month holding p_period_end. Dry run unless p_apply.
CREATE FUNCTION recognize_revenue(p_contract uuid, p_period_end date, p_apply boolean DEFAULT false) RETURNS jsonb
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); agent text := core_via_agent(); cc customer_contract; per record; cl contract_line;
        fig jsonb; out jsonb := '[]'; sid uuid; ids uuid[]; n int := 0;
BEGIN
  IF NOT coalesce(revenue_may(p_contract, 'draft'), false) THEN
    RAISE EXCEPTION 'recognize_revenue: no contract % whose revenue you may draft (a revenue accountant or billing admin)', p_contract
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_apply AND agent IS NOT NULL THEN
    RAISE EXCEPTION 'recognize_revenue: an agent can dry-run revenue, but a person drafts it' USING ERRCODE = 'insufficient_privilege';
  END IF;
  PERFORM pg_advisory_xact_lock(hashtext('psa_revenue:' || p_contract));
  SELECT * INTO cc FROM customer_contract WHERE id = p_contract;
  IF cc.status NOT IN ('approved', 'closed') THEN
    RAISE EXCEPTION 'recognize_revenue: contract % is %; only an approved contract recognises revenue', cc.contract_number, cc.status
      USING ERRCODE = '22023';
  END IF;
  per := revenue_period_check(p_contract, p_period_end);
  FOR cl IN SELECT * FROM contract_line WHERE contract_id = p_contract AND status IN ('active', 'closed') ORDER BY line_number LOOP
    fig := revenue_line_figures(cl, per.period_start, per.period_end);
    IF fig ? 'skipped' THEN
      out := out || jsonb_build_object('line_number', cl.line_number, 'contract_line_id', cl.id, 'skipped', fig ->> 'skipped');
      CONTINUE;
    END IF;
    IF (fig ->> 'amount')::numeric = 0 AND jsonb_array_length(fig -> 'installment_ids') = 0 THEN
      out := out || jsonb_build_object('line_number', cl.line_number, 'contract_line_id', cl.id, 'skipped', 'nothing to recognise',
                                       'cumulative', fig -> 'cumulative');
      CONTINUE;
    END IF;
    IF p_apply AND cl.revenue_treatment = 'straight_line' AND revenue_schedule_for(cl, me, false) IS NULL THEN
      -- Make the monthly schedule, then take the period from its installments (the schedule's own rounding).
      sid := revenue_schedule_for(cl, me, true);
      fig := revenue_line_figures(cl, per.period_start, per.period_end);
    END IF;
    ids := ARRAY(SELECT jsonb_array_elements_text(fig -> 'installment_ids')::uuid);
    IF p_apply THEN
      INSERT INTO revenue_recognition (contract_line_id, period_start, period_end, method, amount, cumulative, inputs,
                                       installment_ids, drafted_by, drafted_via_agent)
      VALUES (cl.id, per.period_start, per.period_end, fig ->> 'method', (fig ->> 'amount')::numeric,
              (fig ->> 'cumulative')::numeric, fig -> 'inputs', ids, me, agent);
      n := n + 1;
    END IF;
    out := out || jsonb_build_object('line_number', cl.line_number, 'contract_line_id', cl.id, 'method', fig ->> 'method',
                                     'amount', (fig ->> 'amount')::numeric, 'cumulative', (fig ->> 'cumulative')::numeric,
                                     'inputs', fig -> 'inputs', 'installments', cardinality(ids));
  END LOOP;
  RETURN jsonb_build_object('contract', cc.contract_number, 'period_start', per.period_start, 'period_end', per.period_end,
                            'applied', p_apply, 'drafted', n, 'lines', out,
                            'total', (SELECT coalesce(sum((x ->> 'amount')::numeric), 0) FROM jsonb_array_elements(out) x));
END $$;

-- The FIN-007 envelope for an approved period: the reclassification journal, one set of entries per line.
CREATE FUNCTION revenue_event_envelope(p_batch uuid, p_contract uuid, p_period_end date, p_entries jsonb) RETURNS jsonb
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT jsonb_build_object(
    'specversion', '1.0', 'id', p_batch::text, 'source', '/psa/revenue', 'type', 'revenue.recognized',
    'subject', 'contract/' || cc.id, 'time', now(), 'datacontenttype', 'application/json',
    'data', jsonb_build_object(
      'company_code', co.code, 'accounting_date', p_period_end, 'currency', cc.currency,
      'memo', 'Revenue recognition ' || coalesce(cc.contract_number, cc.name) || ' to ' || p_period_end,
      'document', jsonb_build_object('kind', 'revenue', 'id', p_batch, 'number', left(coalesce(cc.contract_number, 'C') || '-' || to_char(p_period_end, 'YYYYMM'), 60)),
      'party', jsonb_build_object('kind', 'customer', 'code', c.party_number, 'name', c.name),
      'lines', p_entries))
    FROM customer_contract cc JOIN company co ON co.id = cc.company_id JOIN party c ON c.id = cc.customer_id
   WHERE cc.id = p_contract
$$;

-- Approve or reject a contract's drafts for a period. Approval: a revenue accountant, as a person, who drafted none.
CREATE FUNCTION decide_revenue(p_contract uuid, p_period_end date, p_approve boolean, p_reason text DEFAULT NULL) RETURNS jsonb
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); cc customer_contract; per record; r record; batch uuid := gen_random_uuid();
        sid uuid; seqn int; billed numeric; prev record; net numeric; prev_net numeric; prev_billed numeric; d_asset numeric;
        d_liab numeric; d_rev numeric; entries jsonb := '[]'; pcode text; ev bigint; env jsonb; n int := 0; e record;
        inst uuid[];
BEGIN
  IF NOT coalesce(revenue_may(p_contract, 'approve'), false) THEN
    RAISE EXCEPTION 'decide_revenue: only a revenue accountant, as a signed-in person and not an agent, decides revenue for contract %', p_contract
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NOT p_approve AND (p_reason IS NULL OR length(btrim(p_reason)) < 3) THEN
    RAISE EXCEPTION 'decide_revenue: give a reason to reject' USING ERRCODE = '22023';
  END IF;
  PERFORM pg_advisory_xact_lock(hashtext('psa_revenue:' || p_contract));
  SELECT * INTO cc FROM customer_contract WHERE id = p_contract;
  per := revenue_period_check(p_contract, p_period_end);
  IF NOT EXISTS (SELECT 1 FROM revenue_recognition q JOIN contract_line cl ON cl.id = q.contract_line_id
                  WHERE cl.contract_id = p_contract AND q.period_end = per.period_end AND q.status = 'draft') THEN
    RAISE EXCEPTION 'decide_revenue: contract % has no draft revenue for the period to %', cc.contract_number, per.period_end
      USING ERRCODE = '22023';
  END IF;
  IF EXISTS (SELECT 1 FROM revenue_recognition q JOIN contract_line cl ON cl.id = q.contract_line_id
              WHERE cl.contract_id = p_contract AND q.period_end = per.period_end AND q.status = 'draft' AND q.drafted_by = me) THEN
    RAISE EXCEPTION 'decide_revenue: nobody decides revenue they drafted; another revenue accountant does' USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- A project's manager steers its time and its EAC, so they do not approve as-delivered or percent-complete revenue
  -- on a project they run.
  IF p_approve AND EXISTS (SELECT 1 FROM revenue_recognition q JOIN contract_line cl ON cl.id = q.contract_line_id
                            JOIN project p ON p.id = cl.project_id
                           WHERE cl.contract_id = p_contract AND q.period_end = per.period_end AND q.status = 'draft'
                             AND q.method IN ('as_delivered', 'percent_complete')
                             AND (p.manager_person_id = me OR runs_project(p.id))) THEN
    RAISE EXCEPTION 'decide_revenue: you run a project whose time or estimate drives this revenue; another revenue accountant approves it'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NOT p_approve THEN
    UPDATE revenue_recognition q SET status = 'rejected', decided_by = me, decided_at = now(), decision_reason = left(p_reason, 500)
      FROM contract_line cl
     WHERE cl.id = q.contract_line_id AND cl.contract_id = p_contract AND q.period_end = per.period_end AND q.status = 'draft';
    GET DIAGNOSTICS n = ROW_COUNT;
    RETURN jsonb_build_object('contract', cc.contract_number, 'period_end', per.period_end, 'rejected', n);
  END IF;
  FOR r IN SELECT x.*, cl.line_number, cl.revenue_treatment, p.code AS project_code
             FROM revenue_recognition x JOIN contract_line cl ON cl.id = x.contract_line_id LEFT JOIN project p ON p.id = cl.project_id
            WHERE cl.contract_id = p_contract AND x.period_end = per.period_end AND x.status = 'draft'
            ORDER BY cl.line_number LOOP
    -- The revenue schedule: recognised installments leave 'scheduled'; a delivered or percent-complete period with
    -- revenue adds one installment, due on the period end.
    inst := r.installment_ids;
    IF cardinality(inst) > 0 THEN
      UPDATE schedule_installment SET status = 'due', due_date = coalesce(due_date, planned_date), updated_at = now()
       WHERE id = ANY (inst) AND status = 'scheduled';
    ELSIF r.method IN ('as_delivered', 'percent_complete') AND r.amount > 0 THEN
      sid := revenue_schedule_for((SELECT cl FROM contract_line cl WHERE cl.id = r.contract_line_id), me, true);
      SELECT coalesce(max(seq), 0) + 1 INTO seqn FROM schedule_installment WHERE schedule_id = sid;
      INSERT INTO schedule_installment (schedule_id, seq, share, label, planned_date, amount, status, due_date)
      VALUES (sid, seqn, 1, to_char(per.period_end, 'Mon YYYY'), per.period_end, r.amount, 'due', per.period_end)
      RETURNING ARRAY[id] INTO inst;
      UPDATE schedule SET total_amount = total_amount + r.amount, updated_at = now() WHERE id = sid;
    END IF;
    -- Where the line stood after its last approved period, and where it stands now.
    SELECT x.net_to_date, x.billed_to_date INTO prev FROM revenue_recognition x
     WHERE x.contract_line_id = r.contract_line_id AND x.status = 'approved' AND x.period_end < per.period_end
     ORDER BY x.period_end DESC LIMIT 1;
    prev_net := coalesce(prev.net_to_date, 0);
    prev_billed := coalesce(prev.billed_to_date, 0);
    billed := revenue_billed(r.contract_line_id, per.period_end);
    net := r.cumulative - billed;
    UPDATE revenue_recognition SET status = 'approved', decided_by = me, decided_at = now(), decision_reason = left(p_reason, 500),
           billed_to_date = billed, net_to_date = net, batch_id = batch, installment_ids = inst
     WHERE id = r.id;
    n := n + 1;
    -- The reclassification: invoices since the last period credited revenue with what was billed; revenue should
    -- move by what was recognised, and the difference goes to the contract asset or liability.
    d_asset := greatest(net, 0) - greatest(prev_net, 0);
    d_liab := greatest(-net, 0) - greatest(-prev_net, 0);
    d_rev := r.amount - (billed - prev_billed);
    pcode := r.project_code;
    FOR e IN SELECT * FROM (VALUES ('contract_asset', d_asset), ('contract_liability', d_liab), ('revenue', d_rev)) v(entry, amt)
              WHERE amt <> 0 LOOP
      entries := entries || jsonb_strip_nulls(jsonb_build_object(
        'amount', abs(e.amt), 'entry', e.entry, 'direction', CASE WHEN e.amt > 0 THEN 'increase' ELSE 'decrease' END,
        'contract_line', r.line_number,
        'description', left(replace(e.entry, '_', ' ') || ', line ' || r.line_number || coalesce(' ' || pcode, ''), 100),
        'dimensions', CASE WHEN pcode IS NOT NULL THEN jsonb_build_object('project', pcode) END));
    END LOOP;
  END LOOP;
  IF jsonb_array_length(entries) > 0 THEN
    env := revenue_event_envelope(batch, p_contract, per.period_end, entries);
    ev := core_insert_event('revenue.recognized', 'customer_contract', p_contract, per.period_end, env, NULL, NULL, NULL,
                            NULL, NULL, NULL, NULL);
    INSERT INTO outbox (topic, event_id, subject_id, payload) VALUES ('revenue.recognized', ev, p_contract, env);
    UPDATE revenue_recognition SET event_id = ev WHERE batch_id = batch;
  END IF;
  RETURN jsonb_build_object('contract', cc.contract_number, 'period_end', per.period_end, 'approved', n, 'batch_id', batch,
                            'event_id', ev, 'journal_lines', entries);
END $$;

-- The roll-forward: per contract line and month from p_from to p_to.
CREATE FUNCTION get_revenue_rollforward(p_contract uuid, p_from date, p_to date)
  RETURNS TABLE (contract_line_id uuid, line_number integer, revenue_treatment text, period_start date, period_end date,
                 opening numeric, billed numeric, recognised numeric, closing numeric, contract_asset numeric,
                 contract_liability numeric, difference numeric)
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
#variable_conflict use_column
BEGIN
  IF NOT coalesce(revenue_may(p_contract, 'read'), false) THEN
    RAISE EXCEPTION 'get_revenue_rollforward: no contract % whose revenue you may see', p_contract USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_from IS NULL OR p_to IS NULL OR p_to < p_from OR p_to - p_from > 3700 THEN
    RAISE EXCEPTION 'get_revenue_rollforward: give a from and to date, at most ten years apart' USING ERRCODE = '22023';
  END IF;
  RETURN QUERY
    WITH months AS (
      SELECT m::date AS ms, (m + interval '1 month' - interval '1 day')::date AS me
        FROM generate_series(date_trunc('month', p_from), date_trunc('month', p_to), interval '1 month') m),
    rec AS (SELECT r.contract_line_id, r.period_end, r.amount FROM revenue_recognition r WHERE r.status = 'approved'),
    bil AS (SELECT l.contract_line_id, i.invoice_date, l.amount FROM invoice_line l JOIN invoice i ON i.id = l.invoice_id
             WHERE i.status IN ('approved', 'credited')),
    g AS (
      SELECT cl.id, cl.line_number, cl.revenue_treatment, m.ms, m.me,
             (SELECT coalesce(sum(x.amount), 0) FROM rec x WHERE x.contract_line_id = cl.id AND x.period_end < m.ms)
           - (SELECT coalesce(sum(y.amount), 0) FROM bil y WHERE y.contract_line_id = cl.id AND y.invoice_date < m.ms) AS op,
             (SELECT coalesce(sum(y.amount), 0) FROM bil y WHERE y.contract_line_id = cl.id AND y.invoice_date BETWEEN m.ms AND m.me) AS bl,
             (SELECT coalesce(sum(x.amount), 0) FROM rec x WHERE x.contract_line_id = cl.id AND x.period_end BETWEEN m.ms AND m.me) AS rc,
             (SELECT coalesce(sum(x.amount), 0) FROM rec x WHERE x.contract_line_id = cl.id AND x.period_end <= m.me)
           - (SELECT coalesce(sum(y.amount), 0) FROM bil y WHERE y.contract_line_id = cl.id AND y.invoice_date <= m.me) AS cl_
        FROM contract_line cl CROSS JOIN months m
       WHERE cl.contract_id = p_contract)
    SELECT g.id, g.line_number, g.revenue_treatment, g.ms, g.me, g.op::numeric(18,2), g.bl::numeric(18,2), g.rc::numeric(18,2),
           g.cl_::numeric(18,2), greatest(g.cl_, 0)::numeric(18,2), greatest(-g.cl_, 0)::numeric(18,2),
           (g.op + g.rc - g.bl - g.cl_)::numeric(18,2)
      FROM g ORDER BY g.line_number, g.ms;
END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- A line amount amendment re-projects billing and straight-line or milestone revenue schedules, as before; it leaves
-- a per-period revenue schedule alone (the rest of PSA-007's function is unchanged).
CREATE OR REPLACE FUNCTION amend_line_amount(p_contract_line uuid, p_new_amount numeric, p_reason text, p_apply boolean DEFAULT false)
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
  -- PSA-008: a per-period revenue schedule (time and materials, percent complete) holds only recognised revenue; its
  -- total follows recognition, and the next period catches up from the new amount.
  FOR s IN SELECT * FROM schedule WHERE contract_line_id = cl.id AND status = 'active'
              AND NOT (kind = 'revenue' AND template_id = (SELECT id FROM schedule_template WHERE code = 'PER_PERIOD'))
            ORDER BY kind FOR UPDATE LOOP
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

REVOKE ALL ON FUNCTION revenue_may(uuid, text), revenue_billed(uuid, date), revenue_period_check(uuid, date),
  revenue_schedule_for(contract_line, uuid, boolean), revenue_line_figures(contract_line, date, date),
  recognize_revenue(uuid, date, boolean), revenue_event_envelope(uuid, uuid, date, jsonb),
  decide_revenue(uuid, date, boolean, text), get_revenue_rollforward(uuid, date, date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION recognize_revenue(uuid, date, boolean), decide_revenue(uuid, date, boolean, text),
  get_revenue_rollforward(uuid, date, date) TO core_app;

COMMENT ON FUNCTION recognize_revenue(uuid, date, boolean) IS 'PSA-008: draft a contract''s revenue for the month holding the date, per line by its treatment; dry run unless applied. A revenue accountant or billing admin; an agent dry-runs only.';
COMMENT ON FUNCTION decide_revenue(uuid, date, boolean, text) IS 'PSA-008: a revenue accountant who drafted none of them approves or rejects a contract''s drafts for a period; approval writes revenue.recognized with the contract asset and liability reclassification.';
COMMENT ON FUNCTION get_revenue_rollforward(uuid, date, date) IS 'PSA-008: per contract line and month: opening, billed, recognised, closing, contract asset, contract liability and a difference that is always zero.';
