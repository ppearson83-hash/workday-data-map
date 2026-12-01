# HR Data Model (from the Workday Data Cloud catalog)

Source: `source/catalog_columns.csv` (1,250 tables, 19,331 columns, all `workday_core.public`).
Generated data: `data/hr_tables.csv`, `hr_columns.csv`, `hr_relationships.csv`, `table_security_domains.csv`,
`hr_core_entities.json`, plus `all_tables_classification.csv` (every table with its area and how it was classified).

## Headline stats

| | count |
|---|---|
| Tables in catalog | 1,250 (870 classed non-HR: finance, procurement, projects, student/higher-ed) |
| HR tables | **380** (249 high, 86 medium, 45 low confidence) |
| HR columns | 4,632 (1,119 FK, 657 FK[] multi-valued, 380 PK) |
| HR relationships (FK edges, after expanding multi-target refs) | 2,931 (1,682 many-to-one, 1,249 many-to-many; 2,286 HR to HR) |
| Stub tables (only `id`, `workday_id`, `display_id`) | 247 of the 380 HR tables (916 of 1,250 overall) |
| Table-level security domains on HR tables | 234 distinct (about 1.4 per table) |
| Column-level security domains on HR columns | 378 distinct |

| HR area | tables | | HR area | tables |
|---|---|---|---|---|
| talent_performance_learning | 111 | | compensation | 17 |
| core_person_worker | 68 | | absence_time_off | 15 |
| security_and_config | 50 | | time_tracking | 15 |
| position_job_org | 38 | | benefits | 7 |
| recruiting | 36 | | payroll | 23 |

This tenant catalog leans towards higher education and finance. Benefits, compensation and payroll appear mostly
as reference stubs (for example `bonus_plan`, `merit_plan` and `health_care_election` have 3 columns each). Learning is large because the
learning catalog and questionnaires are fully exposed.

## How tables were classified

Rules are applied in order (see `classified_by` in the CSVs):

1. **Table security domains** (1,000 tables). Each domain is mapped to an area by regex. For example `Worker Data: Time Off*` maps to
   absence, `Candidate Data:*` and `Job Requisition Data` to recruiting, `Person Data:*` to core, and `Set Up: Payroll*` to payroll. Anything
   with Student, Supplier, Customer, Project, Bank, Settlement, Expense and similar words counts as a non-HR vote. The area with the most votes wins. Confidence is
   high when all domains agree, medium when the winner has at least half the votes, and low otherwise. Shared tables whose HR votes are at least
   equal to the non-HR votes (for example `currency` or the payment-election `account`) are treated as HR at reduced confidence.
   Traps handled: `Worker Data: Expense Report`, `Credit Card Transactions`, `Spend Authorization` and
   `Requisitions` are finance and procurement. `Supplier Portal - Time and Tasks` is not time tracking.
2. **Generic domains are ignored**: `Public Reporting Items`, `Audits: Workday Support` and `Internal Requests (public)`.
3. **Stubs and lookups with only generic domains** (about 215 tables) are classified by a table-name keyword
   (for example `payroll_state_authority` goes to payroll). Failing that, they take the majority area of the tables that reference them, at low confidence.
4. **33 manual pins** for known mistakes. For example `job_level` and `worker_type` go to position_job_org,
   `time_type` to time_tracking, `pay_rate_type` to compensation, `succession_pool` to talent (its domain says Talent Pool),
   and the `campaign*` tables to learning campaigns.

Known grey zones (low confidence): questionnaires and surveys (shared by recruiting and talent), generic enums
(`status`, `common_status`, `locale`, `time_zone`), which are filed under security_and_config as platform reference data, and the
payroll tax-authority stubs.

## The hub entities

- **worker** (380 columns, referenced by 149 tables) is the centre. It is a *denormalised current-state
  snapshot*: the current position, job profile, manager, organisations, pay range and demographics are flattened onto one row,
  plus many-to-many arrays pointing at its history (`staffing_event`, `leave_request_event`, `time_off_entry`,
  `payroll_result`, `health_care_election`, `job_application`, `skill`, `case`). It has one table domain but 183 column domains.
- **position** (241 columns) holds the seat in headcount: job profile, supervisory org, company, location, work shift, open
  job requisition, and the worker filling it. `position_restrictions` and `hiring_restrictions` cover the job-management
  variants. Many FKs are typed `position | position_restrictions | hiring_restrictions`.
- **Organisations**: `company` (123 tables reference it), `cost_center`, `region`, `custom_organization`, `matrix_organization`, `pay_group`,
  `supervisory_organization`, `location`/`location_hierarchy`. They are polymorphic: most "organization" columns reference
  **all nine** org types at once.
- **Job catalogue**: `job_profile`, `job_family`, `job_category`, `job_level`, `management_level`, `compensation_pay_range`
  (the compensation grade) and `compensation_basis`.
- **Recruiting chain**: `job_requisition` connects to `job_application` (candidate times requisition, with stages), then `candidate`, then `pre_hire`, then `worker`.
  `pre_hire` is referenced by 67 tables, because pre-hire is the person record before hire.
- **Person** is a 3-column stub. Personal data lives on `worker`, `candidate` and `pre_hire`, and there is **no worker to person FK**.

`data/hr_core_entities.json` lists 56 core entities with 18 key attributes each, their relationships to other core entities,
table domains and their most frequent column domains.

## Patterns worth copying (or fixing)

**Business-process events.** About 13 HR tables are `*_event` tables (`staffing_event`, `leave_request_event`, `leave_return_event`,
`time_off_event`, `job_requisition_event`, `job_application_event`, `post_job_event`, `background_check_event`,
`worker_calibration_event`, `correction_event` and others). They share a common envelope:
`effective_date`, `transaction_effective_moment`, `transaction_entry_moment`, `business_process_name`,
`business_process_reason`/`_category`, `transaction_status`, `date_and_time_initiated`/`_completed`, `due_date`,
`initiating_action`. The event *is* the change record. Effective dating lives on events, not as versioned master rows:
46 HR columns are `*effective_date` and 9 are `transaction_effective_moment`.

**Before and after values.** Events carry `*_proposed` (79 columns) and `*_previous` values (for example `job_profile_proposed`,
`position_previous`, `supervisory_organization_previous`), while master tables carry `*_current` (84 columns). This gives a
bitemporal-ish model: what changed, when it is effective, and when it was entered.

**Multi-valued references.** `FK[]` columns are `ARRAY(BIGINT)` (666 HR columns). They express many-to-many links without
join tables (`worker.health_care_elections`, `job_requisition.hiring_manager_s`, `job_profile.skills_on_job_profile`).
For a relational rebuild, each becomes a junction table. In DuckDB/Parquet you can keep them as `LIST` columns and `UNNEST`.

**Polymorphic FKs.** 140 HR columns reference more than one table (`reference_tables` contains `|`). The most common, on 73
columns, is "any organisation" (company, cost_center, custom_organization, location_hierarchy, matrix_organization, pay_group,
region, retiree_organization, supervisory_organization). Treat it as one `organization` super-type with an `org_type`
column. This is also why `fk_in_count` is inflated for region and custom_organization.

**Stubs.** 247 HR tables carry only identity (`id`, `workday_id`, `display_id`). The catalog shows that they exist and how they connect, not
what attributes they have. Benefit plans, comp plans and most enums need their attributes designed from Workday docs.

## How security attaches

- **Table level** (`table_domains`): the domains that secure the business object as a whole, about 1.4 per HR table. For example
  `job_requisition` uses Job Requisition Data, and `position` uses Worker Data: All Positions.
- **Column level** (`column_domains`): each field is secured on its own, and this is much finer grained (378 distinct domains on HR
  columns). `worker` has 1 table domain but 183 column domains, so its salary fields sit under
  `Worker Data: Compensation by Organization`, IDs under `Person Data: ID Information`, and leave under `Worker Data: Leave of
  Absence`, with self-service twins (`Self-Service: ...`) for the employee's own record.
- 2,392 of the 4,632 HR columns (52%) are only `Public Reporting Items`, so they are visible to anyone who can see the instance.
- For an AI-native rebuild, **policy belongs on the column (attribute) and is evaluated per row relationship**:
  self, manager chain, HR partner for an org. A table-level grant cannot express this, and agents answering questions
  need exactly this field-level filter before retrieval. `table_security_domains.csv` and the `column_domains` field
  in `hr_columns.csv` give the starting policy map.

## Core ER diagram (25 entities)

```mermaid
erDiagram
    WORKER }o--|| POSITION : position
    WORKER }o--|| PRE_HIRE : pre_hire
    WORKER }o--|| COMPENSATION_PAY_RANGE : total_base_pay_range
    WORKER }o--|| PERFORMANCE_REVIEW : most_recent_review
    WORKER }o--o{ STAFFING_EVENT : position_history
    WORKER }o--o{ LEAVE_REQUEST_EVENT : leave_of_absence_requests
    WORKER }o--o{ TIME_OFF_PLAN : all_time_off_plans
    WORKER }o--o{ TIME_OFF_ENTRY : time_off_details
    WORKER }o--o{ HEALTH_CARE_ELECTION : health_care_elections
    WORKER }o--o{ DEPENDENT : dependents
    WORKER }o--o{ PAYROLL_RESULT : payroll_results_completed
    WORKER }o--o{ SKILL : active_skills
    WORKER }o--o{ EMPLOYEE_CONTRACT : employee_contracts
    POSITION }o--|| JOB_PROFILE : job_profile
    POSITION }o--|| SUPERVISORY_ORGANIZATION : supervisory_org
    POSITION }o--|| COMPANY : company
    POSITION }o--|| LOCATION : location
    POSITION }o--|| JOB_REQUISITION : open_job_requisition
    POSITION }o--o{ COST_CENTER : organizations
    JOB_PROFILE }o--o{ JOB_FAMILY : job_family_group
    JOB_PROFILE }o--|| MANAGEMENT_LEVEL : management_level
    JOB_PROFILE }o--o{ COMPENSATION_PAY_RANGE : compensation_grade_profile
    STAFFING_EVENT }o--|| POSITION : position
    STAFFING_EVENT }o--|| JOB_PROFILE : job_profile_proposed
    STAFFING_EVENT }o--|| SUPERVISORY_ORGANIZATION : supervisory_organization
    STAFFING_EVENT }o--|| JOB_REQUISITION : job_requisition
    STAFFING_EVENT }o--|| EMPLOYEE_CONTRACT : employee_contract
    JOB_REQUISITION }o--|| COMPANY : company
    JOB_REQUISITION }o--o{ WORKER : hiring_managers
    JOB_APPLICATION }o--|| JOB_REQUISITION : job_requisition
    JOB_APPLICATION }o--|| CANDIDATE : candidate
    JOB_APPLICATION }o--|| PRE_HIRE : pre_hire
    LEAVE_REQUEST_EVENT }o--|| POSITION : position
    LEAVE_REQUEST_EVENT }o--o{ DEPENDENT : dependent
    TIME_OFF_ENTRY }o--|| POSITION : position
    PERFORMANCE_REVIEW }o--|| WORKER : employee
    SUPERVISORY_ORGANIZATION }o--o{ WORKER : managers
    COST_CENTER }o--o{ SUPERVISORY_ORGANIZATION : org_and_superiors
    PAY_GROUP }o--o{ WORKER : employees
```

Every edge above is a real FK in the catalog. `}o--||` means FK (many-to-one) and `}o--o{` means FK[] (multi-valued).

## Implications for a free, AI-native HR system

- Model **worker, position, org (one super-type) and job_profile** as the master tables, and put every change in a single
  `hr_event` table using the envelope above. Derive the 380-column worker snapshot as a view or materialised Parquet,
  instead of maintaining it by hand.
- Keep `FK[]` as list columns in Parquet and DuckDB, and expose them as junction tables only where writes need them.
- Carry `column_domains` forward as attribute tags. They drive both UI masking and what an LLM agent may retrieve.
