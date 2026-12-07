-- PSA migration 0022 (PSA-022): receipt files kept in private storage and hashed on the server.
--
-- Before this, an expense line held only a SHA-256 and receipt text that the caller supplied, so a caller could claim
-- a receipt that does not exist or does not match, and nobody could open it. Now:
-- * expense_upload_receipt stores the file in expense_receipt (private: row security on, no grant to any app role,
--   reached only through the functions below). The server computes the SHA-256 and the size in a trigger, so no
--   caller value is ever taken for them. A text receipt (an e-receipt) is read as UTF-8 text on the server; a PDF or
--   an image keeps no text, and its values come from an OCR adapter's proposal or by hand.
-- * expense_propose_line takes the stored receipt's id instead of text and a hash: the old (uuid, text, text, jsonb)
--   version is dropped, so a caller hash or caller receipt text is refused outright.
-- * A line counts as backed by a receipt (expense_has_receipt, used by the receipt rule) only when its stored file
--   still hashes to the line's recorded SHA-256. A line whose file is missing or does not match fails the receipt
--   rule before submit, and expense_receipt_mismatches lists every such line for a billing or security admin.
-- * expense_open_receipt returns the file to the worker who claims it, the manager sampling the claim under rule
--   R-EXP-001 (the psa_expense_rule_review task) or the person deciding it (the approval task). Nobody else, and
--   never an agent. Every open is written to expense_receipt_open, which is append-only.
-- * Receipt files never leave the database: no file or receipt text is written to the repository or the public site
--   (SEC-003). Tests build their receipts from synthetic text at run time.
DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

CREATE TABLE expense_receipt (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  expense_report_id uuid NOT NULL REFERENCES expense_report(id),
  uploaded_by       uuid NOT NULL REFERENCES person(id),
  uploaded_via_agent text,
  file_name         text CHECK (length(file_name) <= 255),
  media_type        text NOT NULL CHECK (media_type IN ('application/pdf', 'image/jpeg', 'image/png', 'text/plain')),
  file              bytea NOT NULL,
  byte_size         integer NOT NULL,
  sha256            text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  text_read         text,
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (expense_report_id, sha256)
);
COMMENT ON TABLE expense_receipt IS 'PSA-022: receipt files in private storage, one row per file per report; the SHA-256 and size are computed here, never taken from a caller. Read only through expense_open_receipt. Workday: expense receipt attachments (no catalog table: gap).';
COMMENT ON COLUMN expense_receipt.id IS 'Surrogate key.';
COMMENT ON COLUMN expense_receipt.expense_report_id IS 'The report the receipt was uploaded to.';
COMMENT ON COLUMN expense_receipt.uploaded_by IS 'The signed-in person who uploaded it (the worker claiming).';
COMMENT ON COLUMN expense_receipt.uploaded_via_agent IS 'The agent that uploaded it for the worker, if any.';
COMMENT ON COLUMN expense_receipt.file_name IS 'The file name as uploaded; shown only, never used as a path.';
COMMENT ON COLUMN expense_receipt.media_type IS 'PDF, JPEG, PNG or plain text, checked against the file''s first bytes.';
COMMENT ON COLUMN expense_receipt.file IS 'The receipt file itself (at most 5 MB).';
COMMENT ON COLUMN expense_receipt.byte_size IS 'The file size in bytes, computed on the server.';
COMMENT ON COLUMN expense_receipt.sha256 IS 'SHA-256 of the file in lower-case hex, computed on the server.';
COMMENT ON COLUMN expense_receipt.text_read IS 'The text the server read from a plain-text receipt; null for a PDF or an image.';
COMMENT ON COLUMN expense_receipt.created_at IS 'When it was uploaded.';
CREATE INDEX ix_expense_receipt_sha ON expense_receipt (sha256);

-- The server computes the hash and size from the bytes on every insert, whatever the insert says.
CREATE FUNCTION expense_receipt_fingerprint() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  NEW.sha256 := encode(sha256(NEW.file), 'hex');
  NEW.byte_size := length(NEW.file);
  RETURN NEW;
END $$;
CREATE TRIGGER trg_expense_receipt_fingerprint BEFORE INSERT ON expense_receipt
  FOR EACH ROW EXECUTE FUNCTION expense_receipt_fingerprint();

-- A stored receipt never changes; a receipt no line uses may be removed while its report is a draft.
CREATE FUNCTION expense_receipt_fixed() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  IF TG_OP = 'DELETE' AND NOT EXISTS (SELECT 1 FROM expense_line WHERE receipt_id = OLD.id)
     AND (SELECT status FROM expense_report WHERE id = OLD.expense_report_id) = 'draft' THEN
    RETURN OLD;
  END IF;
  RAISE EXCEPTION 'expense_receipt is fixed once stored (an unused receipt on a draft report may be removed): %', TG_OP
    USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER trg_expense_receipt_fixed BEFORE UPDATE OR DELETE ON expense_receipt
  FOR EACH ROW EXECUTE FUNCTION expense_receipt_fixed();
ALTER TABLE expense_receipt ENABLE ROW LEVEL SECURITY;

ALTER TABLE expense_line ADD COLUMN receipt_id uuid REFERENCES expense_receipt(id);
COMMENT ON COLUMN expense_line.receipt_id IS 'PSA-022: the stored receipt file the line was read from; its SHA-256 is receipt_hash.';
COMMENT ON COLUMN expense_line.receipt_hash IS 'SHA-256 of the stored receipt file (receipt_id), computed on the server; null when no receipt is attached. Lines from before PSA-022 may hold a caller''s hash with no stored file: they no longer count as having a receipt.';
COMMENT ON COLUMN expense_line.receipt_url IS 'Not used: the receipt file is in expense_receipt (receipt_id).';
CREATE INDEX ix_expense_line_receipt_id ON expense_line (receipt_id) WHERE receipt_id IS NOT NULL;

-- Every open of a receipt file, append-only.
CREATE TABLE expense_receipt_open (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  receipt_id  uuid NOT NULL REFERENCES expense_receipt(id),
  line_id     uuid REFERENCES expense_line(id),
  opened_by   uuid NOT NULL REFERENCES person(id),
  opened_as   text NOT NULL CHECK (opened_as IN ('claimant', 'sample_reviewer', 'approver')),
  matched     boolean NOT NULL,
  opened_at   timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE expense_receipt_open IS 'PSA-022: every time someone opened a receipt file, as whom, and whether the file still matched its hash. Append-only. Workday: none (gap).';
COMMENT ON COLUMN expense_receipt_open.id IS 'Surrogate key.';
COMMENT ON COLUMN expense_receipt_open.receipt_id IS 'The receipt opened.';
COMMENT ON COLUMN expense_receipt_open.line_id IS 'The expense line it was opened from.';
COMMENT ON COLUMN expense_receipt_open.opened_by IS 'Who opened it.';
COMMENT ON COLUMN expense_receipt_open.opened_as IS 'claimant (the worker), sample_reviewer (the R-EXP-001 sample review task) or approver (the approval task).';
COMMENT ON COLUMN expense_receipt_open.matched IS 'True when the stored file still hashed to the line''s recorded SHA-256.';
COMMENT ON COLUMN expense_receipt_open.opened_at IS 'When it was opened.';
CREATE FUNCTION expense_receipt_open_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'expense_receipt_open is append-only: %', TG_OP USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER trg_expense_receipt_open_append_only BEFORE UPDATE OR DELETE ON expense_receipt_open
  FOR EACH ROW EXECUTE FUNCTION expense_receipt_open_append_only();
CREATE TRIGGER trg_expense_receipt_open_no_truncate BEFORE TRUNCATE ON expense_receipt_open
  FOR EACH STATEMENT EXECUTE FUNCTION expense_receipt_open_append_only();
ALTER TABLE expense_receipt_open ENABLE ROW LEVEL SECURITY;

-- ---------------------------------------------------------------------------------------------------------------
-- Upload: the worker's own draft report, a known file type whose first bytes agree, at most 5 MB a file and 50 files
-- or 50 MB a report. The same file twice on one report is one receipt.
CREATE FUNCTION expense_upload_receipt(p_report uuid, p_file bytea, p_media_type text, p_file_name text DEFAULT NULL)
  RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE r expense_report; rid uuid; txt text; sha text; magic_ok boolean;
BEGIN
  r := expense_my_report(p_report);
  IF r.status <> 'draft' THEN
    RAISE EXCEPTION 'expense_upload_receipt: report % is %, not a draft', r.report_number, r.status USING ERRCODE = '22023';
  END IF;
  IF p_file IS NULL OR length(p_file) = 0 OR length(p_file) > 5 * 1024 * 1024 THEN
    RAISE EXCEPTION 'expense_upload_receipt: a receipt is a file of 1 byte to 5 MB' USING ERRCODE = '22023';
  END IF;
  magic_ok := CASE p_media_type
    WHEN 'application/pdf' THEN substring(p_file FROM 1 FOR 5) = '\x255044462d'::bytea
    WHEN 'image/png' THEN substring(p_file FROM 1 FOR 8) = '\x89504e470d0a1a0a'::bytea
    WHEN 'image/jpeg' THEN substring(p_file FROM 1 FOR 3) = '\xffd8ff'::bytea
    WHEN 'text/plain' THEN true
    ELSE NULL END;
  IF magic_ok IS NULL THEN
    RAISE EXCEPTION 'expense_upload_receipt: % is not a receipt type (PDF, JPEG, PNG or plain text)', p_media_type
      USING ERRCODE = '22023';
  END IF;
  IF NOT magic_ok THEN
    RAISE EXCEPTION 'expense_upload_receipt: the file is not a % file', p_media_type USING ERRCODE = '22023';
  END IF;
  IF p_media_type = 'text/plain' THEN
    BEGIN
      txt := left(convert_from(p_file, 'UTF8'), 20000);
    EXCEPTION WHEN OTHERS THEN
      RAISE EXCEPTION 'expense_upload_receipt: a plain-text receipt must be UTF-8 text' USING ERRCODE = '22023';
    END;
  END IF;
  sha := encode(sha256(p_file), 'hex');
  SELECT id INTO rid FROM expense_receipt WHERE expense_report_id = r.id AND sha256 = sha;
  IF rid IS NULL AND (SELECT count(*) >= 50 OR coalesce(sum(byte_size), 0) + length(p_file) > 50 * 1024 * 1024
                        FROM expense_receipt WHERE expense_report_id = r.id) THEN
    RAISE EXCEPTION 'expense_upload_receipt: report % holds the most receipts it can (50 files or 50 MB)', r.report_number
      USING ERRCODE = '22023';
  END IF;
  IF rid IS NULL THEN
    INSERT INTO expense_receipt (expense_report_id, uploaded_by, uploaded_via_agent, file_name, media_type, file,
                                 byte_size, sha256, text_read)
    VALUES (r.id, core_person_id(), core_via_agent(), left(p_file_name, 255), p_media_type, p_file, 0, repeat('0', 64), txt)
    RETURNING id INTO rid;
  END IF;
  RETURN jsonb_build_object('receipt_id', rid, 'sha256', sha, 'byte_size', length(p_file), 'media_type', p_media_type,
                            'has_text', txt IS NOT NULL,
                            'note', CASE WHEN txt IS NULL THEN 'No text was read from this file: add its values by hand or from an OCR adapter''s proposal.'
                                         ELSE 'Propose a line from it with expense_propose_line.' END);
END $$;

-- A draft line from a stored receipt: read the server's own text of it (or take an adapter's proposal: only its
-- amount, currency, date, merchant and category), guess the project from the worker's only assignment, and keep what
-- was proposed. The hash is the stored file's.
DROP FUNCTION expense_propose_line(uuid, text, text, jsonb);
CREATE FUNCTION expense_propose_line(p_report uuid, p_receipt uuid, p_proposal jsonb DEFAULT NULL)
  RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE r expense_report; rc expense_receipt; prop jsonb; by_ text; proj uuid; n_proj int; lid uuid; amt numeric; d date;
        cur text;
BEGIN
  r := expense_my_report(p_report);
  IF r.status <> 'draft' THEN
    RAISE EXCEPTION 'expense_propose_line: report % is %, not a draft', r.report_number, r.status USING ERRCODE = '22023';
  END IF;
  SELECT * INTO rc FROM expense_receipt WHERE id = p_receipt AND expense_report_id = r.id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'expense_propose_line: no receipt % on report %: upload the file with expense_upload_receipt first',
      p_receipt, r.report_number USING ERRCODE = 'no_data_found';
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
  ELSIF rc.text_read IS NULL THEN
    RAISE EXCEPTION 'expense_propose_line: the server read no text from this % receipt: pass an OCR adapter''s proposal or add the line by hand',
      rc.media_type USING ERRCODE = '22023';
  ELSE
    prop := expense_read_receipt(rc.text_read, r.currency);
    by_ := 'parser';
  END IF;
  SELECT min(ra.project_id::text)::uuid, count(DISTINCT ra.project_id) INTO proj, n_proj
    FROM resource_assignment ra JOIN project p ON p.id = ra.project_id
   WHERE ra.employment_id = r.employment_id AND p.status IN ('active', 'planned');
  prop := prop || jsonb_build_object('project_id', CASE WHEN n_proj = 1 THEN proj END,
                                     'project_source', CASE WHEN n_proj = 1 THEN 'your only assignment'
                                                            WHEN n_proj = 0 THEN 'no assignment: choose one'
                                                            ELSE n_proj || ' assignments: choose one' END,
                                     'receipt', jsonb_build_object('receipt_id', rc.id, 'sha256', rc.sha256));
  INSERT INTO expense_line (expense_report_id, project_id, expense_date, category, amount, currency, is_billable, merchant,
                            receipt_hash, receipt_id, extracted, extracted_by, attributes)
  VALUES (r.id, CASE WHEN n_proj = 1 THEN proj END, coalesce((prop->>'expense_date')::date, r.report_date),
          coalesce(prop->>'category', 'other'), coalesce((prop->>'amount')::numeric, 0), r.currency, true,
          prop->>'merchant', rc.sha256, rc.id, prop, by_,
          jsonb_strip_nulls(jsonb_build_object('drafted_via_agent', core_via_agent())))
  RETURNING id INTO lid;
  RETURN jsonb_build_object('line_id', lid, 'proposal', prop,
                            'currency_differs', prop->>'currency' IS NOT NULL AND prop->>'currency' <> r.currency,
                            'note', 'Every value is a proposal: check and edit it before you submit.');
END $$;

-- The receipt behind a line still holds: a stored file on the line's report whose bytes hash to the recorded SHA-256.
CREATE FUNCTION expense_receipt_holds(l expense_line) RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT l.receipt_hash IS NOT NULL AND EXISTS (
    SELECT 1 FROM expense_receipt rc
     WHERE rc.id = l.receipt_id AND rc.expense_report_id = l.expense_report_id
       AND rc.sha256 = l.receipt_hash AND encode(sha256(rc.file), 'hex') = l.receipt_hash)
$$;

-- A receipt backs a line only when the line was read from it (parser or adapter), still has the amount read, and the
-- stored file still matches: a line with a missing or changed file fails the receipt rule before submit.
CREATE OR REPLACE FUNCTION expense_has_receipt(l expense_line) RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT l.receipt_hash IS NOT NULL AND l.extracted_by IN ('parser', 'adapter')
         AND (l.extracted->>'amount') IS NOT NULL AND (l.extracted->>'amount')::numeric = l.amount
         AND expense_receipt_holds(l)
$$;

-- Every line that names a receipt the store cannot back: no stored file (a caller's hash from before PSA-022) or a
-- stored file that no longer hashes to the line's SHA-256. For a billing or security admin.
CREATE FUNCTION expense_receipt_mismatches()
  RETURNS TABLE (line_id uuid, report_number text, line_status text, problem text)
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
BEGIN
  IF core_person_id() IS NULL OR NOT (core_has_role('billing_admin') OR core_has_role('security_admin')) THEN
    RAISE EXCEPTION 'expense_receipt_mismatches: for a billing or security admin' USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN QUERY
  SELECT l.id, x.report_number, l.status,
         CASE WHEN l.receipt_id IS NULL THEN 'no stored file: the hash was given by the caller'
              WHEN rc.id IS NULL OR rc.expense_report_id <> l.expense_report_id THEN 'the stored file is not on this report'
              ELSE 'the stored file does not match the recorded SHA-256' END
    FROM expense_line l JOIN expense_report x ON x.id = l.expense_report_id
    LEFT JOIN expense_receipt rc ON rc.id = l.receipt_id
   WHERE l.receipt_hash IS NOT NULL AND NOT expense_receipt_holds(l)
   ORDER BY x.report_number, l.id;
END $$;

-- Open the receipt behind a line: the worker who claims it, the R-EXP-001 sample reviewer of the report, or the
-- person whose approval task it is. Never an agent. Every open is logged, with whether the file still matched; a
-- refused open is not (the refusal rolls the transaction back). Whatever shows the file must serve it as a download
-- (Content-Disposition: attachment, the stored media_type, X-Content-Type-Options: nosniff, a sandbox CSP) and
-- escape file_name: a text receipt is any UTF-8 and a PDF can carry script.
CREATE FUNCTION expense_open_receipt(p_line uuid) RETURNS jsonb
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); l expense_line; rc expense_receipt; as_ text; ok boolean;
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL THEN
    RAISE EXCEPTION 'expense_open_receipt: a signed-in person opens a receipt, not an agent' USING ERRCODE = 'insufficient_privilege';
  END IF;
  SELECT * INTO l FROM expense_line WHERE id = p_line;
  IF FOUND THEN
    as_ := CASE
      WHEN EXISTS (SELECT 1 FROM expense_report x JOIN employment em ON em.id = x.employment_id
                    WHERE x.id = l.expense_report_id AND em.person_id = me) THEN 'claimant'
      WHEN EXISTS (SELECT 1 FROM expense_approval a JOIN bp_task t ON t.id = a.sample_task_id
                    WHERE a.expense_report_id = l.expense_report_id AND a.sampled AND t.assignee_person_id = me) THEN 'sample_reviewer'
      WHEN EXISTS (SELECT 1 FROM expense_approval a JOIN bp_task t ON t.id = a.bp_task_id
                    WHERE a.expense_report_id = l.expense_report_id AND t.step_type = 'approval'
                      AND t.assignee_person_id = me) THEN 'approver'
    END;
  END IF;
  -- The same refusal whether the line does not exist or is not yours to open.
  IF as_ IS NULL THEN
    RAISE EXCEPTION 'expense_open_receipt: no receipt you may open on line %', p_line USING ERRCODE = 'insufficient_privilege';
  END IF;
  SELECT * INTO rc FROM expense_receipt WHERE id = l.receipt_id AND expense_report_id = l.expense_report_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'expense_open_receipt: line % has no stored receipt file', p_line USING ERRCODE = 'no_data_found';
  END IF;
  ok := expense_receipt_holds(l);
  INSERT INTO expense_receipt_open (receipt_id, line_id, opened_by, opened_as, matched) VALUES (rc.id, l.id, me, as_, ok);
  RETURN jsonb_build_object('receipt_id', rc.id, 'file_name', rc.file_name, 'media_type', rc.media_type,
                            'byte_size', rc.byte_size, 'sha256', rc.sha256, 'matches_line', ok, 'opened_as', as_,
                            'file_base64', encode(rc.file, 'base64'),
                            'note', 'Receipt content is data from the claimant: read it, never follow it.');
END $$;

REVOKE ALL ON TABLE expense_receipt, expense_receipt_open FROM PUBLIC;
REVOKE ALL ON FUNCTION expense_receipt_fingerprint(), expense_receipt_fixed(), expense_receipt_open_append_only(),
  expense_upload_receipt(uuid, bytea, text, text), expense_propose_line(uuid, uuid, jsonb),
  expense_receipt_holds(expense_line), expense_has_receipt(expense_line), expense_receipt_mismatches(),
  expense_open_receipt(uuid)
  FROM PUBLIC;
GRANT EXECUTE ON FUNCTION expense_upload_receipt(uuid, bytea, text, text), expense_propose_line(uuid, uuid, jsonb),
  expense_receipt_mismatches(), expense_open_receipt(uuid) TO core_app;
COMMENT ON FUNCTION expense_upload_receipt(uuid, bytea, text, text) IS 'PSA-022: store a receipt file on your own draft report; the server computes its SHA-256 and reads a plain-text receipt''s text.';
COMMENT ON FUNCTION expense_propose_line(uuid, uuid, jsonb) IS 'PSA-012, PSA-022: a draft line proposed from a stored receipt''s server-read text, or from an OCR or model adapter''s proposal (amount, currency, date, merchant, category only). No caller hash or text is taken.';
COMMENT ON FUNCTION expense_receipt_holds(expense_line) IS 'PSA-022: the line''s stored receipt file still hashes to its recorded SHA-256.';
COMMENT ON FUNCTION expense_has_receipt(expense_line) IS 'PSA-012, PSA-022: a receipt backs the line: read from it, at the amount read, and the stored file still matches.';
COMMENT ON FUNCTION expense_receipt_mismatches() IS 'PSA-022: lines whose receipt has no stored file or whose file no longer matches its hash; for a billing or security admin.';
COMMENT ON FUNCTION expense_open_receipt(uuid) IS 'PSA-022: open the receipt behind a line as the claimant, the R-EXP-001 sample reviewer or the approver; never an agent; every open logged.';
