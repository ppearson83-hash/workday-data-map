-- PSA migration 0003 (PSA-010): a worker-owned skills profile that staffing can read and explain.
-- Workers keep their own skills (level, source, last confirmed); a resource manager may also edit them; every
-- change is an event_log row. Closing a project suggests the skills it used to its members, pending until each
-- worker accepts or rejects. Staffing reads one view, v_staffing_profile, which carries no compensation, bank,
-- gov_id or special-category column and no leave reasons or notes. Every ranking of a worker for a resource
-- request is kept with its skill and availability factors, so the worker can see why.
-- The functions take the acting person explicitly until SEC-005 maps the signed-in user to a person (SEC-001);
-- they are SECURITY DEFINER so they work under deny-by-default row-level security, and they check the actor.
-- Their search_path is fixed FROM CURRENT at creation (psa, then wherever the core lives, then pg_temp named last),
-- so a caller cannot shadow a table with a temporary one: without pg_temp in the list Postgres searches it first.

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

-- Skill levels: 1 aware, 2 practised with help, 3 independent, 4 leads others, 5 recognised expert.
ALTER TABLE worker_skill ADD COLUMN last_confirmed_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE worker_skill ADD COLUMN changed_by_person_id uuid REFERENCES person(id);
ALTER TABLE worker_skill DROP CONSTRAINT worker_skill_source_check;
ALTER TABLE worker_skill ADD CONSTRAINT worker_skill_source_check
  CHECK (source IN ('self','manager','inferred_ai','project_suggestion'));
COMMENT ON COLUMN worker_skill.proficiency IS 'Level 1 aware, 2 practised with help, 3 independent, 4 leads others, 5 recognised expert.';
COMMENT ON COLUMN worker_skill.last_confirmed_at IS 'When the worker (or a resource manager) last confirmed this skill; staffing shows its age.';

-- Who may edit other people's skills. Until SEC-005 roles exist this is PSA's own small list.
CREATE TABLE staffing_role (
  person_id   uuid NOT NULL REFERENCES person(id),
  role        text NOT NULL CHECK (role IN ('resource_manager')),
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (person_id, role)
);
COMMENT ON TABLE staffing_role IS 'People who may edit any worker''s skills (resource managers). Replaced by SEC-005 role grants. Workday: resource_pool (owner and manager columns) - no catalog table for staffing roles.';

-- Skills a project exercised, so closing it can suggest them to its members.
CREATE TABLE project_skill (
  project_id  uuid NOT NULL REFERENCES project(id) ON DELETE CASCADE,
  skill_id    uuid NOT NULL REFERENCES skill(id),
  proficiency smallint NOT NULL CHECK (proficiency BETWEEN 1 AND 5),   -- the level the work called for
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (project_id, skill_id)
);
COMMENT ON TABLE project_skill IS 'Skills a project used, at the level it called for; the source of skill suggestions when the project closes. Workday: project (no skills in the catalog: gap).';

CREATE TABLE skill_suggestion (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  employment_id uuid NOT NULL REFERENCES employment(id) ON DELETE CASCADE,
  skill_id      uuid NOT NULL REFERENCES skill(id),
  proficiency   smallint NOT NULL CHECK (proficiency BETWEEN 1 AND 5),
  project_id    uuid REFERENCES project(id),
  reason        text NOT NULL,                         -- shown to the worker: why this is suggested
  status        text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','accepted','rejected')),
  decided_at    timestamptz,
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (employment_id, skill_id, project_id)
);
COMMENT ON TABLE skill_suggestion IS 'A skill suggested to a worker (from a closed project), pending until the worker accepts or rejects it; nothing reaches worker_skill without that. Workday: none (gap).';

CREATE TABLE staffing_ranking (
  id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  resource_request_id  uuid NOT NULL REFERENCES resource_request(id) ON DELETE CASCADE,
  employment_id        uuid NOT NULL REFERENCES employment(id) ON DELETE CASCADE,
  rank                 integer NOT NULL,
  score                numeric(6,4) NOT NULL,
  skill_factor         numeric(6,4) NOT NULL,          -- 0-1: how well the worker's skills meet required_skills
  availability_factor  numeric(6,4) NOT NULL,          -- 0-1: share of the requested hours the worker has free
  factors              jsonb NOT NULL DEFAULT '{}',    -- per-skill detail: required level, worker level, met
  ranked_by            text NOT NULL,                  -- 'rules_v1' or an agent name (SEC-001)
  ranked_at            timestamptz NOT NULL DEFAULT now(),
  created_at           timestamptz NOT NULL DEFAULT now(),
  updated_at           timestamptz NOT NULL DEFAULT now(),
  UNIQUE (resource_request_id, employment_id, ranked_at)
);
COMMENT ON TABLE staffing_ranking IS 'Every time a worker was ranked for a resource request, with the skill and availability factors used, so the worker can see why. Workday: none (staffing suggestions are not stored in the catalog: gap).';

-- The one thing staffing reads about a person. Columns come only from internal and employment classed columns:
-- no cost rate (compensation), no bank, gov_id or special-category data, no leave reasons, no notes.
CREATE VIEW v_staffing_profile WITH (security_invoker = true) AS
SELECT wp.employment_id, p.preferred_name, wp.location, wp.weekly_capacity_hours, ws.skill_id, s.name AS skill,
       ws.proficiency, ws.source, ws.last_confirmed_at
FROM worker_profile wp
JOIN employment e ON e.id = wp.employment_id
JOIN person p ON p.id = e.person_id
LEFT JOIN worker_skill ws ON ws.employment_id = wp.employment_id
LEFT JOIN skill s ON s.id = ws.skill_id
WHERE e.status = 'active';
COMMENT ON VIEW v_staffing_profile IS 'What staffing may read about a worker: name, location, capacity and skills. A test checks every column against the sensitivity register (PSA-010).';

CREATE FUNCTION may_edit_skills(actor uuid, target_employment uuid) RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT EXISTS (SELECT 1 FROM employment e WHERE e.id = target_employment AND e.person_id = actor)
      OR EXISTS (SELECT 1 FROM staffing_role r WHERE r.person_id = actor AND r.role = 'resource_manager')
$$;

-- Add or change a skill. A worker's own edit is source 'self'; a resource manager's is 'manager'. Names match the
-- shared skill list ignoring case; only a resource manager may add a new skill to that list, so a typo by a worker
-- cannot create a skill that staffing requests never match.
CREATE FUNCTION set_skill(actor uuid, target_employment uuid, skill_name text, level smallint) RETURNS void
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE sid uuid; sname text; prev jsonb; own boolean;
BEGIN
  IF NOT may_edit_skills(actor, target_employment) THEN
    RAISE EXCEPTION 'person % may not edit the skills of employment %', actor, target_employment USING ERRCODE = '42501';
  END IF;
  IF level IS NULL OR level NOT BETWEEN 1 AND 5 THEN
    RAISE EXCEPTION 'skill level must be 1 to 5, not %', level USING ERRCODE = '22023';
  END IF;
  own := EXISTS (SELECT 1 FROM employment WHERE id = target_employment AND person_id = actor);
  SELECT id, name INTO sid, sname FROM skill WHERE lower(name) = lower(btrim(skill_name)) ORDER BY name LIMIT 1;
  IF sid IS NULL THEN
    IF NOT EXISTS (SELECT 1 FROM staffing_role r WHERE r.person_id = actor AND r.role = 'resource_manager') THEN
      RAISE EXCEPTION 'unknown skill %: ask a resource manager to add it to the skill list', skill_name USING ERRCODE = '22023';
    END IF;
    INSERT INTO skill (name) VALUES (btrim(skill_name)) RETURNING id, name INTO sid, sname;
  END IF;
  SELECT to_jsonb(w) INTO prev FROM worker_skill w WHERE employment_id = target_employment AND skill_id = sid;
  INSERT INTO worker_skill (employment_id, skill_id, proficiency, source, last_confirmed_at, changed_by_person_id)
  VALUES (target_employment, sid, level, CASE WHEN own THEN 'self' ELSE 'manager' END, now(), actor)
  ON CONFLICT (employment_id, skill_id) DO UPDATE
    SET proficiency = excluded.proficiency, source = excluded.source, last_confirmed_at = now(),
        changed_by_person_id = actor, updated_at = now();
  INSERT INTO event_log (event_type, subject_type, subject_id, payload, previous, actor_person_id)
  VALUES (CASE WHEN prev IS NULL THEN 'skill.added' ELSE 'skill.changed' END, 'employment', target_employment,
          jsonb_build_object('skill', sname, 'proficiency', level), prev, actor);
END $$;

CREATE FUNCTION remove_skill(actor uuid, target_employment uuid, skill_name text) RETURNS void
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE prev jsonb; sname text;
BEGIN
  IF NOT may_edit_skills(actor, target_employment) THEN
    RAISE EXCEPTION 'person % may not edit the skills of employment %', actor, target_employment USING ERRCODE = '42501';
  END IF;
  SELECT name INTO sname FROM skill WHERE lower(name) = lower(btrim(skill_name)) ORDER BY name LIMIT 1;
  DELETE FROM worker_skill w USING skill s
   WHERE w.skill_id = s.id AND s.name = sname AND w.employment_id = target_employment
  RETURNING to_jsonb(w) INTO prev;
  IF prev IS NOT NULL THEN
    INSERT INTO event_log (event_type, subject_type, subject_id, payload, previous, actor_person_id)
    VALUES ('skill.removed', 'employment', target_employment, jsonb_build_object('skill', sname), prev, actor);
  END IF;
END $$;

-- Close a project and suggest its skills to everyone assigned to it who does not already hold them at that level.
-- Only the project's manager or a resource manager may close it, and only an open project can be closed.
CREATE FUNCTION close_project(actor uuid, target_project uuid) RETURNS integer
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE n integer;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM project WHERE id = target_project AND manager_person_id = actor)
     AND NOT EXISTS (SELECT 1 FROM staffing_role r WHERE r.person_id = actor AND r.role = 'resource_manager') THEN
    RAISE EXCEPTION 'person % may not close project %', actor, target_project USING ERRCODE = '42501';
  END IF;
  UPDATE project SET status = 'closed', updated_at = now() WHERE id = target_project AND status <> 'closed';
  IF NOT FOUND THEN
    RAISE EXCEPTION 'project % does not exist or is already closed', target_project USING ERRCODE = '22023';
  END IF;
  INSERT INTO event_log (event_type, subject_type, subject_id, payload, actor_person_id)
  VALUES ('project.closed', 'project', target_project, '{}', actor);
  INSERT INTO skill_suggestion (employment_id, skill_id, proficiency, project_id, reason)
  SELECT DISTINCT ra.employment_id, ps.skill_id, ps.proficiency, ps.project_id,
         'You worked on ' || pj.code || ' (' || pj.name || '), which used ' || s.name || ' at level ' || ps.proficiency || '.'
  FROM resource_assignment ra
  JOIN project pj ON pj.id = ra.project_id
  JOIN project_skill ps ON ps.project_id = ra.project_id
  JOIN skill s ON s.id = ps.skill_id
  LEFT JOIN worker_skill ws ON ws.employment_id = ra.employment_id AND ws.skill_id = ps.skill_id
  WHERE ra.project_id = target_project AND (ws.proficiency IS NULL OR ws.proficiency < ps.proficiency)
  ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;

-- Only the worker decides on their own suggestions. Accepting never lowers a level the worker already holds: if they
-- have since reached the suggested level or above, the skill is just confirmed at its current level.
CREATE FUNCTION decide_skill_suggestion(actor uuid, suggestion uuid, accept boolean) RETURNS void
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE sg skill_suggestion; sname text; cur smallint;
BEGIN
  SELECT * INTO sg FROM skill_suggestion WHERE id = suggestion AND status = 'pending' FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'no pending suggestion %', suggestion; END IF;
  IF NOT EXISTS (SELECT 1 FROM employment WHERE id = sg.employment_id AND person_id = actor) THEN
    RAISE EXCEPTION 'only the worker can accept or reject their suggested skills' USING ERRCODE = '42501';
  END IF;
  UPDATE skill_suggestion SET status = CASE WHEN accept THEN 'accepted' ELSE 'rejected' END,
         decided_at = now(), updated_at = now() WHERE id = suggestion;
  IF accept THEN
    SELECT name INTO sname FROM skill WHERE id = sg.skill_id;
    SELECT proficiency INTO cur FROM worker_skill WHERE employment_id = sg.employment_id AND skill_id = sg.skill_id;
    PERFORM set_skill(actor, sg.employment_id, sname, greatest(cur, sg.proficiency));
    IF cur IS NULL OR cur < sg.proficiency THEN
      UPDATE worker_skill SET source = 'project_suggestion' WHERE employment_id = sg.employment_id AND skill_id = sg.skill_id;
    END IF;
  ELSE
    INSERT INTO event_log (event_type, subject_type, subject_id, payload, actor_person_id)
    VALUES ('skill.suggestion_rejected', 'employment', sg.employment_id,
            jsonb_build_object('suggestion_id', suggestion, 'skill_id', sg.skill_id), actor);
  END IF;
END $$;

-- Everything a worker was ranked for, with the factors used. A worker sees only their own rankings.
CREATE FUNCTION my_rankings(actor uuid)
  RETURNS TABLE (resource_request_id uuid, project_code text, project_role text, rank integer, score numeric,
                 skill_factor numeric, availability_factor numeric, factors jsonb, ranked_by text, ranked_at timestamptz)
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT r.resource_request_id, pj.code, pr.name, r.rank, r.score, r.skill_factor, r.availability_factor, r.factors,
         r.ranked_by, r.ranked_at
  FROM staffing_ranking r
  JOIN employment e ON e.id = r.employment_id AND e.person_id = actor
  JOIN resource_request rr ON rr.id = r.resource_request_id
  JOIN project pj ON pj.id = rr.project_id
  LEFT JOIN project_role pr ON pr.id = rr.project_role_id
  ORDER BY r.ranked_at DESC, pj.code
$$;

-- Rank workers for a resource request by rules (no AI): skill_factor is the mean over required_skills of
-- least(1, worker level / required level); availability_factor is the share of the request window the worker has
-- free after allocations already booked. score = 0.7 x skill + 0.3 x availability. Keeps the top 10 with factors.
CREATE FUNCTION rank_resource_request(request uuid, ranked_by text DEFAULT 'rules_v1') RETURNS integer
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE rr resource_request; n integer; weeks numeric; at timestamptz := clock_timestamp();
BEGIN
  SELECT * INTO rr FROM resource_request WHERE id = request;
  IF NOT FOUND THEN RAISE EXCEPTION 'no resource request %', request; END IF;
  IF jsonb_typeof(coalesce(rr.required_skills, '[]')) <> 'array' OR EXISTS (
       SELECT 1 FROM jsonb_array_elements(coalesce(rr.required_skills, '[]')) x
       WHERE coalesce(btrim(x->>'skill'), '') = '' OR jsonb_typeof(x->'min') IS DISTINCT FROM 'number'
          OR CASE WHEN jsonb_typeof(x->'min') = 'number' THEN (x->>'min')::numeric NOT BETWEEN 1 AND 5 ELSE true END) THEN
    RAISE EXCEPTION 'resource request % has a required skill without a name or a min level of 1 to 5', request
      USING ERRCODE = '22023';
  END IF;
  weeks := greatest(1, (rr.end_date - rr.start_date + 1) / 7.0);
  WITH req AS (
    SELECT x->>'skill' AS skill, (x->>'min')::numeric AS min_level
    FROM jsonb_array_elements(coalesce(rr.required_skills, '[]')) x
  ), cand AS (
    SELECT sp.employment_id, sp.weekly_capacity_hours AS cap
    FROM (SELECT DISTINCT employment_id, weekly_capacity_hours FROM v_staffing_profile) sp
  ), per_skill AS (
    SELECT c.employment_id, req.skill, req.min_level, ws.proficiency,
           least(1, coalesce(ws.proficiency, 0) / req.min_level) AS met
    FROM cand c CROSS JOIN req
    LEFT JOIN skill s ON lower(s.name) = lower(btrim(req.skill))
    LEFT JOIN worker_skill ws ON ws.employment_id = c.employment_id AND ws.skill_id = s.id
  ), skills AS (
    SELECT employment_id, avg(met) AS skill_factor,
           jsonb_agg(jsonb_build_object('skill', skill, 'required', min_level, 'worker', proficiency, 'met', met >= 1)
                     ORDER BY skill) AS detail
    FROM per_skill GROUP BY employment_id
  ), booked AS (
    SELECT ra.employment_id, sum(al.hours) AS hours
    FROM resource_allocation al JOIN resource_assignment ra ON ra.id = al.resource_assignment_id
    WHERE al.period_start BETWEEN rr.start_date AND rr.end_date
    GROUP BY ra.employment_id
  ), scored AS (
    SELECT c.employment_id, coalesce(sk.skill_factor, 1) AS skill_factor,
           greatest(0, 1 - coalesce(b.hours, 0) / nullif(c.cap * weeks, 0)) AS availability_factor,
           coalesce(sk.detail, '[]') AS detail, coalesce(b.hours, 0) AS booked_hours
    FROM cand c LEFT JOIN skills sk USING (employment_id) LEFT JOIN booked b USING (employment_id)
  ), ranked AS (
    SELECT *, round(0.7 * skill_factor + 0.3 * availability_factor, 4) AS score,
           row_number() OVER (ORDER BY 0.7 * skill_factor + 0.3 * availability_factor DESC, employment_id) AS rnk
    FROM scored
  )
  INSERT INTO staffing_ranking (resource_request_id, employment_id, rank, score, skill_factor, availability_factor,
                                factors, ranked_by, ranked_at)
  SELECT request, employment_id, rnk, score, round(skill_factor, 4), round(availability_factor, 4),
         jsonb_build_object('skills', detail, 'booked_hours_in_window', booked_hours, 'window_weeks', round(weeks, 2),
                            'weights', jsonb_build_object('skill', 0.7, 'availability', 0.3)),
         ranked_by, at
  FROM ranked WHERE rnk <= 10;
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;

-- project.status gains 'closed' for close_project (it already allows it); keep updated_at triggers and RLS current.
DO $$ DECLARE t text; BEGIN
  FOR t IN SELECT c.relname FROM pg_class c WHERE c.relnamespace = 'psa'::regnamespace AND c.relkind = 'r'
             AND c.relname IN ('staffing_role','project_skill','skill_suggestion','staffing_ranking') LOOP
    EXECUTE format('CREATE TRIGGER trg_%1$s_updated BEFORE UPDATE ON psa.%1$I FOR EACH ROW EXECUTE FUNCTION set_updated_at()', t);
    EXECUTE format('ALTER TABLE psa.%I ENABLE ROW LEVEL SECURITY', t);
  END LOOP;
  -- Every new table points at a person or employment except project_skill.
  ALTER TABLE psa.staffing_role FORCE ROW LEVEL SECURITY;
  ALTER TABLE psa.skill_suggestion FORCE ROW LEVEL SECURITY;
  ALTER TABLE psa.staffing_ranking FORCE ROW LEVEL SECURITY;
END $$;
GRANT SELECT, INSERT, UPDATE, DELETE ON staffing_role, project_skill, skill_suggestion, staffing_ranking TO core_app;
GRANT SELECT ON v_staffing_profile TO core_app;
REVOKE EXECUTE ON FUNCTION may_edit_skills(uuid, uuid), set_skill(uuid, uuid, text, smallint), remove_skill(uuid, uuid, text),
  close_project(uuid, uuid), decide_skill_suggestion(uuid, uuid, boolean), my_rankings(uuid),
  rank_resource_request(uuid, text) FROM PUBLIC;
-- The functions take the actor as an argument, so no application role may call them until SEC-005 can pass the
-- signed-in person itself; granting EXECUTE before then would let a caller act as anyone.
