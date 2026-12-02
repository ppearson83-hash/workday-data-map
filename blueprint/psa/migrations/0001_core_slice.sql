-- PSA migration 0001 (PSA-001): the core slice. Projects, contracts, rate cards, assignments and time on the
-- shared core (blueprint/core). Workers are core employments; worker_profile holds PSA-only facts.
-- Applied by blueprint/psa/migrate.sh after blueprint/core/migrate.sh. blueprint/psa/schema.sql is generated from
-- these files (python3 blueprint/psa/build_schema.py); edit the migrations, not schema.sql.

CREATE SCHEMA IF NOT EXISTS psa;
-- Put psa first and keep whatever the session already searches (public, or core in blueprint/check), so new
-- objects land in psa and core names still resolve. A DO block keeps psql output clean.
DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path'), false); END $$;

-- company, org_unit (org_type team, practice, business_unit), currency, person, employment, event_log, bp_instance
-- and bp_task are in the shared core. PSA events go to event_log and approvals to bp_task (approval_task is gone).
-- customer stays here until FIN-005 moves Finance's party into the core (ownership.csv).

CREATE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;

CREATE TABLE worker_profile (
  employment_id         uuid PRIMARY KEY REFERENCES employment(id) ON DELETE CASCADE,
  weekly_capacity_hours numeric(6,2) NOT NULL DEFAULT 37.5,
  cost_rate             numeric(18,4),               -- standard hourly cost (class: compensation)
  cost_currency         char(3) REFERENCES currency(code),
  location              text,                        -- delivery location for staffing; HR's assignment.location_id is the record
  bio                   text,                        -- EMBED: skills/experience search for staffing
  attributes            jsonb NOT NULL DEFAULT '{}',
  created_at            timestamptz NOT NULL DEFAULT now(),
  updated_at            timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE worker_profile IS 'PSA-only facts about a worker, keyed by the core employment (PSA-001). Name, email, manager, job, org and dates come from the core person, employment, assignment and org_assignment. Workday: worker (capacity, cost and skills columns), job_profile (rates).';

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
  employment_id uuid REFERENCES employment(id),        -- person-specific override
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
  opportunity_id  uuid,                               -- FK added in 0002 with opportunity
  status          text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','in_approval','approved','on_hold','closed','cancelled')),
  currency        char(3) NOT NULL,
  total_amount    numeric(18,2),
  effective_date  date,
  end_date        date,
  signed_date     date,
  payment_terms_days integer,
  po_number       text,
  salesperson_person_id uuid REFERENCES person(id),
  version         integer NOT NULL DEFAULT 1,
  terms_text      text,                               -- EMBED: contract/SOW clauses for Q&A and obligation extraction
  attributes      jsonb NOT NULL DEFAULT '{}',
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE customer_contract IS 'Contract/SOW header. Workday: customer_contract, customer_contract_type, alternate_customer_contract.';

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
  manager_person_id uuid REFERENCES person(id),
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
ALTER TABLE contract_line ADD CONSTRAINT contract_line_project_fk FOREIGN KEY (project_id) REFERENCES project(id);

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

CREATE TABLE resource_assignment (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  resource_request_id uuid,                            -- FK added in 0002 with resource_request
  project_id          uuid NOT NULL REFERENCES project(id) ON DELETE CASCADE,
  employment_id       uuid NOT NULL REFERENCES employment(id),
  project_role_id     uuid REFERENCES project_role(id),
  task_id             uuid REFERENCES project_task(id),
  booking_type        text NOT NULL DEFAULT 'hard' CHECK (booking_type IN ('soft','hard')),
  source              text NOT NULL DEFAULT 'manual' CHECK (source IN ('manual','ai_suggested','ai_accepted')),
  match_score         numeric(5,4),                   -- AI match confidence
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE resource_assignment IS 'Worker booked to a project. Workday: resource_forecast_line (+ worker arrays on project_resource_plan_detail).';

-- ---------- Time & expenses -------------------------------------------
CREATE TABLE timesheet (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  employment_id uuid NOT NULL REFERENCES employment(id),
  period_start  date NOT NULL,
  period_end    date NOT NULL,
  status        text NOT NULL DEFAULT 'open' CHECK (status IN ('open','submitted','approved','rejected')),
  submitted_at  timestamptz,
  approved_by_person_id uuid REFERENCES person(id),
  approved_at   timestamptz,
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (employment_id, period_start)
);
COMMENT ON TABLE timesheet IS 'Weekly submission/approval envelope. Workday: GAP - no time sheet object in catalog (implied by Enter Time BP).';

CREATE TABLE time_entry (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  timesheet_id    uuid REFERENCES timesheet(id) ON DELETE CASCADE,
  employment_id   uuid NOT NULL REFERENCES employment(id),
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

CREATE INDEX ix_time_entry_worker_date ON time_entry (employment_id, work_date);
CREATE INDEX ix_time_entry_project     ON time_entry (project_id, work_date);
CREATE INDEX ix_assignment_worker      ON resource_assignment (employment_id);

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
