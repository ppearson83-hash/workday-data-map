-- PSA-003: the billable transaction hub. Approved time becomes one cost row (project_transaction) and one priced
-- billable row (billable_transaction), once, with the rate that priced it on record. Billing, WIP, leakage and margin
-- all read from here (Workday: billing_line, billing_rate_application, unbillable_reason; Workday has no bulk read API
-- for them).
--
--   * Approving a time entry (by a person or by rule R-TIME-001) bills it in the same transaction. Replaying the
--     approval, or re-running the billing for an entry, adds nothing: one entry, one cost row, one billable row.
--   * Rating: the project's active time-and-materials contract lines whose dates and rate card cover the work date;
--     on their rate cards, a line for this worker (worker_override), else the line for the entry's role or the
--     assignment's role, the highest when there are several (role, as PSA-004's checks use), else the worker's own
--     default bill rate (worker_default). explain_rate shows which, with the line, card, contract and dates.
--   * Time that is not billed still gets a row: a non-billable project, a fixed-fee project, a non-billable task or a
--     non-billable entry gives status do_not_bill, amount 0 and the reason in words. Billable time with no rate goes
--     on hold (amount 0) with the reason, never a silent gap and never a rate of 0.
--   * The priced row never changes: amount, quantity, rate, rule, dates and project are fixed and the row is never
--     deleted. Hold, release and write-off change only the status, through hold_billable, release_billable and
--     write_off_billable, each with a reason, an action row and an event (billable_item.held, .released,
--     .written_off).
--   * Who may: the project's manager, a billing_admin or an invoice_approver reads (get_unbilled, explain_rate,
--     wip_ageing); the manager or a billing_admin holds or releases; a billing_admin or invoice_approver who is not
--     the project's manager writes off, never their own time. Agents may read and never write these. Cost stays with the owner (SEC-030): no function here returns a cost amount.

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- The priced row: how it was rated.
ALTER TABLE billable_transaction
  ADD COLUMN rate_card_line_id uuid REFERENCES rate_card_line(id),
  ADD COLUMN rate_rule text CHECK (rate_rule IN ('worker_override', 'role', 'worker_default', 'none', 'not_billed')),
  ADD COLUMN rate_valid_from date,
  ADD COLUMN rate_valid_to date,
  ADD COLUMN priced_at timestamptz;
COMMENT ON COLUMN billable_transaction.rate_card_line_id IS 'The rate card line that priced the row; null for a worker default rate, no rate or time not billed.';
COMMENT ON COLUMN billable_transaction.rate_rule IS 'Which rating rule priced it: worker_override, role, worker_default, none (no rate: on hold) or not_billed (do_not_bill).';
COMMENT ON COLUMN billable_transaction.rate_valid_from IS 'First day the applied rate was in force (the later of the rate card and contract line start).';
COMMENT ON COLUMN billable_transaction.rate_valid_to IS 'Last day the applied rate was in force (the earlier of the rate card and contract line end); null when open.';
COMMENT ON COLUMN billable_transaction.priced_at IS 'When the row was priced (when the time was approved).';
COMMENT ON COLUMN billable_transaction.id IS 'Surrogate key.';
COMMENT ON COLUMN billable_transaction.project_transaction_id IS 'The cost row this billable row prices (one each).';
COMMENT ON COLUMN billable_transaction.contract_line_id IS 'The time-and-materials contract line whose rate card priced the row.';
COMMENT ON COLUMN billable_transaction.project_id IS 'The project the work was for.';
COMMENT ON COLUMN billable_transaction.employment_id IS 'The worker who did the work.';
COMMENT ON COLUMN billable_transaction.txn_date IS 'The work date.';
COMMENT ON COLUMN billable_transaction.quantity IS 'Hours (or units) billed.';
COMMENT ON COLUMN billable_transaction.rate IS 'The bill rate applied; null when no rate applied.';
COMMENT ON COLUMN billable_transaction.amount IS 'quantity times rate, rounded to the cent; 0 when not billed or on hold for no rate. Never changes.';
COMMENT ON COLUMN billable_transaction.currency IS 'Currency of the amount.';
COMMENT ON COLUMN billable_transaction.status IS 'unbilled, on_hold, do_not_bill, invoiced or written_off; changed only by the hold, release and write-off functions (and invoicing).';
COMMENT ON COLUMN billable_transaction.unbillable_reason IS 'Why the row is not billed or is on hold, in plain words.';
COMMENT ON COLUMN billable_transaction.invoice_line_id IS 'The invoice line that billed it, once invoiced.';
COMMENT ON COLUMN billable_transaction.created_at IS 'When the row was written.';
COMMENT ON COLUMN billable_transaction.updated_at IS 'When the status last changed.';

-- One cost row per source, one billable row per cost row: replays add nothing.
CREATE UNIQUE INDEX ux_ptxn_source ON project_transaction (source_type, source_id) WHERE source_id IS NOT NULL;
CREATE UNIQUE INDEX ux_btxn_ptxn ON billable_transaction (project_transaction_id) WHERE project_transaction_id IS NOT NULL;
CREATE INDEX ix_btxn_project_date ON billable_transaction (project_id, txn_date);

-- Every hold, release and write-off, with its reason and who did it.
CREATE TABLE billable_action (
  id                     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  billable_transaction_id uuid NOT NULL REFERENCES billable_transaction(id),
  action                 text NOT NULL CHECK (action IN ('hold', 'release', 'write_off')),
  from_status            text NOT NULL,
  to_status              text NOT NULL,
  reason                 text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 500),
  amount                 numeric(18,2) NOT NULL,
  decided_by             uuid NOT NULL REFERENCES person(id),
  event_id               bigint,
  created_at             timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE billable_action IS 'PSA-003: every hold, release and write-off of a billable row, with its reason, the person and the event. Append-only. Workday: billing_line hold and write-off history.';
COMMENT ON COLUMN billable_action.id IS 'Surrogate key.';
COMMENT ON COLUMN billable_action.billable_transaction_id IS 'The billable row acted on.';
COMMENT ON COLUMN billable_action.action IS 'hold, release or write_off.';
COMMENT ON COLUMN billable_action.from_status IS 'The row''s status before the action.';
COMMENT ON COLUMN billable_action.to_status IS 'The row''s status after the action.';
COMMENT ON COLUMN billable_action.reason IS 'Why, in the person''s words (required).';
COMMENT ON COLUMN billable_action.amount IS 'The row''s amount at the time (a write-off writes off all of it); the row itself is unchanged.';
COMMENT ON COLUMN billable_action.decided_by IS 'The person who took the action (never an agent).';
COMMENT ON COLUMN billable_action.event_id IS 'The billable_item.* event in the core event_log.';
COMMENT ON COLUMN billable_action.created_at IS 'When the action was taken.';
CREATE INDEX ix_billable_action_row ON billable_action (billable_transaction_id);
ALTER TABLE billable_action ENABLE ROW LEVEL SECURITY;
ALTER TABLE billable_action FORCE ROW LEVEL SECURITY;

-- ---------------------------------------------------------------------------------------------------------------
-- Rating.
CREATE TYPE billable_rate AS (rate numeric, rule text, rate_card_line_id uuid, contract_line_id uuid, rate_card_id uuid,
                              valid_from date, valid_to date, currency char(3));

-- The rate for a time entry, by the rules above. rule 'none' when there is no rate.
CREATE FUNCTION billable_rate_for(p_entry uuid) RETURNS billable_rate
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE e time_entry; role_id uuid; r billable_rate; dflt numeric;
BEGIN
  SELECT * INTO e FROM time_entry WHERE id = p_entry;
  role_id := coalesce(e.project_role_id,
                      (SELECT ra.project_role_id FROM resource_assignment ra
                        WHERE ra.employment_id = e.employment_id AND ra.project_id = e.project_id
                        ORDER BY ra.created_at LIMIT 1));
  -- The contract lines that can price this date, with their rate cards.
  WITH lines AS (
    SELECT cl.id AS contract_line_id, rc.id AS rate_card_id, rc.currency,
           greatest(rc.valid_from, cl.start_date) AS valid_from, least(rc.valid_to, cl.end_date) AS valid_to
      FROM contract_line cl JOIN rate_card rc ON rc.id = cl.rate_card_id
     WHERE cl.project_id = e.project_id AND cl.line_type = 'time_and_materials' AND cl.status = 'active'
       AND (cl.start_date IS NULL OR cl.start_date <= e.work_date) AND (cl.end_date IS NULL OR cl.end_date >= e.work_date)
       AND (rc.valid_from IS NULL OR rc.valid_from <= e.work_date) AND (rc.valid_to IS NULL OR rc.valid_to >= e.work_date))
  SELECT rl.rate, CASE WHEN rl.employment_id IS NOT NULL THEN 'worker_override' ELSE 'role' END, rl.id,
         l.contract_line_id, l.rate_card_id, l.valid_from, l.valid_to, l.currency
    INTO r
    FROM lines l JOIN rate_card_line rl ON rl.rate_card_id = l.rate_card_id
   WHERE rl.unit = 'hour'
     AND (rl.employment_id = e.employment_id OR (rl.employment_id IS NULL AND rl.project_role_id = role_id))
   ORDER BY (rl.employment_id IS NOT NULL) DESC, rl.rate DESC, rl.id
   LIMIT 1;
  IF r.rate IS NOT NULL THEN
    RETURN r;
  END IF;
  SELECT (wp.attributes ->> 'bill_rate')::numeric INTO dflt FROM worker_profile wp WHERE wp.employment_id = e.employment_id;
  IF dflt IS NOT NULL THEN
    RETURN ROW(dflt, 'worker_default', NULL, NULL, NULL, NULL, NULL, NULL)::billable_rate;
  END IF;
  RETURN ROW(NULL, 'none', NULL, NULL, NULL, NULL, NULL, NULL)::billable_rate;
END $$;

-- Why time is not billed, in words, or null when it is billable.
CREATE FUNCTION billable_not_billed_reason(p_entry uuid) RETURNS text
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT CASE
           WHEN p.billing_type = 'non_billable' THEN 'Project ' || p.code || ' is non-billable.'
           WHEN p.customer_id IS NULL THEN 'Project ' || p.code || ' is internal (no customer).'
           WHEN p.billing_type = 'fixed_fee' THEN 'Project ' || p.code || ' is fixed fee: it bills by its billing schedule, not by hours.'
           WHEN t.id IS NOT NULL AND NOT t.is_billable THEN 'Task ' || t.name || ' on ' || p.code || ' is non-billable.'
           WHEN NOT e.is_billable THEN 'The entry was recorded as non-billable.'
           WHEN e.time_type IN ('internal', 'absence') THEN 'Time type ' || e.time_type || ' is not billed.'
         END
    FROM time_entry e JOIN project p ON p.id = e.project_id LEFT JOIN project_task t ON t.id = e.task_id
   WHERE e.id = p_entry
$$;

-- Bill one approved time entry: one cost row and one billable row, or nothing when they exist already.
CREATE FUNCTION bill_time_entry(p_entry uuid) RETURNS uuid
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE e time_entry; p project; r billable_rate; why text; ptx uuid; btx uuid; cost numeric; cur char(3);
        role_id uuid;
BEGIN
  SELECT * INTO e FROM time_entry WHERE id = p_entry;
  IF NOT FOUND OR e.status NOT IN ('approved', 'billed') OR e.project_id IS NULL THEN
    RETURN NULL;
  END IF;
  SELECT * INTO p FROM project WHERE id = e.project_id;
  why := billable_not_billed_reason(p_entry);
  r := CASE WHEN why IS NULL THEN billable_rate_for(p_entry) END;
  role_id := coalesce(e.project_role_id,
                      (SELECT ra.project_role_id FROM resource_assignment ra
                        WHERE ra.employment_id = e.employment_id AND ra.project_id = e.project_id
                        ORDER BY ra.created_at LIMIT 1));
  -- The currency is the project's or the rate card's, never the worker's cost currency (compensation, SEC-030).
  SELECT round(e.hours * wp.cost_rate, 2) INTO cost FROM worker_profile wp WHERE wp.employment_id = e.employment_id;
  cur := coalesce(p.currency, r.currency, 'XXX');
  INSERT INTO project_transaction (project_id, task_id, employment_id, project_role_id, source_type, source_id, txn_date,
                                   quantity, cost_amount, currency, is_billable, memo)
  VALUES (e.project_id, e.task_id, e.employment_id, role_id, 'time', e.id, e.work_date, e.hours, coalesce(cost, 0), cur,
          why IS NULL, CASE WHEN cost IS NULL THEN 'Approved time; no cost rate for this worker, so costed at 0'
                            ELSE 'Approved time' END)
  ON CONFLICT (source_type, source_id) WHERE source_id IS NOT NULL DO NOTHING
  RETURNING id INTO ptx;
  IF ptx IS NULL THEN
    RETURN NULL;                               -- billed before: a replay adds nothing
  END IF;
  INSERT INTO billable_transaction (project_transaction_id, contract_line_id, project_id, employment_id, txn_date, quantity,
                                    rate, amount, currency, status, unbillable_reason, rate_card_line_id, rate_rule,
                                    rate_valid_from, rate_valid_to, priced_at)
  VALUES (ptx, r.contract_line_id, e.project_id, e.employment_id, e.work_date, e.hours,
          CASE WHEN why IS NULL THEN r.rate END,
          CASE WHEN why IS NULL AND r.rate IS NOT NULL THEN round(e.hours * r.rate, 2) ELSE 0 END,
          cur,
          -- Time already invoiced before the hub (status billed, from history) is recorded as invoiced, never as WIP.
          CASE WHEN why IS NOT NULL THEN 'do_not_bill' WHEN e.status = 'billed' THEN 'invoiced'
               WHEN r.rate IS NULL THEN 'on_hold' ELSE 'unbilled' END,
          coalesce(why, CASE WHEN r.rate IS NULL AND e.status = 'billed' THEN 'Invoiced before the billing hub; no rate found to price it.'
                             WHEN r.rate IS NULL THEN 'No bill rate for this time on ' || p.code
                             || ': it stays on hold until it is priced (re-pricing is a later change); write it off if it will not be billed.' END),
          r.rate_card_line_id, CASE WHEN why IS NOT NULL THEN 'not_billed' ELSE r.rule END,
          r.valid_from, r.valid_to, now())
  RETURNING id INTO btx;
  RETURN btx;
END $$;

CREATE FUNCTION time_entry_bill_on_approval() RETURNS trigger
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
BEGIN
  PERFORM bill_time_entry(NEW.id);
  RETURN NULL;
END $$;
CREATE TRIGGER trg_time_entry_bill AFTER INSERT OR UPDATE OF status ON time_entry
  FOR EACH ROW WHEN (NEW.status IN ('approved', 'billed')) EXECUTE FUNCTION time_entry_bill_on_approval();

-- Bill the approved time that exists already (history approved before this migration; billed history as invoiced).
SELECT count(bill_time_entry(id)) FROM time_entry WHERE status IN ('approved', 'billed');

-- ---------------------------------------------------------------------------------------------------------------
-- The priced row is fixed; only the status moves, and only through the functions below (or invoicing).
CREATE FUNCTION billable_transaction_guard() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'billable_transaction: rows are never deleted; hold or write it off instead'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF (NEW.project_transaction_id, NEW.contract_line_id, NEW.project_id, NEW.employment_id, NEW.txn_date, NEW.quantity,
      NEW.rate, NEW.amount, NEW.currency, NEW.rate_card_line_id, NEW.rate_rule, NEW.rate_valid_from, NEW.rate_valid_to,
      NEW.priced_at, NEW.unbillable_reason, CASE WHEN OLD.invoice_line_id IS NULL THEN NULL ELSE NEW.invoice_line_id END)
     IS DISTINCT FROM
     (OLD.project_transaction_id, OLD.contract_line_id, OLD.project_id, OLD.employment_id, OLD.txn_date, OLD.quantity,
      OLD.rate, OLD.amount, OLD.currency, OLD.rate_card_line_id, OLD.rate_rule, OLD.rate_valid_from, OLD.rate_valid_to,
      OLD.priced_at, OLD.unbillable_reason, OLD.invoice_line_id) THEN
    RAISE EXCEPTION 'billable_transaction %: the priced row never changes (amount, rate, quantity, dates, reason, invoice line once set)', OLD.id
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- The status moves only as the schema owner: inside the SECURITY DEFINER functions (hold, release, write-off, and
  -- invoicing later), or an owner session. A session setting would not do: any session can set one.
  IF (NEW.status IS DISTINCT FROM OLD.status OR NEW.invoice_line_id IS DISTINCT FROM OLD.invoice_line_id)
     AND current_user <> (SELECT pg_get_userbyid(c.relowner) FROM pg_class c WHERE c.oid = TG_RELID) THEN
    RAISE EXCEPTION 'billable_transaction %: % to % only through hold_billable, release_billable or write_off_billable',
      OLD.id, OLD.status, NEW.status USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_billable_transaction_guard BEFORE UPDATE OR DELETE ON billable_transaction
  FOR EACH ROW EXECUTE FUNCTION billable_transaction_guard();
CREATE FUNCTION billable_no_truncate() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION '%: rows are never deleted', TG_TABLE_NAME USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER trg_billable_transaction_no_truncate BEFORE TRUNCATE ON billable_transaction
  FOR EACH STATEMENT EXECUTE FUNCTION billable_no_truncate();
CREATE FUNCTION billable_action_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'billable_action is append-only: % is not allowed', TG_OP USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER trg_billable_action_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON billable_action
  FOR EACH STATEMENT EXECUTE FUNCTION billable_action_append_only();

-- ---------------------------------------------------------------------------------------------------------------
-- Who may: read (the project's manager, a billing_admin or an invoice_approver), hold and release (the project's
-- manager or a billing_admin), write off (a billing_admin or invoice_approver who is not the project's manager, so a
-- write-off always takes a second person from outside the project).
CREATE FUNCTION billable_may(p_project uuid, p_what text) RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT core_person_id() IS NOT NULL AND CASE p_what
    WHEN 'write_off' THEN (core_has_role('billing_admin') OR core_has_role('invoice_approver'))
         AND NOT EXISTS (SELECT 1 FROM project WHERE id = p_project AND manager_person_id = core_person_id())
    WHEN 'read' THEN core_has_role('billing_admin') OR core_has_role('invoice_approver')
         OR EXISTS (SELECT 1 FROM project WHERE id = p_project AND manager_person_id = core_person_id())
    ELSE core_has_role('billing_admin')
         OR EXISTS (SELECT 1 FROM project WHERE id = p_project AND manager_person_id = core_person_id())
  END
$$;

-- Unbilled time for a project through a date: rows still to invoice (unbilled) or held (on_hold), with their age.
CREATE FUNCTION get_unbilled(p_project uuid, p_through date DEFAULT current_date)
  RETURNS TABLE (billable_transaction_id uuid, txn_date date, worker_number text, hours numeric, rate numeric,
                 amount numeric, currency char(3), status text, reason text, age_days integer)
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
#variable_conflict use_column
BEGIN
  IF NOT billable_may(p_project, 'read') THEN
    RAISE EXCEPTION 'get_unbilled: only the project''s manager or a billing admin sees its unbilled time'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN QUERY
    SELECT b.id, b.txn_date, em.worker_number, b.quantity, b.rate, b.amount, b.currency, b.status, b.unbillable_reason,
           (p_through - b.txn_date)::int
      FROM billable_transaction b JOIN employment em ON em.id = b.employment_id
     WHERE b.project_id = p_project AND b.txn_date <= p_through AND b.status IN ('unbilled', 'on_hold')
     ORDER BY b.txn_date, em.worker_number, b.id;
END $$;

-- How a row was priced: the rule, the rate card line, the card, the contract line and the dates, and the sum.
CREATE FUNCTION explain_rate(p_billable uuid) RETURNS jsonb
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
              ELSE 'Not billed: ' || coalesce(b.unbillable_reason, '') END,
           'reason', b.unbillable_reason,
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
    FROM project p JOIN employment em ON em.id = b.employment_id
    LEFT JOIN rate_card_line rl ON rl.id = b.rate_card_line_id
    LEFT JOIN project_role pr ON pr.id = rl.project_role_id
    LEFT JOIN rate_card rc ON rc.id = rl.rate_card_id
    LEFT JOIN contract_line cl ON cl.id = b.contract_line_id
    LEFT JOIN customer_contract cc ON cc.id = cl.contract_id
   WHERE p.id = b.project_id;
  RETURN res;
END $$;

-- Hold, release or write off billable rows, each with a reason, an action row and an event. One call, many rows.
CREATE FUNCTION billable_act(p_ids uuid[], p_action text, p_reason text) RETURNS integer
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); b billable_transaction; to_st text; ev bigint; n int := 0; worker uuid;
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL THEN
    RAISE EXCEPTION '%: a signed-in person does this, not an agent', p_action USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_reason IS NULL OR length(btrim(p_reason)) < 3 THEN
    RAISE EXCEPTION '%: give a reason', p_action USING ERRCODE = '22023';
  END IF;
  IF p_ids IS NULL OR cardinality(p_ids) = 0 OR cardinality(p_ids) > 500 THEN
    RAISE EXCEPTION '%: give between 1 and 500 rows', p_action USING ERRCODE = '22023';
  END IF;
  FOR b IN SELECT * FROM billable_transaction WHERE id = ANY (p_ids) ORDER BY id FOR UPDATE LOOP
    IF NOT billable_may(b.project_id, CASE WHEN p_action = 'write_off' THEN 'write_off' ELSE 'hold' END) THEN
      RAISE EXCEPTION '%: you may not % row % (project manager or billing admin holds; a billing admin or invoice approver who is not the project''s manager writes off)',
        p_action, replace(p_action, '_', ' '), b.id USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT person_id INTO worker FROM employment WHERE id = b.employment_id;
    IF p_action = 'write_off' AND worker = me THEN
      RAISE EXCEPTION 'write_off: nobody writes off their own time (row %)', b.id USING ERRCODE = 'insufficient_privilege';
    END IF;
    to_st := CASE p_action
               WHEN 'hold' THEN CASE WHEN b.status = 'unbilled' THEN 'on_hold' END
               WHEN 'release' THEN CASE WHEN b.status = 'on_hold' AND b.rate IS NOT NULL THEN 'unbilled' END
               WHEN 'write_off' THEN CASE WHEN b.status IN ('unbilled', 'on_hold') THEN 'written_off' END END;
    IF to_st IS NULL THEN
      RAISE EXCEPTION '%: row % is % and cannot be %', p_action, b.id, b.status,
        CASE p_action WHEN 'hold' THEN 'held' WHEN 'release' THEN 'released (it needs a rate to bill)' ELSE 'written off' END
        USING ERRCODE = '22023';
    END IF;
    ev := core_insert_event(
      CASE p_action WHEN 'hold' THEN 'billable_item.held' WHEN 'release' THEN 'billable_item.released'
                    ELSE 'billable_item.written_off' END,
      'billable_transaction', b.id, current_date,
      jsonb_build_object('project_id', b.project_id, 'from_status', b.status, 'to_status', to_st, 'amount', b.amount,
                         'currency', b.currency, 'txn_date', b.txn_date),
      jsonb_build_object('status', b.status), NULL, p_reason, NULL, NULL, NULL, NULL);
    UPDATE billable_transaction SET status = to_st, updated_at = now() WHERE id = b.id;
    INSERT INTO billable_action (billable_transaction_id, action, from_status, to_status, reason, amount, decided_by, event_id)
    VALUES (b.id, p_action, b.status, to_st, p_reason, b.amount, me, ev);
    n := n + 1;
  END LOOP;
  IF n <> cardinality(p_ids) THEN
    RAISE EXCEPTION '%: % of % rows not found', p_action, cardinality(p_ids) - n, cardinality(p_ids) USING ERRCODE = '22023';
  END IF;
  RETURN n;
END $$;
CREATE FUNCTION hold_billable(p_ids uuid[], p_reason text) RETURNS integer
  LANGUAGE sql SECURITY DEFINER SET search_path FROM CURRENT AS $$ SELECT billable_act(p_ids, 'hold', p_reason) $$;
CREATE FUNCTION release_billable(p_ids uuid[], p_reason text) RETURNS integer
  LANGUAGE sql SECURITY DEFINER SET search_path FROM CURRENT AS $$ SELECT billable_act(p_ids, 'release', p_reason) $$;
CREATE FUNCTION write_off_billable(p_ids uuid[], p_reason text) RETURNS integer
  LANGUAGE sql SECURITY DEFINER SET search_path FROM CURRENT AS $$ SELECT billable_act(p_ids, 'write_off', p_reason) $$;

-- ---------------------------------------------------------------------------------------------------------------
-- WIP ageing: unbilled and held amounts per project, customer and status in age buckets (0-30, 31-60, 61+ days).
CREATE VIEW v_wip_ageing WITH (security_invoker = true) AS
  SELECT b.project_id, p.code AS project_code, p.customer_id, c.name AS customer_name, b.status,
         CASE WHEN current_date - b.txn_date <= 30 THEN '0-30' WHEN current_date - b.txn_date <= 60 THEN '31-60'
              ELSE '61+' END AS age_bucket,
         count(*) AS rows, sum(b.quantity) AS hours, sum(b.amount) AS amount, b.currency
    FROM billable_transaction b JOIN project p ON p.id = b.project_id LEFT JOIN party c ON c.id = p.customer_id
   WHERE b.status IN ('unbilled', 'on_hold')
   GROUP BY b.project_id, p.code, p.customer_id, c.name, b.status, age_bucket, b.currency;
COMMENT ON VIEW v_wip_ageing IS 'PSA-003: work in progress (unbilled and held) per project, customer and status, aged from the work date to today in buckets 0-30, 31-60 and 61+ days. Owner reports; people use wip_ageing().';
COMMENT ON COLUMN v_wip_ageing.project_id IS 'The project.';
COMMENT ON COLUMN v_wip_ageing.project_code IS 'The project''s code.';
COMMENT ON COLUMN v_wip_ageing.customer_id IS 'The project''s customer; null for an internal project.';
COMMENT ON COLUMN v_wip_ageing.customer_name IS 'The customer''s name.';
COMMENT ON COLUMN v_wip_ageing.status IS 'unbilled or on_hold.';
COMMENT ON COLUMN v_wip_ageing.age_bucket IS 'Days since the work date: 0-30, 31-60 or 61+.';
COMMENT ON COLUMN v_wip_ageing.rows IS 'Billable rows in the bucket.';
COMMENT ON COLUMN v_wip_ageing.hours IS 'Hours in the bucket.';
COMMENT ON COLUMN v_wip_ageing.amount IS 'Billable amount in the bucket.';
COMMENT ON COLUMN v_wip_ageing.currency IS 'Currency of the amount.';

-- The same, as of a date, for the projects the signed-in person may see.
CREATE FUNCTION wip_ageing(p_as_of date DEFAULT current_date)
  RETURNS TABLE (project_code text, customer_name text, status text, age_bucket text, rows bigint, hours numeric,
                 amount numeric, currency char(3))
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT p.code, c.name, b.status,
         CASE WHEN p_as_of - b.txn_date <= 30 THEN '0-30' WHEN p_as_of - b.txn_date <= 60 THEN '31-60' ELSE '61+' END,
         count(*), sum(b.quantity), sum(b.amount), b.currency
    FROM billable_transaction b JOIN project p ON p.id = b.project_id LEFT JOIN party c ON c.id = p.customer_id
   WHERE b.status IN ('unbilled', 'on_hold') AND b.txn_date <= p_as_of AND billable_may(p.id, 'read')
   GROUP BY 1, 2, 3, 4, b.currency
   ORDER BY 1, 3, 4
$$;

-- ---------------------------------------------------------------------------------------------------------------
REVOKE ALL ON FUNCTION billable_rate_for(uuid), billable_not_billed_reason(uuid), bill_time_entry(uuid),
  time_entry_bill_on_approval(), billable_transaction_guard(), billable_no_truncate(), billable_action_append_only(),
  billable_may(uuid, text), get_unbilled(uuid, date), explain_rate(uuid), billable_act(uuid[], text, text),
  hold_billable(uuid[], text), release_billable(uuid[], text), write_off_billable(uuid[], text), wip_ageing(date)
  FROM PUBLIC;
REVOKE ALL ON billable_action FROM core_app;
GRANT EXECUTE ON FUNCTION get_unbilled(uuid, date), explain_rate(uuid), hold_billable(uuid[], text),
  release_billable(uuid[], text), write_off_billable(uuid[], text), wip_ageing(date) TO core_app;
