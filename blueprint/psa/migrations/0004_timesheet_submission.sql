-- PSA migration 0004 (PSA-002): submitting a week of time.
-- log_time writes the worker's own time_entry rows as drafts. submit_timesheet writes one timesheet_submission row;
-- the act write contract (mcp/act, AI-002) only inserts, so this trigger does the rest in the same transaction:
-- it opens or reopens the week's timesheet as submitted and moves that week's draft entries onto it as submitted.
-- A week already submitted or approved cannot be submitted again; the command says so before it gets here.

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

CREATE TABLE timesheet_submission (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  employment_id  uuid NOT NULL REFERENCES employment(id),
  period_start   date NOT NULL,
  period_end     date NOT NULL,
  timesheet_id   uuid REFERENCES timesheet(id),            -- set by the trigger
  entry_count    integer NOT NULL CHECK (entry_count > 0),
  total_hours    numeric(8,2) NOT NULL CHECK (total_hours > 0),
  submitted_at   timestamptz NOT NULL DEFAULT now(),
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now(),
  CHECK (period_end >= period_start AND period_end - period_start <= 6)
);
COMMENT ON TABLE timesheet_submission IS 'One row each time a worker submits a week of time (PSA-002). Inserting it marks the week''s timesheet and draft entries submitted. Workday: Enter Time business process event (no catalog table: gap).';
CREATE INDEX timesheet_submission_emp_idx ON timesheet_submission (employment_id, period_start);

CREATE FUNCTION apply_timesheet_submission() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE ts timesheet; moved integer;
BEGIN
  SELECT * INTO ts FROM timesheet WHERE employment_id = NEW.employment_id AND period_start = NEW.period_start FOR UPDATE;
  IF FOUND AND ts.status IN ('submitted', 'approved') THEN
    RAISE EXCEPTION 'the timesheet for the week of % is already %', NEW.period_start, ts.status USING ERRCODE = '23514';
  END IF;
  IF FOUND THEN
    UPDATE timesheet SET status = 'submitted', submitted_at = NEW.submitted_at, period_end = greatest(period_end, NEW.period_end),
           approved_by_person_id = NULL, approved_at = NULL, updated_at = now()
     WHERE id = ts.id;
  ELSE
    INSERT INTO timesheet (employment_id, period_start, period_end, status, submitted_at)
    VALUES (NEW.employment_id, NEW.period_start, NEW.period_end, 'submitted', NEW.submitted_at) RETURNING * INTO ts;
  END IF;
  UPDATE time_entry SET timesheet_id = ts.id, status = 'submitted', updated_at = now()
   WHERE employment_id = NEW.employment_id AND status = 'draft' AND work_date BETWEEN NEW.period_start AND NEW.period_end;
  GET DIAGNOSTICS moved = ROW_COUNT;
  IF moved <> NEW.entry_count THEN
    RAISE EXCEPTION 'the week of % has % draft entries, not the % that were previewed', NEW.period_start, moved, NEW.entry_count
      USING ERRCODE = '40001';
  END IF;
  NEW.timesheet_id := ts.id;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_timesheet_submission_apply BEFORE INSERT ON timesheet_submission
  FOR EACH ROW EXECUTE FUNCTION apply_timesheet_submission();
CREATE TRIGGER trg_timesheet_submission_updated BEFORE UPDATE ON timesheet_submission
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();

ALTER TABLE timesheet_submission ENABLE ROW LEVEL SECURITY;
ALTER TABLE timesheet_submission FORCE ROW LEVEL SECURITY;
GRANT SELECT, INSERT ON timesheet_submission TO core_app;
