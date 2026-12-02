-- PSA migration 0002 (PSA-001): the rest of the PSA blueprint on top of 0001 - skills, pools, opportunities,
-- planning, resource requests, expenses, project actuals, billing, revenue, notes and embeddings, plus views and grants.

-- 0001 created the psa schema; put it first on the search_path again for this session.
DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path'), false); END $$;

CREATE TABLE skill (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name        text NOT NULL UNIQUE,
  category    text,
  attributes  jsonb NOT NULL DEFAULT '{}',
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE skill IS 'Skill/competency taxonomy. Workday: competency (stub in catalog). EMBED: name for fuzzy skill matching.';

CREATE TABLE worker_skill (
  employment_id uuid NOT NULL REFERENCES employment(id) ON DELETE CASCADE,
  skill_id    uuid NOT NULL REFERENCES skill(id) ON DELETE CASCADE,
  proficiency smallint CHECK (proficiency BETWEEN 1 AND 5),
  source      text NOT NULL DEFAULT 'self' CHECK (source IN ('self','manager','inferred_ai')),
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (employment_id, skill_id)
);
COMMENT ON TABLE worker_skill IS 'Worker x skill with proficiency. Workday: not in catalog (gap); inferred_ai rows come from CVs/timesheet text.';

CREATE TABLE resource_pool (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name        text NOT NULL,
  owner_person_id uuid REFERENCES person(id),
  rule        jsonb,                                 -- dynamic membership filter (e.g. {"skill":"SAP"})
  attributes  jsonb NOT NULL DEFAULT '{}',
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE resource_pool IS 'Staffing pool. Workday: resource_pool, dynamic_resource_pool.';

CREATE TABLE resource_pool_member (
  pool_id    uuid NOT NULL REFERENCES resource_pool(id) ON DELETE CASCADE,
  employment_id uuid NOT NULL REFERENCES employment(id) ON DELETE CASCADE,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (pool_id, employment_id)
);
COMMENT ON TABLE resource_pool_member IS 'Static pool membership. Workday: resource_pool (membership not exposed in catalog).';

CREATE TABLE opportunity (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  customer_id   uuid NOT NULL REFERENCES customer(id),
  name          text NOT NULL,
  status        text NOT NULL DEFAULT 'open' CHECK (status IN ('open','won','lost','cancelled')),
  amount        numeric(18,2),
  currency      char(3),
  close_date    date,
  probability   numeric(5,2),
  owner_person_id uuid REFERENCES person(id),
  description   text,                                 -- EMBED: scope text, reused to draft SOWs
  attributes    jsonb NOT NULL DEFAULT '{}',
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE opportunity IS 'Pipeline deal feeding soft-booked demand. Workday: opportunity.';

CREATE TABLE contract_amendment (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  contract_id     uuid NOT NULL REFERENCES customer_contract(id) ON DELETE CASCADE,
  amendment_number integer NOT NULL,
  amendment_type  text,
  effective_date  date,
  signed_date     date,
  change_amount   numeric(18,2),
  description     text,
  snapshot        jsonb,                              -- full prior version of header+lines
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now(),
  UNIQUE (contract_id, amendment_number)
);
COMMENT ON TABLE contract_amendment IS 'Change order / version history. Workday: customer_contract_amendment, contract_amendment_type.';

CREATE TABLE task_assignment (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  task_id         uuid NOT NULL REFERENCES project_task(id) ON DELETE CASCADE,
  employment_id   uuid REFERENCES employment(id),
  resource_request_id uuid,                          -- FK added below
  estimated_hours numeric(12,2),
  pct_allocation  numeric(5,2),
  start_date      date,
  end_date        date,
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE task_assignment IS 'Who works on a task. Workday: project_task_resource (array of workers flattened to one row per worker).';

CREATE TABLE project_budget_line (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id   uuid NOT NULL REFERENCES project(id) ON DELETE CASCADE,
  phase_id     uuid REFERENCES project_phase(id),
  task_id      uuid REFERENCES project_task(id),
  version      text NOT NULL DEFAULT 'baseline',     -- baseline / forecast / eac
  measure      text NOT NULL CHECK (measure IN ('cost','revenue','hours')),
  labor        boolean NOT NULL DEFAULT true,
  period_start date NOT NULL,
  amount       numeric(18,2) NOT NULL,
  project_role_id uuid REFERENCES project_role(id),
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE project_budget_line IS 'Time-phased budget/forecast. Workday: plan_entry_line (211 cols), plan_period, plan_structure, project_budget_plan_line_attribute_* (cost_revenue, labor_nonlabor, plan_actual).';

-- ---------- Resource management ---------------------------------------
CREATE TABLE resource_request (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id       uuid NOT NULL REFERENCES project(id) ON DELETE CASCADE,
  project_role_id  uuid REFERENCES project_role(id),
  pool_id          uuid REFERENCES resource_pool(id),
  status           text NOT NULL DEFAULT 'open' CHECK (status IN ('open','soft_booked','hard_booked','filled','cancelled')),
  start_date       date NOT NULL,
  end_date         date NOT NULL,
  hours            numeric(12,2),
  pct_allocation   numeric(5,2),
  bill_rate        numeric(18,4),
  cost_rate        numeric(18,4),
  currency         char(3),
  to_be_hired      boolean NOT NULL DEFAULT false,
  requirements     text,                             -- EMBED: match against worker_profile.bio + worker_skill
  required_skills  jsonb,                            -- [{"skill":"Workday HCM","min":3}]
  attributes       jsonb NOT NULL DEFAULT '{}',
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE resource_request IS 'Staffing demand line. Workday: project_resource_plan_detail (+ project_resource_plan header folded into project), project_booking_status, unnamed_resource.';

CREATE TABLE resource_allocation (
  id                     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  resource_assignment_id uuid NOT NULL REFERENCES resource_assignment(id) ON DELETE CASCADE,
  period_start           date NOT NULL,              -- week start
  hours                  numeric(8,2) NOT NULL,
  created_at             timestamptz NOT NULL DEFAULT now(),
  updated_at             timestamptz NOT NULL DEFAULT now(),
  UNIQUE (resource_assignment_id, period_start)
);
COMMENT ON TABLE resource_allocation IS 'Time-phased forecast hours. Workday: resource_forecast_line_allocation (daily) - weekly here.';

CREATE TABLE worker_unavailability (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  employment_id uuid NOT NULL REFERENCES employment(id) ON DELETE CASCADE,
  start_date  date NOT NULL,
  end_date    date NOT NULL,
  hours_per_day numeric(5,2),
  reason      text,                                  -- leave, training, holiday (no HR detail)
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE worker_unavailability IS 'Capacity reduction for scheduling only. Workday: time_off_entry / work_schedule_calendar reduced to availability (full absence mgmt belongs to the HR system).';

CREATE TABLE expense_report (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  employment_id uuid NOT NULL REFERENCES employment(id),
  company_id    uuid REFERENCES company(id),
  report_number text,
  report_date   date NOT NULL,
  currency      char(3) NOT NULL,
  total_amount  numeric(18,2),
  status        text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','submitted','approved','rejected','paid')),
  attributes    jsonb NOT NULL DEFAULT '{}',
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE expense_report IS 'Expense claim header. Workday: expense_report (143 cols).';

CREATE TABLE expense_line (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  expense_report_id uuid NOT NULL REFERENCES expense_report(id) ON DELETE CASCADE,
  project_id      uuid REFERENCES project(id),
  task_id         uuid REFERENCES project_task(id),
  expense_date    date NOT NULL,
  category        text NOT NULL,                     -- expense item / spend category
  amount          numeric(18,2) NOT NULL,
  currency        char(3) NOT NULL,
  is_billable     boolean NOT NULL DEFAULT true,
  merchant        text,
  receipt_url     text,                              -- AI: OCR receipt -> fields
  memo            text,
  attributes      jsonb NOT NULL DEFAULT '{}',
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE expense_line IS 'Project-tagged expense. Workday: expense_report_lines_and_itemizations (referenced but NOT in catalog), expense_item, spend_category.';

-- ---------- Project actuals (one ledger) ------------------------------
CREATE TABLE project_transaction (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id      uuid NOT NULL REFERENCES project(id),
  task_id         uuid REFERENCES project_task(id),
  employment_id   uuid REFERENCES employment(id),
  project_role_id uuid REFERENCES project_role(id),
  source_type     text NOT NULL CHECK (source_type IN ('time','expense','supplier_invoice','ad_hoc','adjustment')),
  source_id       uuid,                              -- time_entry / expense_line / ... id
  txn_date        date NOT NULL,
  quantity        numeric(18,4),
  cost_amount     numeric(18,2) NOT NULL DEFAULT 0,
  currency        char(3) NOT NULL,
  is_billable     boolean NOT NULL DEFAULT true,
  memo            text,
  attributes      jsonb NOT NULL DEFAULT '{}',
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE project_transaction IS 'Immutable cost actuals ledger. Workday: ad_hoc_project_transaction(_header), project_transaction_source, deferred_billable_project_cost, supplier_invoice_line (project cost). GAP: Workday has no single project actuals table.';

-- ---------- Billing ---------------------------------------------------
CREATE TABLE billing_schedule (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  contract_line_id uuid NOT NULL REFERENCES contract_line(id) ON DELETE CASCADE,
  schedule_type  text NOT NULL CHECK (schedule_type IN ('fixed_amount','milestone','recurring','percent_complete','prepaid')),
  frequency      text CHECK (frequency IN ('weekly','monthly','quarterly','annually','one_time')),
  start_date     date,
  end_date       date,
  retention_pct  numeric(5,2),
  status         text NOT NULL DEFAULT 'active' CHECK (status IN ('draft','active','on_hold','completed','cancelled')),
  attributes     jsonb NOT NULL DEFAULT '{}',
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE billing_schedule IS 'How a fixed/milestone line bills. Workday: billing_schedule, billing_schedule_template, billing_cycle, billing_period, prepaid_mapping.';

CREATE TABLE billing_installment (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  billing_schedule_id uuid NOT NULL REFERENCES billing_schedule(id) ON DELETE CASCADE,
  milestone_task_id uuid REFERENCES project_task(id),
  installment_date date NOT NULL,
  amount          numeric(18,2) NOT NULL,
  status          text NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled','ready','invoiced','on_hold','cancelled')),
  invoice_line_id uuid,                              -- FK added below
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE billing_installment IS 'Scheduled billable amount. Workday: billing_installment, billing_installment_line, milestone_source.';

CREATE TABLE billable_transaction (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_transaction_id uuid REFERENCES project_transaction(id),
  contract_line_id uuid REFERENCES contract_line(id),
  project_id       uuid NOT NULL REFERENCES project(id),
  employment_id    uuid REFERENCES employment(id),
  txn_date         date NOT NULL,
  quantity         numeric(18,4),
  rate             numeric(18,4),
  amount           numeric(18,2) NOT NULL,
  currency         char(3) NOT NULL,
  status           text NOT NULL DEFAULT 'unbilled' CHECK (status IN ('unbilled','on_hold','do_not_bill','invoiced','written_off')),
  unbillable_reason text,
  invoice_line_id  uuid,                             -- FK added below
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE billable_transaction IS 'Priced T&M/expense line awaiting invoice. Workday: billing_line (79 cols), billing_rate_application, unbillable_reason.';

CREATE TABLE invoice (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  invoice_number text UNIQUE,
  company_id     uuid NOT NULL REFERENCES company(id),
  customer_id    uuid NOT NULL REFERENCES customer(id),
  contract_id    uuid REFERENCES customer_contract(id),
  invoice_date   date,
  due_date       date,
  currency       char(3) NOT NULL,
  net_amount     numeric(18,2),
  tax_amount     numeric(18,2),
  total_amount   numeric(18,2),
  status         text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','proposed','approved','sent','paid','partially_paid','cancelled','credited')),
  payment_status text,
  po_number      text,
  narrative      text,                               -- AI-drafted cover note / work summary
  attributes     jsonb NOT NULL DEFAULT '{}',
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE invoice IS 'Customer invoice (draft = proposal). Workday: customer_invoice_document (156 cols), customer_invoice_proposal.';

CREATE TABLE invoice_line (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  invoice_id       uuid NOT NULL REFERENCES invoice(id) ON DELETE CASCADE,
  contract_line_id uuid REFERENCES contract_line(id),
  project_id       uuid REFERENCES project(id),
  task_id          uuid REFERENCES project_task(id),
  service_item_id  uuid REFERENCES service_item(id),
  description      text,
  quantity         numeric(18,4),
  unit_price       numeric(18,4),
  amount           numeric(18,2) NOT NULL,
  tax_code         text,
  revenue_category text,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE invoice_line IS 'Invoice line. Workday: customer_invoice_line (211 cols), customer_contract_line_invoice_application.';

-- ---------- Revenue recognition ---------------------------------------
CREATE TABLE revenue_schedule (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  contract_line_id uuid NOT NULL REFERENCES contract_line(id) ON DELETE CASCADE,
  method           text NOT NULL CHECK (method IN ('as_billed','straight_line','percent_complete','milestone','manual')),
  start_date       date,
  end_date         date,
  total_amount     numeric(18,2),
  status           text NOT NULL DEFAULT 'active' CHECK (status IN ('draft','active','on_hold','completed','cancelled')),
  attributes       jsonb NOT NULL DEFAULT '{}',
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE revenue_schedule IS 'Revenue plan per contract line. Workday: revenue_recognition_schedule, revenue_recognition_schedule_template, schedule_type, revenue_treatment.';

CREATE TABLE revenue_installment (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  revenue_schedule_id uuid NOT NULL REFERENCES revenue_schedule(id) ON DELETE CASCADE,
  period_start        date NOT NULL,
  period_end          date NOT NULL,
  amount              numeric(18,2) NOT NULL,
  percent_complete    numeric(5,2),
  status              text NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled','recognized','on_hold','cancelled','reversed')),
  recognized_at       timestamptz,
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE revenue_installment IS 'Revenue per period. Workday: revenue_recognition_installment + revenue_recognition_installment_line (merged), percent_complete_line, revenue_status.';

-- ---------- AI-native cross-cutting -----------------------------------
CREATE TABLE note (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  entity_type text NOT NULL,                         -- 'project','customer_contract',...
  entity_id   uuid NOT NULL,
  author_person_id uuid REFERENCES person(id),
  body        text NOT NULL,                         -- EMBED: status reports, meeting notes, risks
  kind        text NOT NULL DEFAULT 'note' CHECK (kind IN ('note','status_report','risk','decision','ai_summary')),
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE note IS 'Polymorphic notes/status reports. Workday: note (+ contract/billing notes columns).';

CREATE TABLE ai_embedding (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  entity_type text NOT NULL,
  entity_id   uuid NOT NULL,
  field       text NOT NULL,                         -- which text column was embedded
  chunk_no    integer NOT NULL DEFAULT 0,
  content     text NOT NULL,
  model       text NOT NULL,
  embedding   real[] NOT NULL,                       -- Postgres: swap for vector(N) with pgvector; DuckDB: FLOAT[] + vss
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  UNIQUE (entity_type, entity_id, field, chunk_no, model)
);
COMMENT ON TABLE ai_embedding IS 'Semantic index for any entity text (RAG, staffing match, similar projects). Workday: none (inferred).';

ALTER TABLE customer_contract   ADD CONSTRAINT customer_contract_opportunity_fk FOREIGN KEY (opportunity_id) REFERENCES opportunity(id);
ALTER TABLE resource_assignment ADD CONSTRAINT resource_assignment_rr_fk FOREIGN KEY (resource_request_id) REFERENCES resource_request(id) ON DELETE SET NULL;
ALTER TABLE task_assignment     ADD CONSTRAINT task_assignment_rr_fk FOREIGN KEY (resource_request_id) REFERENCES resource_request(id);
ALTER TABLE billing_installment  ADD CONSTRAINT bi_invoice_line_fk FOREIGN KEY (invoice_line_id) REFERENCES invoice_line(id);
ALTER TABLE billable_transaction ADD CONSTRAINT bt_invoice_line_fk FOREIGN KEY (invoice_line_id) REFERENCES invoice_line(id);

CREATE INDEX ix_alloc_period           ON resource_allocation (period_start);
CREATE INDEX ix_ptxn_project_date      ON project_transaction (project_id, txn_date);
CREATE INDEX ix_btxn_status            ON billable_transaction (status, project_id);
CREATE INDEX ix_invoice_customer       ON invoice (customer_id, invoice_date);
CREATE INDEX ix_note_entity            ON note (entity_type, entity_id);
CREATE INDEX ix_embedding_entity       ON ai_embedding (entity_type, entity_id);

CREATE VIEW v_worker_week_load WITH (security_invoker = true) AS
SELECT ra.employment_id, al.period_start, SUM(al.hours) AS booked_hours,
       MAX(w.weekly_capacity_hours) AS capacity_hours,
       SUM(al.hours) / NULLIF(MAX(w.weekly_capacity_hours),0) AS utilisation
FROM resource_allocation al
JOIN resource_assignment ra ON ra.id = al.resource_assignment_id
JOIN worker_profile w ON w.employment_id = ra.employment_id
GROUP BY ra.employment_id, al.period_start;
COMMENT ON VIEW v_worker_week_load IS 'Forecast utilisation per worker-week (Workday: resource forecast reports).';

CREATE VIEW v_project_actuals WITH (security_invoker = true) AS
SELECT p.id AS project_id, p.name,
       (SELECT COALESCE(SUM(t.hours),0) FROM time_entry t WHERE t.project_id = p.id AND t.status IN ('approved','billed')) AS actual_hours,
       (SELECT COALESCE(SUM(x.cost_amount),0) FROM project_transaction x WHERE x.project_id = p.id) AS actual_cost,
       (SELECT COALESCE(SUM(il.amount),0) FROM invoice_line il JOIN invoice i ON i.id = il.invoice_id
         WHERE il.project_id = p.id AND i.status NOT IN ('draft','cancelled')) AS invoiced,
       p.budget_hours, p.budget_cost, p.budget_revenue
FROM project p;
COMMENT ON VIEW v_project_actuals IS 'Budget vs actuals (fills the catalog gap: no project actuals object).';

-- updated_at maintenance for the tables this file created (skips tables that already have the trigger)
DO $$ DECLARE t text; BEGIN
  FOR t IN SELECT c.table_name FROM information_schema.columns c
           JOIN information_schema.tables tb ON tb.table_name = c.table_name AND tb.table_schema = c.table_schema
           WHERE c.column_name = 'updated_at' AND c.table_schema = current_schema() AND tb.table_type = 'BASE TABLE'
             AND NOT EXISTS (SELECT 1 FROM pg_trigger g JOIN pg_class r ON r.oid = g.tgrelid
                             WHERE r.relname = c.table_name AND r.relnamespace = current_schema()::regnamespace
                               AND g.tgname = 'trg_' || c.table_name || '_updated')
  LOOP EXECUTE format('CREATE TRIGGER trg_%1$s_updated BEFORE UPDATE ON %1$I FOR EACH ROW EXECUTE FUNCTION set_updated_at()', t);
  END LOOP; END $$;

-- Applications connect through core_app (blueprint/core 0007, SEC-001). Deny by default, as the core does (SEC-027):
-- every PSA table has row-level security on and no policy, so core_app sees and writes no rows until SEC-005 adds
-- policies. Tables that hold or point at a worker or person also FORCE it, so the owner is held to it too; run
-- migrations and seed.sh as a role with BYPASSRLS. The views are security_invoker, so they never bypass it.
GRANT USAGE ON SCHEMA psa TO core_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA psa TO core_app;
DO $$ DECLARE t text; BEGIN
  FOR t IN SELECT c.relname FROM pg_class c WHERE c.relnamespace = 'psa'::regnamespace AND c.relkind = 'r' LOOP
    EXECUTE format('ALTER TABLE psa.%I ENABLE ROW LEVEL SECURITY', t);
  END LOOP;
  FOR t IN SELECT DISTINCT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid
           WHERE c.relnamespace = 'psa'::regnamespace AND c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped
             AND (a.attname = 'employment_id' OR a.attname LIKE '%person_id') LOOP
    EXECUTE format('ALTER TABLE psa.%I FORCE ROW LEVEL SECURITY', t);
  END LOOP;
END $$;

-- Optional semantic search with pgvector (free on Supabase/Neon):
--   CREATE EXTENSION IF NOT EXISTS vector;
--   ALTER TABLE ai_embedding ALTER COLUMN embedding TYPE vector(1536) USING embedding::vector;
--   CREATE INDEX ON ai_embedding USING hnsw (embedding vector_cosine_ops);
