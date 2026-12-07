-- PSA migration 0024 (PSA-024): the second PSA load slice. Rate cards, project tasks, invoices, billable
-- transactions and invoice applications load from Workday through the PSA-023 loader, on the same terms: one SECURITY
-- DEFINER entry point (psa_load_apply), a constant that names every table, column and reference, matching only on
-- Workday ids in external_ref, no temporary objects, the owner-only load_apply_marker, and no grants beyond psa_loader.
-- * Load order: rate sheets and their lines, then project tasks, before contract lines and time, so a contract line
--   finds its rate sheet and approved time is priced as it is billed (PSA's usual billing trigger); then invoices and
--   their lines, then billing lines (an invoiced one names its invoice line), then invoice applications.
-- * A billing line for time PSA has billed already is matched, never duplicated: its Time_Block names the time entry,
--   whose billable row (one per cost row, ux_btxn_ptxn) gets the billing line's Workday id. Its quantity and amount
--   must agree with PSA's priced row, which never changes; a difference is rejected, never forced. The one status
--   step a load takes is unbilled -> invoiced, on an invoice line, with an application in the same run naming that
--   row on that line for its amount, and no open PSA reservation on the row; holds, releases, write-offs and
--   do-not-bill stay a person's decision in PSA (billable_action). A billing line with no time block (a fixed fee or
--   milestone) is inserted, on the same terms if it loads invoiced.
-- * An invoice loads as Workday has it, with its totals (summed from its lines when the response has none). Its lines
--   and applications are written once and only with it: a later run cannot add a line to an approved invoice, or an
--   application to a row PSA has reserved on a draft. A later load changes only an invoice's status, by the steps
--   invoice_guard allows. Invoices from Workday do not post to the ledger
--   from here: their history moves with the Finance ledger migration.
-- * The Workday rate card is not public: tenant rate sheets, staging runs and rejects stay under /mnt/project-files/
--   (SEC-003); the fixture's rates are made up.
DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

-- What a load may write, per table, in load order (0023's keys, plus): update_cols: the columns a later load may change
-- (default cols; [] means written once); match: a reference column that finds a row PSA made itself; same: columns that
-- must agree with the row in PSA; status_steps: the [from, to] status steps a load may take (any other change is
-- refused); invoiced_via: a row moves to (or loads as) invoiced only on an invoice line this load inserted (or one of a
-- draft), with no open reservation on the row, and a new application in this run naming that row on that line for
-- its amount (and the load fails if that application does not then load); insert_under: a new line loads only under a
-- parent inserted by this load or still open; applies: an application loads only for a row this run names and a line
-- this load inserted (or one of a draft), for the row's amount, with no open reservation on the row; totals_from: a new
-- invoice's totals, when the response has none, are its staged lines' sum.
CREATE OR REPLACE FUNCTION psa_load_config() RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$ SELECT $cfg${
 "order": ["party", "customer_account", "customer_contract", "project", "rate_card", "rate_card_line", "project_task", "contract_line", "time_entry", "invoice", "invoice_line", "billable_transaction", "invoice_line_source"],
 "tables": {
  "party": {"qual": "party", "key": "id", "own": "customer", "refs": {}, "cols": ["party_number", "name", "status"], "insert_only": ["id", "roles"], "json_cols": ["roles"], "force": {"roles": ["customer"]}},
  "customer_account": {"qual": "psa.customer_account", "key": "party_id", "own": null, "refs": {"party_id": "customer"}, "cols": ["category", "attributes"], "insert_only": [], "json_cols": ["billing_address", "attributes"], "force": {}},
  "customer_contract": {"qual": "psa.customer_contract", "key": "id", "own": "customer_contract", "refs": {"company_id": "company", "customer_id": "customer_account", "bill_to_customer_id": "customer_account"}, "cols": ["contract_number", "name", "company_id", "customer_id", "bill_to_customer_id", "currency", "total_amount", "effective_date", "signed_date", "payment_terms_days", "po_number", "version", "status", "attributes"], "insert_only": ["id"], "json_cols": ["attributes"], "force": {}},
  "project": {"qual": "psa.project", "key": "id", "own": "project", "refs": {"company_id": "company", "customer_id": "customer_account", "manager_person_id": "worker"}, "cols": ["code", "name", "company_id", "customer_id", "manager_person_id", "status", "currency", "start_date", "end_date", "description", "attributes"], "insert_only": ["id"], "json_cols": ["attributes"], "force": {}},
  "rate_card": {"qual": "psa.rate_card", "key": "id", "own": "rate_sheet", "refs": {}, "cols": ["name", "currency", "valid_from", "valid_to", "attributes"], "insert_only": ["id"], "json_cols": ["attributes"], "force": {}},
  "rate_card_line": {"qual": "psa.rate_card_line", "key": "id", "own": "rate_sheet_line", "refs": {"rate_card_id": "rate_sheet", "project_role_id": "project_role", "employment_id": "employment", "service_item_id": "service_item"}, "cols": ["rate_card_id", "project_role_id", "employment_id", "service_item_id", "rate"], "insert_only": ["id"], "json_cols": [], "force": {}},
  "project_task": {"qual": "psa.project_task", "key": "id", "own": "project_task", "refs": {"project_id": "project"}, "cols": ["project_id", "name", "description", "start_date", "end_date", "percent_complete", "attributes"], "insert_only": ["id"], "json_cols": ["attributes"], "force": {}},
  "contract_line": {"qual": "psa.contract_line", "key": "id", "own": "customer_contract_line", "refs": {"contract_id": "customer_contract", "project_id": "project", "service_item_id": "service_item", "rate_card_id": "rate_sheet"}, "cols": ["contract_id", "line_number", "service_item_id", "line_type", "project_id", "rate_card_id", "quantity", "unit_price", "amount", "start_date", "end_date", "status", "attributes"], "insert_only": ["id"], "json_cols": ["attributes"], "force": {}},
  "time_entry": {"qual": "psa.time_entry", "key": "id", "own": "time_block", "refs": {"employment_id": "employment", "project_id": "project", "task_id": "project_task", "project_role_id": "project_role"}, "cols": ["employment_id", "project_id", "task_id", "project_role_id", "work_date", "hours", "time_type", "is_billable", "status", "comment", "source", "attributes"], "insert_only": ["id"], "json_cols": ["attributes"], "force": {"source": "import"}},
  "invoice": {"qual": "psa.invoice", "key": "id", "own": "customer_invoice", "refs": {"company_id": "company", "customer_id": "customer"}, "cols": ["invoice_number", "company_id", "customer_id", "invoice_date", "currency", "net_amount", "tax_amount", "total_amount", "status", "payment_status", "attributes"], "insert_only": ["id"], "json_cols": ["attributes"], "force": {}, "update_cols": ["status"], "status_steps": [["draft", "approved"], ["draft", "cancelled"], ["approved", "credited"]], "totals_from": {"table": "invoice_line", "parent_col": "invoice_id", "amount": "amount"}},
  "invoice_line": {"qual": "psa.invoice_line", "key": "id", "own": "customer_invoice_line", "refs": {"invoice_id": "customer_invoice", "contract_line_id": "customer_contract_line", "project_id": "project", "task_id": "project_task", "service_item_id": "service_item"}, "cols": ["invoice_id", "contract_line_id", "project_id", "task_id", "service_item_id", "description", "quantity", "unit_price", "amount"], "insert_only": ["id"], "json_cols": [], "force": {}, "update_cols": [], "insert_under": {"col": "invoice_id", "qual": "psa.invoice", "open": ["draft"]}},
  "billable_transaction": {"qual": "psa.billable_transaction", "key": "id", "own": "billing_line", "refs": {"project_transaction_id": "time_block_cost", "contract_line_id": "customer_contract_line", "project_id": "project", "employment_id": "employment", "invoice_line_id": "customer_invoice_line"}, "cols": ["project_transaction_id", "contract_line_id", "project_id", "employment_id", "txn_date", "quantity", "rate", "amount", "currency", "status", "unbillable_reason", "invoice_line_id"], "insert_only": ["id"], "json_cols": [], "force": {}, "update_cols": ["status", "invoice_line_id"], "match": "project_transaction_id", "same": ["quantity", "amount"], "status_steps": [["unbilled", "invoiced"]], "invoiced_via": {"status": "invoiced", "line_col": "invoice_line_id", "source": "invoice_line_source", "row_col": "billable_transaction_id"}},
  "invoice_line_source": {"qual": "psa.invoice_line_source", "key": "id", "own": "invoice_application", "refs": {"invoice_line_id": "customer_invoice_line", "billable_transaction_id": "billing_line"}, "cols": ["invoice_line_id", "billable_transaction_id", "amount"], "insert_only": ["id"], "json_cols": [], "force": {}, "update_cols": [], "applies": {"row_col": "billable_transaction_id", "row_qual": "psa.billable_transaction", "line_col": "invoice_line_id"}}
 }
}$cfg$::jsonb $$;
COMMENT ON FUNCTION psa_load_config() IS 'PSA-023, PSA-024: the tables, keys, columns, Workday objects and reference columns a PSA load may write, and how it matches and updates them. A constant: callers never supply it.';

-- 0023's resolver, plus time_block_cost: the PSA cost row of a Workday time block (the billable row's source).
CREATE OR REPLACE FUNCTION psa_load_wd(p_object text, p_wid text) RETURNS uuid
  LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
  SELECT CASE WHEN p_object = 'customer_account' THEN
           (SELECT a.party_id FROM psa.customer_account a
             WHERE a.party_id = (SELECT internal_id FROM external_ref WHERE system = 'workday' AND object = 'customer' AND external_id = p_wid))
         WHEN p_object = 'time_block_cost' THEN
           (SELECT pt.id FROM psa.project_transaction pt
              JOIN external_ref x ON x.internal_id = pt.source_id AND x.system = 'workday' AND x.object = 'time_block'
             WHERE x.external_id = p_wid AND pt.source_type = 'time')
         ELSE coalesce(
           (SELECT internal_id FROM external_ref WHERE system = 'workday' AND object = p_object AND external_id = p_wid),
           CASE WHEN p_object = 'employment' THEN
             (SELECT e.id FROM external_ref x JOIN employment e ON e.person_id = x.internal_id
               WHERE x.system = 'workday' AND x.object = 'worker' AND x.external_id = p_wid
               ORDER BY e.is_primary DESC, e.hire_date DESC LIMIT 1) END) END
$$;

-- Load a staged run (PSA-024: adds update_cols, match, same, status_steps, invoiced_via, insert_under, applies and
-- totals_from from the constant). p_run is {"<table>": [{column: text, ...}, ...], ...} for the tables in psa_load_config(); any
-- other key is refused, any other column ignored. Returns {"batch": <id>, "rows": [{tbl, row_key, workday_id, outcome, reason}]}; outcome is
-- inserted, updated, unchanged or rejected. Nothing is dropped silently.
CREATE OR REPLACE FUNCTION psa_load_apply(p_run jsonb) RETURNS jsonb
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path FROM CURRENT SET client_min_messages = warning AS $$
DECLARE
  cfg jsonb := psa_load_config();
  batch bigint := psa_load_check();
  t text; c jsonb; s record; r jsonb; staged jsonb; wid text; ref_col text; ref_obj text; v uuid; existing uuid; n int;
  cols text[]; ins_cols text[]; jcols text[]; reason text; key text; qual text; fk text; fv jsonb; collist text;
  upd_cols text[]; same_cols text[]; match_col text; matched boolean; differs boolean; cur_status text;
  rule jsonb; parent uuid; row_amount numeric; line uuid;
  inserted uuid[] := '{}';   -- rows this load inserted (any table): a new line or application loads only with them
  named uuid[] := '{}';      -- rows this run names and loaded (inserted, matched, updated or unchanged)
  invoiced jsonb := '[]';    -- [row, line] for every row this load moved to or inserted as invoiced
  inv_pair jsonb;
  results jsonb[] := '{}';
BEGIN
  IF jsonb_typeof(p_run) IS DISTINCT FROM 'object' THEN
    RAISE EXCEPTION 'psa_load_apply: the run must be a JSON object of table -> rows' USING ERRCODE = 'invalid_parameter_value';
  END IF;
  SELECT k INTO t FROM jsonb_object_keys(p_run) k WHERE NOT (cfg -> 'tables') ? k LIMIT 1;
  IF t IS NOT NULL THEN
    RAISE EXCEPTION 'psa_load_apply: % is not a table a PSA load writes', t USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF EXISTS (SELECT 1 FROM jsonb_each(p_run) e WHERE jsonb_typeof(e.value) <> 'array'
                OR EXISTS (SELECT 1 FROM jsonb_array_elements(e.value) x WHERE jsonb_typeof(x) <> 'object')) THEN
    RAISE EXCEPTION 'psa_load_apply: each table''s rows must be a JSON array of objects' USING ERRCODE = 'invalid_parameter_value';
  END IF;
  PERFORM pg_advisory_xact_lock(hashtext('psa-load'));
  INSERT INTO load_apply_marker (xact_id, load_batch_id) VALUES (pg_current_xact_id(), batch);
  FOR t IN SELECT jsonb_array_elements_text(cfg -> 'order') LOOP
    c := cfg -> 'tables' -> t;
    qual := c ->> 'qual'; key := c ->> 'key';
    cols := array(SELECT jsonb_array_elements_text(c -> 'cols'));
    ins_cols := cols || array(SELECT jsonb_array_elements_text(c -> 'insert_only'));
    jcols := array(SELECT jsonb_array_elements_text(c -> 'json_cols'));
    upd_cols := CASE WHEN c ? 'update_cols' THEN array(SELECT jsonb_array_elements_text(c -> 'update_cols')) ELSE cols END;
    same_cols := array(SELECT jsonb_array_elements_text(coalesce(c -> 'same', '[]')));
    match_col := c ->> 'match';
    FOR s IN SELECT e AS rec FROM jsonb_array_elements(coalesce(p_run -> t, '[]')) e LOOP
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
          results := results || jsonb_build_array(t, staged ->> key, NULL, 'rejected', 'no Workday id');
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
          results := results || jsonb_build_array(t, staged ->> key, wid, 'rejected', reason);
          CONTINUE;
        END IF;
        IF c ->> 'own' IS NULL THEN   -- customer_account: the account of the resolved customer party, if there is one
          EXECUTE format('SELECT %I FROM %s WHERE %I = $1', key, qual, key) INTO existing USING (r ->> key)::uuid;
        ELSE
          existing := psa_load_wd(c ->> 'own', wid);
          IF existing IS NOT NULL THEN
            EXECUTE format('SELECT %I FROM %s WHERE %I = $1', key, qual, key) INTO v USING existing;
            IF v IS NULL THEN   -- the Workday id points at a row someone removed: say so, never report it unchanged
              results := results || jsonb_build_array(t, existing::text, wid, 'rejected',
                'external_ref names a ' || t || ' row that is no longer there; restore the row or remove its Workday id');
              CONTINUE;
            END IF;
          END IF;
        END IF;
        matched := false;
        inv_pair := NULL;
        -- a row Workday names that PSA made itself (a billing line for time PSA billed): the one row with the same
        -- source, found through a reference that resolved through external_ref, and named by no other Workday id
        IF existing IS NULL AND match_col IS NOT NULL AND r ->> match_col IS NOT NULL THEN
          EXECUTE format('SELECT %I FROM %s WHERE %I = $1', key, qual, match_col) INTO existing USING (r ->> match_col)::uuid;
          IF existing IS NOT NULL THEN
            IF EXISTS (SELECT 1 FROM external_ref WHERE system = 'workday' AND object = c ->> 'own' AND internal_id = existing) THEN
              results := results || jsonb_build_array(t, existing::text, wid, 'rejected',
                'the ' || t || ' row PSA made for this source already carries another Workday id');
              CONTINUE;
            END IF;
            matched := true;
          END IF;
        END IF;
        IF existing IS NOT NULL AND cardinality(same_cols) > 0 THEN
          -- columns that never change in PSA (a priced billable row) must agree, or the row is refused, never forced
          EXECUTE format('SELECT %s FROM %s t, jsonb_populate_record(null::%s, $1) n WHERE t.%I = $2', 
                         (SELECT string_agg(format('t.%1$I IS DISTINCT FROM n.%1$I', x), ' OR ') FROM unnest(same_cols) x),
                         qual, qual, key) INTO differs USING r, existing;
          IF differs THEN
            results := results || jsonb_build_array(t, existing::text, wid, 'rejected',
              format('Workday and PSA differ on %s, which never change in PSA: price it again in PSA or correct it in Workday',
                     array_to_string(same_cols, ', ')));
            CONTINUE;
          END IF;
        END IF;
        IF existing IS NOT NULL AND c ? 'status_steps' AND r ? 'status' THEN
          EXECUTE format('SELECT status FROM %s WHERE %I = $1', qual, key) INTO cur_status USING existing;
          IF cur_status IS DISTINCT FROM r ->> 'status'
             AND NOT (c -> 'status_steps') @> jsonb_build_array(jsonb_build_array(cur_status, r ->> 'status')) THEN
            results := results || jsonb_build_array(t, existing::text, wid, 'rejected',
              format('Workday has it %s and PSA %s: a load takes only the steps %s; holds, releases, write-offs and do-not-bill are a person''s decision in PSA',
                     r ->> 'status', cur_status,
                     (SELECT string_agg((x ->> 0) || ' to ' || (x ->> 1), ', ') FROM jsonb_array_elements(c -> 'status_steps') x)));
            CONTINUE;
          END IF;
        ELSE
          cur_status := NULL;
        END IF;
        rule := c -> 'invoiced_via';
        IF rule IS NOT NULL AND r ->> 'status' = rule ->> 'status' AND cur_status IS DISTINCT FROM rule ->> 'status' THEN
          -- invoiced only on an invoice line, with this run's application of this row to that line for its amount
          line := (r ->> (rule ->> 'line_col'))::uuid;
          IF existing IS NOT NULL THEN
            EXECUTE format('SELECT amount FROM %s WHERE %I = $1', qual, key) INTO row_amount USING existing;
          ELSE
            row_amount := (r ->> 'amount')::numeric;
          END IF;
          IF line IS NULL THEN
            reason := 'Workday has it invoiced but names no invoice line in this run or the target';
          ELSIF NOT (line = ANY (inserted)
                     OR EXISTS (SELECT 1 FROM invoice_line l JOIN invoice i ON i.id = l.invoice_id WHERE l.id = line AND i.status = 'draft')) THEN
            reason := 'the invoice line was not loaded in this run and its invoice is not a draft: a row is invoiced only with its invoice';
          ELSIF existing IS NOT NULL AND EXISTS (SELECT 1 FROM invoice_line_source x WHERE x.billable_transaction_id = existing
                                                    AND x.released_at IS NULL) THEN
            reason := 'PSA has this row reserved on an invoice already (a draft): discard the draft or bill it in PSA';
          ELSIF NOT EXISTS (SELECT 1 FROM jsonb_array_elements(coalesce(p_run -> (rule ->> 'source'), '[]')) a
                             WHERE replace(a ->> (rule ->> 'row_col'), '-', '') = wid
                               AND psa_load_wd(cfg -> 'tables' -> (rule ->> 'source') -> 'refs' ->> (rule ->> 'line_col'),
                                               replace(a ->> (rule ->> 'line_col'), '-', '')) = line
                               AND (a ->> 'amount')::numeric = row_amount
                               -- a new application: one whose Workday id is loaded already applies nothing now
                               AND NOT EXISTS (SELECT 1 FROM external_ref x WHERE x.system = 'workday'
                                                  AND x.object = cfg -> 'tables' -> (rule ->> 'source') ->> 'own'
                                                  AND x.external_id = replace(a ->> (cfg -> 'tables' -> (rule ->> 'source') ->> 'key'), '-', ''))) THEN
            reason := 'no new invoice application in this run applies this row to that invoice line for its amount';
          END IF;
          IF reason IS NOT NULL THEN
            results := results || jsonb_build_array(t, coalesce(existing::text, staged ->> key), wid, 'rejected', reason);
            CONTINUE;
          END IF;
          inv_pair := jsonb_build_array(coalesce(existing, (r ->> key)::uuid), line);
        END IF;
        rule := c -> 'insert_under';
        IF rule IS NOT NULL AND existing IS NULL THEN
          -- a new line only under a parent this load inserted, or one still open (an approved invoice never changes)
          parent := (r ->> (rule ->> 'col'))::uuid;
          EXECUTE format('SELECT status FROM %s WHERE id = $1', rule ->> 'qual') INTO cur_status USING parent;
          IF NOT (parent = ANY (inserted) OR (rule -> 'open') ? cur_status) THEN
            results := results || jsonb_build_array(t, staged ->> key, wid, 'rejected',
              format('its parent is %s in PSA and was not loaded in this run: a line loads only with its own invoice', cur_status));
            CONTINUE;
          END IF;
        END IF;
        rule := c -> 'applies';
        IF rule IS NOT NULL AND existing IS NULL THEN
          -- an application only for a row this run names, on a line this load inserted, for the row's amount, and
          -- never over a reservation PSA holds
          parent := (r ->> (rule ->> 'row_col'))::uuid;
          line := (r ->> (rule ->> 'line_col'))::uuid;
          EXECUTE format('SELECT amount FROM %s WHERE id = $1', rule ->> 'row_qual') INTO row_amount USING parent;
          reason := CASE
            WHEN NOT parent = ANY (named) THEN 'the billable row is not one this run loaded'
            WHEN NOT (line = ANY (inserted)
                      OR EXISTS (SELECT 1 FROM invoice_line l JOIN invoice i ON i.id = l.invoice_id WHERE l.id = line AND i.status = 'draft'))
              THEN 'the invoice line was not loaded in this run and its invoice is not a draft: an application loads only with its invoice'
            WHEN row_amount IS DISTINCT FROM (r ->> 'amount')::numeric THEN 'the applied amount is not the billable row''s amount'
            WHEN EXISTS (SELECT 1 FROM invoice_line_source x WHERE x.billable_transaction_id = parent AND x.released_at IS NULL)
              THEN 'PSA has this billable row reserved on an invoice already' END;
          IF reason IS NOT NULL THEN
            results := results || jsonb_build_array(t, staged ->> key, wid, 'rejected', reason);
            CONTINUE;
          END IF;
        END IF;
        rule := c -> 'totals_from';
        IF rule IS NOT NULL AND existing IS NULL AND r ->> 'net_amount' IS NULL THEN
          -- the response holds no totals: its staged lines' sum, so a reversal never copies empty totals
          r := r || jsonb_build_object('net_amount',
                 (SELECT coalesce(sum((l ->> (rule ->> 'amount'))::numeric), 0) FROM jsonb_array_elements(coalesce(p_run -> (rule ->> 'table'), '[]')) l
                   WHERE replace(l ->> (rule ->> 'parent_col'), '-', '') = wid));
          r := r || jsonb_build_object('tax_amount', coalesce((r ->> 'tax_amount')::numeric, 0));
        END IF;
        IF rule IS NOT NULL AND existing IS NULL AND r ->> 'total_amount' IS NULL THEN
          r := r || jsonb_build_object('total_amount', (r ->> 'net_amount')::numeric + coalesce((r ->> 'tax_amount')::numeric, 0));
        END IF;
        IF matched THEN
          INSERT INTO external_ref (system, object, external_id, internal_id) VALUES ('workday', c ->> 'own', wid, existing);
          INSERT INTO load_batch_row (load_batch_id, table_name, row_key, op) VALUES (batch, qual, existing::text, 'ref');
        END IF;
        IF existing IS NULL THEN
          -- only the columns the row has a value for, so a column Workday left empty takes the table's default
          r := jsonb_strip_nulls(r);
          collist := (SELECT string_agg(DISTINCT quote_ident(x), ', ') FROM unnest(ins_cols || array[key]) x WHERE r ? x);
          EXECUTE format('INSERT INTO %s (%s) SELECT %s FROM jsonb_populate_record(null::%s, $1)', qual, collist, collist, qual)
            USING r;
          existing := (r ->> key)::uuid;
          inserted := inserted || existing;
          named := named || existing;
          results := results || jsonb_build_array(t, existing::text, wid, 'inserted', NULL);
          INSERT INTO load_batch_row (load_batch_id, table_name, row_key, op) VALUES (batch, qual, existing::text, 'insert');
          IF c ->> 'own' IS NOT NULL THEN
            INSERT INTO external_ref (system, object, external_id, internal_id) VALUES ('workday', c ->> 'own', wid, existing);
            INSERT INTO load_batch_row (load_batch_id, table_name, row_key, op) VALUES (batch, qual, existing::text, 'ref');
          END IF;
        ELSIF cardinality(upd_cols) = 0 THEN   -- written once (an invoice line, an application): never updated
          named := named || existing;
          results := results || jsonb_build_array(t, existing::text, wid, CASE WHEN matched THEN 'matched' ELSE 'unchanged' END, NULL);
        ELSE
          r := jsonb_set(r, array[key], to_jsonb(existing));
          EXECUTE format('UPDATE %1$s t SET %2$s FROM jsonb_populate_record(null::%1$s, $1) n WHERE t.%3$I = $2 AND (%4$s)',
                         qual,
                         (SELECT string_agg(CASE WHEN x = 'attributes' THEN 'attributes = t.attributes || coalesce(n.attributes, ''{}'')'
                                                 ELSE format('%1$I = n.%1$I', x) END, ', ') FROM unnest(upd_cols) x),
                         key,
                         (SELECT string_agg(CASE WHEN x = 'attributes' THEN 'NOT t.attributes @> coalesce(n.attributes, ''{}'')'
                                                 ELSE format('t.%1$I IS DISTINCT FROM n.%1$I', x) END, ' OR ') FROM unnest(upd_cols) x))
            USING r, existing;
          GET DIAGNOSTICS n = ROW_COUNT;
          named := named || existing;
          results := results || jsonb_build_array(t, existing::text, wid,
                                                  CASE WHEN n > 0 THEN 'updated' WHEN matched THEN 'matched' ELSE 'unchanged' END, NULL);
          IF n > 0 THEN
            INSERT INTO load_batch_row (load_batch_id, table_name, row_key, op) VALUES (batch, qual, existing::text, 'update');
          END IF;
        END IF;
        IF inv_pair IS NOT NULL THEN   -- written: the final check holds this load to its application
          invoiced := invoiced || jsonb_build_array(inv_pair);
        END IF;
      EXCEPTION WHEN OTHERS THEN
        -- the database refused the row: its SQLSTATE and message, with quoted values and details masked
        results := results || jsonb_build_array(t, staged ->> key, wid, 'rejected',
          sqlstate || ': ' || regexp_replace(regexp_replace(sqlerrm, '"[^"]*"|''[^'']*''', '"…"', 'g'),
                                             '\([^()]*\)=\([^()]*\)', '(…)=(…)', 'g'));
      END;
    END LOOP;
  END LOOP;
  -- every row this load invoiced has its open application on that line, or nothing of this load stays
  IF EXISTS (SELECT 1 FROM jsonb_array_elements(invoiced) x
              WHERE NOT EXISTS (SELECT 1 FROM invoice_line_source a WHERE a.billable_transaction_id = (x ->> 0)::uuid
                                   AND a.invoice_line_id = (x ->> 1)::uuid AND a.released_at IS NULL)) THEN
    RAISE EXCEPTION 'psa_load_apply: a row this load invoiced has no application on its invoice line; nothing was loaded'
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  DELETE FROM load_apply_marker WHERE xact_id = pg_current_xact_id();
  RETURN jsonb_build_object('batch', batch, 'rows', coalesce((SELECT jsonb_agg(jsonb_build_object(
           'tbl', x ->> 0, 'row_key', x ->> 1, 'workday_id', x ->> 2, 'outcome', x ->> 3, 'reason', x ->> 4)
           ORDER BY x ->> 0, x ->> 1) FROM unnest(results) x), '[]'));
END $$;

REVOKE ALL ON FUNCTION psa_load_config(), psa_load_wd(text, text), psa_load_apply(jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION psa_load_apply(jsonb) TO psa_loader;
COMMENT ON FUNCTION psa_load_apply(jsonb) IS 'PSA-023, PSA-024: load a staged run into PSA, matched on Workday ids in external_ref (a billing line for time PSA billed is matched to PSA''s own billable row); returns the outcome per row. Owner or psa_loader, with an open load batch.';
