-- PSA-005: draft invoices from unbilled work, approve, void by reversal, and days from work to invoice.
--
--   * draft_invoice(project or contract, through) gathers the unbilled billable rows in scope (time from PSA-003 and
--     due installments from PSA-007) into one draft invoice with lines, tax per line and a narrative in plain words.
--     A draft reserves its rows (invoice_line_source, one open reservation per row) but marks none as invoiced, so
--     get_unbilled still shows them; discard_invoice releases them.
--   * approve_invoice: a signed-in invoice_approver (the SEC-009 role that holds the approve_invoice duty), never an
--     agent, never the person who drafted it and never someone whose own time is on it. Approval marks the rows
--     invoiced, dates the invoice and writes one customer_invoice.approved event and one outbox message carrying the
--     FIN-007 envelope (CloudEvents 1.0), so Finance's intake or an accounting package the customer already runs can
--     post it ("keep your ledger"). No payment or dunning here.
--   * void_invoice: an approved invoice is never changed or deleted. Voiding writes a reversal invoice that points at
--     it (reverses_invoice_id) with the amounts negated, marks the original credited, returns its rows to unbilled and
--     sends customer_invoice.voided through the outbox.
--   * work_to_invoice_days / v_work_to_invoice: median and 90th percentile days from work date to invoice date per
--     project and customer, over approved invoices that were not voided.
--
-- The event envelope (data is FIN-007's posting contract plus tax; amounts tax-exclusive and positive, the type says
-- the direction):
--   {specversion '1.0', id <invoice uuid>, source '/psa/billing', type 'customer_invoice.approved' | 'customer_invoice.voided',
--    subject 'invoice/<uuid>', time, datacontenttype 'application/json',
--    data {company_code, accounting_date, currency, memo, document {kind 'customer_invoice', id, number, reverses?},
--          party {kind 'customer', code, name}, total (tax-exclusive), tax_total, gross_total,
--          lines [{amount, tax_code, tax_rate, tax_amount, category, description, dimensions {project}}]}}

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

-- ---------------------------------------------------------------------------------------------------------------
CREATE TABLE tax_code (
  code       text PRIMARY KEY CHECK (code ~ '^[A-Z0-9_]{2,20}$'),
  name       text NOT NULL,
  rate_pct   numeric(6,3) NOT NULL CHECK (rate_pct BETWEEN 0 AND 100),
  created_at timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE tax_code IS 'PSA-005: sales tax codes and their rate for invoice lines; a contract names its code in attributes.tax_code (NONE when it names none). First slice: one rate per code. Workday: tax_code, tax_rate.';
COMMENT ON COLUMN tax_code.code IS 'The code, such as NONE or STD20.';
COMMENT ON COLUMN tax_code.name IS 'Name shown on the invoice.';
COMMENT ON COLUMN tax_code.rate_pct IS 'Tax rate in percent of the tax-exclusive line amount.';
COMMENT ON COLUMN tax_code.created_at IS 'When the code was added.';
INSERT INTO tax_code (code, name, rate_pct) VALUES ('NONE', 'No sales tax', 0), ('STD20', 'Standard rate 20%', 20);
ALTER TABLE tax_code ENABLE ROW LEVEL SECURITY;
ALTER TABLE tax_code FORCE ROW LEVEL SECURITY;

ALTER TABLE invoice
  ADD COLUMN scope_project_id uuid REFERENCES project(id),
  ADD COLUMN through_date date,
  ADD COLUMN drafted_by uuid REFERENCES person(id),
  ADD COLUMN approved_by uuid REFERENCES person(id),
  ADD COLUMN approved_at timestamptz,
  ADD COLUMN reverses_invoice_id uuid REFERENCES invoice(id),
  ADD COLUMN status_reason text,
  ADD COLUMN event_id bigint;
COMMENT ON COLUMN invoice.scope_project_id IS 'PSA-005: the project the draft was made for (null when made for a contract).';
COMMENT ON COLUMN invoice.through_date IS 'PSA-005: the last work date the draft gathered.';
COMMENT ON COLUMN invoice.drafted_by IS 'PSA-005: the person who drafted it (or on whose behalf an agent did).';
COMMENT ON COLUMN invoice.approved_by IS 'PSA-005: the invoice approver.';
COMMENT ON COLUMN invoice.approved_at IS 'PSA-005: when it was approved.';
COMMENT ON COLUMN invoice.reverses_invoice_id IS 'PSA-005: on a reversal, the approved invoice it voids; the original stays as it was, marked credited.';
COMMENT ON COLUMN invoice.status_reason IS 'PSA-005: why a draft was discarded or an invoice voided.';
COMMENT ON COLUMN invoice.event_id IS 'PSA-005: the customer_invoice.approved or .voided event that carried it to the ledger.';
CREATE UNIQUE INDEX ux_invoice_reverses ON invoice (reverses_invoice_id) WHERE reverses_invoice_id IS NOT NULL;

ALTER TABLE invoice_line ADD COLUMN tax_amount numeric(18,2) NOT NULL DEFAULT 0;
COMMENT ON COLUMN invoice_line.tax_amount IS 'PSA-005: tax on the line at its tax code''s rate, rounded to the cent.';

-- Which billable rows each line bills. A row has at most one open reservation (a draft or an approved invoice).
CREATE TABLE invoice_line_source (
  id                      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  invoice_line_id         uuid NOT NULL REFERENCES invoice_line(id),
  billable_transaction_id uuid NOT NULL REFERENCES billable_transaction(id),
  amount                  numeric(18,2) NOT NULL,
  released_at             timestamptz,
  created_at              timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE invoice_line_source IS 'PSA-005: the billable rows behind each invoice line. Released when the draft is discarded or the invoice voided. Workday: customer_contract_line_invoice_application, billing_line to invoice line.';
COMMENT ON COLUMN invoice_line_source.id IS 'Surrogate key.';
COMMENT ON COLUMN invoice_line_source.invoice_line_id IS 'The invoice line.';
COMMENT ON COLUMN invoice_line_source.billable_transaction_id IS 'The billable row it bills.';
COMMENT ON COLUMN invoice_line_source.amount IS 'The row''s amount (the line is their sum).';
COMMENT ON COLUMN invoice_line_source.released_at IS 'When the reservation ended (draft discarded or invoice voided); null while open.';
COMMENT ON COLUMN invoice_line_source.created_at IS 'When the row was gathered.';
CREATE UNIQUE INDEX ux_invoice_source_open ON invoice_line_source (billable_transaction_id) WHERE released_at IS NULL;
CREATE INDEX ix_invoice_source_line ON invoice_line_source (invoice_line_id);
ALTER TABLE invoice_line_source ENABLE ROW LEVEL SECURITY;
ALTER TABLE invoice_line_source FORCE ROW LEVEL SECURITY;

-- Invoices are read and changed only through the functions below.
ALTER TABLE invoice FORCE ROW LEVEL SECURITY;
ALTER TABLE invoice_line FORCE ROW LEVEL SECURITY;
REVOKE ALL ON invoice, invoice_line, invoice_line_source, tax_code FROM core_app;
CREATE SEQUENCE invoice_number_seq;
COMMENT ON SEQUENCE invoice_number_seq IS 'PSA-005: invoice numbers (INV-000001, reversals CR-000001).';

-- The billable row's invoice line moves only with its status: set when it becomes invoiced, cleared when a void
-- returns it to unbilled. (Replaces 0012's guard; the rest is unchanged.)
CREATE OR REPLACE FUNCTION billable_transaction_guard() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'billable_transaction: rows are never deleted; hold or write it off instead'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF (NEW.project_transaction_id, NEW.contract_line_id, NEW.project_id, NEW.employment_id, NEW.txn_date, NEW.quantity,
      NEW.rate, NEW.amount, NEW.currency, NEW.rate_card_line_id, NEW.rate_rule, NEW.rate_valid_from, NEW.rate_valid_to,
      NEW.priced_at, NEW.unbillable_reason, NEW.schedule_installment_id)
     IS DISTINCT FROM
     (OLD.project_transaction_id, OLD.contract_line_id, OLD.project_id, OLD.employment_id, OLD.txn_date, OLD.quantity,
      OLD.rate, OLD.amount, OLD.currency, OLD.rate_card_line_id, OLD.rate_rule, OLD.rate_valid_from, OLD.rate_valid_to,
      OLD.priced_at, OLD.unbillable_reason, OLD.schedule_installment_id)
     OR (NEW.invoice_line_id IS DISTINCT FROM OLD.invoice_line_id
         AND (OLD.status = 'invoiced') = (NEW.status = 'invoiced')) THEN
    RAISE EXCEPTION 'billable_transaction %: the priced row never changes (amount, rate, quantity, dates, reason, installment), and its invoice line moves only as it is invoiced or a void returns it', OLD.id
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF (NEW.status IS DISTINCT FROM OLD.status OR NEW.invoice_line_id IS DISTINCT FROM OLD.invoice_line_id)
     AND current_user <> (SELECT pg_get_userbyid(c.relowner) FROM pg_class c WHERE c.oid = TG_RELID) THEN
    RAISE EXCEPTION 'billable_transaction %: % to % only through hold_billable, release_billable, write_off_billable or invoicing',
      OLD.id, OLD.status, NEW.status USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END $$;

-- An approved invoice and its lines never change; a draft changes only through these functions.
CREATE FUNCTION invoice_guard() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'invoice: invoices are never deleted; discard a draft or void an approved invoice'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF OLD.status IN ('approved', 'credited', 'cancelled')
     AND (to_jsonb(NEW) - 'status' - 'status_reason' - 'updated_at') IS DISTINCT FROM (to_jsonb(OLD) - 'status' - 'status_reason' - 'updated_at') THEN
    RAISE EXCEPTION 'invoice %: it is % and its amounts, dates and parties never change', OLD.invoice_number, OLD.status
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
       (OLD.status = 'draft' AND NEW.status IN ('approved', 'cancelled'))
    OR (OLD.status = 'approved' AND NEW.status = 'credited' AND OLD.reverses_invoice_id IS NULL)) THEN
    RAISE EXCEPTION 'invoice %: % to % is not a step an invoice takes', OLD.invoice_number, OLD.status, NEW.status
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_invoice_guard BEFORE UPDATE OR DELETE ON invoice FOR EACH ROW EXECUTE FUNCTION invoice_guard();
CREATE TRIGGER trg_invoice_no_truncate BEFORE TRUNCATE ON invoice FOR EACH STATEMENT EXECUTE FUNCTION billable_no_truncate();
CREATE FUNCTION invoice_line_guard() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  RAISE EXCEPTION 'invoice_line: lines are written with their invoice and never change' USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER trg_invoice_line_guard BEFORE UPDATE OR DELETE ON invoice_line FOR EACH ROW EXECUTE FUNCTION invoice_line_guard();
CREATE TRIGGER trg_invoice_line_no_truncate BEFORE TRUNCATE ON invoice_line FOR EACH STATEMENT EXECUTE FUNCTION billable_no_truncate();
CREATE FUNCTION invoice_line_source_guard() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  IF TG_OP = 'DELETE' OR (to_jsonb(NEW) - 'released_at') IS DISTINCT FROM (to_jsonb(OLD) - 'released_at')
     OR OLD.released_at IS NOT NULL THEN
    RAISE EXCEPTION 'invoice_line_source: a reservation is only ever released, once' USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_invoice_line_source_guard BEFORE UPDATE OR DELETE ON invoice_line_source
  FOR EACH ROW EXECUTE FUNCTION invoice_line_source_guard();
CREATE TRIGGER trg_invoice_line_source_no_truncate BEFORE TRUNCATE ON invoice_line_source
  FOR EACH STATEMENT EXECUTE FUNCTION billable_no_truncate();

-- ---------------------------------------------------------------------------------------------------------------
-- The FIN-007 envelope for an approved invoice or its reversal.
CREATE FUNCTION invoice_event_envelope(p_invoice uuid, p_type text) RETURNS jsonb
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT jsonb_build_object(
    'specversion', '1.0', 'id', i.id::text, 'source', '/psa/billing', 'type', p_type, 'subject', 'invoice/' || i.id,
    'time', now(), 'datacontenttype', 'application/json',
    'data', jsonb_build_object(
      'company_code', co.code, 'accounting_date', i.invoice_date, 'currency', i.currency,
      'memo', CASE WHEN i.reverses_invoice_id IS NULL THEN 'Customer invoice ' ELSE 'Reversal ' END || i.invoice_number,
      'document', jsonb_strip_nulls(jsonb_build_object('kind', 'customer_invoice', 'id', i.id, 'number', i.invoice_number,
                                                       'reverses', i.reverses_invoice_id)),
      'party', jsonb_build_object('kind', 'customer', 'code', c.party_number, 'name', c.name),
      'total', abs(i.net_amount), 'tax_total', abs(i.tax_amount), 'gross_total', abs(i.total_amount),
      'lines', (SELECT jsonb_agg(jsonb_build_object(
                  'amount', abs(l.amount), 'tax_code', l.tax_code, 'tax_rate', t.rate_pct, 'tax_amount', abs(l.tax_amount),
                  'category', coalesce(l.revenue_category, 'services'), 'description', l.description,
                  'dimensions', jsonb_build_object('project', p.code)) ORDER BY l.created_at, l.id)
                  FROM invoice_line l LEFT JOIN tax_code t ON t.code = l.tax_code LEFT JOIN project p ON p.id = l.project_id
                 WHERE l.invoice_id = i.id AND l.amount <> 0)))
    FROM invoice i JOIN company co ON co.id = i.company_id JOIN party c ON c.id = i.customer_id
   WHERE i.id = p_invoice
$$;

-- Draft an invoice from the unbilled rows of a project, or of a contract, through a date.
CREATE FUNCTION draft_invoice(p_project uuid DEFAULT NULL, p_contract uuid DEFAULT NULL, p_through date DEFAULT current_date)
  RETURNS uuid
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); rows_ int; projects uuid[]; custs uuid[]; curs text[]; cos uuid[]; inv uuid;
        tax text; rate numeric; contract uuid; terms int; ln uuid; g record; n_lines int := 0; nar text; bad uuid;
BEGIN
  IF me IS NULL THEN
    RAISE EXCEPTION 'draft_invoice: sign in first' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF (p_project IS NULL) = (p_contract IS NULL) THEN
    RAISE EXCEPTION 'draft_invoice: give a project or a contract, not both' USING ERRCODE = '22023';
  END IF;
  -- Rights first, before anything about the scope's work is read or locked.
  IF p_project IS NOT NULL AND NOT billable_may(p_project, 'hold') THEN
    RAISE EXCEPTION 'draft_invoice: only the project''s manager or a billing admin drafts its invoice (project %)', p_project
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_contract IS NOT NULL AND (NOT EXISTS (SELECT 1 FROM contract_line WHERE contract_id = p_contract)
       OR EXISTS (SELECT 1 FROM contract_line WHERE contract_id = p_contract
                   AND (project_id IS NULL OR NOT billable_may(project_id, 'hold')))) THEN
    RAISE EXCEPTION 'draft_invoice: only someone who may bill every project under contract % drafts its invoice', p_contract
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  CREATE TEMP TABLE IF NOT EXISTS pg_temp.draft_rows (id uuid, project_id uuid, contract_line_id uuid, employment_id uuid,
    quantity numeric, rate numeric, amount numeric, currency char(3), txn_date date, installment uuid) ON COMMIT DROP;
  DELETE FROM pg_temp.draft_rows;
  INSERT INTO pg_temp.draft_rows
  SELECT b.id, b.project_id, b.contract_line_id, b.employment_id, b.quantity, b.rate, b.amount, b.currency, b.txn_date,
         b.schedule_installment_id
    FROM billable_transaction b LEFT JOIN contract_line cl ON cl.id = b.contract_line_id
   WHERE b.status = 'unbilled' AND b.txn_date <= p_through AND b.amount <> 0
     AND (b.project_id = p_project OR cl.contract_id = p_contract)
     AND NOT EXISTS (SELECT 1 FROM invoice_line_source s WHERE s.billable_transaction_id = b.id AND s.released_at IS NULL)
   FOR UPDATE OF b;
  GET DIAGNOSTICS rows_ = ROW_COUNT;
  IF rows_ = 0 THEN
    RAISE EXCEPTION 'draft_invoice: nothing unbilled and not already on a draft through %', p_through USING ERRCODE = '22023';
  END IF;
  SELECT array_agg(DISTINCT r.project_id), array_agg(DISTINCT p.customer_id), array_agg(DISTINCT r.currency::text),
         array_agg(DISTINCT p.company_id)
    INTO projects, custs, curs, cos FROM pg_temp.draft_rows r JOIN project p ON p.id = r.project_id;
  SELECT x INTO bad FROM unnest(projects) x WHERE NOT billable_may(x, 'hold') LIMIT 1;
  IF bad IS NOT NULL THEN
    RAISE EXCEPTION 'draft_invoice: only the project''s manager or a billing admin drafts its invoice (project %)', bad
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF cardinality(custs) <> 1 OR custs[1] IS NULL OR cardinality(curs) <> 1 OR cardinality(cos) <> 1 THEN
    RAISE EXCEPTION 'draft_invoice: one invoice is for one customer, company and currency; this scope has % customers, % currencies and % companies',
      cardinality(custs), cardinality(curs), cardinality(cos) USING ERRCODE = '22023';
  END IF;
  contract := coalesce(p_contract, (SELECT p.contract_id FROM project p WHERE p.id = p_project),
                       (SELECT cl.contract_id FROM pg_temp.draft_rows r JOIN contract_line cl ON cl.id = r.contract_line_id LIMIT 1));
  SELECT coalesce((SELECT cc.attributes ->> 'tax_code' FROM customer_contract cc WHERE cc.id = contract), 'NONE') INTO tax;
  SELECT rate_pct INTO rate FROM tax_code WHERE code = tax;
  IF rate IS NULL THEN
    RAISE EXCEPTION 'draft_invoice: the contract names tax code %, which is not set up', tax USING ERRCODE = '22023';
  END IF;
  SELECT coalesce((SELECT cc.payment_terms_days FROM customer_contract cc WHERE cc.id = contract),
                  (SELECT pa.payment_terms_days FROM party pa WHERE pa.id = custs[1]), 30) INTO terms;
  INSERT INTO invoice (invoice_number, company_id, customer_id, contract_id, currency, status, scope_project_id, through_date,
                       drafted_by, attributes)
  VALUES ('INV-' || lpad(nextval('invoice_number_seq')::text, 6, '0'), cos[1], custs[1], contract, curs[1], 'draft',
          p_project, p_through, me, jsonb_build_object('payment_terms_days', terms,
                                                       'drafted_via_agent', core_via_agent()))
  RETURNING id INTO inv;
  -- Time: one line per project, contract line, worker and rate. Installments: one line each.
  FOR g IN
    SELECT r.project_id, r.contract_line_id, r.employment_id, r.rate, r.installment, sum(r.quantity) AS qty,
           sum(r.amount) AS amount, array_agg(r.id ORDER BY r.txn_date, r.id) AS ids, array_agg(r.amount ORDER BY r.txn_date, r.id) AS amounts,
           min(r.txn_date) AS first_day, max(r.txn_date) AS last_day
      FROM pg_temp.draft_rows r
     GROUP BY r.project_id, r.contract_line_id, r.employment_id, r.rate, r.installment
     ORDER BY r.project_id, (r.installment IS NOT NULL), min(r.txn_date), r.employment_id, r.rate
  LOOP
    INSERT INTO invoice_line (invoice_id, contract_line_id, project_id, task_id, description, quantity, unit_price, amount,
                              tax_code, tax_amount, revenue_category)
    SELECT inv, g.contract_line_id, g.project_id, si.milestone_task_id,
           CASE WHEN g.installment IS NOT NULL THEN 'Installment ' || si.seq || coalesce(': ' || si.label, '')
                ELSE 'Time by ' || em.worker_number || ', ' || to_char(g.first_day, 'DD Mon') || ' to '
                     || to_char(g.last_day, 'DD Mon YYYY') || ', ' || g.qty || ' hours at ' || g.rate END,
           CASE WHEN g.installment IS NULL THEN g.qty END, CASE WHEN g.installment IS NULL THEN g.rate END, g.amount,
           tax, round(g.amount * rate / 100, 2), coalesce(cl.revenue_category, CASE WHEN g.installment IS NULL THEN 'time' ELSE 'fixed_fee' END)
      FROM (SELECT 1) one LEFT JOIN schedule_installment si ON si.id = g.installment
      LEFT JOIN employment em ON em.id = g.employment_id LEFT JOIN contract_line cl ON cl.id = g.contract_line_id
    RETURNING id INTO ln;
    INSERT INTO invoice_line_source (invoice_line_id, billable_transaction_id, amount)
    SELECT ln, x.id, x.amount FROM unnest(g.ids, g.amounts) AS x(id, amount);
    n_lines := n_lines + 1;
  END LOOP;
  SELECT 'Work for ' || string_agg(DISTINCT p.name, ', ') || ' through ' || to_char(p_through, 'DD Mon YYYY') || ': '
         || coalesce(sum(r.quantity) FILTER (WHERE r.installment IS NULL), 0) || ' hours by '
         || count(DISTINCT r.employment_id) || ' people'
         || CASE WHEN count(r.installment) > 0 THEN ', and ' || count(r.installment) || ' fixed-fee installment(s)' ELSE '' END
         || ', from ' || to_char(min(r.txn_date), 'DD Mon YYYY') || '.'
    INTO nar FROM pg_temp.draft_rows r JOIN project p ON p.id = r.project_id;
  UPDATE invoice i SET net_amount = t.net, tax_amount = t.tax, total_amount = t.net + t.tax, narrative = nar, updated_at = now()
    FROM (SELECT sum(amount) AS net, sum(tax_amount) AS tax FROM invoice_line WHERE invoice_id = inv) t
   WHERE i.id = inv;
  PERFORM core_insert_event('customer_invoice.proposed', 'invoice', inv, current_date,
    jsonb_build_object('lines', n_lines, 'rows', rows_, 'currency', curs[1], 'through', p_through,
                       'net_amount', (SELECT net_amount FROM invoice WHERE id = inv)),
    NULL, NULL, NULL, NULL, NULL, NULL, NULL);
  RETURN inv;
END $$;

-- The people who may see an invoice: those who may read every project on it.
CREATE FUNCTION invoice_may_read(p_invoice uuid) RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT core_person_id() IS NOT NULL
     AND EXISTS (SELECT 1 FROM invoice WHERE id = p_invoice)
     AND NOT EXISTS (SELECT 1 FROM invoice_line l WHERE l.invoice_id = p_invoice AND l.project_id IS NOT NULL
                       AND NOT billable_may(l.project_id, 'read'))
$$;

-- An invoice with its lines, for the people who may see it.
CREATE FUNCTION get_invoice(p_invoice uuid) RETURNS jsonb
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE res jsonb;
BEGIN
  IF NOT invoice_may_read(p_invoice) THEN
    RAISE EXCEPTION 'get_invoice: no invoice % that you may see', p_invoice USING ERRCODE = 'insufficient_privilege';
  END IF;
  SELECT jsonb_build_object('id', i.id, 'number', i.invoice_number, 'status', i.status, 'customer', c.name,
           'currency', i.currency, 'invoice_date', i.invoice_date, 'due_date', i.due_date, 'net_amount', i.net_amount,
           'tax_amount', i.tax_amount, 'total_amount', i.total_amount, 'narrative', i.narrative,
           'through_date', i.through_date, 'reverses', r.invoice_number, 'status_reason', i.status_reason,
           'lines', (SELECT jsonb_agg(jsonb_build_object('description', l.description, 'quantity', l.quantity,
                       'unit_price', l.unit_price, 'amount', l.amount, 'tax_code', l.tax_code, 'tax_amount', l.tax_amount,
                       'project', p.code, 'rows', (SELECT count(*) FROM invoice_line_source s WHERE s.invoice_line_id = l.id))
                       ORDER BY l.created_at, l.id)
                       FROM invoice_line l LEFT JOIN project p ON p.id = l.project_id WHERE l.invoice_id = i.id))
    INTO res
    FROM invoice i JOIN party c ON c.id = i.customer_id LEFT JOIN invoice r ON r.id = i.reverses_invoice_id
   WHERE i.id = p_invoice;
  RETURN res;
END $$;

-- Discard a draft: its rows go back to being free to draft.
CREATE FUNCTION discard_invoice(p_invoice uuid, p_reason text) RETURNS void
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE i invoice;
BEGIN
  SELECT * INTO i FROM invoice WHERE id = p_invoice FOR UPDATE;
  IF NOT FOUND OR NOT invoice_may_read(p_invoice)
     OR NOT (i.drafted_by = core_person_id() OR core_has_role('billing_admin')) THEN
    RAISE EXCEPTION 'discard_invoice: the person who drafted it or a billing admin discards a draft' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF i.status <> 'draft' THEN
    RAISE EXCEPTION 'discard_invoice: % is %, not a draft', i.invoice_number, i.status USING ERRCODE = '22023';
  END IF;
  IF p_reason IS NULL OR length(btrim(p_reason)) < 3 THEN
    RAISE EXCEPTION 'discard_invoice: give a reason' USING ERRCODE = '22023';
  END IF;
  UPDATE invoice_line_source s SET released_at = now()
    FROM invoice_line l WHERE l.id = s.invoice_line_id AND l.invoice_id = p_invoice AND s.released_at IS NULL;
  UPDATE invoice SET status = 'cancelled', status_reason = p_reason, updated_at = now() WHERE id = p_invoice;
  PERFORM core_insert_event('customer_invoice.discarded', 'invoice', p_invoice, current_date,
    jsonb_build_object('number', i.invoice_number), NULL, NULL, p_reason, NULL, NULL, NULL, NULL);
END $$;

-- Approve a draft: an invoice approver, as a person; not who drafted it and nobody whose own time is on it.
CREATE FUNCTION approve_invoice(p_invoice uuid) RETURNS bigint
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); i invoice; bad record; ev bigint; env jsonb; terms int; n_rows int; n_done int;
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL THEN
    RAISE EXCEPTION 'approve_invoice: a signed-in person approves, not an agent' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NOT core_has_role('invoice_approver') THEN
    RAISE EXCEPTION 'approve_invoice: only an invoice approver approves invoices' USING ERRCODE = 'insufficient_privilege';
  END IF;
  SELECT * INTO i FROM invoice WHERE id = p_invoice FOR UPDATE;
  IF NOT FOUND OR NOT invoice_may_read(p_invoice) THEN
    RAISE EXCEPTION 'approve_invoice: no invoice % that you may see', p_invoice USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF i.status <> 'draft' THEN
    RAISE EXCEPTION 'approve_invoice: % is %, not a draft', i.invoice_number, i.status USING ERRCODE = '22023';
  END IF;
  IF i.drafted_by = me THEN
    RAISE EXCEPTION 'approve_invoice: nobody approves an invoice they drafted' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF EXISTS (SELECT 1 FROM invoice_line l JOIN invoice_line_source s ON s.invoice_line_id = l.id
               JOIN billable_transaction b ON b.id = s.billable_transaction_id JOIN employment em ON em.id = b.employment_id
              WHERE l.invoice_id = p_invoice AND em.person_id = me) THEN
    RAISE EXCEPTION 'approve_invoice: your own time is on %; another approver signs it', i.invoice_number
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- Lock the rows first, so a hold or write-off cannot commit between the check and the update.
  SELECT count(*) INTO n_rows FROM (
    SELECT b.id FROM invoice_line l JOIN invoice_line_source s ON s.invoice_line_id = l.id AND s.released_at IS NULL
      JOIN billable_transaction b ON b.id = s.billable_transaction_id
     WHERE l.invoice_id = p_invoice ORDER BY b.id FOR UPDATE OF b) locked;
  SELECT b.id, b.status INTO bad
    FROM invoice_line l JOIN invoice_line_source s ON s.invoice_line_id = l.id AND s.released_at IS NULL
    JOIN billable_transaction b ON b.id = s.billable_transaction_id
   WHERE l.invoice_id = p_invoice AND b.status <> 'unbilled' LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'approve_invoice: row % is now %; discard the draft and draft again', bad.id, bad.status
      USING ERRCODE = '22023';
  END IF;
  UPDATE billable_transaction b SET status = 'invoiced', invoice_line_id = s.invoice_line_id, updated_at = now()
    FROM invoice_line_source s JOIN invoice_line l ON l.id = s.invoice_line_id
   WHERE l.invoice_id = p_invoice AND s.billable_transaction_id = b.id AND s.released_at IS NULL AND b.status = 'unbilled';
  GET DIAGNOSTICS n_done = ROW_COUNT;
  IF n_done <> n_rows THEN
    RAISE EXCEPTION 'approve_invoice: % of % rows were no longer unbilled; discard the draft and draft again', n_rows - n_done, n_rows
      USING ERRCODE = '40001';
  END IF;
  terms := coalesce((i.attributes ->> 'payment_terms_days')::int, 30);
  UPDATE invoice SET invoice_date = current_date, due_date = current_date + terms WHERE id = p_invoice;
  env := invoice_event_envelope(p_invoice, 'customer_invoice.approved');
  ev := core_insert_event('customer_invoice.approved', 'invoice', p_invoice, current_date, env, NULL, NULL, NULL,
                          NULL, NULL, NULL, NULL);
  INSERT INTO outbox (topic, event_id, subject_id, payload) VALUES ('customer_invoice.approved', ev, p_invoice, env);
  UPDATE invoice SET status = 'approved', approved_by = me, approved_at = now(), event_id = ev, updated_at = now()
   WHERE id = p_invoice;
  RETURN ev;
END $$;

-- Void an approved invoice by reversal: the original stays (marked credited), a reversal points at it, rows return.
CREATE FUNCTION void_invoice(p_invoice uuid, p_reason text) RETURNS uuid
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); i invoice; rev uuid; ev bigint; env jsonb;
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL THEN
    RAISE EXCEPTION 'void_invoice: a signed-in person voids, not an agent' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NOT core_has_role('invoice_approver') THEN
    RAISE EXCEPTION 'void_invoice: only an invoice approver voids invoices' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_reason IS NULL OR length(btrim(p_reason)) < 3 THEN
    RAISE EXCEPTION 'void_invoice: give a reason' USING ERRCODE = '22023';
  END IF;
  SELECT * INTO i FROM invoice WHERE id = p_invoice FOR UPDATE;
  IF NOT FOUND OR NOT invoice_may_read(p_invoice) THEN
    RAISE EXCEPTION 'void_invoice: no invoice % that you may see', p_invoice USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF i.status <> 'approved' OR i.reverses_invoice_id IS NOT NULL THEN
    RAISE EXCEPTION 'void_invoice: % is % and cannot be voided', i.invoice_number,
      CASE WHEN i.reverses_invoice_id IS NOT NULL THEN 'a reversal' ELSE i.status END USING ERRCODE = '22023';
  END IF;
  INSERT INTO invoice (invoice_number, company_id, customer_id, contract_id, invoice_date, due_date, currency, net_amount,
                       tax_amount, total_amount, status, narrative, scope_project_id, through_date, drafted_by, approved_by,
                       approved_at, reverses_invoice_id, status_reason, attributes)
  VALUES ('CR-' || lpad(nextval('invoice_number_seq')::text, 6, '0'), i.company_id, i.customer_id, i.contract_id, current_date,
          current_date, i.currency, -i.net_amount, -i.tax_amount, -i.total_amount, 'draft',
          'Reverses ' || i.invoice_number || ': ' || p_reason, i.scope_project_id, i.through_date, me, me, now(), i.id,
          p_reason, '{}')
  RETURNING id INTO rev;
  INSERT INTO invoice_line (invoice_id, contract_line_id, project_id, task_id, service_item_id, description, quantity,
                            unit_price, amount, tax_code, tax_amount, revenue_category)
  SELECT rev, contract_line_id, project_id, task_id, service_item_id, 'Reversal: ' || description, -quantity, unit_price,
         -amount, tax_code, -tax_amount, revenue_category
    FROM invoice_line WHERE invoice_id = i.id ORDER BY created_at, id;
  UPDATE invoice_line_source s SET released_at = now()
    FROM invoice_line l WHERE l.id = s.invoice_line_id AND l.invoice_id = i.id AND s.released_at IS NULL;
  UPDATE billable_transaction b SET status = 'unbilled', invoice_line_id = NULL, updated_at = now()
    FROM invoice_line l WHERE l.invoice_id = i.id AND b.invoice_line_id = l.id AND b.status = 'invoiced';
  UPDATE invoice SET status = 'credited', status_reason = p_reason, updated_at = now() WHERE id = i.id;
  env := invoice_event_envelope(rev, 'customer_invoice.voided');
  ev := core_insert_event('customer_invoice.voided', 'invoice', rev, current_date, env, NULL, NULL, p_reason,
                          NULL, NULL, NULL, NULL);
  INSERT INTO outbox (topic, event_id, subject_id, payload) VALUES ('customer_invoice.voided', ev, rev, env);
  UPDATE invoice SET status = 'approved', event_id = ev WHERE id = rev;
  RETURN rev;
END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Days from work to invoice: every billable row billed by an approved invoice that was not voided.
CREATE VIEW v_work_to_invoice WITH (security_invoker = true) AS
  SELECT b.project_id, p.code AS project_code, i.customer_id, c.name AS customer_name,
         count(*) AS rows,
         percentile_cont(0.5) WITHIN GROUP (ORDER BY i.invoice_date - b.txn_date) AS median_days,
         percentile_cont(0.9) WITHIN GROUP (ORDER BY i.invoice_date - b.txn_date) AS p90_days
    FROM invoice i JOIN invoice_line l ON l.invoice_id = i.id
    JOIN invoice_line_source s ON s.invoice_line_id = l.id
    JOIN billable_transaction b ON b.id = s.billable_transaction_id
    JOIN project p ON p.id = b.project_id JOIN party c ON c.id = i.customer_id
   WHERE i.status = 'approved' AND i.reverses_invoice_id IS NULL
   GROUP BY b.project_id, p.code, i.customer_id, c.name;
COMMENT ON VIEW v_work_to_invoice IS 'PSA-005: median and 90th percentile days from work date to invoice date per project and customer, over approved invoices not voided. Owner reports; people use work_to_invoice_days().';
COMMENT ON COLUMN v_work_to_invoice.project_id IS 'The project.';
COMMENT ON COLUMN v_work_to_invoice.project_code IS 'The project''s code.';
COMMENT ON COLUMN v_work_to_invoice.customer_id IS 'The invoiced customer.';
COMMENT ON COLUMN v_work_to_invoice.customer_name IS 'The customer''s name.';
COMMENT ON COLUMN v_work_to_invoice.rows IS 'Billable rows invoiced.';
COMMENT ON COLUMN v_work_to_invoice.median_days IS 'Median days from work date to invoice date.';
COMMENT ON COLUMN v_work_to_invoice.p90_days IS '90th percentile days from work date to invoice date.';

CREATE FUNCTION work_to_invoice_days()
  RETURNS TABLE (project_code text, customer_name text, rows bigint, median_days double precision, p90_days double precision)
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT v.project_code, v.customer_name, v.rows, v.median_days, v.p90_days
    FROM v_work_to_invoice v WHERE billable_may(v.project_id, 'read') ORDER BY v.project_code, v.customer_name
$$;

-- ---------------------------------------------------------------------------------------------------------------
REVOKE ALL ON FUNCTION invoice_guard(), invoice_line_guard(), invoice_line_source_guard(),
  invoice_event_envelope(uuid, text), draft_invoice(uuid, uuid, date), invoice_may_read(uuid), get_invoice(uuid),
  discard_invoice(uuid, text), approve_invoice(uuid), void_invoice(uuid, text), work_to_invoice_days() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION draft_invoice(uuid, uuid, date), get_invoice(uuid), discard_invoice(uuid, text),
  approve_invoice(uuid), void_invoice(uuid, text), work_to_invoice_days() TO core_app;
