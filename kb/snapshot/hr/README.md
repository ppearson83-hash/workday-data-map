# Workday HR knowledge base

A linked, machine-readable map of Workday HCM: **data (catalog tables) -> business process -> web service operation -> security domain / group**.
It is the blueprint for a free-to-run, AI-native HR system. Everything is plain CSV/JSON with stable keys, so it loads straight into
DuckDB (CLI, Python or DuckDB-WASM in a Vercel explorer).

Sources: the Workday Data Cloud catalog (`source/catalog_columns.csv`), Workday's web service operation catalogue (metadata only,
nothing executed), doc.workday.com, general Workday knowledge and, for security, a **real read-only extract of the demo tenant's
Domain Security Policy Summary report** (`data/tenant_*`, see `data/tenant_security_README.md`). It covers 10 functional areas.
No other tenant data was read.

## Layout

```
hr-kb/
  README.md                 this file
  source/catalog_columns.csv raw catalog (19k column rows; read with keep_default_na=False)
  docs/                     narrative docs: data-model, business-processes, web-services, security-model, ai-native-design
  scripts/                  build_data_model.py, build_business_processes.py, build_crosswalk.py (re-runnable)
  data/
    manifest.json           every data file: description, rows, columns, primary key, joins   <- start here
    -- research outputs --
    hr_tables.csv, hr_columns.csv, hr_relationships.csv, table_security_domains.csv,
    all_tables_classification.csv, hr_core_entities.json             data model (380 HR tables)
    business_processes_hr.json/.csv, bp_steps_hr.csv                 40 business processes
    web_services_hr.csv, web_services_key_ops.json                    1,670 web service operations
    security_domains_hr.csv, security_groups_hr.csv                   439 domains, 38 groups
    target_schema_mapping.csv                                         Workday -> target AI-native schema
    tenant_domain_policies.csv, tenant_domain_permissions.csv,
    tenant_security_groups.csv, tenant_security_README.md             REAL tenant security (1,003 domains, 7,151 grants, 174 groups)
    -- integration layer (build_crosswalk.py) --
    bp_op_links.csv          BP -> op links checked against the op catalogue (86 rows)
    business_object_map.csv  object label in BP/op files -> canonical object -> table(s) (315 rows, 89 objects)
    crosswalk.csv            faceted BP x object x table x op x domain x group x action (10,512 rows)
    kb_graph_nodes.csv       3,673 nodes   kb_graph_edges.csv  14,144 edges
    kb_sanity_report.json    integrity checks and match rates
```

Rebuild the integration layer: `python3 -I scripts/build_crosswalk.py` (reads the research files, never changes them).

## Keys

| Entity | Key in CSVs | Graph id |
|---|---|---|
| Table | `table` (snake_case catalog name) | `table:worker` |
| Business object | `business_object` (canonical) | `bo:Job Profile` |
| Business process | `bp_type` | `bp:Hire` |
| Web service op | `title` in web_services_hr (`tool_name` is per segment) | `op:Hire_Employee` |
| Security domain | `domain` / `security_domain` | `domain:Worker Data: Compensation` |
| Security group | `group_name` / `security_group` | `group:HR Partner` |
| HR area | `hr_area` | `area:recruiting` |

`crosswalk.csv` is long and faceted. Filter on `facet`:

| facet | one row per | meaning of `action` |
|---|---|---|
| `data` | BP, object, table, table domain | `read` / `write` |
| `data_access` | BP, table, domain, group | granted permissions, e.g. `view\|modify`; also `perm_view/perm_modify/perm_get/perm_put` (`true`/`false`; get/put empty when inferred) |
| `api` | BP, op | operation type (`business_process`, `read`, `create_update`...) |
| `bp_security` | BP, group | `initiate` / `approve` / `view` / `rescind` / `correct` / `cancel` |
| `bp_step` | BP step, group | step type (`initiation`, `approval`, `subprocess`...) |
| `functional_area_domain` | BP, domain in its functional area | `policy_area` (tenant domains where the area is covered, medium; otherwise inferred, low) |

Every row has `source` and `confidence` (`high` / `medium` / `low`). Graph edges use `rel` values such as
`touches`, `reads`, `writes`, `stored_in`, `secured_by`, `fk_to`, `invoked_via`, `launches`, `acts_on`, `initiate_by`, `approve_by`,
`view_by` (BP), `granted_to` (domain -> group, attributes view/modify/get/put), `has_access_to`, `has_subprocess`, `step_performed_by`, `in_area`.

## Querying with DuckDB

`table` is a reserved word in SQL, so quote it: `"table"`.

```sql
create view crosswalk      as select * from read_csv_auto('data/crosswalk.csv', all_varchar=true);
create view bp_op_links    as select * from read_csv_auto('data/bp_op_links.csv', all_varchar=true);
create view kb_graph_edges as select * from read_csv_auto('data/kb_graph_edges.csv', all_varchar=true);

-- Which tables does Hire touch?
select "table", string_agg(distinct business_object, ', ') objects, string_agg(distinct action, '/') action
from crosswalk where facet='data' and bp_type='Hire' and "table"<>'' group by 1 order by 1;
```
Result (excerpt, 23 tables in total):
```
table                    objects                                              action
government_identifier    Government ID                                        write
job_profile              Job Profile                                          read
location                 Location                                             read
pay_group                Pay Group Assignment, Pay Group                      read/write
position                 Worker Job, Organization Assignment, Position, ...   write/read
pre_hire                 Pre-Hire                                             read
supervisory_organization Supervisory Organization                             read
workday_account          Workday Account                                      write
worker                   Worker Job, Compensation Plan Assignment, Worker,... write
```

```sql
-- Which security groups can initiate Hire?
select security_group, string_agg(distinct facet, ', ') via from crosswalk
where bp_type='Hire' and ((facet='bp_security' and action='initiate') or (facet='bp_step' and action='initiation'))
group by 1;
```
```
security_group    via
HR Administrator  bp_security
Recruiter         bp_security
HR Partner        bp_security, bp_step
```

```sql
-- Which web service operations implement Hire?
select op_id, matched_segment, status, confidence from bp_op_links where bp_type='Hire' and op_id<>'';
```
```
op_id                     matched_segment  status               confidence
op:Hire_Employee          Staffing         exact_same_segment   high
op:Get_Workers            Staffing         exact_same_segment   high
op:Put_Applicant          Recruiting       exact_other_segment  medium
op:Correct_Hire_Employee  Staffing         catalog_bp_type      high
```

```sql
-- Who can view / modify "Worker Data: Compensation"? (real tenant grants)
select replace(dst,'group:','') security_group,
       json_extract_string(attributes,'$.view') v, json_extract_string(attributes,'$.modify') m,
       json_extract_string(attributes,'$.get') g, json_extract_string(attributes,'$.put') p, source
from kb_graph_edges where src='domain:Worker Data: Compensation' and rel='granted_to' order by m desc, 1;
```
```
security_group              v     m      g      p      source
Compensation Administrator  true  true   false  false  tenant
Compensation Partner        true  true   false  false  tenant
HR Administrator            true  true   false  false  tenant
HR Partner                  true  true   false  false  tenant
Implementers                true  true   false  false  tenant
Benefits Administrator      true  false  false  false  tenant
HR Analyst / HR Auditor / HR Executive / Manager / Management Chain / Payroll Partner (+ country variants) ... view only
(24 groups in total)
```

```sql
-- Who can modify the data Hire touches (through the tables' security domains)?
select security_group, count(distinct "table") tables, count(distinct security_domain) domains, string_agg(distinct source, ',') src
from crosswalk where facet='data_access' and bp_type='Hire' and perm_modify='true'
group by 1 order by tables desc, 1 limit 6;
```
```
security_group                      tables  domains  src
Implementers                        15      14       tenant
HR Administrator                    6       6        inferred,tenant
Compensation Administrator          5       5        tenant
HR Partner                          5       4        tenant
Finance Organization Administrator  4       4        tenant
HR Organization Administrator       3       3        tenant
```

```sql
-- Graph: what is bp:Hire connected to?
select rel, count(*) n from kb_graph_edges where src='bp:Hire' group by rel order by n desc;
-- touches 23, has_subprocess 9, writes 8, step_performed_by 8, reads 8, approve_by 4, view_by 3, invoked_via 3, initiate_by 3, ...
```

## Confidence and data-quality caveats

- **Security is now partly real.**
  - Domain -> group grants come from the demo tenant (`source=tenant`, `confidence=high`) wherever the domain is in the extract.
    That covers 6,880 of the 7,664 `granted_to` edges and 3,491 of the 3,812 `data_access` rows.
  - The tenant extract covers 10 functional areas: Advanced Compensation, Benefits, Contact Information, Core Compensation,
    Jobs & Positions, Organizations and Roles, Personal Data, Recruiting, Staffing, and Time Off and Leave.
  - The rest is **still inferred** (`source=inferred`, `confidence=low`, typical groups from `security_domains_hr.csv`): Talent and
    Performance, Learning, Time Tracking, Payroll, Onboarding, Business Process / Security / Set Up, HR Service Delivery, and
    any domain the report did not list.
  - Table -> domain comes from the catalog (high). BP -> group (initiate/approve/...) still comes from documentation and typical
    configuration (medium). Business-process security policies were not in the extract.
  - It is a **demo** tenant. Its grants show a realistic configuration, not a standard one. For example, `Implementers` has broad
    access.
- **Catalog domain names vs the tenant.** Exact name matches against the tenant's 1,003 domains:
  - HR table-level domains: 115 of 234 (49%). Normalised matching finds no more.
  - HR column-level domains: 178 of 378 (47%). Table or column combined: 226 of 478 (47%).
  - `security_domains_hr`: 219 of 438 (50%).
  - Across the whole catalog: table domains 121 of 803 (15%), column domains 182 of 592 (31%).
  - Domains that don't match are mostly in areas the extract leaves out (Payroll, Goals, Business Process, Set Up).
  - 393 of 484 BP `data` rows with a domain point at a tenant domain.
- **Table-level domains are coarse.** For example, `worker` is secured only by `Worker Data: Public Worker Reports` at table level.
  Column-level domains (`hr_columns.column_domains`) are finer but aren't in the crosswalk yet.
- **Groups.** The 174 tenant groups are graph nodes (`in_tenant=true`). Inferred names are renamed to the tenant spelling where
  there is a clear match, for example `Candidate As Self` -> `Candidate as Self` and `HR Analyst / HR Reporting` -> `HR Analyst`.
  23 inferred groups have no tenant match (`in_tenant=false`). These include Hiring Manager, Onboarding Partner, Security
  Auditor, Learning Administrator and the example group patterns.
- **Stubs.** 247 of the 380 HR tables (916 of 1,250 overall) are identity-only stubs (`id`, `workday_id`, `display_id`). They show
  that an object exists and how it connects, not what it holds. `kb_graph_nodes.attributes.is_stub` flags them.
- **Business object -> table is mostly curated** (295 of 315 rows), with heuristics (`table_name`, `business_object_label`,
  `column_reference`, `column_prefix`) as fallback. Several objects have no table and are carried on `worker` or `position`
  columns: Compensation Plan Assignment, Employment Data, Legal and Preferred Name.
- **BP -> op links.** 67 op names were parsed from the 40 BPs. 55 match a catalogue title exactly (**82%**: 47 in the named
  segment, 8 in another segment). Another 7 have fuzzy or prefix candidates (92% with candidates). 4 fall back to ops whose
  `bp_type` launches the BP, and 1 is not found (`Submit_Payment_Election`). 9 of the 16 "(verify)" names were confirmed. 17 more
  links come from the catalogue's own `bp_type`.
- Graph `table` nodes cover the 380 HR tables plus one non-HR table that a business object maps to (`procurement_supplier`).
  `fk_to` edges are HR-to-HR only.
- Heuristics live in `scripts/build_crosswalk.py` (`BP_ALIAS`, `RAW2CANON`, `CURATED`, `GROUP_ALIAS`, `FA2AREA`). Fix mappings there and re-run.

## Known gaps

- No catalog tables for: Benefit Plan, Benefit Event, Payroll Input, Payment Election, Tax Election, One-Time Payment, Document,
  Custom Object, Review Template, Flex Team, Safety Incident and Workforce Plan.
- BPs with no matched op: Offboarding and Open Enrollment Event (no op named). Weak links that need checking against the WSDL:
  `Put_Employee_Review`, `Edit_Contingent_Worker_Contract`, `Put_Supervisory_Organization`, `Change_Benefit_Elections`,
  `Get_Benefit_Enrollments`, `Get_Offers`, `Put_Payroll_Input` (closest is `Submit Payroll Input`), and `Submit_Payment_Election`
  (not found).
- Groups referenced by BPs or steps but missing from the tenant include Business Process Execution User, Cost Center Manager,
  Finance/Budget Partner, IT Support, Interviewers and Position Management Partner. The tenant has close variants such as
  `Cost Center Manager (Reporting)`, but these were not auto-mapped.
- 112 tenant domains have no group grants in the report.
- 96 ops (mostly `Configuration / Reference Data`) and 6 example/inferred groups have no edges. 279 HR tables are not reached by any of the
  40 BPs, mostly learning, talent, lookups and stubs.
- 88 BP types named only in the op catalogue are graph nodes with `documented=false`. They have no steps or security.
- To close the remaining security gaps, extract the other functional areas (Talent, Payroll, Time Tracking, Onboarding) and the
  business process security policies the same way. Re-running `build_crosswalk.py` will then replace the inferred rows.
