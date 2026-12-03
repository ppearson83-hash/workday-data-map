-- PSA-006: every project gets a budget, actuals and margin page on one actuals ledger.
--
--   * The ledger: project_transaction is the one record of what a project consumed (hours and cost); with the PSA-003
--     billable rows it gives revenue, billed and written-off amounts. Nobody updates or deletes a ledger row, whatever
--     their role; a correction is a new row that reverses the old one (reverse_project_transaction).
--   * Budgets come in versions (budget_version). Amending a budget writes a new version from a date; the lines of a
--     version never change, so any earlier baseline is still reportable as of its date (budget_version_as_of).
--   * Owner reports: v_project_financials, v_customer_financials and v_practice_financials, with each metric defined in
--     the COMMENT. They show actual cost, so only the owner and finance reporting read them.
--   * People: get_project_health(project, as_of) for whoever runs the project or bills it. Cost there is at actual
--     cost only when the caller may see every worker's pay (the compensation grant); otherwise it is at standard cost
--     (hours by role times the role band, SEC-030), so a project manager never sees one person's cost rate. It says
--     how the margin moved over the last four weeks, why, and what to do, by fixed rules (no model).

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- The ledger is append-only for every role.
ALTER TABLE project_transaction
  ADD COLUMN reverses_transaction_id uuid REFERENCES project_transaction(id),
  ADD COLUMN reason text,
  ADD COLUMN recorded_by uuid REFERENCES person(id);
COMMENT ON COLUMN project_transaction.reverses_transaction_id IS 'PSA-006: on a correcting row, the row it reverses (quantity and cost negated). Each row is reversed at most once.';
COMMENT ON COLUMN project_transaction.reason IS 'PSA-006: why a correcting row was written.';
COMMENT ON COLUMN project_transaction.recorded_by IS 'PSA-006: the person who wrote a correcting row.';
CREATE UNIQUE INDEX ux_ptxn_reverses ON project_transaction (reverses_transaction_id) WHERE reverses_transaction_id IS NOT NULL;
DROP TRIGGER IF EXISTS trg_project_transaction_updated ON project_transaction;

CREATE FUNCTION project_transaction_append_only() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  RAISE EXCEPTION 'project_transaction is the actuals ledger: % is not allowed for any role; reverse the row with reverse_project_transaction', TG_OP
    USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER trg_project_transaction_append_only BEFORE UPDATE OR DELETE ON project_transaction
  FOR EACH ROW EXECUTE FUNCTION project_transaction_append_only();
CREATE TRIGGER trg_project_transaction_no_truncate BEFORE TRUNCATE ON project_transaction
  FOR EACH STATEMENT EXECUTE FUNCTION project_transaction_append_only();
-- And no session role holds the privileges at all.
REVOKE UPDATE, DELETE, TRUNCATE ON project_transaction FROM core_app, PUBLIC;

-- Reverse a ledger row: a billing admin, as a person, with a reason. The billable row is not touched (write it off).
CREATE FUNCTION reverse_project_transaction(p_id uuid, p_reason text) RETURNS uuid
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); t project_transaction; rid uuid;
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL OR NOT core_has_role('billing_admin') THEN
    RAISE EXCEPTION 'reverse_project_transaction: a billing admin, as a signed-in person' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_reason IS NULL OR length(btrim(p_reason)) < 3 THEN
    RAISE EXCEPTION 'reverse_project_transaction: give a reason' USING ERRCODE = '22023';
  END IF;
  SELECT * INTO t FROM project_transaction WHERE id = p_id;
  IF NOT FOUND OR t.reverses_transaction_id IS NOT NULL THEN
    RAISE EXCEPTION 'reverse_project_transaction: no original ledger row %', p_id USING ERRCODE = '22023';
  END IF;
  INSERT INTO project_transaction (project_id, task_id, employment_id, project_role_id, source_type, source_id, txn_date,
                                   quantity, cost_amount, currency, is_billable, memo, reverses_transaction_id, reason,
                                   recorded_by)
  VALUES (t.project_id, t.task_id, t.employment_id, t.project_role_id, 'adjustment', NULL, current_date, -t.quantity,
          -t.cost_amount, t.currency, t.is_billable, 'Reverses ' || t.source_type || ' row of ' || t.txn_date, t.id, p_reason, me)
  RETURNING id INTO rid;
  PERFORM core_insert_event('project_transaction.reversed', 'project_transaction', rid, current_date,
    jsonb_build_object('project_id', t.project_id, 'reverses', t.id, 'quantity', -t.quantity), NULL, NULL, p_reason,
    NULL, NULL, NULL, NULL);
  RETURN rid;
END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Budget versions.
CREATE TABLE budget_version (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id     uuid NOT NULL REFERENCES project(id),
  version_no     integer NOT NULL CHECK (version_no > 0),
  effective_from date NOT NULL,
  reason         text NOT NULL,
  created_by     uuid REFERENCES person(id),
  created_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (project_id, version_no)
);
COMMENT ON TABLE budget_version IS 'PSA-006: a project budget version. Version 1 is the first baseline; an amendment adds the next version from its date and leaves the earlier ones reportable. Workday: Assign Plan as Baseline Event, Budget Amendment Event, plan_structure.';
COMMENT ON COLUMN budget_version.id IS 'Surrogate key.';
COMMENT ON COLUMN budget_version.project_id IS 'The project.';
COMMENT ON COLUMN budget_version.version_no IS 'Version number, from 1.';
COMMENT ON COLUMN budget_version.effective_from IS 'The date from which this version is the project''s budget.';
COMMENT ON COLUMN budget_version.reason IS 'Why the budget was set or amended. Shown on the project page: do not name people.';
COMMENT ON COLUMN budget_version.created_by IS 'The person who set it (null for the migrated baseline).';
COMMENT ON COLUMN budget_version.created_at IS 'When it was recorded.';
ALTER TABLE budget_version ENABLE ROW LEVEL SECURITY;
ALTER TABLE budget_version FORCE ROW LEVEL SECURITY;
REVOKE ALL ON budget_version FROM core_app;

ALTER TABLE project_budget_line ADD COLUMN budget_version_id uuid REFERENCES budget_version(id);
COMMENT ON COLUMN project_budget_line.budget_version_id IS 'PSA-006: the budget version the line belongs to; lines never change once written.';

-- The migrated baseline: each project's header budget hours become version 1, from the project start.
WITH v AS (
  INSERT INTO budget_version (project_id, version_no, effective_from, reason)
  SELECT p.id, 1, coalesce(p.start_date, current_date), 'Baseline from the project header (PSA-006 migration)'
    FROM project p
   WHERE p.budget_hours IS NOT NULL OR p.budget_cost IS NOT NULL OR p.budget_revenue IS NOT NULL
      OR EXISTS (SELECT 1 FROM project_budget_line b WHERE b.project_id = p.id)
  RETURNING id, project_id, effective_from)
INSERT INTO project_budget_line (project_id, version, measure, labor, period_start, amount, budget_version_id)
SELECT v.project_id, 'baseline', m.measure, true, v.effective_from, m.amount, v.id
  FROM v JOIN project p ON p.id = v.project_id
  CROSS JOIN LATERAL (VALUES ('hours', p.budget_hours), ('cost', p.budget_cost), ('revenue', p.budget_revenue)) AS m(measure, amount)
 WHERE m.amount IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM project_budget_line b WHERE b.project_id = p.id);
UPDATE project_budget_line b SET budget_version_id = v.id
  FROM budget_version v WHERE v.project_id = b.project_id AND v.version_no = 1 AND b.budget_version_id IS NULL;
ALTER TABLE project_budget_line ALTER COLUMN budget_version_id SET NOT NULL;
DROP TRIGGER IF EXISTS trg_project_budget_line_updated ON project_budget_line;
CREATE FUNCTION project_budget_line_fixed() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  RAISE EXCEPTION 'project_budget_line: budget lines never change (%); amend the budget to add a version', TG_OP
    USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER trg_project_budget_line_fixed BEFORE UPDATE OR DELETE ON project_budget_line
  FOR EACH ROW EXECUTE FUNCTION project_budget_line_fixed();
CREATE TRIGGER trg_project_budget_line_no_truncate BEFORE TRUNCATE ON project_budget_line
  FOR EACH STATEMENT EXECUTE FUNCTION project_budget_line_fixed();
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON project_budget_line FROM core_app, PUBLIC;  -- amend_budget is the way in
CREATE TRIGGER trg_budget_version_fixed BEFORE UPDATE OR DELETE ON budget_version
  FOR EACH ROW EXECUTE FUNCTION project_budget_line_fixed();

-- The version in force on a date (the latest that started on or before it).
CREATE FUNCTION budget_version_as_of(p_project uuid, p_as_of date) RETURNS uuid
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT id FROM budget_version WHERE project_id = p_project AND effective_from <= p_as_of
   ORDER BY effective_from DESC, version_no DESC LIMIT 1
$$;

-- Amend a project's budget: a new version from a date with all its lines. The manager or a billing admin, as a person.
CREATE FUNCTION amend_budget(p_project uuid, p_lines jsonb, p_reason text, p_effective date DEFAULT current_date)
  RETURNS uuid
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); vid uuid; n int; l jsonb;
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL OR NOT billable_may(p_project, 'hold') THEN
    RAISE EXCEPTION 'amend_budget: the project''s manager or a billing admin, as a signed-in person' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_reason IS NULL OR length(btrim(p_reason)) < 3 THEN
    RAISE EXCEPTION 'amend_budget: give a reason' USING ERRCODE = '22023';
  END IF;
  IF jsonb_typeof(p_lines) IS DISTINCT FROM 'array' OR jsonb_array_length(p_lines) = 0 OR jsonb_array_length(p_lines) > 500 THEN
    RAISE EXCEPTION 'amend_budget: give 1 to 500 lines' USING ERRCODE = '22023';
  END IF;
  -- A new version starts after the latest one (so no earlier baseline is hidden by a tie), and within a month back
  -- or a year ahead of today (so no far-future version blocks every later amendment).
  IF p_effective IS NULL OR p_effective < current_date - 31 OR p_effective > current_date + 366 THEN
    RAISE EXCEPTION 'amend_budget: a new version starts between 31 days ago and a year from today' USING ERRCODE = '22023';
  END IF;
  -- Only a billing admin who does not manage the project may date a version in the future, so a manager cannot park
  -- a far-off version that blocks every amendment until then.
  IF p_effective > current_date AND (NOT core_has_role('billing_admin')
       OR EXISTS (SELECT 1 FROM project WHERE id = p_project AND manager_person_id = me)) THEN
    RAISE EXCEPTION 'amend_budget: only a billing admin who does not manage the project dates a version in the future' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_effective <= (SELECT max(effective_from) FROM budget_version WHERE project_id = p_project) THEN
    RAISE EXCEPTION 'amend_budget: a new version starts after the current one' USING ERRCODE = '22023';
  END IF;
  PERFORM 1 FROM project WHERE id = p_project FOR UPDATE;
  SELECT coalesce(max(version_no), 0) + 1 INTO n FROM budget_version WHERE project_id = p_project;
  INSERT INTO budget_version (project_id, version_no, effective_from, reason, created_by)
  VALUES (p_project, n, p_effective, p_reason, me) RETURNING id INTO vid;
  FOR l IN SELECT value FROM jsonb_array_elements(p_lines) LOOP
    IF l ->> 'measure' NOT IN ('hours', 'cost', 'revenue') OR (l ->> 'amount') IS NULL OR (l ->> 'amount')::numeric < 0 THEN
      RAISE EXCEPTION 'amend_budget: each line needs a measure (hours, cost or revenue) and a non-negative amount' USING ERRCODE = '22023';
    END IF;
    INSERT INTO project_budget_line (project_id, version, measure, labor, period_start, amount, project_role_id, budget_version_id)
    VALUES (p_project, 'baseline', l ->> 'measure', coalesce((l ->> 'labor')::boolean, true),
            coalesce((l ->> 'period_start')::date, p_effective), (l ->> 'amount')::numeric,
            (l ->> 'project_role_id')::uuid, vid);
  END LOOP;
  PERFORM core_insert_event('project_budget.amended', 'project', p_project, p_effective,
    jsonb_build_object('version', n, 'lines', jsonb_array_length(p_lines)), NULL, NULL, p_reason, NULL, NULL, NULL, NULL);
  RETURN vid;
END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- The figures for one project as of a date, at actual or standard cost.
CREATE TYPE project_figures AS (
  project_id uuid, as_of date, hours numeric, billable_hours numeric, revenue numeric, billed numeric, written_off numeric,
  held_no_rate_hours numeric, cost numeric, cost_basis text, margin numeric, margin_pct numeric, utilisation_pct numeric,
  budget_version integer, budget_hours numeric, budget_cost numeric, budget_revenue numeric, hours_used_pct numeric,
  etc_hours numeric, eac_cost numeric, eac_revenue numeric, eac_margin_pct numeric, currency char(3));

CREATE FUNCTION project_figures_for(p_project uuid, p_from date, p_through date, p_basis text) RETURNS project_figures
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE f project_figures; v uuid;
BEGIN
  f.project_id := p_project; f.as_of := p_through; f.cost_basis := p_basis;
  -- Hours are time rows and the rows that reverse them. At standard, hours are priced at the role band, other rows
  -- that name a person are left out (their cost could be that person's pay), and only rows naming no one count at cost.
  SELECT coalesce(sum(t.quantity) FILTER (WHERE coalesce(o.source_type, t.source_type) = 'time'), 0),
         coalesce(sum(CASE WHEN p_basis = 'actual' THEN t.cost_amount
                           WHEN coalesce(o.source_type, t.source_type) = 'time' THEN t.quantity * coalesce(pr.default_cost_rate, 0)
                           WHEN t.employment_id IS NULL THEN t.cost_amount
                           ELSE 0 END), 0)
    INTO f.hours, f.cost
    FROM project_transaction t LEFT JOIN project_transaction o ON o.id = t.reverses_transaction_id
    LEFT JOIN project_role pr ON pr.id = t.project_role_id
   WHERE t.project_id = p_project AND t.txn_date BETWEEN p_from AND p_through;
  f.cost := round(f.cost, 2);
  SELECT coalesce(sum(b.quantity) FILTER (WHERE b.status IN ('unbilled', 'on_hold', 'invoiced', 'written_off') AND b.employment_id IS NOT NULL
                                           AND b.rate IS NOT NULL), 0),
         coalesce(sum(b.amount) FILTER (WHERE b.status IN ('unbilled', 'on_hold', 'invoiced')), 0),
         coalesce(sum(b.amount) FILTER (WHERE b.status = 'invoiced'), 0),
         coalesce(sum(b.amount) FILTER (WHERE b.status = 'written_off'), 0),
         coalesce(sum(b.quantity) FILTER (WHERE b.status = 'on_hold' AND b.rate_rule = 'none'), 0),
         max(b.currency)
    INTO f.billable_hours, f.revenue, f.billed, f.written_off, f.held_no_rate_hours, f.currency
    FROM billable_transaction b WHERE b.project_id = p_project AND b.txn_date BETWEEN p_from AND p_through;
  f.margin := f.revenue - f.cost;
  f.margin_pct := CASE WHEN f.revenue > 0 THEN round(100 * f.margin / f.revenue, 1) END;
  f.utilisation_pct := CASE WHEN f.hours > 0 THEN round(100 * f.billable_hours / f.hours, 1) END;
  v := budget_version_as_of(p_project, p_through);
  SELECT bv.version_no,
         sum(l.amount) FILTER (WHERE l.measure = 'hours'), sum(l.amount) FILTER (WHERE l.measure = 'cost'),
         sum(l.amount) FILTER (WHERE l.measure = 'revenue')
    INTO f.budget_version, f.budget_hours, f.budget_cost, f.budget_revenue
    FROM budget_version bv LEFT JOIN project_budget_line l ON l.budget_version_id = bv.id
   WHERE bv.id = v GROUP BY bv.version_no;
  f.hours_used_pct := CASE WHEN f.budget_hours > 0 THEN round(100 * f.hours / f.budget_hours, 1) END;
  f.etc_hours := CASE WHEN f.budget_hours IS NOT NULL THEN greatest(f.budget_hours - f.hours, 0) END;
  f.eac_cost := CASE WHEN f.etc_hours IS NOT NULL AND f.hours > 0 THEN round(f.cost + f.etc_hours * f.cost / f.hours, 2) END;
  f.eac_revenue := CASE WHEN f.etc_hours IS NOT NULL AND f.hours > 0 THEN round(f.revenue + f.etc_hours * f.revenue / f.hours, 2) END;
  f.eac_margin_pct := CASE WHEN f.eac_revenue > 0 THEN round(100 * (f.eac_revenue - f.eac_cost) / f.eac_revenue, 1) END;
  RETURN f;
END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Owner reports, at actual cost. Metric definitions are in the comments.
CREATE VIEW v_project_financials WITH (security_invoker = true) AS
  SELECT p.code AS project_code, p.name AS project_name, p.customer_id, p.org_unit_id AS practice_id, f.*
    FROM project p CROSS JOIN LATERAL project_figures_for(p.id, '-infinity'::date, current_date, 'actual') f;
COMMENT ON VIEW v_project_financials IS 'PSA-006, owner reports (actual cost). Per project to today. hours: net ledger hours (time rows plus the rows that reverse them). billable_hours: hours on billable rows that carried a rate (billed or not). revenue: billable amount of rows unbilled, on hold or invoiced (written-off and not-billed rows excluded; installments included). billed: invoiced amount. cost: ledger cost_amount (actual). margin = revenue - cost; margin_pct = margin / revenue. utilisation_pct = billable_hours / hours. Budget is the version in force today: hours_used_pct = hours / budget hours. EAC inputs: etc_hours = budget hours - hours (not below 0); eac_cost = cost + etc_hours x cost per hour to date; eac_revenue = revenue + etc_hours x revenue per hour to date; eac_margin_pct from those.';
CREATE VIEW v_customer_financials WITH (security_invoker = true) AS
  SELECT f.customer_id, c.name AS customer_name, count(*) AS projects, sum(f.hours) AS hours,
         sum(f.billable_hours) AS billable_hours, sum(f.revenue) AS revenue, sum(f.billed) AS billed, sum(f.cost) AS cost,
         sum(f.margin) AS margin,
         CASE WHEN sum(f.revenue) > 0 THEN round(100 * sum(f.margin) / sum(f.revenue), 1) END AS margin_pct,
         CASE WHEN sum(f.hours) > 0 THEN round(100 * sum(f.billable_hours) / sum(f.hours), 1) END AS utilisation_pct
    FROM v_project_financials f LEFT JOIN party c ON c.id = f.customer_id
   GROUP BY f.customer_id, c.name;
COMMENT ON VIEW v_customer_financials IS 'PSA-006, owner reports (actual cost). v_project_financials summed per customer: margin_pct = sum(margin) / sum(revenue); utilisation_pct = sum(billable_hours) / sum(hours). Internal projects have no customer.';
CREATE VIEW v_practice_financials WITH (security_invoker = true) AS
  SELECT f.practice_id, o.name AS practice_name, count(*) AS projects, sum(f.hours) AS hours,
         sum(f.billable_hours) AS billable_hours, sum(f.revenue) AS revenue, sum(f.cost) AS cost, sum(f.margin) AS margin,
         CASE WHEN sum(f.revenue) > 0 THEN round(100 * sum(f.margin) / sum(f.revenue), 1) END AS margin_pct,
         CASE WHEN sum(f.hours) > 0 THEN round(100 * sum(f.billable_hours) / sum(f.hours), 1) END AS utilisation_pct
    FROM v_project_financials f LEFT JOIN org_unit o ON o.id = f.practice_id
   GROUP BY f.practice_id, o.name;
COMMENT ON VIEW v_practice_financials IS 'PSA-006, owner reports (actual cost). v_project_financials summed per practice (the project''s org unit): margin_pct = sum(margin) / sum(revenue); utilisation_pct = sum(billable_hours) / sum(hours) recorded on its projects.';
REVOKE ALL ON v_project_financials, v_customer_financials, v_practice_financials FROM core_app, PUBLIC;
DO $$ DECLARE c record; BEGIN
  FOR c IN SELECT v.relname, a.attname FROM pg_attribute a JOIN pg_class v ON v.oid = a.attrelid
            WHERE v.relname IN ('v_project_financials', 'v_customer_financials', 'v_practice_financials')
              AND v.relnamespace = current_schema()::regnamespace AND a.attnum > 0 LOOP
    EXECUTE format('COMMENT ON COLUMN %I.%I IS %L', c.relname, c.attname,
      CASE c.attname
        WHEN 'margin_pct' THEN 'Margin as a percent of revenue.'
        WHEN 'utilisation_pct' THEN 'Billable hours as a percent of hours recorded.'
        WHEN 'cost_basis' THEN 'actual (ledger cost) in these owner views.'
        ELSE 'See the view comment: ' || replace(c.attname, '_', ' ') || '.' END);
  END LOOP;
END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- The project page: figures, how the margin moved over the last four weeks, why, and what to do.
CREATE FUNCTION get_project_health(p_project uuid, p_as_of date DEFAULT current_date) RETURNS jsonb
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE p project; basis text; tot project_figures; cur project_figures; pre project_figures;
        w0 date := p_as_of - 27; p0 date := p_as_of - 55; p1 date := p_as_of - 28;
        drivers jsonb := '[]'; actions jsonb := '[]'; elapsed numeric; last_work date; r record;
        rate0 numeric; rate1 numeric; crate0 numeric; crate1 numeric; nb0 numeric; nb1 numeric; impact numeric;
        old_unbilled numeric; old_unbilled_hours numeric; budget_margin numeric;
BEGIN
  SELECT * INTO p FROM project WHERE id = p_project;
  IF NOT FOUND OR NOT (runs_project(p_project) OR billable_may(p_project, 'read')) THEN
    RAISE EXCEPTION 'get_project_health: no project % that you run or bill', p_project USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- Actual cost only for someone who may see every worker's pay on the project; otherwise standard cost.
  basis := CASE WHEN NOT EXISTS (
             SELECT 1 FROM project_transaction t WHERE t.project_id = p_project AND t.employment_id IS NOT NULL
                AND NOT core_can_employment_read(t.employment_id, 'compensation')) THEN 'actual' ELSE 'standard' END;
  tot := project_figures_for(p_project, '-infinity', p_as_of, basis);
  cur := project_figures_for(p_project, w0, p_as_of, basis);
  pre := project_figures_for(p_project, p0, p1, basis);
  SELECT max(txn_date) INTO last_work FROM project_transaction WHERE project_id = p_project AND source_type = 'time' AND txn_date <= p_as_of;
  elapsed := CASE WHEN p.start_date IS NOT NULL AND p.end_date > p.start_date
                  THEN round(100 * least(greatest(p_as_of - p.start_date, 0), p.end_date - p.start_date)::numeric / (p.end_date - p.start_date), 1) END;
  budget_margin := CASE WHEN tot.budget_revenue > 0 AND tot.budget_cost IS NOT NULL
                        THEN round(100 * (tot.budget_revenue - tot.budget_cost) / tot.budget_revenue, 1) END;

  -- Why the margin moved: last four weeks against the four before, each effect in money on this period's hours.
  IF cur.hours > 0 AND pre.hours > 0 THEN
    rate0 := CASE WHEN pre.billable_hours > 0 THEN pre.revenue / pre.billable_hours END;
    rate1 := CASE WHEN cur.billable_hours > 0 THEN cur.revenue / cur.billable_hours END;
    crate0 := pre.cost / pre.hours; crate1 := cur.cost / cur.hours;
    nb0 := 1 - pre.billable_hours / pre.hours; nb1 := 1 - cur.billable_hours / cur.hours;
    IF rate0 IS NOT NULL AND rate1 IS NOT NULL AND abs(rate1 - rate0) >= 0.5 THEN
      impact := round((rate1 - rate0) * cur.billable_hours, 2);
      drivers := drivers || jsonb_build_object('driver', 'bill_rate', 'impact', impact,
        'text', format('Average bill rate %s from %s to %s %s an hour.', CASE WHEN rate1 > rate0 THEN 'rose' ELSE 'fell' END,
                       round(rate0, 2), round(rate1, 2), cur.currency));
    END IF;
    IF abs(nb1 - nb0) >= 0.02 THEN
      impact := round(-(nb1 - nb0) * cur.hours * coalesce(rate1, rate0, 0), 2);
      drivers := drivers || jsonb_build_object('driver', 'non_billable_share', 'impact', impact,
        'text', format('Hours not billed went from %s%% to %s%% of time.', round(100 * nb0), round(100 * nb1)));
    END IF;
    IF abs(crate1 - crate0) >= 0.5 THEN
      impact := round(-(crate1 - crate0) * cur.hours, 2);
      drivers := drivers || jsonb_build_object('driver', 'cost_mix', 'impact', impact,
        'text', format('Cost per hour (%s cost) %s from %s to %s %s: %s.', basis, CASE WHEN crate1 > crate0 THEN 'rose' ELSE 'fell' END,
                       round(crate0, 2), round(crate1, 2), cur.currency,
                       CASE WHEN basis = 'standard' AND crate1 > crate0 THEN 'more hours from more senior roles'
                            WHEN basis = 'standard' THEN 'more hours from more junior roles'
                            WHEN crate1 > crate0 THEN 'a more senior mix of people or higher cost rates'
                            ELSE 'a more junior mix of people or lower cost rates' END));
    END IF;
    IF cur.written_off > 0 THEN
      drivers := drivers || jsonb_build_object('driver', 'write_offs', 'impact', -cur.written_off,
        'text', format('%s %s was written off in the last four weeks.', cur.currency, to_char(cur.written_off, 'FM999G999G990D00')));
    END IF;
    IF cur.held_no_rate_hours > 0 THEN
      drivers := drivers || jsonb_build_object('driver', 'no_rate', 'impact', round(-cur.held_no_rate_hours * coalesce(rate1, rate0, 0), 2),
        'text', format('%s hours have no bill rate, so they earn nothing until a rate is set.', trim_scale(cur.held_no_rate_hours)));
    END IF;
    SELECT coalesce(jsonb_agg(d ORDER BY abs((d ->> 'impact')::numeric) DESC), '[]') INTO drivers FROM jsonb_array_elements(drivers) d;
  END IF;

  -- What to do, by fixed rules.
  FOR r IN SELECT pr.name AS role, sum(b.quantity) AS hours
             FROM billable_transaction b JOIN project_transaction t ON t.id = b.project_transaction_id
             LEFT JOIN project_role pr ON pr.id = t.project_role_id
            WHERE b.project_id = p_project AND b.status = 'on_hold' AND b.rate_rule = 'none' AND b.txn_date <= p_as_of
            GROUP BY pr.name ORDER BY 2 DESC LIMIT 3 LOOP
    actions := actions || jsonb_build_object('action', 'add_rate', 'text',
      format('Add a bill rate for %s on the contract''s rate card: %s hours are held with no rate.', coalesce(r.role, 'the role'), trim_scale(r.hours)));
  END LOOP;
  IF tot.hours_used_pct IS NOT NULL AND elapsed IS NOT NULL AND tot.hours_used_pct > elapsed + 10 THEN
    actions := actions || jsonb_build_object('action', 'amend_budget', 'text',
      format('%s%% of budget hours are used with %s%% of the schedule gone: raise a change order or amend the budget.', tot.hours_used_pct, elapsed));
  END IF;
  IF tot.eac_margin_pct IS NOT NULL AND budget_margin IS NOT NULL AND tot.eac_margin_pct < budget_margin - 5 THEN
    actions := actions || jsonb_build_object('action', 'margin_at_risk', 'text',
      format('At this rate the project finishes at %s%% margin against %s%% budgeted.', tot.eac_margin_pct, budget_margin));
  END IF;
  SELECT coalesce(sum(amount), 0), coalesce(sum(quantity), 0) INTO old_unbilled, old_unbilled_hours
    FROM billable_transaction WHERE project_id = p_project AND status = 'unbilled' AND txn_date < p_as_of - 30;
  IF old_unbilled > 0 THEN
    actions := actions || jsonb_build_object('action', 'draft_invoice', 'text',
      format('%s %s of unbilled work (%s hours) is over 30 days old: draft an invoice.', tot.currency, to_char(old_unbilled, 'FM999G999G990D00'), trim_scale(old_unbilled_hours)));
  END IF;
  IF cur.hours > 0 AND pre.hours > 0 AND nb1 > nb0 + 0.05 THEN
    SELECT pt.name AS task, sum(t.quantity) AS hours INTO r
      FROM project_transaction t JOIN billable_transaction b ON b.project_transaction_id = t.id
      LEFT JOIN project_task pt ON pt.id = t.task_id
     WHERE t.project_id = p_project AND t.txn_date BETWEEN w0 AND p_as_of AND b.status = 'do_not_bill'
     GROUP BY pt.name ORDER BY 2 DESC, 1 LIMIT 1;
    IF FOUND THEN
      actions := actions || jsonb_build_object('action', 'review_non_billable', 'text',
        format('Review time that is not billed: %s took %s hours of it in the last four weeks.', coalesce(r.task, 'time with no task'), trim_scale(r.hours)));
    END IF;
  END IF;
  IF p.status NOT IN ('closed', 'cancelled') AND p.start_date <= p_as_of AND p.end_date >= p_as_of THEN
    IF last_work IS NULL OR last_work < p_as_of - 14 THEN
      actions := actions || jsonb_build_object('action', 'check_plan', 'text',
        format('No time booked since %s while the project runs to %s: check the plan and missing timesheets.',
               coalesce(to_char(last_work, 'DD Mon YYYY'), 'the start'), to_char(p.end_date, 'DD Mon YYYY')));
    END IF;
  END IF;

  RETURN jsonb_build_object(
    'project', jsonb_build_object('id', p.id, 'code', p.code, 'name', p.name, 'start_date', p.start_date, 'end_date', p.end_date,
                                  'billing_type', p.billing_type, 'customer', (SELECT name FROM party WHERE id = p.customer_id)),
    'as_of', p_as_of, 'cost_basis', basis,
    'cost_basis_text', CASE basis WHEN 'actual' THEN 'Cost is actual cost from the ledger.'
                       ELSE 'Cost is at standard: hours by role times the role band, so no one''s own rate shows.' END,
    'to_date', to_jsonb(tot) - 'project_id',
    'last_4_weeks', to_jsonb(cur) - ARRAY['project_id', 'budget_version', 'budget_hours', 'budget_cost', 'budget_revenue',
                                          'hours_used_pct', 'etc_hours', 'eac_cost', 'eac_revenue', 'eac_margin_pct']
                    || jsonb_build_object('from', w0),
    'prior_4_weeks', to_jsonb(pre) - ARRAY['project_id', 'budget_version', 'budget_hours', 'budget_cost', 'budget_revenue',
                                           'hours_used_pct', 'etc_hours', 'eac_cost', 'eac_revenue', 'eac_margin_pct']
                     || jsonb_build_object('from', p0),
    'schedule_elapsed_pct', elapsed, 'budget_margin_pct', budget_margin, 'last_work_date', last_work,
    'margin_change_pts', CASE WHEN cur.margin_pct IS NOT NULL AND pre.margin_pct IS NOT NULL THEN cur.margin_pct - pre.margin_pct END,
    'drivers', drivers, 'actions', actions,
    'budget_versions', (SELECT jsonb_agg(jsonb_build_object('version', version_no, 'from', effective_from, 'reason', reason)
                                         ORDER BY version_no) FROM budget_version WHERE project_id = p_project));
END $$;

-- The projects whose page the signed-in person may open.
CREATE FUNCTION my_health_projects() RETURNS TABLE (code text, name text)
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT p.code, p.name FROM project p
   WHERE core_person_id() IS NOT NULL AND (runs_project(p.id) OR billable_may(p.id, 'read'))
   ORDER BY p.code
$$;

-- ---------------------------------------------------------------------------------------------------------------
REVOKE ALL ON FUNCTION project_transaction_append_only(), reverse_project_transaction(uuid, text), project_budget_line_fixed(),
  budget_version_as_of(uuid, date), amend_budget(uuid, jsonb, text, date), project_figures_for(uuid, date, date, text),
  get_project_health(uuid, date), my_health_projects() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION reverse_project_transaction(uuid, text), amend_budget(uuid, jsonb, text, date),
  get_project_health(uuid, date), my_health_projects() TO core_app;
