-- PSA migration 0005 (PSA-018): the project-side reporting line. project_span(as_of) gives, per person, how many
-- people they approve project time or staffing for, next to their line span, so a project manager with 5 direct
-- reports and 14 project members is not reported as a narrow span. The definition is written once in
-- blueprint/psa/project_span/definition.txt and is the COMMENT on both objects (a test checks they match).

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

CREATE FUNCTION project_span(as_of date)
  RETURNS TABLE (person_id uuid, projects_managed integer, direct_reports integer, project_members integer, combined_span integer)
  LANGUAGE sql STABLE SET search_path FROM CURRENT AS $f$
  WITH managed AS (
    SELECT p.id AS project_id, p.manager_person_id AS person_id
    FROM project p
    WHERE p.manager_person_id IS NOT NULL AND p.customer_id IS NOT NULL
      AND (p.status IN ('active', 'on_hold') OR (p.status = 'closed' AND as_of < current_date))
      AND (p.start_date IS NULL OR p.start_date <= as_of) AND (p.end_date IS NULL OR p.end_date >= as_of)
  ), staffed AS (
    -- employment covers D by its dates only: status is today's value, and people on leave still count
    SELECT e.id, e.person_id FROM employment e
    WHERE (e.hire_date IS NULL OR e.hire_date <= as_of) AND (e.termination_date IS NULL OR e.termination_date >= as_of)
  ), members AS (
    SELECT DISTINCT m.person_id, e.person_id AS member
    FROM managed m
    JOIN resource_assignment ra ON ra.project_id = m.project_id AND ra.booking_type = 'hard'
    JOIN staffed e ON e.id = ra.employment_id
    WHERE e.person_id <> m.person_id
      AND NOT EXISTS (SELECT 1 FROM resource_allocation al WHERE al.resource_assignment_id = ra.id
                      HAVING min(al.period_start) > as_of OR max(al.period_start) + 6 < as_of)
  ), reports AS (
    SELECT DISTINCT mgr.person_id, e.person_id AS member
    FROM assignment a
    JOIN staffed e ON e.id = a.employment_id
    JOIN staffed mgr ON mgr.id = a.manager_employment_id
    WHERE a.valid_during @> as_of AND upper_inf(a.recorded_during)
      AND e.person_id <> mgr.person_id
  ), people AS (
    SELECT person_id FROM managed UNION SELECT person_id FROM reports
  )
  SELECT pp.person_id,
         (SELECT count(*) FROM managed x WHERE x.person_id = pp.person_id)::int,
         (SELECT count(*) FROM reports x WHERE x.person_id = pp.person_id)::int,
         (SELECT count(*) FROM members x WHERE x.person_id = pp.person_id)::int,
         (SELECT count(*) FROM (SELECT member FROM reports x WHERE x.person_id = pp.person_id
                                UNION SELECT member FROM members x WHERE x.person_id = pp.person_id) u)::int
  FROM people pp
$f$;
COMMENT ON FUNCTION project_span(date) IS 'Project span (PSA-018): for a person P on a date D, the number of distinct people, other than P, whose project time or staffing P approves on D. A person counts when they are a member of at least one project that P manages on D. P manages a project on D when P is its project manager (the Project Manager role on the project in Workday), the project has a customer, and D is inside its start and end dates while it is active or on hold (a closed project counts only for dates before today, since status is today''s value). Internal projects with no customer are left out: everyone books time to them, so they say nothing about who leads whom. Members are the people with a confirmed (hard) booking on the project (Worker Projects - Directly Assigned, or named on a resource plan line) that covers D, meaning D falls within the weeks of its forecast hours when it has any, and whose employment covers D (hired on or before D, not terminated before D; people on leave still count). Soft bookings are proposals and do not count. The project manager approves the project time of every member (Enter Time routes project time to the Project Manager) and requests their staffing. A person on two or more of P''s projects counts once. Resource managers approve bookings into a resource pool, not a person''s work, so they are not counted. Line span is P''s direct reports on D (Worker''s Manager), counted while both employments cover D, and combined span is the distinct people in either set, so a direct report who is also a project member counts once.';

CREATE VIEW v_project_span WITH (security_invoker = true) AS SELECT * FROM project_span(current_date);
COMMENT ON VIEW v_project_span IS 'Project span (PSA-018): for a person P on a date D, the number of distinct people, other than P, whose project time or staffing P approves on D. A person counts when they are a member of at least one project that P manages on D. P manages a project on D when P is its project manager (the Project Manager role on the project in Workday), the project has a customer, and D is inside its start and end dates while it is active or on hold (a closed project counts only for dates before today, since status is today''s value). Internal projects with no customer are left out: everyone books time to them, so they say nothing about who leads whom. Members are the people with a confirmed (hard) booking on the project (Worker Projects - Directly Assigned, or named on a resource plan line) that covers D, meaning D falls within the weeks of its forecast hours when it has any, and whose employment covers D (hired on or before D, not terminated before D; people on leave still count). Soft bookings are proposals and do not count. The project manager approves the project time of every member (Enter Time routes project time to the Project Manager) and requests their staffing. A person on two or more of P''s projects counts once. Resource managers approve bookings into a resource pool, not a person''s work, so they are not counted. Line span is P''s direct reports on D (Worker''s Manager), counted while both employments cover D, and combined span is the distinct people in either set, so a direct report who is also a project member counts once.';
GRANT SELECT ON v_project_span TO core_app;
