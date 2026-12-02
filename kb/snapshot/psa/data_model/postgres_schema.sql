-- =====================================================================
-- Open PSA core schema (free to run, AI-native)
-- Derived from the Workday PSA data catalog (source=catalog + inferred).
-- Target: PostgreSQL 14+ (Supabase/Neon free tiers, or local).
-- DuckDB (tested 2.0): apply 3 mechanical edits - (a) `jsonb` -> `JSON`,
--   (b) drop `ON DELETE CASCADE|SET NULL` clauses (DuckDB FKs are RESTRICT only),
--   (c) skip `ALTER TABLE ... ADD CONSTRAINT` lines (deferred FKs) and the
--   "POSTGRES ONLY" section at the bottom. Validated on PostgreSQL 16 as-is.
-- Conventions:
--   * uuid PKs, created_at/updated_at on every table, soft status via text + CHECK
--     (portable, no enums), money as numeric(18,2), rates numeric(18,4).
--   * `attributes jsonb` on every business table = extensibility instead of
--     Workday's 100-200 worktag/custom columns per object.
--   * Embeddings live in ONE side table (ai_embedding) keyed by entity, so any
--     row can be semantically searched without widening business tables.
--     Tables where semantic search pays off are marked  -- EMBED: ...
--   * Every table comment names the Workday table_id(s) it replaces.
-- =====================================================================

-- ---------- Shared / reference ---------------------------------------
CREATE TABLE company (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name          text NOT NULL,
  base_currency char(3) NOT NULL DEFAULT 'GBP',      -- ISO 4217, replaces currency table
  country       char(2),
  attributes    jsonb NOT NULL DEFAULT '{}',
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE company IS 'Legal entity. Workday: company (+ currency, business_unit as attributes).';

CREATE TABLE org_unit (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id  uuid REFERENCES company(id),
  parent_id   uuid REFERENCES org_unit(id),
  kind        text NOT NULL DEFAULT 'team' CHECK (kind IN ('team','cost_center','practice','region','business_unit')),
  name        text NOT NULL,
  attributes  jsonb NOT NULL DEFAULT '{}',
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE org_unit IS 'One self-referencing org tree. Workday: supervisory_organization, cost_center, region, business_unit, custom_organization.';

CREATE TABLE worker (
  id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id            uuid REFERENCES company(id),
  org_unit_id           uuid REFERENCES org_unit(id),
  manager_id            uuid REFERENCES worker(id),
  full_name             text NOT NULL,
  email                 text UNIQUE,
  job_title             text,
  worker_type           text NOT NULL DEFAULT 'employee' CHECK (worker_type IN ('employee','contractor','subcontractor','placeholder')),
  location              text,
  weekly_capacity_hours numeric(6,2) NOT NULL DEFAULT 37.5,
  cost_rate             numeric(18,4),               -- standard hourly cost
  cost_currency         char(3),
  hire_date             date,
  end_date              date,
  active                boolean NOT NULL DEFAULT true,
  bio                   text,                        -- EMBED: skills/experience search for staffing
  attributes            jsonb NOT NULL DEFAULT '{}',
  created_at            timestamptz NOT NULL DEFAULT now(),
  updated_at            timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE worker IS 'Person who delivers or manages work. Workday: worker (380 cols trimmed), job_profile, job_level, worker_type, position (as attributes). Basis for a separate HR module.';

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
  worker_id   uuid NOT NULL REFERENCES worker(id) ON DELETE CASCADE,
  skill_id    uuid NOT NULL REFERENCES skill(id) ON DELETE CASCADE,
  proficiency smallint CHECK (proficiency BETWEEN 1 AND 5),
  source      text NOT NULL DEFAULT 'self' CHECK (source IN ('self','manager','inferred_ai')),
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (worker_id, skill_id)
);
COMMENT ON TABLE worker_skill IS 'Worker x skill with proficiency. Workday: not in catalog (gap); inferred_ai rows come from CVs/timesheet text.';

CREATE TABLE project_role (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name             text NOT NULL UNIQUE,
  category         text,
  default_bill_rate numeric(18,4),
  default_cost_rate numeric(18,4),
  currency         char(3),
  description      text,
  attributes       jsonb NOT NULL DEFAULT '{}',
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE project_role IS 'Delivery role (Consultant, PM...). Workday: project_role, project_role_category.';

CREATE TABLE resource_pool (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name        text NOT NULL,
  owner_id    uuid REFERENCES worker(id),
  rule        jsonb,                                 -- dynamic membership filter (e.g. {"skill":"SAP"})
  attributes  jsonb NOT NULL DEFAULT '{}',
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE resource_pool IS 'Staffing pool. Workday: resource_pool, dynamic_resource_pool.';

CREATE TABLE resource_pool_member (
  pool_id    uuid NOT NULL REFERENCES resource_pool(id) ON DELETE CASCADE,
  worker_id  uuid NOT NULL REFERENCES worker(id) ON DELETE CASCADE,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (pool_id, worker_id)
);
COMMENT ON TABLE resource_pool_member IS 'Static pool membership. Workday: resource_pool (membership not exposed in catalog).';

CREATE TABLE customer (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name             text NOT NULL,
  status           text NOT NULL DEFAULT 'active' CHECK (status IN ('prospect','active','inactive')),
  category         text,
  default_currency char(3),
  payment_terms_days integer DEFAULT 30,
  billing_email    text,
  billing_address  jsonb,
  tax_id           text,
  notes            text,                              -- EMBED: account context for AI assistants
  attributes       jsonb NOT NULL DEFAULT '{}',
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE customer IS 'Client. Workday: customer (225 cols trimmed), customer_category, payment_terms.';

CREATE TABLE opportunity (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  customer_id   uuid NOT NULL REFERENCES customer(id),
  name          text NOT NULL,
  status        text NOT NULL DEFAULT 'open' CHECK (status IN ('open','won','lost','cancelled')),
  amount        numeric(18,2),
  currency      char(3),
  close_date    date,
  probability   numeric(5,2),
  owner_id      uuid REFERENCES worker(id),
  description   text,                                 -- EMBED: scope text, reused to draft SOWs
  attributes    jsonb NOT NULL DEFAULT '{}',
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE opportunity IS 'Pipeline deal feeding soft-booked demand. Workday: opportunity.';

CREATE TABLE service_item (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name         text NOT NULL,
  line_type    text NOT NULL DEFAULT 'time_and_materials'
               CHECK (line_type IN ('time_and_materials','fixed_fee','milestone','subscription','expense','usage')),
  unit         text NOT NULL DEFAULT 'hour',
  unit_price   numeric(18,4),
  revenue_category text,
  attributes   jsonb NOT NULL DEFAULT '{}',
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE service_item IS 'Sellable item/service. Workday: sales_item, sales_item_group, contract_line_type, revenue_category, unit_of_measure.';

CREATE TABLE rate_card (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name        text NOT NULL,
  currency    char(3) NOT NULL,
  valid_from  date,
  valid_to    date,
  attributes  jsonb NOT NULL DEFAULT '{}',
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE rate_card IS 'Bill rate sheet. Workday: contract_rate_sheet, usage_billing_rate, sales_item_price_list (headers only in catalog).';

CREATE TABLE rate_card_line (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  rate_card_id  uuid NOT NULL REFERENCES rate_card(id) ON DELETE CASCADE,
  project_role_id uuid REFERENCES project_role(id),
  worker_id     uuid REFERENCES worker(id),        -- person-specific override
  service_item_id uuid REFERENCES service_item(id),
  rate          numeric(18,4) NOT NULL,
  unit          text NOT NULL DEFAULT 'hour',
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE rate_card_line IS 'Rate per role/worker/item. Workday: GAP - rate sheet lines/rules not in catalog (billing_rate_application is a stub).';

-- ---------- Customer contracts ----------------------------------------
CREATE TABLE customer_contract (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  contract_number text UNIQUE,
  name            text NOT NULL,
  company_id      uuid NOT NULL REFERENCES company(id),
  customer_id     uuid NOT NULL REFERENCES customer(id),
  bill_to_customer_id uuid REFERENCES customer(id),
  opportunity_id  uuid REFERENCES opportunity(id),
  status          text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','in_approval','approved','on_hold','closed','cancelled')),
  currency        char(3) NOT NULL,
  total_amount    numeric(18,2),
  effective_date  date,
  end_date        date,
  signed_date     date,
  payment_terms_days integer,
  po_number       text,
  salesperson_id  uuid REFERENCES worker(id),
  version         integer NOT NULL DEFAULT 1,
  terms_text      text,                               -- EMBED: contract/SOW clauses for Q&A and obligation extraction
  attributes      jsonb NOT NULL DEFAULT '{}',
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE customer_contract IS 'Contract/SOW header. Workday: customer_contract, customer_contract_type, alternate_customer_contract.';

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

CREATE TABLE contract_line (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  contract_id     uuid NOT NULL REFERENCES customer_contract(id) ON DELETE CASCADE,
  line_number     integer NOT NULL,
  service_item_id uuid REFERENCES service_item(id),
  line_type       text NOT NULL CHECK (line_type IN ('time_and_materials','fixed_fee','milestone','subscription','expense','usage')),
  project_id      uuid,                               -- FK added after project table
  rate_card_id    uuid REFERENCES rate_card(id),
  quantity        numeric(18,4),
  unit_price      numeric(18,4),
  amount          numeric(18,2),                      -- fixed fee / not-to-exceed cap
  revenue_category text,
  revenue_treatment text CHECK (revenue_treatment IN ('as_billed','straight_line','percent_complete','milestone','manual')),
  start_date      date,
  end_date        date,
  status          text NOT NULL DEFAULT 'active' CHECK (status IN ('active','on_hold','closed','cancelled')),
  attributes      jsonb NOT NULL DEFAULT '{}',
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now(),
  UNIQUE (contract_id, line_number)
);
COMMENT ON TABLE contract_line IS 'What is sold and how it bills/recognises. Workday: customer_contract_line (166 cols), contract_line_type, contract_line_fee, contract_discount_premium, contract_line_renewal, revenue_treatment.';

-- ---------- Projects & planning ---------------------------------------
CREATE TABLE project (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code            text UNIQUE,
  name            text NOT NULL,
  company_id      uuid NOT NULL REFERENCES company(id),
  customer_id     uuid REFERENCES customer(id),       -- null = internal project
  contract_id     uuid REFERENCES customer_contract(id),
  parent_id       uuid REFERENCES project(id),        -- programme / hierarchy
  portfolio       text,
  manager_id      uuid REFERENCES worker(id),
  org_unit_id     uuid REFERENCES org_unit(id),
  status          text NOT NULL DEFAULT 'planned' CHECK (status IN ('pipeline','planned','active','on_hold','closed','cancelled')),
  billing_type    text NOT NULL DEFAULT 'time_and_materials' CHECK (billing_type IN ('time_and_materials','fixed_fee','mixed','non_billable')),
  currency        char(3),
  start_date      date,
  end_date        date,
  budget_hours    numeric(12,2),
  budget_cost     numeric(18,2),
  budget_revenue  numeric(18,2),
  health          text CHECK (health IN ('green','amber','red')),  -- can be AI-scored
  description     text,                               -- EMBED: scope/objectives, "find similar past projects"
  attributes      jsonb NOT NULL DEFAULT '{}',
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE project IS 'Engagement. Workday: project (catalog only has ids!), project_hierarchy, project_group, project_portfolio, project_booking_status.';
ALTER TABLE contract_line ADD CONSTRAINT contract_line_project_fk FOREIGN KEY (project_id) REFERENCES project(id);

CREATE TABLE project_phase (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id  uuid NOT NULL REFERENCES project(id) ON DELETE CASCADE,
  parent_id   uuid REFERENCES project_phase(id),
  name        text NOT NULL,
  sort_order  integer NOT NULL DEFAULT 0,
  start_date  date,
  end_date    date,
  attributes  jsonb NOT NULL DEFAULT '{}',
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE project_phase IS 'Phase/WBS level. Workday: project_plan_phase + project_phase (definition merged in; templates via attributes).';

CREATE TABLE project_task (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id       uuid NOT NULL REFERENCES project(id) ON DELETE CASCADE,
  phase_id         uuid REFERENCES project_phase(id) ON DELETE SET NULL,
  parent_id        uuid REFERENCES project_task(id),
  name             text NOT NULL,
  description      text,                              -- EMBED: map free-text time entries to tasks
  sort_order       integer NOT NULL DEFAULT 0,
  start_date       date,
  end_date         date,
  estimated_hours  numeric(12,2),
  percent_complete numeric(5,2) DEFAULT 0,
  is_milestone     boolean NOT NULL DEFAULT false,
  is_billable      boolean NOT NULL DEFAULT true,
  closed_for_time  boolean NOT NULL DEFAULT false,
  depends_on       uuid[],                            -- predecessor task ids (DuckDB: UUID[])
  attributes       jsonb NOT NULL DEFAULT '{}',
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE project_task IS 'Task/milestone. Workday: project_plan_task + project_task (definition), date_milestone, percent_complete_line.';

CREATE TABLE task_assignment (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  task_id         uuid NOT NULL REFERENCES project_task(id) ON DELETE CASCADE,
  worker_id       uuid REFERENCES worker(id),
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
  requirements     text,                             -- EMBED: match against worker.bio + worker_skill
  required_skills  jsonb,                            -- [{"skill":"Workday HCM","min":3}]
  attributes       jsonb NOT NULL DEFAULT '{}',
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE resource_request IS 'Staffing demand line. Workday: project_resource_plan_detail (+ project_resource_plan header folded into project), project_booking_status, unnamed_resource.';
ALTER TABLE task_assignment ADD CONSTRAINT task_assignment_rr_fk FOREIGN KEY (resource_request_id) REFERENCES resource_request(id);

CREATE TABLE resource_assignment (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  resource_request_id uuid REFERENCES resource_request(id) ON DELETE SET NULL,
  project_id          uuid NOT NULL REFERENCES project(id) ON DELETE CASCADE,
  worker_id           uuid NOT NULL REFERENCES worker(id),
  project_role_id     uuid REFERENCES project_role(id),
  task_id             uuid REFERENCES project_task(id),
  booking_type        text NOT NULL DEFAULT 'hard' CHECK (booking_type IN ('soft','hard')),
  source              text NOT NULL DEFAULT 'manual' CHECK (source IN ('manual','ai_suggested','ai_accepted')),
  match_score         numeric(5,4),                   -- AI match confidence
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE resource_assignment IS 'Worker booked to a project. Workday: resource_forecast_line (+ worker arrays on project_resource_plan_detail).';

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
  worker_id   uuid NOT NULL REFERENCES worker(id) ON DELETE CASCADE,
  start_date  date NOT NULL,
  end_date    date NOT NULL,
  hours_per_day numeric(5,2),
  reason      text,                                  -- leave, training, holiday (no HR detail)
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE worker_unavailability IS 'Capacity reduction for scheduling only. Workday: time_off_entry / work_schedule_calendar reduced to availability (full absence mgmt belongs to the HR system).';

-- ---------- Time & expenses -------------------------------------------
CREATE TABLE timesheet (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  worker_id     uuid NOT NULL REFERENCES worker(id),
  period_start  date NOT NULL,
  period_end    date NOT NULL,
  status        text NOT NULL DEFAULT 'open' CHECK (status IN ('open','submitted','approved','rejected')),
  submitted_at  timestamptz,
  approved_by   uuid REFERENCES worker(id),
  approved_at   timestamptz,
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (worker_id, period_start)
);
COMMENT ON TABLE timesheet IS 'Weekly submission/approval envelope. Workday: GAP - no time sheet object in catalog (implied by Enter Time BP).';

CREATE TABLE time_entry (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  timesheet_id    uuid REFERENCES timesheet(id) ON DELETE CASCADE,
  worker_id       uuid NOT NULL REFERENCES worker(id),
  project_id      uuid REFERENCES project(id),
  task_id         uuid REFERENCES project_task(id),
  project_role_id uuid REFERENCES project_role(id),
  work_date       date NOT NULL,
  hours           numeric(6,2) NOT NULL CHECK (hours >= 0 AND hours <= 24),
  time_type       text NOT NULL DEFAULT 'project' CHECK (time_type IN ('project','internal','overtime','travel','absence')),
  is_billable     boolean NOT NULL DEFAULT true,
  status          text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','submitted','approved','rejected','billed')),
  comment         text,                               -- EMBED: narrative -> auto task mapping & invoice text
  source          text NOT NULL DEFAULT 'manual' CHECK (source IN ('manual','timer','calendar','ai_drafted','import')),
  attributes      jsonb NOT NULL DEFAULT '{}',
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE time_entry IS 'Reported hours. Workday: time_block, incomplete_time_block, time_clock_event, time_type, time_type_subtype, time_profile.';

CREATE TABLE expense_report (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  worker_id     uuid NOT NULL REFERENCES worker(id),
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
  worker_id       uuid REFERENCES worker(id),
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
  worker_id        uuid REFERENCES worker(id),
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
ALTER TABLE billing_installment  ADD CONSTRAINT bi_invoice_line_fk FOREIGN KEY (invoice_line_id) REFERENCES invoice_line(id);
ALTER TABLE billable_transaction ADD CONSTRAINT bt_invoice_line_fk FOREIGN KEY (invoice_line_id) REFERENCES invoice_line(id);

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
  author_id   uuid REFERENCES worker(id),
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

CREATE TABLE event_log (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  occurred_at timestamptz NOT NULL DEFAULT now(),
  actor_type  text NOT NULL CHECK (actor_type IN ('user','agent','system')),
  actor_id    text,
  entity_type text NOT NULL,
  entity_id   uuid,
  action      text NOT NULL,                         -- e.g. 'time_entry.approved', mirrors Workday BP events
  payload     jsonb,
  rationale   text                                   -- agent explanation for human review
);
COMMENT ON TABLE event_log IS 'Append-only business-process/audit stream; replaces Workday BP event history and lets agents act with an audit trail. Workday: *_event tables (billing_schedule_event, staffing_event...) generalised.';

CREATE TABLE approval_task (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  entity_type  text NOT NULL,
  entity_id    uuid NOT NULL,
  step         text NOT NULL,                        -- 'approve_timesheet','approve_invoice',...
  assignee_id  uuid REFERENCES worker(id),
  status       text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','delegated','auto_approved')),
  ai_recommendation text,                            -- agent pre-check result
  decided_at   timestamptz,
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE approval_task IS 'Human-in-the-loop inbox for business-process steps. Workday: business process steps/inbox (not in data catalog).';

-- ---------- Indexes ---------------------------------------------------
CREATE INDEX ix_time_entry_worker_date ON time_entry (worker_id, work_date);
CREATE INDEX ix_time_entry_project     ON time_entry (project_id, work_date);
CREATE INDEX ix_alloc_period           ON resource_allocation (period_start);
CREATE INDEX ix_assignment_worker      ON resource_assignment (worker_id);
CREATE INDEX ix_ptxn_project_date      ON project_transaction (project_id, txn_date);
CREATE INDEX ix_btxn_status            ON billable_transaction (status, project_id);
CREATE INDEX ix_invoice_customer       ON invoice (customer_id, invoice_date);
CREATE INDEX ix_note_entity            ON note (entity_type, entity_id);
CREATE INDEX ix_embedding_entity       ON ai_embedding (entity_type, entity_id);
CREATE INDEX ix_event_entity           ON event_log (entity_type, entity_id, occurred_at);

-- ---------- Handy views (portable) ------------------------------------
CREATE VIEW v_worker_week_load AS
SELECT ra.worker_id, al.period_start, SUM(al.hours) AS booked_hours,
       MAX(w.weekly_capacity_hours) AS capacity_hours,
       SUM(al.hours) / NULLIF(MAX(w.weekly_capacity_hours),0) AS utilisation
FROM resource_allocation al
JOIN resource_assignment ra ON ra.id = al.resource_assignment_id
JOIN worker w ON w.id = ra.worker_id
GROUP BY ra.worker_id, al.period_start;
COMMENT ON VIEW v_worker_week_load IS 'Forecast utilisation per worker-week (Workday: resource forecast reports).';

CREATE VIEW v_project_actuals AS
SELECT p.id AS project_id, p.name,
       (SELECT COALESCE(SUM(t.hours),0) FROM time_entry t WHERE t.project_id = p.id AND t.status IN ('approved','billed')) AS actual_hours,
       (SELECT COALESCE(SUM(x.cost_amount),0) FROM project_transaction x WHERE x.project_id = p.id) AS actual_cost,
       (SELECT COALESCE(SUM(il.amount),0) FROM invoice_line il JOIN invoice i ON i.id = il.invoice_id
         WHERE il.project_id = p.id AND i.status NOT IN ('draft','cancelled')) AS invoiced,
       p.budget_hours, p.budget_cost, p.budget_revenue
FROM project p;
COMMENT ON VIEW v_project_actuals IS 'Budget vs actuals (fills the catalog gap: no project actuals object).';

-- ---------- POSTGRES ONLY (skip on DuckDB) ----------------------------
-- updated_at maintenance
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
DO $$ DECLARE t text; BEGIN
  FOR t IN SELECT c.table_name FROM information_schema.columns c
           JOIN information_schema.tables tb ON tb.table_name = c.table_name AND tb.table_schema = c.table_schema
           WHERE c.column_name = 'updated_at' AND c.table_schema = current_schema() AND tb.table_type = 'BASE TABLE'
  LOOP EXECUTE format('CREATE TRIGGER trg_%1$s_updated BEFORE UPDATE ON %1$I FOR EACH ROW EXECUTE FUNCTION set_updated_at()', t);
  END LOOP; END $$;
-- Optional semantic search with pgvector (free on Supabase/Neon):
--   CREATE EXTENSION IF NOT EXISTS vector;
--   ALTER TABLE ai_embedding ALTER COLUMN embedding TYPE vector(1536) USING embedding::vector;
--   CREATE INDEX ON ai_embedding USING hnsw (embedding vector_cosine_ops);
-- Multi-tenant / row-level security: add tenant_id uuid to each table and enable RLS policies.
