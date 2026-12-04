-- PSA migration 0017 (PSA-009): estimate at completion, a what-if that writes nothing, and a drift alert.
-- forecast_eac gives a project's estimate at completion: what is booked to date plus the hours still planned, priced at
-- cost and bill rates. forecast_margin applies changes (swap a person, extend the plan) to the remaining plan in memory
-- and returns the margin before and after; it writes nothing. When EAC passes a configurable share of budget a
-- budget.threshold_crossed event is written once per crossing, with the largest contributing variance.
--
-- Rules, so a hand calculation gives the same answer:
-- * Actuals are project_figures_for from the start through the as-of date (PSA-006): hours are time rows, cost is at
--   standard (hours by role times the role band) unless the reader may see the pay of every worker involved, revenue
--   is billable rows that are unbilled, held or invoiced.
-- * The remaining plan is every resource_allocation week on the project (soft and hard bookings) that starts after the
--   as-of date. Its cost is hours times the role band's default_cost_rate (at actual basis, the worker's cost_rate).
--   Its revenue is hours times the bill rate the time would get: the time-and-materials contract line's rate card
--   (worker override first, then the role) on the week's date, else the worker's default bill rate, else nothing; a
--   non-billable or internal project earns nothing. Hours with no rate count as unpriced_hours.
--   Fixed-fee and milestone revenue is not forecast here (it follows the PSA-007 schedules).
-- * EAC = actuals + remaining. Against budget, cost is compared when the budget in force has a cost line, else hours.
-- * The alert compares EAC at standard cost (so no one's pay is in it) with the project's threshold, else the default
--   (90%). It fires when EAC goes from below to at or above the threshold; it re-arms when EAC drops back below or the
--   threshold changes. Checks run after time, budget lines or planned hours are written, once per statement.
-- * The event names psa_forecast when no person is signed in (a load, the owner). In a person's session the event log
--   stamps that person as the actor (core rule), so a crossing caused by their time or threshold change names them;
--   the payload's detected_by says the drift check wrote it.
-- * The largest contributing variance is the role whose actual hours to date most exceed its planned hours to date
--   (allocation weeks that started on or before the as-of date), priced at the role band.

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

CREATE TABLE forecast_threshold (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id  uuid UNIQUE REFERENCES project(id) ON DELETE CASCADE,
  pct         numeric(5,1) NOT NULL CHECK (pct > 0 AND pct <= 500),
  set_by      uuid REFERENCES person(id),
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_forecast_threshold_default ON forecast_threshold ((true)) WHERE project_id IS NULL;
COMMENT ON TABLE forecast_threshold IS 'PSA-009: the share of budget at which EAC raises budget.threshold_crossed; the row with no project is the default.';
COMMENT ON COLUMN forecast_threshold.id IS 'Row id.';
COMMENT ON COLUMN forecast_threshold.project_id IS 'The project this threshold is for; null for the default.';
COMMENT ON COLUMN forecast_threshold.pct IS 'Percent of budget (cost, else hours) at which EAC raises the alert.';
COMMENT ON COLUMN forecast_threshold.set_by IS 'The person who last set it; null for the shipped default.';
COMMENT ON COLUMN forecast_threshold.created_at IS 'When the row was written.';
COMMENT ON COLUMN forecast_threshold.updated_at IS 'When the row last changed.';
CREATE TRIGGER trg_forecast_threshold_updated BEFORE UPDATE ON forecast_threshold FOR EACH ROW EXECUTE FUNCTION set_updated_at();
INSERT INTO forecast_threshold (project_id, pct) VALUES (NULL, 90);

CREATE TABLE forecast_alert_state (
  project_id     uuid PRIMARY KEY REFERENCES project(id) ON DELETE CASCADE,
  threshold_pct  numeric(5,1) NOT NULL,
  crossed        boolean NOT NULL DEFAULT false,
  eac_pct        numeric(8,1),
  measure        text CHECK (measure IN ('cost', 'hours')),
  checked_at     timestamptz NOT NULL DEFAULT now(),
  crossed_at     timestamptz,
  event_id       bigint REFERENCES event_log(id)
);
COMMENT ON TABLE forecast_alert_state IS 'PSA-009: whether a project''s EAC is over its threshold, so the alert fires once per crossing.';
COMMENT ON COLUMN forecast_alert_state.project_id IS 'The project.';
COMMENT ON COLUMN forecast_alert_state.threshold_pct IS 'The threshold the last check used.';
COMMENT ON COLUMN forecast_alert_state.crossed IS 'True while EAC is at or over the threshold.';
COMMENT ON COLUMN forecast_alert_state.eac_pct IS 'EAC as a percent of budget at the last check (standard cost).';
COMMENT ON COLUMN forecast_alert_state.measure IS 'cost or hours: what the last check compared.';
COMMENT ON COLUMN forecast_alert_state.checked_at IS 'When it was last checked.';
COMMENT ON COLUMN forecast_alert_state.crossed_at IS 'When it last crossed.';
COMMENT ON COLUMN forecast_alert_state.event_id IS 'The budget.threshold_crossed event of the last crossing.';

ALTER TABLE forecast_threshold ENABLE ROW LEVEL SECURITY;
ALTER TABLE forecast_alert_state ENABLE ROW LEVEL SECURITY;
CREATE POLICY forecast_threshold_read ON forecast_threshold FOR SELECT TO core_app
  USING (project_id IS NULL OR runs_project(project_id) OR billable_may(project_id, 'read'));
CREATE POLICY forecast_alert_state_read ON forecast_alert_state FOR SELECT TO core_app
  USING (runs_project(project_id) OR billable_may(project_id, 'read'));
GRANT SELECT ON forecast_threshold, forecast_alert_state TO core_app;

-- ---------------------------------------------------------------------------------------------------------------
-- The bill rate an hour of planned work would get, as billable_rate_for prices a time entry.
CREATE FUNCTION forecast_bill_rate(p_project uuid, p_employment uuid, p_role uuid, p_on date) RETURNS numeric
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT CASE WHEN p.billing_type = 'non_billable' OR p.customer_id IS NULL THEN 0 ELSE coalesce(
    (SELECT rl.rate
       FROM contract_line cl JOIN rate_card rc ON rc.id = cl.rate_card_id
       JOIN rate_card_line rl ON rl.rate_card_id = rc.id
      WHERE cl.project_id = p_project AND cl.line_type = 'time_and_materials' AND cl.status = 'active'
        AND (cl.start_date IS NULL OR cl.start_date <= p_on) AND (cl.end_date IS NULL OR cl.end_date >= p_on)
        AND (rc.valid_from IS NULL OR rc.valid_from <= p_on) AND (rc.valid_to IS NULL OR rc.valid_to >= p_on)
        AND rl.unit = 'hour'
        AND (rl.employment_id = p_employment OR (rl.employment_id IS NULL AND rl.project_role_id = p_role))
      ORDER BY (rl.employment_id IS NOT NULL) DESC, rl.rate DESC, rl.id LIMIT 1),
    (SELECT (wp.attributes ->> 'bill_rate')::numeric FROM worker_profile wp WHERE wp.employment_id = p_employment)) END
    FROM project p WHERE p.id = p_project
$$;

-- The plan still to work: one element per allocation week after the as-of date.
CREATE FUNCTION forecast_plan(p_project uuid, p_as_of date) RETURNS jsonb
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT coalesce(jsonb_agg(jsonb_build_object('employment_id', ra.employment_id, 'project_role_id', ra.project_role_id,
                                               'task_id', ra.task_id, 'week', al.period_start, 'hours', al.hours)
                            ORDER BY al.period_start, ra.employment_id, ra.id), '[]')
    FROM resource_allocation al JOIN resource_assignment ra ON ra.id = al.resource_assignment_id
   WHERE ra.project_id = p_project AND al.period_start > p_as_of AND al.hours > 0
$$;

-- Actuals plus a plan, priced. The plan is passed in so a what-if can price an edited copy.
CREATE FUNCTION forecast_figures(p_project uuid, p_as_of date, p_basis text, p_plan jsonb) RETURNS jsonb
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE f project_figures; rh numeric; rc numeric; rr numeric; ru numeric; eh numeric; ec numeric; er numeric;
        measure text; pct numeric;
BEGIN
  IF p_basis NOT IN ('standard', 'actual') THEN
    RAISE EXCEPTION 'forecast: basis is standard or actual' USING ERRCODE = '22023';
  END IF;
  f := project_figures_for(p_project, '-infinity', p_as_of, p_basis);
  SELECT coalesce(sum(x.hours), 0),
         coalesce(sum(x.hours * coalesce(CASE WHEN p_basis = 'actual' THEN wp.cost_rate END, pr.default_cost_rate, 0)), 0),
         coalesce(sum(x.hours * coalesce(forecast_bill_rate(p_project, x.employment_id, x.project_role_id, x.week), 0)), 0),
         coalesce(sum(x.hours) FILTER (WHERE forecast_bill_rate(p_project, x.employment_id, x.project_role_id, x.week) IS NULL), 0)
    INTO rh, rc, rr, ru
    FROM jsonb_to_recordset(p_plan) AS x(employment_id uuid, project_role_id uuid, week date, hours numeric)
    LEFT JOIN project_role pr ON pr.id = x.project_role_id
    LEFT JOIN worker_profile wp ON wp.employment_id = x.employment_id;
  rc := round(rc, 2); rr := round(rr, 2);
  eh := f.hours + rh; ec := f.cost + rc; er := f.revenue + rr;
  IF f.budget_cost > 0 THEN
    measure := 'cost'; pct := round(100 * ec / f.budget_cost, 1);
  ELSIF f.budget_hours > 0 THEN
    measure := 'hours'; pct := round(100 * eh / f.budget_hours, 1);
  END IF;
  RETURN jsonb_build_object(
    'as_of', p_as_of, 'cost_basis', p_basis, 'currency', f.currency,
    'actual', jsonb_build_object('hours', f.hours, 'cost', f.cost, 'revenue', f.revenue),
    'remaining', jsonb_build_object('hours', rh, 'cost', rc, 'revenue', rr, 'unpriced_hours', ru),
    'eac', jsonb_build_object('hours', eh, 'cost', ec, 'revenue', er, 'margin', er - ec,
                              'margin_pct', CASE WHEN er > 0 THEN round(100 * (er - ec) / er, 1) END),
    'budget', jsonb_build_object('version', f.budget_version, 'hours', f.budget_hours, 'cost', f.budget_cost,
                                 'revenue', f.budget_revenue),
    'measure', measure, 'eac_pct_of_budget', pct);
END $$;

-- Actual cost only for someone who may see the pay of every worker with time or planned hours on the project (and of
-- any extra workers named); otherwise standard cost.
CREATE FUNCTION forecast_basis(p_project uuid, p_extra uuid[] DEFAULT '{}') RETURNS text
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT CASE WHEN core_person_id() IS NOT NULL AND NOT EXISTS (
           SELECT 1 FROM (SELECT t.employment_id FROM project_transaction t WHERE t.project_id = p_project AND t.employment_id IS NOT NULL
                          UNION SELECT ra.employment_id FROM resource_assignment ra WHERE ra.project_id = p_project
                          UNION SELECT unnest(p_extra)) w(employment_id)
            WHERE w.employment_id IS NOT NULL AND NOT core_can_employment_read(w.employment_id, 'compensation'))
         THEN 'actual' ELSE 'standard' END
$$;

-- The project's EAC for its manager, a resource manager, a project manager over it or a billing reader.
CREATE FUNCTION forecast_eac(p_project uuid, p_as_of date DEFAULT current_date) RETURNS jsonb
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE p project; out jsonb;
BEGIN
  SELECT * INTO p FROM project WHERE id = p_project;
  IF NOT FOUND OR NOT (runs_project(p_project) OR billable_may(p_project, 'read')) THEN
    RAISE EXCEPTION 'forecast_eac: no project % that you run or bill', p_project USING ERRCODE = 'insufficient_privilege';
  END IF;
  out := forecast_figures(p_project, p_as_of, forecast_basis(p_project), forecast_plan(p_project, p_as_of));
  RETURN jsonb_build_object('project', jsonb_build_object('id', p.id, 'code', p.code, 'name', p.name)) || out
    || jsonb_build_object('threshold_pct', forecast_threshold_for(p_project));
END $$;

CREATE FUNCTION forecast_threshold_for(p_project uuid) RETURNS numeric
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT coalesce((SELECT pct FROM forecast_threshold WHERE project_id = p_project),
                  (SELECT pct FROM forecast_threshold WHERE project_id IS NULL))
$$;

-- What-if: apply changes to the remaining plan in memory and price it again. Writes nothing.
--   {"swap": {"from": <employment>, "to": <employment>, "role": <project_role, optional>}}  the planned hours of one
--     worker move to another, at the new role if given;
--   {"extend": {"weeks": 1..26, "phase": <project_phase, optional>}}  each assignment (in that phase, by its task)
--     repeats its last planned week for that many more weeks.
CREATE FUNCTION forecast_margin(p_project uuid, p_changes jsonb, p_as_of date DEFAULT current_date) RETURNS jsonb
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE p project; plan jsonb; c jsonb; kind text; arg jsonb; basis text; before jsonb; after jsonb; n int; weeks int;
        named uuid[] := '{}'; applied jsonb := '[]'; e_from uuid; e_to uuid; r_to uuid; ph uuid;
BEGIN
  SELECT * INTO p FROM project WHERE id = p_project;
  IF NOT FOUND OR NOT (runs_project(p_project) OR billable_may(p_project, 'read')) THEN
    RAISE EXCEPTION 'forecast_margin: no project % that you run or bill', p_project USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF jsonb_typeof(p_changes) IS DISTINCT FROM 'array' OR jsonb_array_length(p_changes) = 0 OR jsonb_array_length(p_changes) > 20 THEN
    RAISE EXCEPTION 'forecast_margin: give 1 to 20 changes' USING ERRCODE = '22023';
  END IF;
  plan := forecast_plan(p_project, p_as_of);
  FOR c IN SELECT value FROM jsonb_array_elements(p_changes) LOOP
    IF jsonb_typeof(c) IS DISTINCT FROM 'object' OR (SELECT count(*) FROM jsonb_object_keys(c)) <> 1 THEN
      RAISE EXCEPTION 'forecast_margin: each change is one of swap or extend' USING ERRCODE = '22023';
    END IF;
    kind := (SELECT k FROM jsonb_object_keys(c) k); arg := c -> kind;
    IF kind = 'swap' THEN
      e_from := (arg ->> 'from')::uuid; e_to := (arg ->> 'to')::uuid; r_to := (arg ->> 'role')::uuid;
      -- One answer for a worker who is missing, gone or not yours to plan, so the check tells nobody who is employed.
      IF e_from IS NULL OR e_to IS NULL
         OR NOT (is_resource_manager() OR core_can_employment_read(e_to, 'employment')
                 OR EXISTS (SELECT 1 FROM resource_assignment ra WHERE ra.employment_id = e_to AND runs_project(ra.project_id)))
         OR NOT EXISTS (SELECT 1 FROM employment WHERE id = e_to AND status IN ('active', 'on_leave')) THEN
        RAISE EXCEPTION 'forecast_margin: a swap names the worker planned now (from) and a current worker you may plan (to): someone on one of your projects, or anyone for a resource manager'
          USING ERRCODE = '22023';
      END IF;
      IF r_to IS NOT NULL AND NOT EXISTS (SELECT 1 FROM project_role WHERE id = r_to) THEN
        RAISE EXCEPTION 'forecast_margin: no project role %', r_to USING ERRCODE = '22023';
      END IF;
      SELECT count(*) INTO n FROM jsonb_array_elements(plan) x WHERE (x ->> 'employment_id')::uuid = e_from;
      IF n = 0 THEN
        RAISE EXCEPTION 'forecast_margin: the worker to swap out has no planned hours after %', p_as_of USING ERRCODE = '22023';
      END IF;
      SELECT jsonb_agg(CASE WHEN (x ->> 'employment_id')::uuid = e_from
                            THEN x || jsonb_build_object('employment_id', e_to,
                                                         'project_role_id', coalesce(r_to, (x ->> 'project_role_id')::uuid))
                            ELSE x END ORDER BY ord)
        INTO plan FROM jsonb_array_elements(plan) WITH ORDINALITY AS t(x, ord);
      named := named || e_to;
      applied := applied || jsonb_build_object('swap', jsonb_build_object('from', e_from, 'to', e_to, 'role', r_to, 'weeks', n));
    ELSIF kind = 'extend' THEN
      weeks := (arg ->> 'weeks')::int; ph := (arg ->> 'phase')::uuid;
      IF weeks IS NULL OR weeks < 1 OR weeks > 26 THEN
        RAISE EXCEPTION 'forecast_margin: extend by 1 to 26 weeks' USING ERRCODE = '22023';
      END IF;
      IF ph IS NOT NULL AND NOT EXISTS (SELECT 1 FROM project_phase WHERE id = ph AND project_id = p_project) THEN
        RAISE EXCEPTION 'forecast_margin: no phase % on this project', ph USING ERRCODE = '22023';
      END IF;
      WITH rows AS (
        SELECT x, (x ->> 'week')::date AS wk FROM jsonb_array_elements(plan) x
         WHERE ph IS NULL OR (x ->> 'task_id')::uuid IN (SELECT id FROM project_task WHERE phase_id = ph)),
      last AS (
        SELECT DISTINCT ON (x ->> 'employment_id', x ->> 'project_role_id', x ->> 'task_id') x, wk
          FROM rows ORDER BY x ->> 'employment_id', x ->> 'project_role_id', x ->> 'task_id', wk DESC),
      added AS (
        SELECT l.x || jsonb_build_object('week', l.wk + 7 * g) AS x
          FROM last l CROSS JOIN generate_series(1, weeks) g)
      SELECT plan || coalesce(jsonb_agg(x ORDER BY x ->> 'week', x ->> 'employment_id'), '[]'), count(*)
        INTO plan, n FROM added;
      IF n = 0 THEN
        RAISE EXCEPTION 'forecast_margin: nothing planned after % to extend', p_as_of USING ERRCODE = '22023';
      END IF;
      applied := applied || jsonb_build_object('extend', jsonb_build_object('weeks', weeks, 'phase', ph, 'added_weeks', n));
    ELSE
      RAISE EXCEPTION 'forecast_margin: unknown change %; use swap or extend', kind USING ERRCODE = '22023';
    END IF;
  END LOOP;
  basis := forecast_basis(p_project, named);
  before := forecast_figures(p_project, p_as_of, basis, forecast_plan(p_project, p_as_of));
  after := forecast_figures(p_project, p_as_of, basis, plan);
  RETURN jsonb_build_object(
    'project', jsonb_build_object('id', p.id, 'code', p.code, 'name', p.name), 'as_of', p_as_of, 'cost_basis', basis,
    'changes', applied, 'writes_nothing', true,
    'before', before -> 'eac' || jsonb_build_object('remaining', before -> 'remaining', 'eac_pct_of_budget', before -> 'eac_pct_of_budget'),
    'after', after -> 'eac' || jsonb_build_object('remaining', after -> 'remaining', 'eac_pct_of_budget', after -> 'eac_pct_of_budget'),
    'margin_change', ((after -> 'eac' ->> 'margin')::numeric - (before -> 'eac' ->> 'margin')::numeric),
    'margin_pct_change', ((after -> 'eac' ->> 'margin_pct')::numeric - (before -> 'eac' ->> 'margin_pct')::numeric));
END $$;

-- Set a project's alert threshold (its manager or a billing admin, as a person), or the default (a billing admin).
CREATE FUNCTION set_forecast_threshold(p_project uuid, p_pct numeric) RETURNS numeric
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); old numeric;
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL
     OR (p_project IS NULL AND NOT core_has_role('billing_admin'))
     OR (p_project IS NOT NULL AND NOT billable_may(p_project, 'hold')) THEN
    RAISE EXCEPTION 'set_forecast_threshold: the project''s manager or a billing admin (the default: a billing admin), as a signed-in person'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_pct IS NULL OR p_pct <= 0 OR p_pct > 500 THEN
    RAISE EXCEPTION 'set_forecast_threshold: a percent above 0 and up to 500' USING ERRCODE = '22023';
  END IF;
  old := forecast_threshold_for(p_project);
  IF p_project IS NULL THEN
    UPDATE forecast_threshold SET pct = p_pct, set_by = me WHERE project_id IS NULL;
  ELSE
    INSERT INTO forecast_threshold (project_id, pct, set_by) VALUES (p_project, p_pct, me)
    ON CONFLICT (project_id) DO UPDATE SET pct = excluded.pct, set_by = excluded.set_by;
  END IF;
  PERFORM core_insert_event('forecast.threshold_set', CASE WHEN p_project IS NULL THEN 'psa' ELSE 'project' END, p_project,
    current_date, jsonb_build_object('pct', p_pct), jsonb_build_object('pct', old), NULL, NULL, NULL, NULL, NULL, NULL);
  IF p_project IS NOT NULL THEN
    PERFORM forecast_check(p_project, current_date);
  END IF;
  RETURN p_pct;
END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- The drift check: one project, at standard cost. Writes the state row and, on a crossing, the event.
CREATE FUNCTION forecast_check(p_project uuid, p_as_of date) RETURNS boolean
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE s forecast_alert_state; thr numeric; f jsonb; pct numeric; over boolean; p project; v record; ev bigint;
BEGIN
  SELECT * INTO p FROM project WHERE id = p_project;
  IF NOT FOUND THEN RETURN false; END IF;
  thr := forecast_threshold_for(p_project);
  INSERT INTO forecast_alert_state (project_id, threshold_pct) VALUES (p_project, coalesce(thr, 0))
  ON CONFLICT (project_id) DO NOTHING;
  SELECT * INTO s FROM forecast_alert_state WHERE project_id = p_project FOR UPDATE;
  IF thr IS NULL THEN RETURN false; END IF;
  f := forecast_figures(p_project, p_as_of, 'standard', forecast_plan(p_project, p_as_of));
  pct := (f ->> 'eac_pct_of_budget')::numeric;
  over := pct IS NOT NULL AND pct >= thr;
  -- A changed threshold re-arms the alert.
  IF s.threshold_pct IS DISTINCT FROM thr THEN s.crossed := false; END IF;
  IF over AND NOT s.crossed THEN
    -- The role whose hours to date most exceed its plan to date, at the role band.
    SELECT pr.name AS role, pr.id AS role_id, coalesce(a.hours, 0) AS actual_hours, coalesce(pl.hours, 0) AS planned_hours,
           coalesce(a.hours, 0) - coalesce(pl.hours, 0) AS variance_hours,
           round((coalesce(a.hours, 0) - coalesce(pl.hours, 0)) * coalesce(pr.default_cost_rate, 0), 2) AS variance_cost
      INTO v
      FROM (SELECT t.project_role_id AS role_id, sum(t.quantity) AS hours
              FROM project_transaction t LEFT JOIN project_transaction o ON o.id = t.reverses_transaction_id
             WHERE t.project_id = p_project AND t.txn_date <= p_as_of AND coalesce(o.source_type, t.source_type) = 'time'
             GROUP BY 1) a
      FULL JOIN (SELECT ra.project_role_id AS role_id, sum(al.hours) AS hours
                   FROM resource_allocation al JOIN resource_assignment ra ON ra.id = al.resource_assignment_id
                  WHERE ra.project_id = p_project AND al.period_start <= p_as_of GROUP BY 1) pl
        ON coalesce(pl.role_id, '00000000-0000-0000-0000-000000000000') = coalesce(a.role_id, '00000000-0000-0000-0000-000000000000')
      LEFT JOIN project_role pr ON pr.id = coalesce(a.role_id, pl.role_id)
     WHERE coalesce(a.hours, 0) > coalesce(pl.hours, 0)
     ORDER BY 6 DESC, 5 DESC, 1 LIMIT 1;
    INSERT INTO event_log (event_type, subject_type, subject_id, effective_date, payload, recorded_at, actor_service)
    VALUES ('budget.threshold_crossed', 'project', p_project, p_as_of, jsonb_build_object(
      'project', jsonb_build_object('id', p.id, 'code', p.code, 'name', p.name),
      'detected_by', 'psa_forecast drift check', 'threshold_pct', thr, 'measure', f ->> 'measure', 'eac_pct_of_budget', pct, 'cost_basis', 'standard',
      'eac', f -> 'eac', 'budget', f -> 'budget', 'currency', f ->> 'currency',
      'largest_variance', CASE WHEN v.variance_hours IS NOT NULL THEN jsonb_build_object(
        'role', coalesce(v.role, 'no role'), 'project_role_id', v.role_id, 'actual_hours', v.actual_hours,
        'planned_hours', v.planned_hours, 'variance_hours', v.variance_hours, 'variance_cost', v.variance_cost) END,
      'text', format('%s: estimate at completion is %s%% of budget %s (threshold %s%%)%s.', p.code, pct, f ->> 'measure', thr,
                     CASE WHEN v.variance_hours IS NOT NULL
                          THEN format('; largest variance: %s, %s hours over plan to date (%s %s at standard cost)',
                                      coalesce(v.role, 'no role'), trim_scale(v.variance_hours), f ->> 'currency', v.variance_cost)
                          ELSE '' END)), now(), 'psa_forecast')
    RETURNING id INTO ev;
    UPDATE forecast_alert_state SET threshold_pct = thr, crossed = true, eac_pct = pct, measure = f ->> 'measure',
           checked_at = now(), crossed_at = now(), event_id = ev WHERE project_id = p_project;
    RETURN true;
  END IF;
  UPDATE forecast_alert_state SET threshold_pct = thr, crossed = over, eac_pct = pct, measure = f ->> 'measure',
         checked_at = now() WHERE project_id = p_project;
  RETURN false;
END $$;

-- Statement-level watchers: one check per project per statement, however many rows it wrote.
CREATE FUNCTION forecast_watch_transactions() RETURNS trigger
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE pid uuid;
BEGIN
  FOR pid IN SELECT DISTINCT project_id FROM changed ORDER BY 1 LOOP
    BEGIN
      PERFORM forecast_check(pid, current_date);
    EXCEPTION WHEN OTHERS THEN
      -- The check never blocks the write that triggered it: a failure is a warning and the next write checks again.
      RAISE WARNING 'forecast_check(%) failed: %', pid, SQLERRM;
    END;
  END LOOP;
  RETURN NULL;
END $$;
CREATE TRIGGER trg_forecast_watch_transactions AFTER INSERT ON project_transaction
  REFERENCING NEW TABLE AS changed FOR EACH STATEMENT EXECUTE FUNCTION forecast_watch_transactions();
CREATE TRIGGER trg_forecast_watch_budget AFTER INSERT ON project_budget_line
  REFERENCING NEW TABLE AS changed FOR EACH STATEMENT EXECUTE FUNCTION forecast_watch_transactions();

CREATE FUNCTION forecast_watch_allocations() RETURNS trigger
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE pid uuid;
BEGIN
  FOR pid IN SELECT DISTINCT ra.project_id FROM changed c JOIN resource_assignment ra ON ra.id = c.resource_assignment_id ORDER BY 1 LOOP
    BEGIN
      PERFORM forecast_check(pid, current_date);
    EXCEPTION WHEN OTHERS THEN
      -- The check never blocks the write that triggered it: a failure is a warning and the next write checks again.
      RAISE WARNING 'forecast_check(%) failed: %', pid, SQLERRM;
    END;
  END LOOP;
  RETURN NULL;
END $$;
CREATE TRIGGER trg_forecast_watch_alloc_insert AFTER INSERT ON resource_allocation
  REFERENCING NEW TABLE AS changed FOR EACH STATEMENT EXECUTE FUNCTION forecast_watch_allocations();
CREATE TRIGGER trg_forecast_watch_alloc_update AFTER UPDATE ON resource_allocation
  REFERENCING NEW TABLE AS changed FOR EACH STATEMENT EXECUTE FUNCTION forecast_watch_allocations();

-- SEC-029: the drift check's events name a registered built-in account.
INSERT INTO service_account (name, purpose, built_in) VALUES
  ('psa_forecast', 'PSA-009: budget.threshold_crossed written by the drift check in psa.forecast_check; the threshold and figures are in the payload', true)
ON CONFLICT (name) DO NOTHING;

REVOKE ALL ON FUNCTION forecast_bill_rate(uuid, uuid, uuid, date), forecast_plan(uuid, date),
  forecast_figures(uuid, date, text, jsonb), forecast_basis(uuid, uuid[]), forecast_eac(uuid, date),
  forecast_threshold_for(uuid), forecast_margin(uuid, jsonb, date), set_forecast_threshold(uuid, numeric),
  forecast_check(uuid, date), forecast_watch_transactions(), forecast_watch_allocations() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION forecast_eac(uuid, date), forecast_margin(uuid, jsonb, date),
  set_forecast_threshold(uuid, numeric) TO core_app;

COMMENT ON FUNCTION forecast_eac(uuid, date) IS 'PSA-009: estimate at completion: actuals to date plus the remaining planned hours at cost and bill rates, against budget.';
COMMENT ON FUNCTION forecast_margin(uuid, jsonb, date) IS 'PSA-009: what-if on the remaining plan (swap a person, extend); returns EAC margin before and after and writes nothing.';
COMMENT ON FUNCTION set_forecast_threshold(uuid, numeric) IS 'PSA-009: set the share of budget at which EAC raises budget.threshold_crossed, for a project or the default.';
COMMENT ON FUNCTION forecast_check(uuid, date) IS 'PSA-009: the drift check; writes budget.threshold_crossed once per crossing.';
