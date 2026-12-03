-- PSA migration 0016 (PSA-011): staff a project by asking. A project manager opens a resource request (skills, dates,
-- hours a week); find_available_people nets each worker's weekly capacity against the bookings they already have and
-- their approved time off; propose_staffing ranks that shortlist by rules, with a reason per candidate, and writes
-- nothing; assign_resource shows the booking week by week (with any over-allocation) before it commits a soft booking
-- by the project manager, and only a resource manager makes a booking hard (confirm_booking). capacity_for returns the
-- bookings a time-off request over some dates would collide with, for HR's time-off flow.
--
-- Rules, so the same inputs always give the same answer and nothing depends on a model:
-- * Weeks start on Monday. A week's capacity is the worker's weekly_capacity_hours; approved leave takes a fifth of it
--   per weekday off; bookings are the resource_allocation hours for that week.
-- * A worker is available when, in every week of the window, booked + leave + the hours asked (a part week at either
--   end in proportion to its weekdays) stays within capacity.
--   So anyone already over 100%, or on approved leave for the period, is left out.
-- * skill_match is the mean over the required skills of least(1, worker level / required level), as in
--   rank_resource_request (PSA-010); with skills asked for, a worker with none of them is left out.
-- * Rank: skill_match, then the hours free in the tightest week, then employment id. A model may reword a reason;
--   it never changes the order (the reason text is complete without one).
-- * Leave always counts against availability, but only a resource manager or someone who may read the worker's
--   employment sees it as leave: for anyone else leave_days is null, a reason says nothing about leave, and the dry
--   run shows bookings and leave as one 'unavailable' figure.

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

ALTER TABLE resource_request ADD COLUMN hours_per_week numeric(6,2) CHECK (hours_per_week > 0 AND hours_per_week <= 80);
ALTER TABLE resource_request ADD COLUMN requested_by_person_id uuid REFERENCES person(id);
ALTER TABLE resource_request ADD COLUMN filled_at timestamptz;
COMMENT ON COLUMN resource_request.hours_per_week IS 'Hours a week the request asks for (PSA-011); 22.5 is three days of a 37.5-hour week.';
COMMENT ON COLUMN resource_request.requested_by_person_id IS 'Who opened the request (PSA-011).';
COMMENT ON COLUMN resource_request.filled_at IS 'When a resource manager confirmed a hard booking against it (PSA-011).';

ALTER TABLE resource_assignment ADD COLUMN start_date date;
ALTER TABLE resource_assignment ADD COLUMN end_date date;
ALTER TABLE resource_assignment ADD COLUMN hours_per_week numeric(6,2);
ALTER TABLE resource_assignment ADD COLUMN booked_by_person_id uuid REFERENCES person(id);
ALTER TABLE resource_assignment ADD COLUMN hard_booked_by_person_id uuid REFERENCES person(id);
ALTER TABLE resource_assignment ADD COLUMN hard_booked_at timestamptz;
ALTER TABLE resource_assignment ADD CONSTRAINT resource_assignment_dates_check CHECK (end_date >= start_date);
ALTER TABLE resource_assignment ADD CONSTRAINT resource_assignment_hard_by_check
  CHECK (hard_booked_by_person_id IS NULL OR booking_type = 'hard');
COMMENT ON COLUMN resource_assignment.start_date IS 'First day of the booking (PSA-011); null on bookings made before it.';
COMMENT ON COLUMN resource_assignment.end_date IS 'Last day of the booking (PSA-011).';
COMMENT ON COLUMN resource_assignment.hours_per_week IS 'Hours a week booked (PSA-011); resource_allocation holds them week by week.';
COMMENT ON COLUMN resource_assignment.booked_by_person_id IS 'Who made the booking (PSA-011).';
COMMENT ON COLUMN resource_assignment.hard_booked_by_person_id IS 'The resource manager who made it hard (PSA-011).';
COMMENT ON COLUMN resource_assignment.hard_booked_at IS 'When it was made hard (PSA-011).';

-- Is the signed-in person a resource manager?
CREATE FUNCTION is_resource_manager() RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT core_person_id() IS NOT NULL
     AND EXISTS (SELECT 1 FROM staffing_role s WHERE s.person_id = core_person_id() AND s.role = 'resource_manager')
$$;

-- May the signed-in person see this worker's leave? A resource manager, or someone who may read the worker's
-- employment (their manager, HR). Leave always counts against availability; only these people see it as leave.
CREATE FUNCTION may_see_leave(p_employment uuid) RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT is_resource_manager()
      OR coalesce((SELECT core_can(e.person_id, 'employment') FROM employment e WHERE e.id = p_employment), false)
$$;

-- Each worker's weeks in a window: capacity, hours booked, hours of approved leave and hours free.
CREATE FUNCTION staffing_weeks(p_from date, p_to date, p_employment uuid DEFAULT NULL)
  RETURNS TABLE (employment_id uuid, week_start date, window_days integer, capacity numeric, booked numeric,
                 leave_hours numeric, free numeric)
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  WITH w AS (
    SELECT g::date AS week_start,
           (SELECT count(*) FROM generate_series(greatest(g::date, p_from), least(g::date + 6, p_to), interval '1 day') d
             WHERE extract(isodow FROM d) < 6)::int AS window_days
    FROM generate_series(date_trunc('week', p_from), p_to, interval '7 days') g
  ), cand AS (
    SELECT DISTINCT sp.employment_id, sp.weekly_capacity_hours AS cap
    FROM v_staffing_profile sp
    WHERE sp.weekly_capacity_hours > 0 AND (p_employment IS NULL OR sp.employment_id = p_employment)
  ), booked AS (
    SELECT ra.employment_id, al.period_start, sum(al.hours) AS hours
    FROM resource_allocation al JOIN resource_assignment ra ON ra.id = al.resource_assignment_id
    WHERE al.period_start BETWEEN date_trunc('week', p_from)::date AND p_to
    GROUP BY ra.employment_id, al.period_start
  ), leave AS (
    SELECT lr.employment_id, date_trunc('week', d)::date AS week_start, count(*) AS days
    FROM leave_request lr, generate_series(greatest(lr.start_date, p_from), least(lr.end_date, p_to), interval '1 day') d
    WHERE lr.status = 'approved' AND lr.start_date <= p_to AND lr.end_date >= p_from AND extract(isodow FROM d) < 6
    GROUP BY lr.employment_id, date_trunc('week', d)::date
  )
  SELECT c.employment_id, w.week_start, w.window_days, c.cap, coalesce(b.hours, 0), round(c.cap / 5 * coalesce(l.days, 0), 2),
         round(c.cap - coalesce(b.hours, 0) - c.cap / 5 * coalesce(l.days, 0), 2)
  FROM cand c CROSS JOIN w
  LEFT JOIN booked b ON b.employment_id = c.employment_id AND b.period_start = w.week_start
  LEFT JOIN leave l ON l.employment_id = c.employment_id AND l.week_start = w.week_start
$$;

-- Who can be staffed: skills (a JSON list of {"skill", "min"}), dates and hours a week.
CREATE FUNCTION find_available_people(p_skills jsonb, p_from date, p_to date, p_hours_per_week numeric,
                                      p_project uuid DEFAULT NULL)
  RETURNS TABLE (employment_id uuid, name text, location text, skill_match numeric, skills jsonb,
                 free_hours_per_week numeric, peak_booked_pct numeric, leave_days integer)
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
BEGIN
  IF core_person_id() IS NULL OR NOT (is_resource_manager() OR (p_project IS NOT NULL AND runs_project(p_project))) THEN
    RAISE EXCEPTION 'find_available_people: for a resource manager, or the manager of the project named'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_from IS NULL OR p_to IS NULL OR p_to < p_from OR p_to - p_from > 366 THEN
    RAISE EXCEPTION 'find_available_people: give a start and an end date, at most a year apart' USING ERRCODE = '22023';
  END IF;
  IF p_hours_per_week IS NULL OR p_hours_per_week <= 0 OR p_hours_per_week > 80 THEN
    RAISE EXCEPTION 'find_available_people: hours a week must be more than 0 and at most 80' USING ERRCODE = '22023';
  END IF;
  IF jsonb_typeof(coalesce(p_skills, '[]')) <> 'array' OR EXISTS (
       SELECT 1 FROM jsonb_array_elements(coalesce(p_skills, '[]')) x
       WHERE coalesce(btrim(x->>'skill'), '') = '' OR jsonb_typeof(x->'min') IS DISTINCT FROM 'number'
          OR CASE WHEN jsonb_typeof(x->'min') = 'number' THEN (x->>'min')::numeric NOT BETWEEN 1 AND 5 ELSE true END) THEN
    RAISE EXCEPTION 'find_available_people: each skill needs a name and a min level of 1 to 5' USING ERRCODE = '22023';
  END IF;
  RETURN QUERY
  WITH wk AS (SELECT * FROM staffing_weeks(p_from, p_to)),
  fit AS (
    SELECT wk.employment_id, min(wk.free) AS free, max(wk.booked / wk.capacity) AS peak,
           round(sum(wk.leave_hours / (wk.capacity / 5)))::int AS leave_days
    FROM wk GROUP BY wk.employment_id
    HAVING bool_and(wk.booked + wk.leave_hours + p_hours_per_week * wk.window_days / 5.0 <= wk.capacity)
  ), req AS (
    SELECT x->>'skill' AS skill, (x->>'min')::numeric AS min_level FROM jsonb_array_elements(coalesce(p_skills, '[]')) x
  ), per_skill AS (
    SELECT f.employment_id, req.skill, req.min_level, ws.proficiency,
           least(1, coalesce(ws.proficiency, 0) / req.min_level) AS met
    FROM fit f CROSS JOIN req
    LEFT JOIN skill s ON lower(s.name) = lower(btrim(req.skill))
    LEFT JOIN worker_skill ws ON ws.employment_id = f.employment_id AND ws.skill_id = s.id
  ), sk AS (
    SELECT ps.employment_id, avg(ps.met) AS m,
           jsonb_agg(jsonb_build_object('skill', ps.skill, 'required', ps.min_level, 'worker', ps.proficiency,
                                        'met', ps.met >= 1) ORDER BY ps.skill) AS detail
    FROM per_skill ps GROUP BY ps.employment_id
  )
  SELECT f.employment_id, p.preferred_name, wp.location, round(coalesce(sk.m, 1), 4), coalesce(sk.detail, '[]'::jsonb),
         f.free, round(100 * f.peak, 1), CASE WHEN may_see_leave(f.employment_id) THEN f.leave_days END
  FROM fit f
  JOIN worker_profile wp ON wp.employment_id = f.employment_id
  JOIN employment e ON e.id = f.employment_id
  JOIN person p ON p.id = e.person_id
  LEFT JOIN sk ON sk.employment_id = f.employment_id
  WHERE sk.m IS NULL OR sk.m > 0
  ORDER BY coalesce(sk.m, 1) DESC, f.free DESC, f.employment_id;
END $$;

-- Hours a week a request asks for: its own figure, else its allocation share of a 37.5-hour week, else its hours
-- spread over its weeks.
CREATE FUNCTION resource_request_weekly_hours(rr resource_request) RETURNS numeric
  LANGUAGE sql IMMUTABLE AS $$
  SELECT round(coalesce(rr.hours_per_week, rr.pct_allocation / 100 * 37.5,
                        rr.hours / greatest(1, (rr.end_date - rr.start_date + 1) / 7.0)), 2)
$$;

-- Open a request for someone on a project.
CREATE FUNCTION open_resource_request(p_project uuid, p_role_code text, p_from date, p_to date, p_hours_per_week numeric,
                                      p_skills jsonb DEFAULT '[]', p_requirements text DEFAULT NULL) RETURNS uuid
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); rid uuid; role_id uuid;
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL OR NOT runs_project(p_project) THEN
    RAISE EXCEPTION 'open_resource_request: the project''s manager opens a request, as themselves'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- The same checks as the search, so a request that cannot be searched cannot be opened.
  PERFORM 1 FROM find_available_people(p_skills, p_from, p_to, p_hours_per_week, p_project) LIMIT 1;
  IF p_role_code IS NOT NULL THEN
    SELECT id INTO role_id FROM project_role WHERE code = p_role_code;
    IF role_id IS NULL THEN
      RAISE EXCEPTION 'open_resource_request: no project role %', p_role_code USING ERRCODE = '22023';
    END IF;
  END IF;
  INSERT INTO resource_request (project_id, project_role_id, status, start_date, end_date, hours_per_week, hours,
                                required_skills, requirements, requested_by_person_id)
  VALUES (p_project, role_id, 'open', p_from, p_to, p_hours_per_week,
          round(p_hours_per_week * ((p_to - p_from + 1) / 7.0), 2), coalesce(p_skills, '[]'), p_requirements, me)
  RETURNING id INTO rid;
  PERFORM core_insert_event('resource_request.opened', 'resource_request', rid, p_from,
    jsonb_build_object('project_id', p_project, 'from', p_from, 'to', p_to, 'hours_per_week', p_hours_per_week,
                       'skills', coalesce(p_skills, '[]')), NULL, NULL, NULL, NULL, NULL, NULL, NULL);
  RETURN rid;
END $$;

-- The ranked shortlist for a request, with a reason per candidate. Writes nothing.
CREATE FUNCTION propose_staffing(p_request uuid, p_limit integer DEFAULT 5)
  RETURNS TABLE (rank integer, employment_id uuid, name text, skill_match numeric, free_hours_per_week numeric,
                 reason text, factors jsonb)
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE rr resource_request; hrs numeric;
BEGIN
  SELECT * INTO rr FROM resource_request WHERE id = p_request;
  IF rr.id IS NULL OR NOT (is_resource_manager() OR runs_project(rr.project_id)) THEN
    RAISE EXCEPTION 'propose_staffing: no request % that is yours to staff', p_request USING ERRCODE = 'insufficient_privilege';
  END IF;
  hrs := resource_request_weekly_hours(rr);
  RETURN QUERY
  SELECT (row_number() OVER (ORDER BY f.skill_match DESC, f.free_hours_per_week DESC, f.employment_id))::int,
         f.employment_id, f.name, f.skill_match, f.free_hours_per_week,
         format('%s meets %s of %s required skills (%s); %s h a week free in the tightest week against %s h asked%s.',
                f.name,
                (SELECT count(*) FROM jsonb_array_elements(f.skills) s WHERE (s->>'met')::boolean),
                jsonb_array_length(f.skills),
                coalesce((SELECT string_agg(format('%s %s of %s', s->>'skill', coalesce(s->>'worker', 'none'), s->>'required'), ', '
                                            ORDER BY s->>'skill') FROM jsonb_array_elements(f.skills) s), 'no skills asked'),
                trim_scale(f.free_hours_per_week), trim_scale(hrs),
                CASE WHEN f.leave_days > 0 THEN format('; %s day%s of approved leave in the window', f.leave_days,
                                                       CASE WHEN f.leave_days = 1 THEN '' ELSE 's' END) ELSE '' END),
         jsonb_build_object('skills', f.skills, 'peak_booked_pct', f.peak_booked_pct, 'leave_days', f.leave_days,
                            'hours_asked', hrs, 'order', 'skill_match, then free hours in the tightest week, then id',
                            'ranked_by', 'rules_v1')
  FROM find_available_people(rr.required_skills, rr.start_date, rr.end_date, hrs, rr.project_id) f
  ORDER BY 1
  LIMIT greatest(1, least(coalesce(p_limit, 5), 20));
END $$;

-- Book a worker against a request. p_apply false (the default) returns the week-by-week diff and changes nothing.
-- A project manager books soft; only a resource manager books hard. Over-allocation is allowed but flagged in the
-- diff, and committing it writes a capacity.alert event.
CREATE FUNCTION assign_resource(p_request uuid, p_employment uuid, p_booking text DEFAULT 'soft', p_apply boolean DEFAULT false)
  RETURNS jsonb
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); rr resource_request; hrs numeric; weeks jsonb; over jsonb; diff jsonb; aid uuid;
        ev bigint; worker text; see_leave boolean;
BEGIN
  SELECT * INTO rr FROM resource_request WHERE id = p_request FOR UPDATE;
  IF me IS NULL OR rr.id IS NULL OR NOT (is_resource_manager() OR runs_project(rr.project_id)) THEN
    RAISE EXCEPTION 'assign_resource: no request % that is yours to staff', p_request USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_booking NOT IN ('soft', 'hard') THEN
    RAISE EXCEPTION 'assign_resource: a booking is soft or hard' USING ERRCODE = '22023';
  END IF;
  IF p_booking = 'hard' AND NOT is_resource_manager() THEN
    RAISE EXCEPTION 'assign_resource: only a resource manager makes a hard booking; book it soft and ask them to confirm'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF rr.status <> 'open' THEN
    RAISE EXCEPTION 'assign_resource: request % is %, not open', p_request, rr.status USING ERRCODE = '22023';
  END IF;
  SELECT p.preferred_name INTO worker FROM employment e JOIN person p ON p.id = e.person_id
   JOIN worker_profile wp ON wp.employment_id = e.id WHERE e.id = p_employment AND e.status = 'active';
  IF worker IS NULL THEN
    RAISE EXCEPTION 'assign_resource: no active worker %', p_employment USING ERRCODE = '22023';
  END IF;
  hrs := resource_request_weekly_hours(rr);
  see_leave := may_see_leave(p_employment);
  -- Each week: hours this booking adds (a part week in proportion to its weekdays), and the load after it.
  WITH w AS (
    SELECT s.week_start, s.capacity, s.booked, s.leave_hours,
           round(hrs * s.window_days / 5.0, 2) AS adds
    FROM staffing_weeks(rr.start_date, rr.end_date, p_employment) s
  )
  -- Someone who may not see the worker's leave gets one 'unavailable' figure (bookings and leave together) instead.
  SELECT jsonb_agg(CASE WHEN see_leave THEN jsonb_build_object('booked', booked, 'leave', leave_hours)
                        ELSE jsonb_build_object('unavailable', booked + leave_hours) END
                   || jsonb_build_object('week', week_start, 'capacity', capacity, 'adds', adds,
                                         'after', booked + leave_hours + adds,
                                         'pct', round(100 * (booked + leave_hours + adds) / capacity, 1)) ORDER BY week_start),
         coalesce(jsonb_agg(week_start ORDER BY week_start) FILTER (WHERE booked + leave_hours + adds > capacity), '[]')
    INTO weeks, over FROM w;
  diff := jsonb_build_object('request', p_request, 'project_id', rr.project_id, 'employment_id', p_employment,
                             'worker', worker, 'booking', p_booking, 'hours_per_week', hrs,
                             'from', rr.start_date, 'to', rr.end_date, 'weeks', weeks,
                             'over_allocated_weeks', over, 'capacity_alert', jsonb_array_length(over) > 0,
                             'request_status_after', CASE p_booking WHEN 'hard' THEN 'filled' ELSE 'soft_booked' END,
                             'applied', false);
  IF NOT coalesce(p_apply, false) THEN
    RETURN diff;
  END IF;
  IF core_via_agent() IS NOT NULL THEN
    RAISE EXCEPTION 'assign_resource: an agent may show the booking; a person commits it' USING ERRCODE = 'insufficient_privilege';
  END IF;
  INSERT INTO resource_assignment (resource_request_id, project_id, employment_id, project_role_id, booking_type, source,
                                   start_date, end_date, hours_per_week, booked_by_person_id,
                                   hard_booked_by_person_id, hard_booked_at)
  VALUES (p_request, rr.project_id, p_employment, rr.project_role_id, p_booking, 'manual', rr.start_date, rr.end_date, hrs, me,
          CASE WHEN p_booking = 'hard' THEN me END, CASE WHEN p_booking = 'hard' THEN now() END)
  RETURNING id INTO aid;
  INSERT INTO resource_allocation (resource_assignment_id, period_start, hours)
  SELECT aid, (x->>'week')::date, (x->>'adds')::numeric FROM jsonb_array_elements(weeks) x WHERE (x->>'adds')::numeric > 0;
  UPDATE resource_request SET status = CASE p_booking WHEN 'hard' THEN 'filled' ELSE 'soft_booked' END,
         filled_at = CASE WHEN p_booking = 'hard' THEN now() END, updated_at = now()
   WHERE id = p_request;
  ev := core_insert_event('assignment.changed', 'resource_assignment', aid, rr.start_date,
    jsonb_build_object('resource_request_id', p_request, 'project_id', rr.project_id, 'employment_id', p_employment,
                       'booking', p_booking, 'hours_per_week', hrs, 'from', rr.start_date, 'to', rr.end_date),
    NULL, NULL, NULL, NULL, NULL, NULL, NULL);
  IF p_booking = 'hard' THEN
    PERFORM core_insert_event('resource_request.filled', 'resource_request', p_request, rr.start_date,
      jsonb_build_object('project_id', rr.project_id, 'resource_assignment_id', aid, 'employment_id', p_employment),
      NULL, NULL, NULL, NULL, ev, NULL, NULL);
  END IF;
  IF jsonb_array_length(over) > 0 THEN
    PERFORM core_insert_event('capacity.alert', 'employment', p_employment, rr.start_date,
      jsonb_build_object('resource_assignment_id', aid, 'project_id', rr.project_id, 'weeks', over), NULL, NULL,
      'Booked over capacity', NULL, ev, NULL, NULL);
  END IF;
  RETURN diff || jsonb_build_object('applied', true, 'resource_assignment_id', aid);
END $$;

-- A resource manager makes a soft booking hard; the request is then filled.
CREATE FUNCTION confirm_booking(p_assignment uuid) RETURNS jsonb
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); ra resource_assignment; ev bigint;
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL OR NOT is_resource_manager() THEN
    RAISE EXCEPTION 'confirm_booking: a resource manager confirms a booking, as themselves' USING ERRCODE = 'insufficient_privilege';
  END IF;
  SELECT * INTO ra FROM resource_assignment WHERE id = p_assignment FOR UPDATE;
  IF ra.id IS NULL OR ra.booking_type <> 'soft' THEN
    RAISE EXCEPTION 'confirm_booking: no soft booking %', p_assignment USING ERRCODE = '22023';
  END IF;
  UPDATE resource_assignment SET booking_type = 'hard', hard_booked_by_person_id = me, hard_booked_at = now(), updated_at = now()
   WHERE id = p_assignment;
  ev := core_insert_event('assignment.changed', 'resource_assignment', p_assignment, coalesce(ra.start_date, current_date),
    jsonb_build_object('resource_request_id', ra.resource_request_id, 'project_id', ra.project_id,
                       'employment_id', ra.employment_id, 'booking', 'hard', 'hours_per_week', ra.hours_per_week,
                       'from', ra.start_date, 'to', ra.end_date),
    jsonb_build_object('booking', 'soft'), NULL, NULL, NULL, NULL, NULL, NULL);
  IF ra.resource_request_id IS NOT NULL THEN
    UPDATE resource_request SET status = 'filled', filled_at = now(), updated_at = now()
     WHERE id = ra.resource_request_id AND status IN ('open', 'soft_booked');
    IF FOUND THEN
      PERFORM core_insert_event('resource_request.filled', 'resource_request', ra.resource_request_id,
        coalesce(ra.start_date, current_date),
        jsonb_build_object('project_id', ra.project_id, 'resource_assignment_id', p_assignment, 'employment_id', ra.employment_id),
        NULL, NULL, NULL, NULL, ev, NULL, NULL);
    END IF;
  END IF;
  RETURN jsonb_build_object('resource_assignment_id', p_assignment, 'booking', 'hard', 'request_status', 'filled');
END $$;

-- The bookings a time-off request over these dates would collide with: for the worker themselves, a resource manager,
-- or someone who may read the worker's employment (their manager, HR).
CREATE FUNCTION capacity_for(p_employment uuid, p_from date, p_to date)
  RETURNS TABLE (project_code text, project_name text, booking_type text, week_start date, hours numeric,
                 resource_assignment_id uuid)
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE pid uuid;
BEGIN
  SELECT person_id INTO pid FROM employment WHERE id = p_employment;
  IF core_person_id() IS NULL OR pid IS NULL
     OR NOT (pid = core_person_id() OR is_resource_manager() OR core_can(pid, 'employment')) THEN
    RAISE EXCEPTION 'capacity_for: not your record to read' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_from IS NULL OR p_to IS NULL OR p_to < p_from THEN
    RAISE EXCEPTION 'capacity_for: give a start and an end date' USING ERRCODE = '22023';
  END IF;
  RETURN QUERY
  SELECT pj.code, pj.name, ra.booking_type, al.period_start, al.hours, ra.id
  FROM resource_allocation al
  JOIN resource_assignment ra ON ra.id = al.resource_assignment_id
  JOIN project pj ON pj.id = ra.project_id
  WHERE ra.employment_id = p_employment AND al.hours > 0
    AND al.period_start BETWEEN date_trunc('week', p_from)::date AND p_to
  ORDER BY al.period_start, pj.code;
END $$;

REVOKE ALL ON FUNCTION is_resource_manager(), may_see_leave(uuid), staffing_weeks(date, date, uuid),
  find_available_people(jsonb, date, date, numeric, uuid), resource_request_weekly_hours(resource_request),
  open_resource_request(uuid, text, date, date, numeric, jsonb, text), propose_staffing(uuid, integer),
  assign_resource(uuid, uuid, text, boolean), confirm_booking(uuid), capacity_for(uuid, date, date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION find_available_people(jsonb, date, date, numeric, uuid),
  open_resource_request(uuid, text, date, date, numeric, jsonb, text), propose_staffing(uuid, integer),
  assign_resource(uuid, uuid, text, boolean), confirm_booking(uuid), capacity_for(uuid, date, date) TO core_app;

COMMENT ON FUNCTION find_available_people(jsonb, date, date, numeric, uuid) IS 'PSA-011: workers with the skills and free hours for every week of a window, net of bookings and approved leave.';
COMMENT ON FUNCTION propose_staffing(uuid, integer) IS 'PSA-011: the ranked shortlist for a resource request with a reason per candidate; read-only and rule-based.';
COMMENT ON FUNCTION assign_resource(uuid, uuid, text, boolean) IS 'PSA-011: book a worker against a request; dry run by default with a week-by-week diff and any over-allocation.';
COMMENT ON FUNCTION confirm_booking(uuid) IS 'PSA-011: a resource manager makes a soft booking hard and fills its request.';
COMMENT ON FUNCTION capacity_for(uuid, date, date) IS 'PSA-011: the bookings a worker has in a date range, for the time-off flow to show collisions.';
