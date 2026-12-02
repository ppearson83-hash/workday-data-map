-- PSA migration 0006 (PSA-013): pre-filled timesheets and the missing-time list.
-- psa/prefill_week (apps/psa/act) writes draft time_entry rows from a worker's assignments (source ai_drafted) and,
-- when a calendar is connected, from calendar events (source calendar). Drafts are never submitted for the worker:
-- only psa/submit_timesheet, which the worker confirms, submits a week. Calendar drafts are removed in one action by
-- inserting one time_draft_removal row (the act write contract only inserts); its trigger deletes that week's draft
-- entries from that source. missing_time(period_start, period_end) lists, per project manager, the assigned workers
-- with no submitted or approved timesheet for a week in the period, so reminders go out before the billing run.

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

CREATE TABLE time_draft_removal (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  employment_id  uuid NOT NULL REFERENCES employment(id),
  period_start   date NOT NULL,
  period_end     date NOT NULL,
  source         text NOT NULL CHECK (source IN ('calendar', 'ai_drafted')),
  entry_count    integer NOT NULL CHECK (entry_count > 0),
  removed_at     timestamptz NOT NULL DEFAULT now(),
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now(),
  CHECK (period_end >= period_start AND period_end - period_start <= 6)
);
COMMENT ON TABLE time_draft_removal IS 'One row each time a worker removes the pre-filled drafts of one source from a week (PSA-013). Inserting it deletes those draft entries. Workday: no catalog table (gap).';
CREATE INDEX time_draft_removal_emp_idx ON time_draft_removal (employment_id, period_start);

CREATE FUNCTION apply_time_draft_removal() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE removed integer;
BEGIN
  DELETE FROM time_entry
   WHERE employment_id = NEW.employment_id AND status = 'draft' AND source = NEW.source
     AND work_date BETWEEN NEW.period_start AND NEW.period_end;
  GET DIAGNOSTICS removed = ROW_COUNT;
  IF removed <> NEW.entry_count THEN
    RAISE EXCEPTION 'the week of % has % % drafts, not the % that were previewed', NEW.period_start, removed, NEW.source, NEW.entry_count
      USING ERRCODE = '40001';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_time_draft_removal_apply BEFORE INSERT ON time_draft_removal
  FOR EACH ROW EXECUTE FUNCTION apply_time_draft_removal();
CREATE TRIGGER trg_time_draft_removal_updated BEFORE UPDATE ON time_draft_removal
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();

ALTER TABLE time_draft_removal ENABLE ROW LEVEL SECURITY;
ALTER TABLE time_draft_removal FORCE ROW LEVEL SECURITY;
GRANT SELECT, INSERT ON time_draft_removal TO core_app;

-- Who is expected to send time for a week: a confirmed (hard) booking on a project with a customer that is active or on
-- hold and whose dates overlap the week, where the booking has forecast hours that week or no forecast at all, and
-- the worker's employment overlaps the week and they are not away (a full-day unavailability) every working day. The
-- project manager is not listed against their own project. A week is sent when its timesheet is submitted or approved,
-- or its submission is waiting for the project manager. Status is today's value, as in project_span (0005).
CREATE FUNCTION missing_time(period_start date, period_end date)
  RETURNS TABLE (manager_person_id uuid, project_id uuid, project_code text, employment_id uuid, worker_number text, week_start date)
  LANGUAGE sql STABLE SET search_path FROM CURRENT AS $f$
  WITH weeks AS (
    SELECT w::date AS ws, w::date + 6 AS we
    FROM generate_series(date_trunc('week', missing_time.period_start::timestamp), missing_time.period_end::timestamp, interval '7 days') w
  )
  SELECT DISTINCT p.manager_person_id, p.id, p.code, e.id, e.worker_number, wk.ws
  FROM weeks wk
  JOIN project p ON p.customer_id IS NOT NULL AND p.status IN ('active', 'on_hold')
       AND (p.start_date IS NULL OR p.start_date <= wk.we) AND (p.end_date IS NULL OR p.end_date >= wk.ws)
  JOIN resource_assignment ra ON ra.project_id = p.id AND ra.booking_type = 'hard'
  JOIN employment e ON e.id = ra.employment_id
       AND (e.hire_date IS NULL OR e.hire_date <= wk.we) AND (e.termination_date IS NULL OR e.termination_date >= wk.ws)
  WHERE p.manager_person_id IS DISTINCT FROM e.person_id
    AND (NOT EXISTS (SELECT 1 FROM resource_allocation al WHERE al.resource_assignment_id = ra.id)
         OR EXISTS (SELECT 1 FROM resource_allocation al WHERE al.resource_assignment_id = ra.id
                     AND al.period_start BETWEEN wk.ws AND wk.we AND al.hours > 0))
    AND NOT EXISTS (SELECT 1 FROM timesheet t WHERE t.employment_id = e.id AND t.period_start = wk.ws
                     AND t.status IN ('submitted', 'approved'))
    -- a submission waiting for the project manager has been sent (it lives in bp_instance until they decide)
    AND NOT EXISTS (SELECT 1 FROM bp_instance b CROSS JOIN LATERAL jsonb_array_elements(coalesce(b.input->'planned_changes', '[]')) c
                     WHERE b.bp_type = 'enter_time' AND b.subject_type = 'employment' AND b.subject_id = e.id
                       AND b.status IN ('draft', 'in_progress') AND c->>'table' = 'timesheet_submission'
                       AND (c->'row'->>'period_start')::date = wk.ws)
    -- nor is anyone away for every working day of the week
    AND EXISTS (SELECT 1 FROM generate_series(wk.ws, wk.ws + 4, interval '1 day') d
                 WHERE NOT EXISTS (SELECT 1 FROM worker_unavailability u WHERE u.employment_id = e.id
                                    AND d::date BETWEEN u.start_date AND u.end_date AND u.hours_per_day IS NULL))
$f$;
COMMENT ON FUNCTION missing_time(date, date) IS 'PSA-013: per project manager, the assigned workers with no submitted or approved timesheet for a week in the period (one row per project, worker and week).';
GRANT EXECUTE ON FUNCTION missing_time(date, date) TO core_app;
