-- PSA migration 0010 (SEC-030 slice 2): row rules for the project tables, and cost rates only in the form a role
-- allows.
--
-- Before: every PSA table had row-level security on and no policy, so core_app read nothing (deny by default) and the
-- application had to go round it. After:
-- * Project tables are read by the people who run the project: its manager (project.manager_person_id), a holder of
--   the core project_manager role whose scope reaches the project's org (project.org_unit_id), and a resource manager
--   (staffing_role). A worker on the project reads the project, its phases and tasks, and their own assignment,
--   allocation and transactions. Writes stay with the PSA commands (SECURITY DEFINER); no write policy is added.
-- * Individual cost is compensation (security/sensitivity/register.csv). core_app cannot select the columns that hold
--   one person's cost: worker_profile.cost_rate and cost_currency, resource_request.cost_rate (a named request prices one person) and
--   project_transaction.cost_amount. v_project_actuals is security_invoker and sums cost_amount, so core_app now gets
--   "permission denied" from it (fail closed). Instead:
--     - v_project_cost gives the people who run a project its cost at standard: hours by role times the role's band
--       (project_role.default_cost_rate), per role and in total. Actual cost is never shown to them. They can read who
--       booked how many hours, so any exact actual figure (a total, a role's blend) can be differenced over time or
--       across projects into one person's rate; a figure built only from hours and published bands cannot.
--       Actual project cost stays with reports run as the database owner until Finance holds a grant for it.
--     - v_worker_cost gives one person's cost rate to whoever holds the compensation grant on them (core_can_read),
--       and to the person themselves.
-- * project_role (role names and bands) is read by anyone signed in.
-- * A resource manager (staffing_role, which has no scope) reads every project: staffing is practice-wide. Narrow it
--   when SEC-005 role grants replace staffing_role.

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

-- Does the signed-in person run this project?
CREATE FUNCTION runs_project(p_project uuid) RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT core_person_id() IS NOT NULL AND EXISTS (
    SELECT 1 FROM project p WHERE p.id = p_project AND (
      p.manager_person_id = core_person_id()
      OR EXISTS (SELECT 1 FROM staffing_role s WHERE s.person_id = core_person_id() AND s.role = 'resource_manager')
      OR EXISTS (SELECT 1 FROM core_my_roles() r WHERE r.role_code = 'project_manager' AND (
            r.scope = 'all'
            OR (r.scope = 'org' AND r.org_unit_id = p.org_unit_id)
            OR (r.scope = 'org_subtree' AND EXISTS (SELECT 1 FROM org_closure c
                                                    WHERE c.ancestor_id = r.org_unit_id AND c.descendant_id = p.org_unit_id))))))
$$;

-- Is the signed-in person assigned to this project through an employment that is active today? A leaver keeps
-- their own rows (my_employment) but no longer reads the project.
CREATE FUNCTION on_project(p_project uuid) RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT core_person_id() IS NOT NULL AND EXISTS (
    SELECT 1 FROM resource_assignment ra JOIN worker_current wc ON wc.id = ra.employment_id
    WHERE ra.project_id = p_project AND wc.person_id = core_person_id() AND wc.status = 'active')
$$;

-- Is this employment the signed-in person's own?
CREATE FUNCTION my_employment(p_employment uuid) RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT core_person_id() IS NOT NULL
     AND EXISTS (SELECT 1 FROM employment e WHERE e.id = p_employment AND e.person_id = core_person_id())
$$;

CREATE FUNCTION assignment_visible(p_assignment uuid) RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT EXISTS (SELECT 1 FROM resource_assignment ra WHERE ra.id = p_assignment
                 AND (runs_project(ra.project_id) OR my_employment(ra.employment_id)))
$$;

REVOKE ALL ON FUNCTION runs_project(uuid), on_project(uuid), my_employment(uuid), assignment_visible(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION runs_project(uuid), on_project(uuid), my_employment(uuid), assignment_visible(uuid) TO core_app;

CREATE POLICY project_read ON project FOR SELECT TO core_app USING (runs_project(id) OR on_project(id));
CREATE POLICY project_phase_read ON project_phase FOR SELECT TO core_app USING (runs_project(project_id) OR on_project(project_id));
CREATE POLICY project_task_read ON project_task FOR SELECT TO core_app USING (runs_project(project_id) OR on_project(project_id));
CREATE POLICY resource_request_read ON resource_request FOR SELECT TO core_app USING (runs_project(project_id));
CREATE POLICY resource_assignment_read ON resource_assignment FOR SELECT TO core_app
  USING (runs_project(project_id) OR my_employment(employment_id));
CREATE POLICY resource_allocation_read ON resource_allocation FOR SELECT TO core_app USING (assignment_visible(resource_assignment_id));
CREATE POLICY project_budget_line_read ON project_budget_line FOR SELECT TO core_app USING (runs_project(project_id));
CREATE POLICY project_transaction_read ON project_transaction FOR SELECT TO core_app
  USING (runs_project(project_id) OR my_employment(employment_id));
CREATE POLICY project_role_read ON project_role FOR SELECT TO core_app USING (core_person_id() IS NOT NULL);
-- worker_profile without its cost: the directory's view of a worker (capacity, delivery location, bio).
CREATE POLICY worker_profile_read ON worker_profile FOR SELECT TO core_app
  USING (core_can_employment_read(employment_id, 'internal'));

-- Columns that hold one person's cost leave core_app's reach. A table-wide SELECT grant covers every column, so it
-- is replaced by a grant on the other columns.
DO $$ DECLARE t text; c text; cols text; BEGIN
  FOR t, c IN SELECT * FROM (VALUES ('worker_profile', 'cost_rate,cost_currency'), ('resource_request', 'cost_rate'),
                                    ('project_transaction', 'cost_amount')) v LOOP
    SELECT string_agg(quote_ident(a.attname), ', ' ORDER BY a.attnum) INTO cols
    FROM pg_attribute a WHERE a.attrelid = format('psa.%I', t)::regclass AND a.attnum > 0 AND NOT a.attisdropped
      AND a.attname <> ALL (string_to_array(c, ','));
    EXECUTE format('REVOKE SELECT ON psa.%I FROM core_app', t);
    EXECUTE format('GRANT SELECT (%s) ON psa.%I TO core_app', cols, t);
  END LOOP;
END $$;

-- Cost for the people who run a project: standard cost from hours and role bands, never actual cost.
CREATE VIEW v_project_cost WITH (security_barrier = true) AS
WITH per_role AS (
  SELECT x.project_id, x.project_role_id, sum(coalesce(x.quantity, 0)) AS hours,
         count(DISTINCT e.person_id) AS people
  FROM project_transaction x LEFT JOIN employment e ON e.id = x.employment_id
  WHERE x.source_type = 'time' AND runs_project(x.project_id)
  GROUP BY x.project_id, x.project_role_id)
SELECT r.project_id, r.project_role_id, pr.name AS project_role, pr.default_cost_rate AS role_band_rate,
       pr.currency, r.hours, r.people, round(r.hours * pr.default_cost_rate, 2) AS standard_cost,
       sum(round(r.hours * pr.default_cost_rate, 2)) OVER (PARTITION BY r.project_id) AS project_standard_cost
FROM per_role r LEFT JOIN project_role pr ON pr.id = r.project_role_id;
COMMENT ON VIEW v_project_cost IS 'SEC-030: project cost at standard (hours by role times the role band) for the people who run the project. Actual cost is not shown: with per-person hours visible, any exact actual figure could be differenced into one person''s rate.';

-- One person's cost rate, for whoever holds the compensation grant on them, and for themselves.
CREATE VIEW v_worker_cost WITH (security_barrier = true) AS
SELECT wp.employment_id, wp.cost_rate, wp.cost_currency
FROM worker_profile wp
WHERE my_employment(wp.employment_id) OR core_can_employment_read(wp.employment_id, 'compensation');
COMMENT ON VIEW v_worker_cost IS 'SEC-030: a worker''s cost rate, for the worker and for roles with the compensation grant (payroll, HR, a line manager).';

-- The views and helpers run as their owner, which must bypass row security (the migration role does): the policies
-- call the helpers, and the helpers read the same tables. An owner that cannot bypass it sees no rows (fails closed).
-- The views run as their owner (who can read the cost columns) and filter by the caller; core_app reads only them.
REVOKE ALL ON v_project_cost, v_worker_cost FROM PUBLIC;
GRANT SELECT ON v_project_cost, v_worker_cost TO core_app;
