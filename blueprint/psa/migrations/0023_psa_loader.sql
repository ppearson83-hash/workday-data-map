-- PSA migration 0023 (PSA-023): a least-privilege login for PSA loads, on the HR-028 pattern.
--
-- PSA-016's loader (blueprint/psa/load/load.py) ran its load as the owner, so only synthetic runs were allowed. After
-- this migration a tenant run loads as a login granted core_loader (FIN-023) and psa_loader, which holds no table
-- rights at all:
-- * The loader reads and writes PSA only through two functions. psa_load_stage(table, rows) keeps staged rows in a
--   temporary table of its own for the transaction; psa_load_apply() loads them. Both are SECURITY DEFINER with a
--   pinned search_path (pg_temp last). The tables, the key and the columns a load may write, the Workday objects and
--   the reference columns are constants in psa_load_config(), never taken from the caller. Identifiers are built
--   with format('%I') or come from that constant, and values are bound with USING.
-- * Both need a session with an open load batch (core_open_load_batch) that is either the owner (synthetic runs:
--   the fixture, tests and demos) or a psa_loader login.
-- * Scope: a load inserts rows into the allowed tables, and changes only a row that carries a Workday id in
--   external_ref. It matches a row by that id and never by a key the caller names. A customer account is reached only
--   through its customer party's Workday id. Every reference it writes resolves through external_ref, to a row of
--   this run or one that already carries a Workday id (company, worker, employment, project_task, project_role,
--   service_item), so application rows Workday never named are out of reach. An insert never takes an existing row:
--   an id already in use is refused.
-- * Imported time is always source 'import'. time_entry_approval_guard lets approved time in only from an owner
--   session or from psa_load_apply in a loader session with an open batch (psa_load_session()); nothing else changes
--   in that guard.
-- * Every insert, update and new Workday id is listed in load_batch_row. Rejected rows come back with their SQLSTATE
--   and the message with quoted values and (column)=(value) details masked, never the failing row.
-- * No grants to core_app or any API role. To set up a login, as the owner:
--     create role <login> login password '...';  grant core_loader, psa_loader to <login>;
--   No migration grants one role to another (a non-superuser owner may not).
DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'psa_loader') THEN
    CREATE ROLE psa_loader NOLOGIN;
  END IF;
END $$;

-- What a load may write, per table, in load order. blueprint/psa/tests/test_psa_load.py checks it matches the columns
-- the PSA-015 source map fills (load.py mapped_columns) so the two cannot drift apart.
--   qual: the table; key: its key; own: its Workday object in external_ref (null: reached through refs only);
--   refs: reference column -> Workday object; cols: written on insert and update; insert_only: written on insert;
--   json_cols: staged as JSON text; force: values the load always writes.
CREATE FUNCTION psa_load_config() RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$ SELECT $cfg${
 "order": ["party", "customer_account", "customer_contract", "project", "contract_line", "time_entry"],
 "tables": {
  "party": {"qual": "party", "key": "id", "own": "customer", "refs": {},
            "cols": ["party_number", "name", "status"], "insert_only": ["id", "roles"], "json_cols": ["roles"],
            "force": {"roles": ["customer"]}},
  "customer_account": {"qual": "psa.customer_account", "key": "party_id", "own": null, "refs": {"party_id": "customer"},
            "cols": ["category", "attributes"], "insert_only": [], "json_cols": ["billing_address", "attributes"], "force": {}},
  "customer_contract": {"qual": "psa.customer_contract", "key": "id", "own": "customer_contract",
            "refs": {"company_id": "company", "customer_id": "customer_account", "bill_to_customer_id": "customer_account"},
            "cols": ["contract_number", "name", "company_id", "customer_id", "bill_to_customer_id", "currency", "total_amount",
                     "effective_date", "signed_date", "payment_terms_days", "po_number", "version", "status", "attributes"],
            "insert_only": ["id"], "json_cols": ["attributes"], "force": {}},
  "project": {"qual": "psa.project", "key": "id", "own": "project",
            "refs": {"company_id": "company", "customer_id": "customer_account", "manager_person_id": "worker"},
            "cols": ["code", "name", "company_id", "customer_id", "manager_person_id", "status", "currency", "start_date",
                     "end_date", "description", "attributes"],
            "insert_only": ["id"], "json_cols": ["attributes"], "force": {}},
  "contract_line": {"qual": "psa.contract_line", "key": "id", "own": "customer_contract_line",
            "refs": {"contract_id": "customer_contract", "project_id": "project", "service_item_id": "service_item"},
            "cols": ["contract_id", "line_number", "service_item_id", "line_type", "project_id", "quantity", "unit_price",
                     "amount", "start_date", "end_date", "status", "attributes"],
            "insert_only": ["id"], "json_cols": ["attributes"], "force": {}},
  "time_entry": {"qual": "psa.time_entry", "key": "id", "own": "time_block",
            "refs": {"employment_id": "employment", "project_id": "project", "task_id": "project_task",
                     "project_role_id": "project_role"},
            "cols": ["employment_id", "project_id", "task_id", "project_role_id", "work_date", "hours", "time_type",
                     "is_billable", "status", "comment", "source", "attributes"],
            "insert_only": ["id"], "json_cols": ["attributes"], "force": {"source": "import"}}
 }
}$cfg$::jsonb $$;
COMMENT ON FUNCTION psa_load_config() IS 'PSA-023: the tables, keys, columns, Workday objects and reference columns a PSA load may write. A constant: callers never supply it.';

-- Who may load: the owner (synthetic runs) or a psa_loader login, with an open load batch of this session.
CREATE FUNCTION psa_load_check() RETURNS bigint
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE b bigint := core_current_load_batch();
BEGIN
  IF NOT (inbox_owner_session() OR pg_has_role(session_user, 'psa_loader', 'member')) THEN
    RAISE EXCEPTION 'psa_load: % is not a PSA loader (grant core_loader and psa_loader to the login that runs loads)', session_user
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF b IS NULL THEN
    RAISE EXCEPTION 'psa_load: open a load batch first (core_open_load_batch)' USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN b;
END $$;

-- True only inside psa_load_apply in a loader session with an open batch: lets imported approved time past the guard.
CREATE FUNCTION psa_load_session() RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT coalesce(current_setting('psa.load_applying', true), '') = 'on'
     AND core_current_load_batch() IS NOT NULL
     AND (inbox_owner_session() OR pg_has_role(session_user, 'psa_loader', 'member'))
$$;

-- Keep staged rows for this transaction. rows: a JSON array of objects, column name -> text, as the staging run holds.
CREATE FUNCTION psa_load_stage(p_table text, p_rows jsonb) RETURNS integer
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path FROM CURRENT SET client_min_messages = warning AS $$
DECLARE n integer;
BEGIN
  PERFORM psa_load_check();
  IF NOT (psa_load_config() -> 'tables') ? p_table THEN
    RAISE EXCEPTION 'psa_load_stage: % is not a table a PSA load writes', p_table USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF jsonb_typeof(p_rows) <> 'array' OR EXISTS (SELECT 1 FROM jsonb_array_elements(p_rows) e WHERE jsonb_typeof(e) <> 'object') THEN
    RAISE EXCEPTION 'psa_load_stage: rows must be a JSON array of objects' USING ERRCODE = 'invalid_parameter_value';
  END IF;
  CREATE TEMP TABLE IF NOT EXISTS psa_load_staged (tbl text NOT NULL, seq bigserial, rec jsonb NOT NULL) ON COMMIT DROP;
  INSERT INTO pg_temp.psa_load_staged (tbl, rec) SELECT p_table, e FROM jsonb_array_elements(p_rows) e;
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;

-- The target id of a Workday id: this run's rows first, then external_ref. A time block's worker is a person, whose
-- primary employment the time books to. A customer account is the account of the customer's Workday party.
CREATE FUNCTION psa_load_wd(p_object text, p_wid text) RETURNS uuid
  LANGUAGE plpgsql STABLE SET search_path FROM CURRENT AS $$
BEGIN   -- plpgsql, not sql: the run's map is a temporary table psa_load_apply creates
  IF p_object = 'customer_account' THEN
    RETURN (SELECT a.party_id FROM psa.customer_account a WHERE a.party_id = psa_load_wd('customer', p_wid));
  END IF;
  RETURN coalesce(
    (SELECT internal FROM pg_temp.psa_load_map WHERE object = p_object AND wid = p_wid),
    (SELECT internal_id FROM external_ref WHERE system = 'workday' AND object = p_object AND external_id = p_wid),
    CASE WHEN p_object = 'employment' THEN
      (SELECT e.id FROM external_ref x JOIN employment e ON e.person_id = x.internal_id
        WHERE x.system = 'workday' AND x.object = 'worker' AND x.external_id = p_wid
        ORDER BY e.is_primary DESC, e.hire_date DESC LIMIT 1) END);
END $$;

-- Load the staged rows. Returns {"batch": <id>, "rows": [{tbl, row_key, workday_id, outcome, reason}]}; outcome is
-- inserted, updated, unchanged or rejected. Nothing is dropped silently.
CREATE FUNCTION psa_load_apply() RETURNS jsonb
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path FROM CURRENT SET client_min_messages = warning AS $$
DECLARE
  cfg jsonb := psa_load_config();
  batch bigint := psa_load_check();
  t text; c jsonb; s record; r jsonb; staged jsonb; wid text; ref_col text; ref_obj text; v uuid; existing uuid; n int;
  cols text[]; ins_cols text[]; jcols text[]; reason text; key text; qual text; fk text; fv jsonb; out jsonb; collist text;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('psa-load'));
  PERFORM set_config('psa.load_applying', 'on', true);
  CREATE TEMP TABLE IF NOT EXISTS psa_load_staged (tbl text NOT NULL, seq bigserial, rec jsonb NOT NULL) ON COMMIT DROP;
  DROP TABLE IF EXISTS pg_temp.psa_load_map;
  DROP TABLE IF EXISTS pg_temp.psa_load_result;
  CREATE TEMP TABLE psa_load_map (object text, wid text, internal uuid, PRIMARY KEY (object, wid)) ON COMMIT DROP;
  CREATE TEMP TABLE psa_load_result (tbl text, row_key text, workday_id text, outcome text, reason text) ON COMMIT DROP;
  FOR t IN SELECT jsonb_array_elements_text(cfg -> 'order') LOOP
    c := cfg -> 'tables' -> t;
    qual := c ->> 'qual'; key := c ->> 'key';
    cols := array(SELECT jsonb_array_elements_text(c -> 'cols'));
    ins_cols := cols || array(SELECT jsonb_array_elements_text(c -> 'insert_only'));
    jcols := array(SELECT jsonb_array_elements_text(c -> 'json_cols'));
    FOR s IN SELECT rec FROM pg_temp.psa_load_staged WHERE tbl = t ORDER BY seq LOOP
      staged := s.rec;
      -- only the columns this table allows, from the constant; anything else the caller staged is ignored
      SELECT coalesce(jsonb_object_agg(k, staged -> k), '{}') INTO r FROM unnest(ins_cols || array[key]) k WHERE staged ? k;
      wid := replace(staged ->> key, '-', '');
      BEGIN
        FOREACH ref_col IN ARRAY jcols LOOP   -- json, jsonb and array columns are staged as JSON text
          IF r ->> ref_col IS NOT NULL THEN r := jsonb_set(r, array[ref_col], (r ->> ref_col)::jsonb); END IF;
        END LOOP;
        IF jsonb_typeof(r -> 'attributes') = 'object' THEN
          wid := coalesce(r -> 'attributes' ->> 'workday_id', wid);
        END IF;
        IF wid IS NULL OR wid = '' THEN
          INSERT INTO pg_temp.psa_load_result VALUES (t, staged ->> key, NULL, 'rejected', 'no Workday id');
          CONTINUE;
        END IF;
        FOR fk, fv IN SELECT * FROM jsonb_each(c -> 'force') LOOP
          r := jsonb_set(r, array[fk], fv);
        END LOOP;
        reason := NULL;
        FOR ref_col, ref_obj IN SELECT * FROM jsonb_each_text(c -> 'refs') LOOP
          CONTINUE WHEN r ->> ref_col IS NULL;
          v := psa_load_wd(ref_obj, replace(r ->> ref_col, '-', ''));
          IF v IS NULL THEN
            reason := format('%s: Workday %s %s is not in this run or the target', ref_col, ref_obj, replace(r ->> ref_col, '-', ''));
            EXIT;
          END IF;
          r := jsonb_set(r, array[ref_col], to_jsonb(v));
        END LOOP;
        IF reason IS NOT NULL THEN
          INSERT INTO pg_temp.psa_load_result VALUES (t, staged ->> key, wid, 'rejected', reason);
          CONTINUE;
        END IF;
        IF c ->> 'own' IS NULL THEN   -- customer_account: the account of the resolved customer party, if there is one
          EXECUTE format('SELECT %I FROM %s WHERE %I = $1', key, qual, key) INTO existing USING (r ->> key)::uuid;
        ELSE
          existing := psa_load_wd(c ->> 'own', wid);
          IF existing IS NOT NULL THEN
            EXECUTE format('SELECT %I FROM %s WHERE %I = $1', key, qual, key) INTO v USING existing;
            IF v IS NULL THEN   -- the Workday id points at a row someone removed: say so, never report it unchanged
              INSERT INTO pg_temp.psa_load_result VALUES (t, existing::text, wid, 'rejected',
                'external_ref names a ' || t || ' row that is no longer there; restore the row or remove its Workday id');
              CONTINUE;
            END IF;
          END IF;
        END IF;
        IF existing IS NULL THEN
          -- only the columns the row has a value for, so a column Workday left empty takes the table's default
          r := jsonb_strip_nulls(r);
          collist := (SELECT string_agg(DISTINCT quote_ident(x), ', ') FROM unnest(ins_cols || array[key]) x WHERE r ? x);
          EXECUTE format('INSERT INTO %s (%s) SELECT %s FROM jsonb_populate_record(null::%s, $1)', qual, collist, collist, qual)
            USING r;
          existing := (r ->> key)::uuid;
          INSERT INTO pg_temp.psa_load_result VALUES (t, existing::text, wid, 'inserted', NULL);
          INSERT INTO load_batch_row (load_batch_id, table_name, row_key, op) VALUES (batch, qual, existing::text, 'insert');
          IF c ->> 'own' IS NOT NULL THEN
            INSERT INTO external_ref (system, object, external_id, internal_id) VALUES ('workday', c ->> 'own', wid, existing);
            INSERT INTO load_batch_row (load_batch_id, table_name, row_key, op) VALUES (batch, qual, existing::text, 'ref');
          END IF;
        ELSE
          r := jsonb_set(r, array[key], to_jsonb(existing));
          EXECUTE format('UPDATE %1$s t SET %2$s FROM jsonb_populate_record(null::%1$s, $1) n WHERE t.%3$I = $2 AND (%4$s)',
                         qual,
                         (SELECT string_agg(CASE WHEN x = 'attributes' THEN 'attributes = t.attributes || coalesce(n.attributes, ''{}'')'
                                                 ELSE format('%1$I = n.%1$I', x) END, ', ') FROM unnest(cols) x),
                         key,
                         (SELECT string_agg(CASE WHEN x = 'attributes' THEN 'NOT t.attributes @> coalesce(n.attributes, ''{}'')'
                                                 ELSE format('t.%1$I IS DISTINCT FROM n.%1$I', x) END, ' OR ') FROM unnest(cols) x))
            USING r, existing;
          GET DIAGNOSTICS n = ROW_COUNT;
          INSERT INTO pg_temp.psa_load_result VALUES (t, existing::text, wid, CASE WHEN n > 0 THEN 'updated' ELSE 'unchanged' END, NULL);
          IF n > 0 THEN
            INSERT INTO load_batch_row (load_batch_id, table_name, row_key, op) VALUES (batch, qual, existing::text, 'update');
          END IF;
        END IF;
        IF c ->> 'own' IS NOT NULL THEN
          INSERT INTO pg_temp.psa_load_map VALUES (c ->> 'own', wid, existing) ON CONFLICT DO NOTHING;
        END IF;
      EXCEPTION WHEN OTHERS THEN
        -- the database refused the row: its SQLSTATE and message, with quoted values and details masked
        INSERT INTO pg_temp.psa_load_result VALUES (t, staged ->> key, wid, 'rejected',
          sqlstate || ': ' || regexp_replace(regexp_replace(sqlerrm, '"[^"]*"|''[^'']*''', '"…"', 'g'),
                                             '\([^()]*\)=\([^()]*\)', '(…)=(…)', 'g'));
      END;
    END LOOP;
  END LOOP;
  PERFORM set_config('psa.load_applying', 'off', true);
  SELECT jsonb_build_object('batch', batch, 'rows', coalesce(jsonb_agg(to_jsonb(x) ORDER BY x.tbl, x.row_key), '[]'))
    INTO out FROM pg_temp.psa_load_result x;
  RETURN out;
END $$;

-- Imported approved time: from an owner session (as before) or from psa_load_apply in a loader session.
CREATE OR REPLACE FUNCTION time_entry_approval_guard() RETURNS trigger
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE a time_approval; pol time_approval_policy := time_policy_in_force(); worker uuid;
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.status NOT IN ('draft', 'submitted') AND NOT ((inbox_owner_session() OR psa_load_session()) AND NEW.source = 'import') THEN
      RAISE EXCEPTION 'time entry: new time is draft or submitted, not % (it is approved through time_route)', NEW.status
        USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
  END IF;
  -- Approved time does not go back: its decision would be reused. A correction is a new entry.
  IF OLD.status IN ('approved', 'billed') AND NEW.status NOT IN ('approved', 'billed') THEN
    RAISE EXCEPTION 'time entry %: approved time cannot go back to %; resubmit a corrected entry', NEW.id, NEW.status
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF OLD.status IN ('approved', 'billed')
     AND (NEW.hours, NEW.work_date, NEW.project_id, NEW.is_billable, NEW.employment_id, NEW.task_id, NEW.time_type)
         IS DISTINCT FROM (OLD.hours, OLD.work_date, OLD.project_id, OLD.is_billable, OLD.employment_id, OLD.task_id, OLD.time_type) THEN
    RAISE EXCEPTION 'time entry %: approved time cannot be changed; return it and resubmit a corrected entry', NEW.id
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NEW.status = 'approved' AND OLD.status IS DISTINCT FROM 'approved' THEN
    SELECT person_id INTO worker FROM employment WHERE id = NEW.employment_id;
    SELECT * INTO a FROM time_approval WHERE time_entry_id = NEW.id;
    IF NOT FOUND OR NOT ((a.outcome = 'person_approved' AND a.decided_by IS NOT NULL AND a.decided_by <> worker
                          AND a.on_behalf_of_person_id IS DISTINCT FROM worker)
                         OR (a.outcome = 'rule_approved' AND pol.tier = 'rule_completed' AND NOT pol.switched_off
                             AND a.rule_id = pol.rule_id AND a.rule_version = pol.rule_version
                             AND a.billable_value <= pol.amount_limit AND NEW.resubmits_time_entry_id IS NULL)) THEN
      RAISE EXCEPTION 'time entry %: approved only by a named person other than the worker, or by rule % while the policy allows it',
        NEW.id, pol.rule_id USING ERRCODE = 'insufficient_privilege';
    END IF;
  END IF;
  RETURN NEW;
END $$;

REVOKE ALL ON FUNCTION psa_load_config(), psa_load_check(), psa_load_session(), psa_load_stage(text, jsonb),
  psa_load_wd(text, text), psa_load_apply() FROM PUBLIC;
GRANT USAGE ON SCHEMA psa TO psa_loader;   -- to name the two functions; no table in it is granted
GRANT EXECUTE ON FUNCTION psa_load_stage(text, jsonb), psa_load_apply() TO psa_loader;
COMMENT ON FUNCTION psa_load_stage(text, jsonb) IS 'PSA-023: keep a PSA staging run''s rows for psa_load_apply, in this transaction. Owner or psa_loader, with an open load batch.';
COMMENT ON FUNCTION psa_load_apply() IS 'PSA-023: load the staged rows into PSA, matched on Workday ids in external_ref; returns the outcome per row. Owner or psa_loader, with an open load batch.';
