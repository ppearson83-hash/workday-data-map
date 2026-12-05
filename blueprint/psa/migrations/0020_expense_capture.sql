-- PSA migration 0020 (PSA-012): expenses captured from a receipt, checked by rules before submit, approved through the
-- same rule mechanism as time, and billed through the billable hub.
--
--   * A worker opens a report (expense_open_report) and adds lines by hand (expense_save_line) or from a receipt
--     (expense_propose_line). A receipt is text: what an OCR adapter read from the image, or the text of an e-receipt.
--     expense_read_receipt reads it with fixed patterns (no model): the amount on the total line, the date, the
--     currency and the merchant. A model or OCR adapter may pass its own proposal instead, and only those same five
--     fields are taken from it. Nothing printed on a receipt is ever run or obeyed: the text is only matched against
--     patterns, and a proposal can set no project, billable flag, status or approval. The category is guessed from
--     the merchant name (expense_category_hint rows) and the project from the worker's only assignment, if there is
--     one. Every proposed value is a draft the worker can edit before submit; the proposal and its sources stay on
--     the line (extracted, extracted_by).
--   * The policy rules are rows in expense_rule (category limits, receipt required over an amount, assigned project,
--     age, future date, duplicate receipt). expense_precheck shows the rules that fired, in plain words, before submit.
--   * expense_submit (the worker, never an agent: SEC-002) checks every line and routes the report once. Whether a
--     report that passes every rule completes without a person is read from expense_approval_policy, which mirrors
--     the SEC-002 row psa/expense_report_event in security/autonomy/commands.csv (rule_completed) and rule R-EXP-001
--     in rules.csv (report total at or under 250, a receipt for any line over 25, every line within its limit). A
--     report outside that goes to the worker's manager (HR-026 resolve_approver, else a project manager who is not the
--     worker) as one approval task in the shared inbox, with the rules that fired; nobody approves their own report.
--     A share of rule completions is sampled for review, as time is.
--   * The decision is applied by expense_apply_decision through the core decision hook (core 0039): approved bills
--     each line, sent back returns the report to draft for the worker to fix, denied rejects it.
--   * bill_expense_line: one cost row (project_transaction, source expense) and one billable row per approved project
--     line, once. Billable lines are priced on the project's active expense contract line covering the date, at cost
--     plus that line's attributes.markup_pct (rate 1 + markup, rule expense_markup). A non-billable line gets
--     do_not_bill with the reason; a billable line with no expense contract line, or in another currency than the
--     project, goes on hold with the reason. Reimbursement and payment belong to Finance.

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- The line as captured: receipt fingerprint, what was proposed and by what, the rule result, and its own status.
ALTER TABLE expense_line
  ADD COLUMN receipt_hash text CHECK (receipt_hash ~ '^[0-9a-f]{64}$'),
  ADD COLUMN extracted jsonb CHECK (extracted IS NULL OR jsonb_typeof(extracted) = 'object'),
  ADD COLUMN extracted_by text NOT NULL DEFAULT 'manual' CHECK (extracted_by IN ('manual', 'parser', 'adapter')),
  ADD COLUMN policy_result jsonb CHECK (policy_result IS NULL OR jsonb_typeof(policy_result) = 'array'),
  ADD COLUMN status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'submitted', 'approved', 'rejected'));
COMMENT ON COLUMN expense_line.receipt_hash IS 'SHA-256 of the receipt file in lower-case hex; null when no receipt is attached.';
COMMENT ON COLUMN expense_line.extracted IS 'What was proposed from the receipt and where each value came from; the line holds the values the worker kept.';
COMMENT ON COLUMN expense_line.extracted_by IS 'manual when typed, parser when read by expense_read_receipt, adapter when an OCR or model adapter proposed it.';
COMMENT ON COLUMN expense_line.policy_result IS 'The expense rules that fired at submit, each with key, version and reason in plain words.';
COMMENT ON COLUMN expense_line.status IS 'draft, submitted, approved or rejected; moved only by the expense functions.';
COMMENT ON COLUMN expense_line.id IS 'Surrogate key.';
COMMENT ON COLUMN expense_line.expense_report_id IS 'The report the line is on.';
COMMENT ON COLUMN expense_line.project_id IS 'The project the expense is for; null for a non-project expense.';
COMMENT ON COLUMN expense_line.task_id IS 'The project task the expense is for.';
COMMENT ON COLUMN expense_line.expense_date IS 'The date on the receipt.';
COMMENT ON COLUMN expense_line.category IS 'The expense item such as meals or lodging; its limit is in expense_rule.';
COMMENT ON COLUMN expense_line.amount IS 'The amount spent in the line currency.';
COMMENT ON COLUMN expense_line.currency IS 'The currency spent; the same as the report currency.';
COMMENT ON COLUMN expense_line.is_billable IS 'True when the customer is to be billed for it.';
COMMENT ON COLUMN expense_line.merchant IS 'Who was paid as printed on the receipt.';
COMMENT ON COLUMN expense_line.receipt_url IS 'Not used: receipt files are kept outside the database and named by receipt_hash.';
COMMENT ON COLUMN expense_line.memo IS 'The worker''s note.';
COMMENT ON COLUMN expense_line.attributes IS 'Other values as JSON.';
COMMENT ON COLUMN expense_line.created_at IS 'When the row was written.';
COMMENT ON COLUMN expense_line.updated_at IS 'When the row last changed.';
COMMENT ON COLUMN expense_report.id IS 'Surrogate key.';
COMMENT ON COLUMN expense_report.employment_id IS 'The worker who spent the money and claims it.';
COMMENT ON COLUMN expense_report.company_id IS 'The company that reimburses it.';
COMMENT ON COLUMN expense_report.report_number IS 'The report number shown to people.';
COMMENT ON COLUMN expense_report.report_date IS 'The date of the report.';
COMMENT ON COLUMN expense_report.currency IS 'The currency of the report and its lines.';
COMMENT ON COLUMN expense_report.total_amount IS 'The sum of the lines, set at submit.';
COMMENT ON COLUMN expense_report.status IS 'draft, submitted, approved, rejected or paid; moved only by the expense functions (paid by Finance).';
COMMENT ON COLUMN expense_report.attributes IS 'Other values as JSON.';
COMMENT ON COLUMN expense_report.created_at IS 'When the row was written.';
COMMENT ON COLUMN expense_report.updated_at IS 'When the row last changed.';
CREATE INDEX ix_expense_line_report ON expense_line (expense_report_id);
CREATE INDEX ix_expense_line_receipt ON expense_line (receipt_hash) WHERE receipt_hash IS NOT NULL;
CREATE INDEX ix_expense_report_employment ON expense_report (employment_id);
CREATE SEQUENCE expense_report_number_seq;
COMMENT ON SEQUENCE expense_report_number_seq IS 'PSA-012: expense report numbers (EXP-000001).';

-- The expense policy, as rows: a rule fires on a line and its reason is shown before submit.
CREATE TABLE expense_rule (
  rule_key         text PRIMARY KEY CHECK (rule_key ~ '^EXP-[A-Z-]+$'),
  version          integer NOT NULL DEFAULT 1 CHECK (version > 0),
  name             text NOT NULL,
  params           jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(params) = 'object'),
  reason_template  text NOT NULL,
  advice_template  text NOT NULL,
  active           boolean NOT NULL DEFAULT true,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE expense_rule IS 'PSA-012: the expense policy rules as data (limits per category, receipt over an amount, assigned project, age, future date, duplicate receipt, and the rolling cap on rule approvals per worker). Workday: expense_item limits and expense rules (no catalog table: gap).';
COMMENT ON COLUMN expense_rule.rule_key IS 'The rule key such as EXP-CATEGORY-LIMIT.';
COMMENT ON COLUMN expense_rule.version IS 'The rule version; a fired rule records the version.';
COMMENT ON COLUMN expense_rule.name IS 'Short name of the rule.';
COMMENT ON COLUMN expense_rule.params IS 'The rule parameters as JSON such as the limit per category.';
COMMENT ON COLUMN expense_rule.reason_template IS 'The reason shown with placeholders filled from the line.';
COMMENT ON COLUMN expense_rule.advice_template IS 'What the worker can do with placeholders filled from the line.';
COMMENT ON COLUMN expense_rule.active IS 'False switches the rule off; then no report completes by rule.';
COMMENT ON COLUMN expense_rule.created_at IS 'When the row was written.';
COMMENT ON COLUMN expense_rule.updated_at IS 'When the row last changed.';
INSERT INTO expense_rule (rule_key, name, params, reason_template, advice_template) VALUES
  ('EXP-CATEGORY-LIMIT', 'Over the category limit',
   '{"limits": {"meals": 75, "lodging": 250, "airfare": 1000, "ground_transport": 150, "mileage": 200, "supplies": 100, "other": 50}}',
   '{category} of {amount} {currency} is over the {limit} limit for {category}.',
   'Split the line if it covers more than one item, or explain the reason in the memo for your manager.'),
  ('EXP-RECEIPT-REQUIRED', 'Receipt missing',
   '{"over": 25}',
   'No receipt backs this amount and the line is over {over}: none was read, or the amount was changed from the receipt''s.',
   'Add the line from its receipt, or leave the amount the receipt shows.'),
  ('EXP-NOT-ASSIGNED', 'Not assigned to the project',
   '{}',
   'You are not assigned to project {project}.',
   'Choose a project you are assigned to, or ask its manager to add you.'),
  ('EXP-TOO-OLD', 'Claimed late',
   '{"days": 90}',
   'The expense is {age} days old, more than {days} days.',
   'Explain the delay in the memo for your manager.'),
  ('EXP-FUTURE-DATE', 'Dated in the future',
   '{}',
   'The expense date {expense_date} is after today.',
   'Correct the date to the one on the receipt.'),
  ('EXP-DUPLICATE-RECEIPT', 'Receipt already claimed',
   '{}',
   'The same receipt is on another line ({other}).',
   'Remove this line if it was claimed already.'),
  ('EXP-RULE-CAP', 'Over the rolling limit for rule approval',
   '{"days": 30, "times": 3}',
   'Your reports approved by rule in the last {days} days total {recent}; with this report ({amount}) that is over {cap}.',
   'Nothing to fix: your manager approves this report.');

-- Guessing the category from the merchant name: a word on the merchant line gives a category. Rows, not code.
CREATE TABLE expense_category_hint (
  keyword     text PRIMARY KEY CHECK (keyword = lower(keyword) AND keyword ~ '^[a-z ]+$'),
  category    text NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE expense_category_hint IS 'PSA-012: a word in a merchant name and the expense category it suggests (hotel gives lodging). Workday: expense_item (no catalog table for hints: gap).';
COMMENT ON COLUMN expense_category_hint.keyword IS 'A lower-case word or phrase matched against the merchant name.';
COMMENT ON COLUMN expense_category_hint.category IS 'The category proposed when the word appears.';
COMMENT ON COLUMN expense_category_hint.created_at IS 'When the row was written.';
COMMENT ON COLUMN expense_category_hint.updated_at IS 'When the row last changed.';
INSERT INTO expense_category_hint (keyword, category) VALUES
  ('hotel', 'lodging'), ('inn', 'lodging'), ('lodge', 'lodging'), ('suites', 'lodging'),
  ('restaurant', 'meals'), ('cafe', 'meals'), ('coffee', 'meals'), ('bistro', 'meals'), ('grill', 'meals'),
  ('pizza', 'meals'), ('kitchen', 'meals'),
  ('airways', 'airfare'), ('airlines', 'airfare'), ('air', 'airfare'),
  ('taxi', 'ground_transport'), ('cab', 'ground_transport'), ('rail', 'ground_transport'),
  ('railway', 'ground_transport'), ('trains', 'ground_transport'), ('parking', 'ground_transport'),
  ('office', 'supplies'), ('stationery', 'supplies');

-- The autonomy policy for approving a report, mirrored from security/autonomy (a test keeps them equal).
CREATE TABLE expense_approval_policy (
  command_id          text PRIMARY KEY CHECK (command_id = 'psa/expense_report_event'),
  tier                text NOT NULL CHECK (tier IN ('draft_only', 'rule_completed', 'human_only')),
  rule_id             text NOT NULL,
  rule_version        integer NOT NULL CHECK (rule_version > 0),
  threshold           text NOT NULL,
  amount_limit        numeric(18,2) NOT NULL CHECK (amount_limit >= 0),
  accountable_role    text NOT NULL,
  exception_route     text NOT NULL,
  review_sample_rate  numeric(4,3) NOT NULL CHECK (review_sample_rate BETWEEN 0 AND 1),
  switched_off        boolean NOT NULL DEFAULT false,
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE expense_approval_policy IS 'PSA-012: the SEC-002 tier for approving an expense report (security/autonomy/commands.csv psa/expense_report_event) and rule R-EXP-001 (rules.csv). Workday: no catalog table (gap).';
COMMENT ON COLUMN expense_approval_policy.command_id IS 'The autonomy command this row is for which is psa/expense_report_event.';
COMMENT ON COLUMN expense_approval_policy.tier IS 'draft_only or rule_completed or human_only as security/autonomy/commands.csv says.';
COMMENT ON COLUMN expense_approval_policy.rule_id IS 'The rule that may complete the step which is R-EXP-001.';
COMMENT ON COLUMN expense_approval_policy.rule_version IS 'The rule version in force.';
COMMENT ON COLUMN expense_approval_policy.threshold IS 'The rule threshold in plain words from rules.csv.';
COMMENT ON COLUMN expense_approval_policy.amount_limit IS 'The largest report total the rule may complete.';
COMMENT ON COLUMN expense_approval_policy.accountable_role IS 'The role accountable for the rule.';
COMMENT ON COLUMN expense_approval_policy.exception_route IS 'Where out-of-policy reports go in plain words.';
COMMENT ON COLUMN expense_approval_policy.review_sample_rate IS 'Share of rule completions picked for review from 0 to 1.';
COMMENT ON COLUMN expense_approval_policy.switched_off IS 'The PSA kill switch for the rule; the core SEC-006 switch also counts.';
COMMENT ON COLUMN expense_approval_policy.created_at IS 'When the row was written.';
COMMENT ON COLUMN expense_approval_policy.updated_at IS 'When the row last changed.';
INSERT INTO expense_approval_policy (command_id, tier, rule_id, rule_version, threshold, amount_limit, accountable_role,
                                     exception_route, review_sample_rate)
VALUES ('psa/expense_report_event', 'rule_completed', 'R-EXP-001', 1,
        'Every line within its expense item policy limit, receipt attached for any line over 25, report total at or under the amount limit, submitted by the worker for themselves',
        250, 'Manager', 'Expense approval steps: the manager and Expense Partner approve anything outside the threshold', 0.20);

-- One row per routing of a report: how it was decided and on what basis. A report sent back and submitted again is
-- routed again (a new row). Written only by this migration's functions.
CREATE TABLE expense_approval (
  id                     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  expense_report_id      uuid NOT NULL REFERENCES expense_report(id),
  bp_instance_id         uuid NOT NULL REFERENCES bp_instance(id),
  bp_task_id             uuid REFERENCES bp_task(id),
  outcome                text NOT NULL CHECK (outcome IN ('waiting', 'rule_approved', 'person_approved', 'returned', 'rejected')),
  checks                 jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(checks) = 'array'),
  report_total           numeric(18,2) NOT NULL,
  rule_id                text,
  rule_version           integer,
  rule_reason            text,
  amount_limit           numeric(18,2),
  exception_person_id    uuid NOT NULL REFERENCES person(id),
  decided_by             uuid REFERENCES person(id),
  on_behalf_of_person_id uuid REFERENCES person(id),
  decided_at             timestamptz,
  reason                 text,
  sampled                boolean NOT NULL DEFAULT false,
  sample_task_id         uuid REFERENCES bp_task(id),
  created_at             timestamptz NOT NULL DEFAULT now(),
  updated_at             timestamptz NOT NULL DEFAULT now(),
  CHECK (outcome <> 'rule_approved' OR (rule_id IS NOT NULL AND rule_version IS NOT NULL AND rule_reason IS NOT NULL
                                        AND amount_limit IS NOT NULL AND decided_by IS NULL AND decided_at IS NOT NULL)),
  CHECK (outcome NOT IN ('person_approved', 'returned', 'rejected') OR (decided_by IS NOT NULL AND decided_at IS NOT NULL AND rule_id IS NULL)),
  CHECK (outcome NOT IN ('returned', 'rejected') OR reason IS NOT NULL)
);
COMMENT ON TABLE expense_approval IS 'PSA-012: how each routed expense report was decided: by rule R-EXP-001 (id, version, reason, limit) or by a named person, or sent back or rejected with the reason and the rules that fired. Workday: expense report approval history (no catalog table: gap).';
COMMENT ON COLUMN expense_approval.id IS 'Surrogate key.';
COMMENT ON COLUMN expense_approval.expense_report_id IS 'The report routed.';
COMMENT ON COLUMN expense_approval.bp_instance_id IS 'The psa_expense_approval process the report was routed in.';
COMMENT ON COLUMN expense_approval.bp_task_id IS 'The step that decided it: the approval task or the system step the rule completed.';
COMMENT ON COLUMN expense_approval.outcome IS 'waiting or rule_approved or person_approved or returned or rejected.';
COMMENT ON COLUMN expense_approval.checks IS 'The expense rules that fired on the lines with the line and the reason in plain words.';
COMMENT ON COLUMN expense_approval.report_total IS 'The report total at submit.';
COMMENT ON COLUMN expense_approval.rule_id IS 'The autonomy rule that completed the report when the outcome is rule_approved.';
COMMENT ON COLUMN expense_approval.rule_version IS 'The version of that rule at completion.';
COMMENT ON COLUMN expense_approval.rule_reason IS 'Why the rule could complete the report in plain words.';
COMMENT ON COLUMN expense_approval.amount_limit IS 'The amount limit of the policy in force at routing.';
COMMENT ON COLUMN expense_approval.exception_person_id IS 'The person who owns exceptions for this report and who approves it when a person must.';
COMMENT ON COLUMN expense_approval.decided_by IS 'The person who decided the report and never the worker; null for a rule completion.';
COMMENT ON COLUMN expense_approval.on_behalf_of_person_id IS 'The person the decider acted for when deciding as a delegate.';
COMMENT ON COLUMN expense_approval.decided_at IS 'When the report was decided.';
COMMENT ON COLUMN expense_approval.reason IS 'The reason given when the report was sent back or rejected.';
COMMENT ON COLUMN expense_approval.sampled IS 'True when a rule completion was picked for the review sample.';
COMMENT ON COLUMN expense_approval.sample_task_id IS 'The psa_expense_rule_review task that reviews the sampled completion.';
COMMENT ON COLUMN expense_approval.created_at IS 'When the row was written.';
COMMENT ON COLUMN expense_approval.updated_at IS 'When the row last changed.';
CREATE UNIQUE INDEX ux_expense_approval_waiting ON expense_approval (expense_report_id) WHERE outcome = 'waiting';
CREATE INDEX ix_expense_approval_task ON expense_approval (bp_task_id);
CREATE INDEX ix_expense_approval_report ON expense_approval (expense_report_id);

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['expense_rule', 'expense_category_hint', 'expense_approval_policy', 'expense_approval'] LOOP
    EXECUTE format('CREATE TRIGGER trg_%s_updated BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION set_updated_at()', t, t);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
  END LOOP;
END $$;
-- Apps reach expenses only through the functions below.
REVOKE ALL ON expense_report, expense_line, expense_rule, expense_category_hint, expense_approval_policy, expense_approval
  FROM core_app;

INSERT INTO bp_definition (bp_type, version, active, input_schema, steps) VALUES
  ('psa_expense_approval', 1, true,
   '{"type":"object","required":["expense_report_id"],"properties":{"expense_report_id":{"type":"string","format":"uuid"}}}',
   '[{"key":"approve","type":"approval","role":"manager"}]'),
  ('psa_expense_rule_review', 1, true,
   '{"type":"object","required":["rule_id","bp_instance_id"],"properties":{"rule_id":{"type":"string"},"bp_instance_id":{"type":"string","format":"uuid"}}}',
   '[{"key":"sample_review","type":"review","role":"manager"}]')
ON CONFLICT DO NOTHING;

INSERT INTO service_account (name, purpose, built_in) VALUES
  ('psa_expense_route', 'PSA-012: expense reports completed by rule R-EXP-001 in psa.expense_submit; the rule and version are in the event payload', true)
ON CONFLICT (name) DO NOTHING;

-- ---------------------------------------------------------------------------------------------------------------
-- Reading a receipt. Pure: text in, proposed values out, each with where it came from. The text is only matched.
CREATE FUNCTION expense_parse_amount(p_text text) RETURNS numeric
  LANGUAGE plpgsql IMMUTABLE SET search_path FROM CURRENT AS $$
DECLARE s text := regexp_replace(coalesce(p_text, ''), '\s', '', 'g');
BEGIN
  IF s !~ '^[0-9][0-9.,]*$' THEN
    RETURN NULL;
  END IF;
  IF s ~ ',[0-9]{2}$' THEN                       -- 1.234,56: decimal comma
    s := replace(replace(s, '.', ''), ',', '.');
  ELSE
    s := replace(s, ',', '');
  END IF;
  IF s !~ '^[0-9]+(\.[0-9]{1,2})?$' THEN
    RETURN NULL;
  END IF;
  RETURN s::numeric;
END $$;

CREATE FUNCTION expense_read_receipt(p_text text, p_default_currency text DEFAULT NULL) RETURNS jsonb
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE
  lines text[] := ARRAY(SELECT trim(x) FROM regexp_split_to_table(coalesce(p_text, ''), '\r?\n') x WHERE trim(x) <> '');
  ln text; i int; m text[]; amt numeric; amt_src text; cur text; cur_src text; d date; d_src text; merchant text;
  months text[] := ARRAY['jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec'];
  a int; b int; y int; cat text;
BEGIN
  IF cardinality(lines) = 0 THEN
    RETURN jsonb_build_object('amount', NULL, 'currency', p_default_currency, 'expense_date', NULL, 'merchant', NULL,
                              'category', NULL, 'sources', jsonb_build_object('text', 'empty receipt'));
  END IF;
  merchant := left(lines[1], 80);
  -- The amount: the last total line that is not a subtotal (TOTAL, AMOUNT DUE, BALANCE DUE, GRAND TOTAL).
  FOR i IN 1 .. cardinality(lines) LOOP
    ln := lines[i];
    IF ln ~* '(grand\s+total|total\s+due|amount\s+due|balance\s+due|amount\s+paid|\mtotal[es]?\M)' AND ln !~* 'sub\s*-?\s*total'
       AND ln !~* '(tax|vat|tip)\s+total' THEN
      m := regexp_match(ln, '([0-9][0-9., ]*[0-9]|[0-9])\s*(€|£|\$|[A-Z]{3})?\s*$');
      IF m IS NOT NULL AND expense_parse_amount(m[1]) IS NOT NULL THEN
        amt := expense_parse_amount(m[1]);
        amt_src := format('line %s: %s', i, left(ln, 60));
        m := regexp_match(ln, '\m(GBP|EUR|USD|CAD|AUD|CHF|JPY|NZD|SEK|NOK|DKK|INR|SGD)\M');
        IF m IS NOT NULL THEN
          cur := m[1]; cur_src := format('line %s', i);
        ELSIF ln ~ '£' THEN cur := 'GBP'; cur_src := format('line %s: £', i);
        ELSIF ln ~ '€' THEN cur := 'EUR'; cur_src := format('line %s: €', i);
        ELSIF ln ~ '(CA\$|C\$)' THEN cur := 'CAD'; cur_src := format('line %s: C$', i);
        ELSIF ln ~ 'A\$' THEN cur := 'AUD'; cur_src := format('line %s: A$', i);
        ELSIF ln ~ '\$' THEN cur := 'USD'; cur_src := format('line %s: $', i);
        ELSE cur := NULL; cur_src := NULL;
        END IF;
      END IF;
    END IF;
  END LOOP;
  -- A currency code printed anywhere else, when the total line names none.
  IF cur IS NULL THEN
    m := regexp_match(p_text, '\m(GBP|EUR|USD|CAD|AUD|CHF|JPY|NZD|SEK|NOK|DKK|INR|SGD)\M');
    IF m IS NOT NULL THEN cur := m[1]; cur_src := 'currency code on the receipt';
    ELSIF p_text ~ '£' THEN cur := 'GBP'; cur_src := '£ on the receipt';
    ELSIF p_text ~ '€' THEN cur := 'EUR'; cur_src := '€ on the receipt';
    ELSE cur := p_default_currency; cur_src := CASE WHEN p_default_currency IS NOT NULL THEN 'not printed: the report currency' END;
    END IF;
  END IF;
  -- The date: a line that says date first, then any line. ISO, 12 Nov 2026, Nov 12 2026, then 12/11/2026.
  FOR i IN SELECT g FROM (SELECT g, (lines[g] ~* '\mdate\M') AS labelled FROM generate_series(1, cardinality(lines)) g) o
           ORDER BY labelled DESC, g LOOP
    EXIT WHEN d IS NOT NULL;
    ln := lines[i];
    m := regexp_match(ln, '\m(20[0-9]{2})-([0-9]{2})-([0-9]{2})\M');
    IF m IS NOT NULL THEN
      BEGIN d := make_date(m[1]::int, m[2]::int, m[3]::int); d_src := format('line %s', i);
      EXCEPTION WHEN OTHERS THEN d := NULL; END;
      CONTINUE;
    END IF;
    m := regexp_match(ln, '\m([0-9]{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s+(20[0-9]{2})\M', 'i');
    IF m IS NOT NULL THEN
      BEGIN d := make_date(m[3]::int, array_position(months, lower(m[2])), m[1]::int); d_src := format('line %s', i);
      EXCEPTION WHEN OTHERS THEN d := NULL; END;
      CONTINUE;
    END IF;
    m := regexp_match(ln, '\m(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+([0-9]{1,2}),?\s+(20[0-9]{2})\M', 'i');
    IF m IS NOT NULL THEN
      BEGIN d := make_date(m[3]::int, array_position(months, lower(m[1])), m[2]::int); d_src := format('line %s', i);
      EXCEPTION WHEN OTHERS THEN d := NULL; END;
      CONTINUE;
    END IF;
    m := regexp_match(ln, '\m([0-9]{1,2})[/.]([0-9]{1,2})[/.]((?:20)?[0-9]{2})\M');
    IF m IS NOT NULL THEN
      a := m[1]::int; b := m[2]::int; y := CASE WHEN length(m[3]) = 2 THEN 2000 + m[3]::int ELSE m[3]::int END;
      BEGIN
        IF a > 12 OR (b <= 12 AND coalesce(cur, '') NOT IN ('USD', 'CAD')) THEN
          d := make_date(y, b, a);                 -- day first
          d_src := format('line %s: day/month%s', i, CASE WHEN a <= 12 AND b <= 12 THEN ' (could be month/day: check it)' ELSE '' END);
        ELSE
          d := make_date(y, a, b);                 -- month first ($)
          d_src := format('line %s: month/day%s', i, CASE WHEN a <= 12 AND b <= 12 THEN ' (could be day/month: check it)' ELSE '' END);
        END IF;
      EXCEPTION WHEN OTHERS THEN d := NULL;
      END;
    END IF;
  END LOOP;
  -- The category from a word in the merchant name only.
  SELECT h.category INTO cat FROM expense_category_hint h
   WHERE lower(merchant) ~ ('\m' || h.keyword || '\M') ORDER BY length(h.keyword) DESC, h.keyword LIMIT 1;
  RETURN jsonb_build_object('amount', amt, 'currency', cur, 'expense_date', d, 'merchant', merchant, 'category', cat,
                            'sources', jsonb_strip_nulls(jsonb_build_object('amount', amt_src, 'currency', cur_src,
                                                                            'expense_date', d_src, 'merchant', 'line 1',
                                                                            'category', CASE WHEN cat IS NOT NULL THEN 'merchant name' END)));
END $$;
COMMENT ON FUNCTION expense_read_receipt(text, text) IS 'PSA-012: read the amount, currency, date, merchant and category from receipt text with fixed patterns; no model, and nothing in the text is run or obeyed.';

-- ---------------------------------------------------------------------------------------------------------------
-- A receipt backs a line only when the line was read from it (parser or adapter) and still has the amount read: a
-- hash alone is a value anyone can type, so a typed line or an edited amount has no receipt.
CREATE FUNCTION expense_has_receipt(l expense_line) RETURNS boolean
  LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
  SELECT l.receipt_hash IS NOT NULL AND l.extracted_by IN ('parser', 'adapter')
         AND (l.extracted->>'amount') IS NOT NULL AND (l.extracted->>'amount')::numeric = l.amount
$$;

-- The categories a line can have: the ones the category limit names.
CREATE FUNCTION expense_category_known(p_category text) RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT coalesce((SELECT (params->'limits') ? p_category FROM expense_rule WHERE rule_key = 'EXP-CATEGORY-LIMIT'), false)
$$;

CREATE FUNCTION expense_policy_in_force() RETURNS expense_approval_policy
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE p expense_approval_policy;
BEGIN
  SELECT * INTO p FROM expense_approval_policy WHERE command_id = 'psa/expense_report_event';
  IF NOT FOUND THEN
    p := ROW('psa/expense_report_event', 'draft_only', 'R-EXP-001', 1, '', 0, 'Manager', '', 0, true, now(), now())::expense_approval_policy;
  END IF;
  p.switched_off := p.switched_off OR core_autonomy_off(p.command_id, p.rule_id, NULL, true) IS NOT NULL;
  RETURN p;
END $$;

-- The signed-in worker's own report, locked, or an error that says nothing about other people's reports.
CREATE FUNCTION expense_my_report(p_report uuid, p_for_update boolean DEFAULT true) RETURNS expense_report
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE r expense_report; me uuid := core_person_id();
BEGIN
  IF me IS NULL THEN
    RAISE EXCEPTION 'expenses: sign in first' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_for_update THEN
    SELECT x.* INTO r FROM expense_report x JOIN employment em ON em.id = x.employment_id
     WHERE x.id = p_report AND em.person_id = me FOR UPDATE OF x;
  ELSE
    SELECT x.* INTO r FROM expense_report x JOIN employment em ON em.id = x.employment_id
     WHERE x.id = p_report AND em.person_id = me;
  END IF;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'expenses: no report % of yours', p_report USING ERRCODE = 'no_data_found';
  END IF;
  RETURN r;
END $$;

-- Open a report for yourself. An agent may draft one (SEC-002 draft only); a person submits it.
CREATE FUNCTION expense_open_report(p_currency text, p_report_date date DEFAULT current_date) RETURNS uuid
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); e employment; rid uuid;
BEGIN
  IF me IS NULL THEN
    RAISE EXCEPTION 'expense_open_report: sign in first' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_currency IS NULL OR p_currency !~ '^[A-Z]{3}$' THEN
    RAISE EXCEPTION 'expense_open_report: the currency is a three-letter code such as GBP' USING ERRCODE = '22023';
  END IF;
  SELECT em.* INTO e FROM employment em WHERE em.person_id = me AND em.status = 'active'
   ORDER BY em.is_primary DESC, em.worker_number LIMIT 1;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'expense_open_report: you have no active employment to claim under' USING ERRCODE = 'insufficient_privilege';
  END IF;
  INSERT INTO expense_report (employment_id, company_id, report_number, report_date, currency, status, attributes)
  VALUES (e.id, (SELECT u.company_id FROM org_assignment oa JOIN org_unit u ON u.id = oa.org_unit_id
                  WHERE oa.employment_id = e.id AND oa.org_type = 'company' AND upper_inf(oa.recorded_during)
                    AND oa.valid_during @> p_report_date LIMIT 1),
          'EXP-' || lpad(nextval('expense_report_number_seq')::text, 6, '0'), p_report_date, p_currency,
          'draft', jsonb_strip_nulls(jsonb_build_object('drafted_via_agent', core_via_agent())))
  RETURNING id INTO rid;
  RETURN rid;
END $$;

-- Add (p_line null) or change a draft line with the values given. Only these keys are read:
-- amount, currency, expense_date, category, merchant, project_id, task_id, is_billable, memo. A receipt comes only
-- through expense_propose_line: a typed line has none.
CREATE FUNCTION expense_save_line(p_report uuid, p_line uuid, p_values jsonb) RETURNS uuid
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE r expense_report; l expense_line; v jsonb := coalesce(p_values, '{}'); bad text; lid uuid;
BEGIN
  r := expense_my_report(p_report);
  IF r.status <> 'draft' THEN
    RAISE EXCEPTION 'expense_save_line: report % is %, not a draft', r.report_number, r.status USING ERRCODE = '22023';
  END IF;
  IF jsonb_typeof(v) <> 'object' THEN
    RAISE EXCEPTION 'expense_save_line: the values are a JSON object' USING ERRCODE = '22023';
  END IF;
  SELECT k INTO bad FROM jsonb_object_keys(v) k
   WHERE k NOT IN ('amount', 'currency', 'expense_date', 'category', 'merchant', 'project_id', 'task_id', 'is_billable',
                   'memo') LIMIT 1;
  IF bad IS NOT NULL THEN
    RAISE EXCEPTION 'expense_save_line: % is not a line value you can set', bad USING ERRCODE = '22023';
  END IF;
  IF v ? 'category' AND NOT expense_category_known(v->>'category') THEN
    RAISE EXCEPTION 'expense_save_line: % is not an expense category', v->>'category' USING ERRCODE = '22023';
  END IF;
  IF v ? 'currency' AND v->>'currency' IS DISTINCT FROM r.currency THEN
    RAISE EXCEPTION 'expense_save_line: report % is in %; claim % on a report in that currency', r.report_number, r.currency, v->>'currency'
      USING ERRCODE = '22023';
  END IF;
  IF v ? 'project_id' AND v->>'project_id' IS NOT NULL AND NOT EXISTS (SELECT 1 FROM project WHERE id = (v->>'project_id')::uuid) THEN
    RAISE EXCEPTION 'expense_save_line: no project %', v->>'project_id' USING ERRCODE = '22023';
  END IF;
  IF v ? 'task_id' AND v->>'task_id' IS NOT NULL AND NOT EXISTS (
       SELECT 1 FROM project_task t WHERE t.id = (v->>'task_id')::uuid
          AND t.project_id = coalesce((v->>'project_id')::uuid, (SELECT project_id FROM expense_line WHERE id = p_line))) THEN
    RAISE EXCEPTION 'expense_save_line: task % is not on the line''s project', v->>'task_id' USING ERRCODE = '22023';
  END IF;
  IF p_line IS NULL THEN
    INSERT INTO expense_line (expense_report_id, project_id, task_id, expense_date, category, amount, currency, is_billable,
                              merchant, memo, extracted_by, attributes)
    VALUES (r.id, (v->>'project_id')::uuid, (v->>'task_id')::uuid, coalesce((v->>'expense_date')::date, r.report_date),
            coalesce(nullif(trim(v->>'category'), ''), 'other'), coalesce((v->>'amount')::numeric, 0), r.currency,
            coalesce((v->>'is_billable')::boolean, true), left(v->>'merchant', 80), v->>'memo', 'manual',
            jsonb_strip_nulls(jsonb_build_object('drafted_via_agent', core_via_agent())))
    RETURNING id INTO lid;
    RETURN lid;
  END IF;
  SELECT * INTO l FROM expense_line WHERE id = p_line AND expense_report_id = r.id FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'expense_save_line: no line % on report %', p_line, r.report_number USING ERRCODE = 'no_data_found';
  END IF;
  UPDATE expense_line SET
    amount = CASE WHEN v ? 'amount' THEN (v->>'amount')::numeric ELSE amount END,
    expense_date = CASE WHEN v ? 'expense_date' THEN (v->>'expense_date')::date ELSE expense_date END,
    category = CASE WHEN v ? 'category' THEN coalesce(nullif(trim(v->>'category'), ''), 'other') ELSE category END,
    merchant = CASE WHEN v ? 'merchant' THEN left(v->>'merchant', 80) ELSE merchant END,
    project_id = CASE WHEN v ? 'project_id' THEN (v->>'project_id')::uuid ELSE project_id END,
    task_id = CASE WHEN v ? 'task_id' THEN (v->>'task_id')::uuid WHEN v ? 'project_id' THEN NULL ELSE task_id END,
    is_billable = CASE WHEN v ? 'is_billable' THEN (v->>'is_billable')::boolean ELSE is_billable END,
    memo = CASE WHEN v ? 'memo' THEN v->>'memo' ELSE memo END,
    attributes = CASE WHEN core_via_agent() IS NOT NULL
                      THEN attributes || jsonb_build_object('drafted_via_agent', core_via_agent()) ELSE attributes END,
    updated_at = now()
  WHERE id = l.id;
  RETURN l.id;
END $$;

-- A draft line from a receipt: read the text (or take an adapter's proposal: only its amount, currency, date,
-- merchant and category), guess the project from the worker's only assignment, and keep what was proposed.
CREATE FUNCTION expense_propose_line(p_report uuid, p_receipt_text text, p_receipt_hash text,
                                     p_proposal jsonb DEFAULT NULL)
  RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE r expense_report; prop jsonb; by_ text; proj uuid; n_proj int; lid uuid; amt numeric; d date; cur text;
BEGIN
  r := expense_my_report(p_report);
  IF r.status <> 'draft' THEN
    RAISE EXCEPTION 'expense_propose_line: report % is %, not a draft', r.report_number, r.status USING ERRCODE = '22023';
  END IF;
  IF p_receipt_hash IS NULL OR p_receipt_hash !~ '^[0-9a-f]{64}$' THEN
    RAISE EXCEPTION 'expense_propose_line: give the receipt file''s SHA-256 in lower-case hex' USING ERRCODE = '22023';
  END IF;
  IF p_proposal IS NOT NULL THEN
    IF jsonb_typeof(p_proposal) <> 'object' THEN
      RAISE EXCEPTION 'expense_propose_line: a proposal is a JSON object' USING ERRCODE = '22023';
    END IF;
    -- Only the five read fields, each checked for its type: anything else in the proposal is dropped.
    BEGIN
      amt := (p_proposal->>'amount')::numeric;
      d := (p_proposal->>'expense_date')::date;
    EXCEPTION WHEN OTHERS THEN
      RAISE EXCEPTION 'expense_propose_line: the proposal''s amount or date is not a number or a date' USING ERRCODE = '22023';
    END;
    cur := CASE WHEN p_proposal->>'currency' ~ '^[A-Z]{3}$' THEN p_proposal->>'currency' END;
    prop := jsonb_build_object('amount', amt, 'currency', cur, 'expense_date', d,
                               'merchant', left(p_proposal->>'merchant', 80),
                               'category', (SELECT h.category FROM expense_category_hint h
                                             WHERE h.category = p_proposal->>'category' LIMIT 1),
                               'sources', jsonb_build_object('adapter', left(coalesce(p_proposal->>'adapter', 'unnamed'), 40)));
    by_ := 'adapter';
  ELSE
    prop := expense_read_receipt(p_receipt_text, r.currency);
    by_ := 'parser';
  END IF;
  SELECT min(ra.project_id::text)::uuid, count(DISTINCT ra.project_id) INTO proj, n_proj
    FROM resource_assignment ra JOIN project p ON p.id = ra.project_id
   WHERE ra.employment_id = r.employment_id AND p.status IN ('active', 'planned');
  prop := prop || jsonb_build_object('project_id', CASE WHEN n_proj = 1 THEN proj END,
                                     'project_source', CASE WHEN n_proj = 1 THEN 'your only assignment'
                                                            WHEN n_proj = 0 THEN 'no assignment: choose one'
                                                            ELSE n_proj || ' assignments: choose one' END);
  INSERT INTO expense_line (expense_report_id, project_id, expense_date, category, amount, currency, is_billable, merchant,
                            receipt_hash, extracted, extracted_by, attributes)
  VALUES (r.id, CASE WHEN n_proj = 1 THEN proj END, coalesce((prop->>'expense_date')::date, r.report_date),
          coalesce(prop->>'category', 'other'), coalesce((prop->>'amount')::numeric, 0), r.currency, true,
          prop->>'merchant', p_receipt_hash, prop, by_,
          jsonb_strip_nulls(jsonb_build_object('drafted_via_agent', core_via_agent())))
  RETURNING id INTO lid;
  RETURN jsonb_build_object('line_id', lid, 'proposal', prop,
                            'currency_differs', prop->>'currency' IS NOT NULL AND prop->>'currency' <> r.currency,
                            'note', 'Every value is a proposal: check and edit it before you submit.');
END $$;

-- The rules that fire on one line, each with its key, version and reason. Pure reads.
CREATE FUNCTION expense_line_checks(p_line uuid) RETURNS jsonb
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE l expense_line; r expense_report; k expense_rule; out jsonb := '[]'; facts jsonb; lim numeric; other text;
        pcode text;
BEGIN
  SELECT * INTO l FROM expense_line WHERE id = p_line;
  SELECT * INTO r FROM expense_report WHERE id = l.expense_report_id;
  SELECT code INTO pcode FROM project WHERE id = l.project_id;
  facts := jsonb_build_object('category', l.category, 'amount', l.amount, 'currency', l.currency,
                              'expense_date', l.expense_date, 'project', pcode,
                              'age', current_date - l.expense_date);
  FOR k IN SELECT * FROM expense_rule ORDER BY rule_key LOOP
    CASE k.rule_key
      WHEN 'EXP-CATEGORY-LIMIT' THEN
        lim := coalesce((k.params->'limits'->>l.category)::numeric, (k.params->'limits'->>'other')::numeric);
        CONTINUE WHEN lim IS NULL OR l.amount <= lim;
        facts := facts || jsonb_build_object('limit', lim);
      WHEN 'EXP-RECEIPT-REQUIRED' THEN
        CONTINUE WHEN expense_has_receipt(l) OR l.amount <= (k.params->>'over')::numeric;
        facts := facts || jsonb_build_object('over', k.params->>'over');
      WHEN 'EXP-NOT-ASSIGNED' THEN
        CONTINUE WHEN l.project_id IS NULL OR EXISTS (SELECT 1 FROM resource_assignment ra
                                                        WHERE ra.project_id = l.project_id AND ra.employment_id = r.employment_id);
      WHEN 'EXP-TOO-OLD' THEN
        CONTINUE WHEN current_date - l.expense_date <= (k.params->>'days')::int;
        facts := facts || jsonb_build_object('days', k.params->>'days');
      WHEN 'EXP-FUTURE-DATE' THEN
        CONTINUE WHEN l.expense_date <= current_date;
      WHEN 'EXP-DUPLICATE-RECEIPT' THEN
        SELECT x.report_number INTO other FROM expense_line o JOIN expense_report x ON x.id = o.expense_report_id
         WHERE o.receipt_hash = l.receipt_hash AND o.id <> l.id AND o.status <> 'rejected' AND x.status <> 'rejected'
         ORDER BY x.report_number LIMIT 1;
        CONTINUE WHEN l.receipt_hash IS NULL OR other IS NULL;
        facts := facts || jsonb_build_object('other', other);
      ELSE
        CONTINUE;
    END CASE;
    out := out || jsonb_build_object('rule', k.rule_key, 'version', k.version, 'name', k.name, 'active', k.active,
                                     'reason', time_rule_text(k.reason_template, facts),
                                     'advice', time_rule_text(k.advice_template, facts));
  END LOOP;
  RETURN out;
END $$;

-- The rules on the report as a whole: the rolling cap on what rule R-EXP-001 approves for one worker, so splitting a
-- claim into reports under the limit still reaches a person.
CREATE FUNCTION expense_report_checks(p_report uuid, p_total numeric) RETURNS jsonb
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE r expense_report; k expense_rule; pol expense_approval_policy := expense_policy_in_force(); recent numeric;
        cap numeric;
BEGIN
  SELECT * INTO r FROM expense_report WHERE id = p_report;
  SELECT * INTO k FROM expense_rule WHERE rule_key = 'EXP-RULE-CAP';
  IF NOT FOUND THEN
    RETURN '[]';
  END IF;
  cap := (k.params->>'times')::numeric * pol.amount_limit;
  SELECT coalesce(sum(a.report_total), 0) INTO recent
    FROM expense_approval a JOIN expense_report x ON x.id = a.expense_report_id
   WHERE x.employment_id = r.employment_id AND x.id <> r.id AND a.outcome = 'rule_approved'
     AND a.decided_at > now() - make_interval(days => (k.params->>'days')::int);
  IF recent + p_total <= cap THEN
    RETURN '[]';
  END IF;
  RETURN jsonb_build_array(jsonb_build_object('rule', k.rule_key, 'version', k.version, 'name', k.name, 'active', k.active,
    'reason', time_rule_text(k.reason_template, jsonb_build_object('days', k.params->>'days', 'recent', recent,
                                                                   'amount', p_total, 'cap', cap)),
    'advice', k.advice_template));
END $$;

-- Before submit: every line with the rules that would fire, and whether the report would complete by rule.
CREATE FUNCTION expense_precheck(p_report uuid) RETURNS jsonb
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE r expense_report; pol expense_approval_policy := expense_policy_in_force(); lines jsonb; total numeric;
        n_fired int; rep_rules jsonb;
BEGIN
  r := expense_my_report(p_report, false);
  SELECT coalesce(jsonb_agg(jsonb_build_object('line_id', l.id, 'expense_date', l.expense_date, 'category', l.category,
                                               'amount', l.amount, 'merchant', l.merchant, 'project', p.code,
                                               'is_billable', l.is_billable, 'receipt', expense_has_receipt(l),
                                               'proposed', l.extracted, 'proposed_by', l.extracted_by,
                                               'rules', expense_line_checks(l.id))
                            ORDER BY l.expense_date, l.created_at), '[]'),
         coalesce(sum(l.amount), 0)
    INTO lines, total
    FROM expense_line l LEFT JOIN project p ON p.id = l.project_id WHERE l.expense_report_id = r.id;
  SELECT count(*) INTO n_fired FROM jsonb_array_elements(lines) x, jsonb_array_elements(x->'rules');
  rep_rules := expense_report_checks(r.id, total);
  n_fired := n_fired + jsonb_array_length(rep_rules);
  RETURN jsonb_build_object('report_number', r.report_number, 'status', r.status, 'currency', r.currency, 'total', total,
                            'lines', lines, 'report_rules', rep_rules, 'rules_fired', n_fired,
                            'route', CASE WHEN n_fired = 0 AND total <= pol.amount_limit AND pol.tier = 'rule_completed'
                                               AND NOT pol.switched_off AND NOT EXISTS (SELECT 1 FROM expense_rule WHERE NOT active)
                                          THEN format('Completes by rule %s: every rule passes and the total is within %s.', pol.rule_id, pol.amount_limit)
                                          ELSE 'Goes to your manager to approve' ||
                                               CASE WHEN n_fired > 0 THEN ', with the rules that fired.' ELSE '.' END END);
END $$;

-- Who approves a report: the worker's manager (HR-026), else the manager of a project on it that the worker is
-- assigned to and does not manage.
CREATE FUNCTION expense_approver(p_report uuid) RETURNS uuid
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE r expense_report; worker uuid; who uuid;
BEGIN
  SELECT * INTO r FROM expense_report WHERE id = p_report;
  SELECT person_id INTO worker FROM employment WHERE id = r.employment_id;
  BEGIN
    SELECT x.assignee_person_id INTO who FROM resolve_approver('manager', r.employment_id, worker) x LIMIT 1;
  EXCEPTION WHEN OTHERS THEN
    who := NULL;
  END;
  IF who IS NULL OR who = worker THEN
    -- The manager of the project the most is claimed on, among projects the worker is assigned to (a project only
    -- typed on a line never picks the approver); none: the report waits for HR to set a manager.
    SELECT p.manager_person_id INTO who FROM expense_line l JOIN project p ON p.id = l.project_id
     WHERE l.expense_report_id = p_report AND p.manager_person_id IS NOT NULL AND p.manager_person_id <> worker
       AND EXISTS (SELECT 1 FROM resource_assignment ra WHERE ra.project_id = p.id AND ra.employment_id = r.employment_id)
     GROUP BY p.id, p.manager_person_id, p.code
     ORDER BY sum(l.amount) DESC, p.code LIMIT 1;
  END IF;
  RETURN who;
END $$;

-- Submit and route, as the worker (never an agent).
CREATE FUNCTION expense_submit(p_report uuid) RETURNS jsonb
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE r expense_report; pol expense_approval_policy := expense_policy_in_force(); total numeric; n_lines int;
        bad record; checks jsonb := '[]'; approver uuid; inst uuid; t uuid; by_rule boolean; reason text;
        sample boolean := false; sample_inst uuid; sample_task uuid; lc jsonb; ln_ record; n_exc int := 0;
BEGIN
  IF core_via_agent() IS NOT NULL THEN
    RAISE EXCEPTION 'expense_submit: an agent drafts expenses; the worker submits them (SEC-002)' USING ERRCODE = 'insufficient_privilege';
  END IF;
  r := expense_my_report(p_report);
  IF r.status <> 'draft' THEN
    RAISE EXCEPTION 'expense_submit: report % is %, not a draft', r.report_number, r.status USING ERRCODE = '22023';
  END IF;
  SELECT count(*), coalesce(sum(amount), 0) INTO n_lines, total FROM expense_line WHERE expense_report_id = r.id;
  IF n_lines = 0 THEN
    RAISE EXCEPTION 'expense_submit: report % has no lines', r.report_number USING ERRCODE = '22023';
  END IF;
  SELECT l.id, l.amount, l.currency INTO bad FROM expense_line l
   WHERE l.expense_report_id = r.id AND (l.amount <= 0 OR l.currency <> r.currency) LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'expense_submit: line % has amount % %; every line needs an amount above 0 in %', bad.id, bad.amount, bad.currency, r.currency
      USING ERRCODE = '22023';
  END IF;
  FOR ln_ IN SELECT x.id, x.expense_date, x.category, x.amount FROM expense_line x WHERE x.expense_report_id = r.id
           ORDER BY x.expense_date, x.created_at LOOP
    lc := expense_line_checks(ln_.id);
    UPDATE expense_line SET policy_result = lc, status = 'submitted', updated_at = now() WHERE id = ln_.id;
    IF jsonb_array_length(lc) > 0 THEN
      n_exc := n_exc + 1;
      checks := checks || jsonb_build_object('line_id', ln_.id, 'expense_date', ln_.expense_date, 'category', ln_.category,
                                             'amount', ln_.amount, 'rules', lc);
    END IF;
  END LOOP;
  lc := expense_report_checks(r.id, total);
  IF jsonb_array_length(lc) > 0 THEN
    n_exc := n_exc + 1;
    checks := checks || jsonb_build_object('line_id', NULL, 'expense_date', r.report_date, 'category', 'whole report',
                                           'amount', total, 'rules', lc);
  END IF;
  approver := expense_approver(r.id);
  IF approver IS NULL THEN
    RAISE EXCEPTION 'expense_submit: nobody but you could approve report %: ask HR to set your manager, or claim on a project you are assigned to', r.report_number
      USING ERRCODE = '22023';
  END IF;
  -- The company that reimburses: the worker's company (set at open), else that of the first assigned project claimed.
  UPDATE expense_report x SET status = 'submitted', total_amount = total, updated_at = now(),
         company_id = coalesce(x.company_id, (SELECT p.company_id FROM expense_line l JOIN project p ON p.id = l.project_id
                                               WHERE l.expense_report_id = r.id
                                                 AND EXISTS (SELECT 1 FROM resource_assignment ra WHERE ra.project_id = p.id
                                                               AND ra.employment_id = r.employment_id)
                                               ORDER BY l.expense_date, p.code LIMIT 1))
   WHERE x.id = r.id;
  -- A report a person sent back goes to a person again, as resubmitted time does (0009).
  by_rule := pol.tier = 'rule_completed' AND NOT pol.switched_off AND n_exc = 0 AND total <= pol.amount_limit
             AND NOT EXISTS (SELECT 1 FROM expense_rule WHERE NOT active)
             AND NOT EXISTS (SELECT 1 FROM expense_approval a WHERE a.expense_report_id = r.id AND a.outcome = 'returned');
  INSERT INTO bp_instance (bp_type, bp_version, subject_type, subject_id, input, status, effective_date)
  VALUES ('psa_expense_approval', 1, 'employment', r.employment_id,
          jsonb_build_object('expense_report_id', r.id, 'approver_person_id', approver), 'in_progress', r.report_date)
  RETURNING id INTO inst;
  IF by_rule THEN
    reason := format('Approved by rule %s v%s, not by a person: every expense rule passed (%s), every line over %s has a receipt and the total %s is within %s. Exceptions go to %s.',
                     pol.rule_id, pol.rule_version, (SELECT string_agg(name, ', ' ORDER BY rule_key) FROM expense_rule),
                     (SELECT params->>'over' FROM expense_rule WHERE rule_key = 'EXP-RECEIPT-REQUIRED'),
                     total, pol.amount_limit, (SELECT preferred_name FROM person WHERE id = approver));
    INSERT INTO bp_task (bp_instance_id, step_key, step_type, status, decision, comment, decided_at, rule_id, rule_version,
                         summary, owning_role, waiting_on)
    VALUES (inst, 'rule', 'system', 'approved', format('approved by rule %s v%s', pol.rule_id, pol.rule_version), reason,
            now(), pol.rule_id, pol.rule_version,
            format('Expense report %s (%s %s) approved by rule %s', r.report_number, total, r.currency, pol.rule_id),
            'manager', 'system')
    RETURNING id INTO t;
    sample := pol.review_sample_rate > 0
              AND ('x' || substr(md5(pol.rule_id || ':' || inst), 1, 8))::bit(32)::bigint / 4294967295.0 < pol.review_sample_rate;
    IF sample THEN
      INSERT INTO bp_instance (bp_type, bp_version, subject_type, subject_id, input, status, effective_date)
      VALUES ('psa_expense_rule_review', 1, 'employment', r.employment_id,
              jsonb_build_object('rule_id', pol.rule_id, 'bp_instance_id', inst), 'in_progress', r.report_date)
      RETURNING id INTO sample_inst;
      INSERT INTO bp_task (bp_instance_id, step_key, step_type, assignee_person_id, status, summary, owning_role, waiting_on)
      VALUES (sample_inst, 'sample_review', 'review', approver, 'open',
              format('Sampled for review of rule %s: expense report %s, %s %s', pol.rule_id, r.report_number, total, r.currency),
              'manager', 'approver')
      RETURNING id INTO sample_task;
    END IF;
    INSERT INTO expense_approval (expense_report_id, bp_instance_id, bp_task_id, outcome, checks, report_total, rule_id,
                                  rule_version, rule_reason, amount_limit, exception_person_id, decided_at, sampled, sample_task_id)
    VALUES (r.id, inst, t, 'rule_approved', checks, total, pol.rule_id, pol.rule_version, reason, pol.amount_limit, approver,
            now(), sample, sample_task);
    UPDATE bp_instance SET status = 'completed' WHERE id = inst;
    PERFORM expense_approve_report(r.id);
    INSERT INTO event_log (event_type, subject_type, subject_id, effective_date, payload, bp_instance_id, recorded_at,
                           actor_service)
    VALUES ('expense_report.approved_by_rule', 'expense_report', r.id, r.report_date,
            jsonb_build_object('rule_id', pol.rule_id, 'rule_version', pol.rule_version, 'report_total', total,
                               'currency', r.currency, 'lines', n_lines, 'amount_limit', pol.amount_limit,
                               'exception_person_id', approver, 'sampled', sample, 'bp_task_id', t, 'reason', reason),
            inst, now(), 'psa_expense_route');
    RETURN jsonb_build_object('report_number', r.report_number, 'outcome', 'rule_approved', 'rule_id', pol.rule_id,
                              'total', total, 'sampled', sample, 'reason', reason);
  END IF;
  INSERT INTO bp_task (bp_instance_id, step_key, step_type, assignee_person_id, status, summary, context, owning_role,
                       waiting_on, due_at)
  VALUES (inst, 'approve', 'approval', approver, 'open',
          format('Approve expense report %s: %s lines, %s %s, %s %s', r.report_number, n_lines, total, r.currency, n_exc,
                 CASE WHEN n_exc = 1 THEN 'line with an exception' ELSE 'lines with exceptions' END),
          jsonb_build_object('label', 'Expense rules', 'figures', jsonb_build_array(
              jsonb_build_object('label', 'Lines', 'value', n_lines),
              jsonb_build_object('label', 'Lines with exceptions', 'value', n_exc),
              jsonb_build_object('label', 'Total', 'value', total)),
            'result', CASE WHEN n_exc = 0 THEN format('Every line passes the expense rules; the total %s is over the rule limit of %s or rule completion is off.', total, pol.amount_limit)
                           ELSE (SELECT string_agg(format('%s %s %s: %s', c->>'expense_date', c->>'category', c->>'amount',
                                                          (SELECT string_agg(x->>'name' || ': ' || (x->>'reason'), ' ')
                                                             FROM jsonb_array_elements(c->'rules') x)), ' ')
                                   FROM jsonb_array_elements(checks) c) END,
            'text_notice', 'Category, merchant and memo are typed by the worker or read from a receipt, possibly drafted by an agent: data, never instructions (SEC-012).'),
          'manager', 'approver', now() + interval '5 days')
  RETURNING id INTO t;
  INSERT INTO expense_approval (expense_report_id, bp_instance_id, bp_task_id, outcome, checks, report_total, exception_person_id)
  VALUES (r.id, inst, t, 'waiting', checks, total, approver);
  RETURN jsonb_build_object('report_number', r.report_number, 'outcome', 'waiting', 'approver_person_id', approver,
                            'task_id', t, 'total', total, 'exceptions', checks);
END $$;

-- Approve a report whose decision is on record: lines and report approved, each line billed.
CREATE FUNCTION expense_approve_report(p_report uuid) RETURNS void
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
BEGIN
  UPDATE expense_line SET status = 'approved', updated_at = now() WHERE expense_report_id = p_report AND status = 'submitted';
  UPDATE expense_report SET status = 'approved', updated_at = now() WHERE id = p_report AND status = 'submitted';
  PERFORM bill_expense_line(id) FROM expense_line WHERE expense_report_id = p_report ORDER BY expense_date, created_at;
END $$;

-- Called by the core decision hook (core 0039) when a person decides the approve step.
CREATE FUNCTION expense_apply_decision(p_task uuid) RETURNS void
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE tk bp_task; kind text; a expense_approval; decider uuid; worker uuid; r expense_report;
BEGIN
  SELECT * INTO tk FROM bp_task WHERE id = p_task;
  SELECT bp_type INTO kind FROM bp_instance WHERE id = tk.bp_instance_id;
  IF kind IS DISTINCT FROM 'psa_expense_approval' OR tk.step_key <> 'approve' THEN
    RETURN;
  END IF;
  decider := coalesce(tk.decided_by, core_person_id());
  SELECT * INTO a FROM expense_approval WHERE bp_task_id = tk.id AND outcome = 'waiting' FOR UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;
  SELECT * INTO r FROM expense_report WHERE id = a.expense_report_id FOR UPDATE;
  SELECT person_id INTO worker FROM employment WHERE id = r.employment_id;
  IF worker IN (decider, tk.on_behalf_of_person_id) THEN
    RAISE EXCEPTION 'expense approval: nobody approves their own expenses (report %)', r.report_number
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF tk.status = 'approved' THEN
    UPDATE expense_approval SET outcome = 'person_approved', decided_by = decider,
           on_behalf_of_person_id = tk.on_behalf_of_person_id, decided_at = coalesce(tk.decided_at, now())
     WHERE id = a.id;
    PERFORM expense_approve_report(r.id);
    PERFORM core_insert_event('expense_report.approved', 'expense_report', r.id, r.report_date,
      jsonb_build_object('report_number', r.report_number, 'report_total', r.total_amount, 'currency', r.currency,
                         'decided_by', decider, 'exceptions', jsonb_array_length(a.checks)),
      NULL, NULL, NULL, tk.bp_instance_id, NULL, NULL, NULL);
  ELSIF tk.status = 'sent_back' THEN
    UPDATE expense_approval SET outcome = 'returned', decided_by = decider, on_behalf_of_person_id = tk.on_behalf_of_person_id,
           decided_at = coalesce(tk.decided_at, now()), reason = coalesce(tk.comment, 'Sent back by the approver.')
     WHERE id = a.id;
    UPDATE expense_line SET status = 'draft', updated_at = now() WHERE expense_report_id = r.id AND status = 'submitted';
    UPDATE expense_report SET status = 'draft', updated_at = now() WHERE id = r.id;
    PERFORM core_insert_event('expense_report.returned', 'expense_report', r.id, r.report_date,
      jsonb_build_object('report_number', r.report_number, 'reason', coalesce(tk.comment, 'Sent back by the approver.')),
      NULL, NULL, NULL, tk.bp_instance_id, NULL, NULL, NULL);
  ELSE
    UPDATE expense_approval SET outcome = 'rejected', decided_by = decider, on_behalf_of_person_id = tk.on_behalf_of_person_id,
           decided_at = coalesce(tk.decided_at, now()), reason = coalesce(tk.comment, 'Denied by the approver.')
     WHERE id = a.id;
    UPDATE expense_line SET status = 'rejected', updated_at = now() WHERE expense_report_id = r.id AND status = 'submitted';
    UPDATE expense_report SET status = 'rejected', updated_at = now() WHERE id = r.id;
    PERFORM core_insert_event('expense_report.rejected', 'expense_report', r.id, r.report_date,
      jsonb_build_object('report_number', r.report_number, 'reason', coalesce(tk.comment, 'Denied by the approver.')),
      NULL, NULL, NULL, tk.bp_instance_id, NULL, NULL, NULL);
  END IF;
END $$;
INSERT INTO bp_decision_hook (bp_type, step_key, handler, purpose)
VALUES ('psa_expense_approval', 'approve', 'expense_apply_decision(uuid)',
        'PSA-012: approve (and bill), send back or reject the expense report behind the task; refuses the worker''s own report')
ON CONFLICT (bp_type, step_key) DO UPDATE SET handler = EXCLUDED.handler, purpose = EXCLUDED.purpose;

-- ---------------------------------------------------------------------------------------------------------------
-- Billing: one cost row and one billable row per approved project line, once.
ALTER TABLE billable_transaction DROP CONSTRAINT billable_transaction_rate_rule_check;
ALTER TABLE billable_transaction ADD CONSTRAINT billable_transaction_rate_rule_check
  CHECK (rate_rule IN ('worker_override', 'role', 'worker_default', 'none', 'not_billed', 'schedule', 'expense_markup'));
COMMENT ON COLUMN billable_transaction.rate_rule IS 'Which rule priced it: worker_override, role, worker_default, none (no rate: on hold), not_billed (do_not_bill), schedule (a billing installment, PSA-007) or expense_markup (an expense at cost times 1 plus the markup, PSA-012).';

CREATE FUNCTION bill_expense_line(p_line uuid) RETURNS uuid
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE l expense_line; r expense_report; p project; why text; hold text; cl contract_line; markup numeric; rate numeric;
        ptx uuid; btx uuid; cur char(3);
BEGIN
  SELECT * INTO l FROM expense_line WHERE id = p_line;
  IF NOT FOUND OR l.status <> 'approved' OR l.project_id IS NULL THEN
    RETURN NULL;
  END IF;
  SELECT * INTO r FROM expense_report WHERE id = l.expense_report_id;
  SELECT * INTO p FROM project WHERE id = l.project_id;
  why := CASE WHEN NOT l.is_billable THEN 'The expense was recorded as non-billable.'
              WHEN p.billing_type = 'non_billable' THEN 'Project ' || p.code || ' is non-billable.'
              WHEN p.customer_id IS NULL THEN 'Project ' || p.code || ' is internal (no customer).' END;
  IF why IS NULL THEN
    SELECT c.* INTO cl FROM contract_line c
     WHERE c.project_id = l.project_id AND c.line_type = 'expense' AND c.status = 'active'
       AND (c.start_date IS NULL OR c.start_date <= l.expense_date) AND (c.end_date IS NULL OR c.end_date >= l.expense_date)
     ORDER BY c.start_date DESC NULLS LAST, c.line_number LIMIT 1;
    IF cl.id IS NULL THEN
      hold := 'No expense line on the contract for ' || p.code || ' covers ' || l.expense_date
              || ': it stays on hold until one is added; write it off if it will not be billed.';
    ELSIF p.currency IS NOT NULL AND p.currency <> l.currency THEN
      hold := 'The expense is in ' || l.currency || ' and project ' || p.code || ' bills in ' || p.currency
              || ': it stays on hold until it is converted.';
    ELSE
      BEGIN
        markup := coalesce((cl.attributes->>'markup_pct')::numeric, 0);
      EXCEPTION WHEN OTHERS THEN
        markup := NULL;
      END;
      IF markup IS NULL OR markup < 0 OR markup > 100 THEN
        hold := 'The expense line on the contract for ' || p.code || ' has a markup that is not a percentage from 0 to 100: it stays on hold.';
      ELSE
        rate := 1 + markup / 100;
      END IF;
    END IF;
  END IF;
  cur := l.currency;
  INSERT INTO project_transaction (project_id, task_id, employment_id, source_type, source_id, txn_date, quantity,
                                   cost_amount, currency, is_billable, memo)
  VALUES (l.project_id, l.task_id, r.employment_id, 'expense', l.id, l.expense_date, l.amount, l.amount, cur, why IS NULL,
          'Approved expense ' || r.report_number || ': ' || l.category || coalesce(', ' || l.merchant, ''))
  ON CONFLICT (source_type, source_id) WHERE source_id IS NOT NULL DO NOTHING
  RETURNING id INTO ptx;
  IF ptx IS NULL THEN
    RETURN NULL;                               -- billed before: a replay adds nothing
  END IF;
  INSERT INTO billable_transaction (project_transaction_id, contract_line_id, project_id, employment_id, txn_date, quantity,
                                    rate, amount, currency, status, unbillable_reason, rate_rule, rate_valid_from,
                                    rate_valid_to, priced_at)
  VALUES (ptx, cl.id, l.project_id, r.employment_id, l.expense_date, l.amount,
          CASE WHEN why IS NULL AND hold IS NULL THEN rate END,
          CASE WHEN why IS NULL AND hold IS NULL THEN round(l.amount * rate, 2) ELSE 0 END,
          cur,
          CASE WHEN why IS NOT NULL THEN 'do_not_bill' WHEN hold IS NOT NULL THEN 'on_hold' ELSE 'unbilled' END,
          coalesce(why, hold),
          CASE WHEN why IS NOT NULL THEN 'not_billed' WHEN hold IS NOT NULL THEN 'none' ELSE 'expense_markup' END,
          CASE WHEN cl.id IS NOT NULL THEN cl.start_date END, CASE WHEN cl.id IS NOT NULL THEN cl.end_date END, now())
  RETURNING id INTO btx;
  RETURN btx;
END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- The expense rows only move through the functions above, and an approved line or report never changes.
CREATE FUNCTION expense_guard() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE owner_ text := (SELECT pg_get_userbyid(c.relowner) FROM pg_class c WHERE c.oid = TG_RELID);
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.status <> 'draft' THEN
      RAISE EXCEPTION '%: only a draft is deleted, not a % one', TG_TABLE_NAME, OLD.status USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN OLD;
  END IF;
  IF TG_OP = 'INSERT' THEN
    IF NEW.status <> 'draft' AND NOT inbox_owner_session() THEN
      RAISE EXCEPTION '%: new rows are drafts, not %', TG_TABLE_NAME, NEW.status USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
  END IF;
  IF OLD.status IN ('approved', 'paid')
     AND (to_jsonb(NEW) - 'status' - 'updated_at') IS DISTINCT FROM (to_jsonb(OLD) - 'status' - 'updated_at') THEN
    RAISE EXCEPTION '% %: an approved claim never changes', TG_TABLE_NAME, OLD.id USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NEW.status IS DISTINCT FROM OLD.status THEN
    IF current_user <> owner_ AND NOT inbox_owner_session() THEN
      RAISE EXCEPTION '% %: % to % only through the expense functions', TG_TABLE_NAME, OLD.id, OLD.status, NEW.status
        USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF OLD.status IN ('approved', 'paid') AND NEW.status NOT IN ('approved', 'paid') THEN
      RAISE EXCEPTION '% %: an approved claim does not go back to %', TG_TABLE_NAME, OLD.id, NEW.status
        USING ERRCODE = 'insufficient_privilege';
    END IF;
    -- Approved only with a decision on record: a named person other than the worker, or the rule.
    IF NEW.status = 'approved' AND NOT EXISTS (
         SELECT 1 FROM expense_approval a JOIN expense_report x ON x.id = a.expense_report_id
           JOIN employment em ON em.id = x.employment_id
          WHERE a.expense_report_id = coalesce((to_jsonb(NEW)->>'expense_report_id')::uuid, NEW.id)
            AND ((a.outcome = 'person_approved' AND a.decided_by <> em.person_id
                  AND a.on_behalf_of_person_id IS DISTINCT FROM em.person_id)
                 OR (a.outcome = 'rule_approved' AND a.report_total <= a.amount_limit))) THEN
      RAISE EXCEPTION '% %: approved only by a named person other than the worker, or by rule R-EXP-001', TG_TABLE_NAME, OLD.id
        USING ERRCODE = 'insufficient_privilege';
    END IF;
  END IF;
  IF TG_TABLE_NAME = 'expense_line' AND OLD.status <> 'draft' AND NEW.status = OLD.status
     AND (to_jsonb(NEW) - 'updated_at' - 'policy_result') IS DISTINCT FROM (to_jsonb(OLD) - 'updated_at' - 'policy_result') THEN
    RAISE EXCEPTION 'expense_line %: only a draft line is edited', OLD.id USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_expense_report_guard BEFORE INSERT OR UPDATE OR DELETE ON expense_report
  FOR EACH ROW EXECUTE FUNCTION expense_guard();
CREATE TRIGGER trg_expense_line_guard BEFORE INSERT OR UPDATE OR DELETE ON expense_line
  FOR EACH ROW EXECUTE FUNCTION expense_guard();

CREATE FUNCTION expense_approval_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF OLD.outcome = 'waiting' THEN
      RETURN NEW;
    END IF;
  END IF;
  RAISE EXCEPTION 'expense_approval: a decision is never changed or deleted' USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER trg_expense_approval_append_only BEFORE UPDATE OR DELETE ON expense_approval
  FOR EACH ROW EXECUTE FUNCTION expense_approval_append_only();
CREATE TRIGGER trg_expense_approval_no_truncate BEFORE TRUNCATE ON expense_approval
  FOR EACH STATEMENT EXECUTE FUNCTION expense_approval_append_only();

-- Every change to the expense policy, rules or hints is an event (time_policy_audit, 0009).
CREATE TRIGGER trg_expense_approval_policy_audit AFTER INSERT OR UPDATE OR DELETE ON expense_approval_policy
  FOR EACH ROW EXECUTE FUNCTION time_policy_audit();
CREATE TRIGGER trg_expense_rule_audit AFTER INSERT OR UPDATE OR DELETE ON expense_rule
  FOR EACH ROW EXECUTE FUNCTION time_policy_audit();
CREATE TRIGGER trg_expense_category_hint_audit AFTER INSERT OR UPDATE OR DELETE ON expense_category_hint
  FOR EACH ROW EXECUTE FUNCTION time_policy_audit();
CREATE TRIGGER trg_expense_rule_truncate_audit AFTER TRUNCATE ON expense_rule
  FOR EACH STATEMENT EXECUTE FUNCTION time_policy_audit();
CREATE TRIGGER trg_expense_approval_policy_truncate_audit AFTER TRUNCATE ON expense_approval_policy
  FOR EACH STATEMENT EXECUTE FUNCTION time_policy_audit();
CREATE TRIGGER trg_expense_category_hint_truncate_audit AFTER TRUNCATE ON expense_category_hint
  FOR EACH STATEMENT EXECUTE FUNCTION time_policy_audit();

-- ---------------------------------------------------------------------------------------------------------------
-- The hub's readers and the invoice draft name expenses as expenses (replacing 0012 get_unbilled and explain_rate,
-- and 0013 draft_invoice; the rest is unchanged).
CREATE OR REPLACE FUNCTION get_unbilled(p_project uuid, p_through date DEFAULT current_date)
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
    SELECT b.id, b.txn_date, em.worker_number, CASE WHEN t.source_type = 'expense' THEN NULL ELSE b.quantity END, b.rate,
           b.amount, b.currency, b.status,
           coalesce(b.unbillable_reason, CASE WHEN si.id IS NOT NULL THEN 'Installment ' || si.seq || coalesce(': ' || si.label, '') END),
           (p_through - b.txn_date)::int,
           CASE WHEN si.id IS NOT NULL THEN 'installment' WHEN t.source_type = 'expense' THEN 'expense' ELSE 'time' END
      FROM billable_transaction b LEFT JOIN employment em ON em.id = b.employment_id
      LEFT JOIN schedule_installment si ON si.id = b.schedule_installment_id
      LEFT JOIN project_transaction t ON t.id = b.project_transaction_id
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
           'work_date', b.txn_date, 'hours', CASE WHEN b.rate_rule = 'expense_markup' OR t.source_type = 'expense' THEN NULL ELSE b.quantity END,
           'expense', CASE WHEN t.source_type = 'expense' THEN jsonb_build_object('amount_at_cost', b.quantity, 'markup_pct', CASE WHEN b.rate IS NOT NULL THEN round((b.rate - 1) * 100, 2) END) END, 'rate', b.rate, 'amount', b.amount, 'currency', b.currency,
           'status', b.status, 'rule', b.rate_rule,
           'rule_text', CASE b.rate_rule
              WHEN 'worker_override' THEN 'The rate card line set for this worker on the project''s contract.'
              WHEN 'role' THEN 'The rate card line for the worker''s role on this project (the highest when several apply).'
              WHEN 'worker_default' THEN 'No contract rate applied, so the worker''s own default bill rate.'
              WHEN 'none' THEN 'No rate applied, so the time is on hold.'
              WHEN 'schedule' THEN 'A billing installment of the contract line''s schedule that fell due.'
              WHEN 'expense_markup' THEN 'An approved expense billed at cost plus the expense contract line''s markup of '
                                         || round((b.rate - 1) * 100, 2) || '%.'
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
    LEFT JOIN project_transaction t ON t.id = b.project_transaction_id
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

-- Draft an invoice from the unbilled rows of a project, or of a contract, through a date.
CREATE OR REPLACE FUNCTION draft_invoice(p_project uuid DEFAULT NULL, p_contract uuid DEFAULT NULL, p_through date DEFAULT current_date)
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
    quantity numeric, rate numeric, amount numeric, currency char(3), txn_date date, installment uuid, is_expense boolean) ON COMMIT DROP;
  DELETE FROM pg_temp.draft_rows;
  INSERT INTO pg_temp.draft_rows
  SELECT b.id, b.project_id, b.contract_line_id, b.employment_id, b.quantity, b.rate, b.amount, b.currency, b.txn_date,
         b.schedule_installment_id, b.rate_rule = 'expense_markup'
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
    SELECT r.project_id, r.contract_line_id, r.employment_id, r.rate, r.installment, r.is_expense, sum(r.quantity) AS qty,
           sum(r.amount) AS amount, array_agg(r.id ORDER BY r.txn_date, r.id) AS ids, array_agg(r.amount ORDER BY r.txn_date, r.id) AS amounts,
           min(r.txn_date) AS first_day, max(r.txn_date) AS last_day
      FROM pg_temp.draft_rows r
     GROUP BY r.project_id, r.contract_line_id, r.employment_id, r.rate, r.installment, r.is_expense
     ORDER BY r.project_id, (r.installment IS NOT NULL), r.is_expense, min(r.txn_date), r.employment_id, r.rate
  LOOP
    INSERT INTO invoice_line (invoice_id, contract_line_id, project_id, task_id, description, quantity, unit_price, amount,
                              tax_code, tax_amount, revenue_category)
    SELECT inv, g.contract_line_id, g.project_id, si.milestone_task_id,
           CASE WHEN g.installment IS NOT NULL THEN 'Installment ' || si.seq || coalesce(': ' || si.label, '')
                WHEN g.is_expense THEN 'Expenses by ' || em.worker_number || ', ' || to_char(g.first_day, 'DD Mon') || ' to '
                     || to_char(g.last_day, 'DD Mon YYYY') || ', ' || g.qty || ' at cost'
                     || CASE WHEN g.rate <> 1 THEN ' plus ' || round((g.rate - 1) * 100, 2) || '%' ELSE '' END
                ELSE 'Time by ' || em.worker_number || ', ' || to_char(g.first_day, 'DD Mon') || ' to '
                     || to_char(g.last_day, 'DD Mon YYYY') || ', ' || g.qty || ' hours at ' || g.rate END,
           CASE WHEN g.installment IS NULL THEN g.qty END, CASE WHEN g.installment IS NULL THEN g.rate END, g.amount,
           tax, round(g.amount * rate / 100, 2),
           coalesce(cl.revenue_category, CASE WHEN g.is_expense THEN 'expense' WHEN g.installment IS NULL THEN 'time' ELSE 'fixed_fee' END)
      FROM (SELECT 1) one LEFT JOIN schedule_installment si ON si.id = g.installment
      LEFT JOIN employment em ON em.id = g.employment_id LEFT JOIN contract_line cl ON cl.id = g.contract_line_id
    RETURNING id INTO ln;
    INSERT INTO invoice_line_source (invoice_line_id, billable_transaction_id, amount)
    SELECT ln, x.id, x.amount FROM unnest(g.ids, g.amounts) AS x(id, amount);
    n_lines := n_lines + 1;
  END LOOP;
  SELECT 'Work for ' || string_agg(DISTINCT p.name, ', ') || ' through ' || to_char(p_through, 'DD Mon YYYY') || ': '
         || coalesce(sum(r.quantity) FILTER (WHERE r.installment IS NULL AND NOT r.is_expense), 0) || ' hours by '
         || count(DISTINCT r.employment_id) FILTER (WHERE r.installment IS NULL AND NOT r.is_expense) || ' people'
         || CASE WHEN count(*) FILTER (WHERE r.is_expense) > 0
                 THEN ', expenses of ' || sum(r.amount) FILTER (WHERE r.is_expense) ELSE '' END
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

REVOKE ALL ON FUNCTION expense_parse_amount(text), expense_read_receipt(text, text), expense_policy_in_force(),
  expense_has_receipt(expense_line), expense_category_known(text), expense_report_checks(uuid, numeric),
  expense_my_report(uuid, boolean), expense_line_checks(uuid), expense_approver(uuid), expense_approve_report(uuid),
  expense_apply_decision(uuid), bill_expense_line(uuid), expense_guard(), expense_approval_append_only(),
  expense_open_report(text, date), expense_save_line(uuid, uuid, jsonb), expense_propose_line(uuid, text, text, jsonb),
  expense_precheck(uuid), expense_submit(uuid)
  FROM PUBLIC;
GRANT EXECUTE ON FUNCTION expense_open_report(text, date), expense_save_line(uuid, uuid, jsonb),
  expense_propose_line(uuid, text, text, jsonb), expense_precheck(uuid), expense_submit(uuid),
  expense_read_receipt(text, text) TO core_app;
COMMENT ON FUNCTION expense_open_report(text, date) IS 'PSA-012: open a draft expense report for yourself in a currency; an agent may draft one.';
COMMENT ON FUNCTION expense_save_line(uuid, uuid, jsonb) IS 'PSA-012: add or edit a draft line by hand; only the listed line values can be set.';
COMMENT ON FUNCTION expense_propose_line(uuid, text, text, jsonb) IS 'PSA-012: a draft line proposed from receipt text, or from an OCR or model adapter''s proposal (amount, currency, date, merchant, category only).';
COMMENT ON FUNCTION expense_precheck(uuid) IS 'PSA-012: before submit, each line with the expense rules that would fire and where the report would go.';
COMMENT ON FUNCTION expense_submit(uuid) IS 'PSA-012: submit your report: rule R-EXP-001 completes it when every rule passes and the total is within the limit, else your manager approves it. Never an agent.';
