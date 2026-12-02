# Shared core schema (HR-001)

The tables that HR, Finance and PSA all build on, defined once. `blueprint/core/migrations/` is the canonical definition: the three area schemas load on top of it and must not redefine any of its tables, views or functions. The collision check (`blueprint/check`) treats the core as a fourth area, so a module that redefines a core table fails CI.

Version 1 is migrations `0001` to `0009`. Later migrations add to it: `0026_hire_and_change_job.sql` records Hire and Change Job as events with a dry run (HR-002, below); `0022_person_detail_events.sql` makes personal details change only through events (HR-024, below); `0020_approvals_inbox.sql` is the one approvals inbox with dated delegation (HR-003, below); `0014_employment_status_history.sql` makes employment status and its dates bitemporal (HR-022); `0011_manager_resolution.sql` resolves the manager approver (HR-026, below); `0010_leave_request.sql` is the first leave slice (HR-021, see `apps/leave/README.md`): `leave_plan`, `leave_request`, `leave_ledger` and the functions `leave_submit` and `leave_decide`, the only way to write them. It runs on plain Postgres 15 or later (tested on 16; the views use `security_invoker` so row-level security applies through them) with the `btree_gist` and `pgcrypto` extensions, and needs nothing that only Supabase has.

## Tables, views and functions

The owner area decides changes to a table. Any area may read it and add rows through its own processes.

| Object | Kind | Owner | Used by | Replaces in Workday or the earlier blueprints |
|---|---|---|---|---|
| `ref_code` | table | core | all | Hundreds of lookup tables with an id and a name |
| `currency` | table | Finance | all | Currency; Finance's own `currency` table |
| `company` | table | Finance | all | Company; Finance's and PSA's `company` tables (merged) |
| `party` | table | Finance | Finance, PSA | Supplier, customer and payee; Finance's `party` (moved by FIN-005, migration 0016); PSA `customer` points here next |
| `external_ref` | table | core | all | Workday WIDs and reference ids; `external_ids` jsonb columns |
| `person` | table | HR | all | Worker, pre-hire, candidate and contact as separate objects; HR `person` |
| `person_contact` | table | HR | HR | Home address, personal email, phone (sensitivity class contact) |
| `person_identity` | table | HR | HR, Finance (tax ids of worker payees) | National and government ids (class gov_id) |
| `person_statutory` | table | HR | HR | Date of birth and legal sex, with source and who declared them (class statutory; payroll reads it). SEC-031 |
| `person_special_category` | table | HR | HR | Ethnicity, disability and gender identity, one row per category, with purpose, "prefer not to say" and who declared it (class special_category). SEC-031 |
| `person_statutory_history`, `person_special_category_history` | table | HR | HR | Every version of the two tables above, append-only |
| `person_relationship` | table | HR | HR | Dependents, beneficiaries, emergency contacts |
| `org_unit` | table | HR | all | Nine Workday organisation types; HR's and PSA's `org_unit` (merged) |
| `org_closure` | table | HR | all | Organisation hierarchy lookups; maintained by trigger |
| `job_profile` | table | HR | HR, PSA | Job profile; PSA `job_title` text |
| `position` | table | HR | HR | Position |
| `employment` | table | HR | HR, PSA, Finance | Worker as an employment, one per person per job |
| `assignment` | table | HR | HR, PSA | Worker `*_current` columns and job history (bitemporal) |
| `org_assignment` | table | HR | HR, Finance, PSA | Company, cost center, region and pay group assignments (bitemporal) |
| `bp_definition` | table | core | all | Business process definitions; Finance `approval_policy` |
| `bp_instance` | table | core | all | Business process events in progress |
| `bp_task` | table | core | all | Inbox steps; PSA `approval_task` |
| `event_log` | table | core | all | Business process event history; HR's and PSA's `event_log` (merged), Finance `workflow_event` |
| `outbox` | table | core | all | Integration events; HR's and Finance's `outbox` (merged) |
| `event_log_status` | view | core | all | Event status, derived (in effect, corrected, rescinded) |
| `worker_current` | view | HR | all | Current worker |
| `assignment_as_of(employment_id, on_date, known_at)` | function | HR | all | Effective-dated and "as of entry moment" reporting |
| `worker_as_of(on_date, known_at)` | function | HR | all | The same for every employment, including status, hire date and termination date (HR-022) |
| `employment_status` | table | HR | HR, PSA, Finance | Employment status, termination and leave dates over time, bitemporal like `assignment` (HR-022, migration `0014`). The hire date is the start of the first version. Written by the process functions (`employment_terminate`, `employment_correct_termination`, `employment_rescind_termination`, `employment_status_set`) or, for code that still writes `employment` directly, by a trigger that turns that write into versions. Correcting or rescinding a termination returns to the status it followed. The termination date is the last day employed (Workday's meaning): the worker is `terminated` from the next day, and a passed termination date makes the row `terminated`; `employment_status_daily()` must run once a day so planned changes reach `employment.status`, which access control reads. |
| `employment_status_as_of(employment_id, on_date, known_at)` | function | HR | all | The status version on a business date as known at a moment |
| `core_app` | role | core | all | Application role: grants below |
| `core_schema_migration` | table | core | tooling | Created by `migrate.sh`; one row per applied migration |

"core" means the table is shared infrastructure: a change needs a review from all three areas.

## Rules

- **Change by migration only.** Add the next numbered `.sql` file; never edit an applied migration. `migrate.sh` refuses to run when an applied file's checksum changed.
- **No redefinitions.** An area schema that creates a core object fails `blueprint/check` in CI (for example `table:org_unit@core,psa`), and so does one that drops, alters, re-grants or replaces a core object (the check compares a dump of the core before and after each area).
- **One event log.** Every area writes its business events to `event_log` (`subject_type`, `subject_id`, `event_type`), and its integrations to `outbox` in the same transaction.
- **Append-only, enforced.** `event_log` has triggers that raise on `UPDATE`, `DELETE` and `TRUNCATE` for every role including the owner, and `core_app` holds only `SELECT` and `INSERT` on it. A correction is a new event with `corrects_event_id`; a rescind is a new event with `rescinds_event_id`. `event_log_status` derives the status, so nothing in the log is ever updated. Only a migration (run by the owner) could drop the triggers.
- **Deny by default (SEC-027).** Migration `0008` turns row-level security on for every table `core_app` holds a grant on. Only `ref_code`, `currency` and `company` have a policy (read-only); every other table has none, so a role granted `core_app` reads and writes no rows until the SEC-005 policies land. Tables that hold or point at a person also force it, so the owner is held to it too: run `migrate.sh` and `seed.sh` as a role with `BYPASSRLS` (a superuser, or a role given it). `org_unit` and `org_closure` are not forced, because the closure rebuild runs as the owner. `core_app` cannot delete from `person` or its four satellites. A test fails when any table granted to `core_app` has row-level security off, so a new table must turn it on in the same migration.
- **Access by position and scope (SEC-005).** Migration `0009` adds `role_definition`, `role_class_grant` (role to sensitivity class, read or write) and `role_assignment` (role to a position, with scope `self`, `org`, `org_subtree` or `all`; `segment` is reserved). Whoever holds the position today, through a current `assignment`, holds its roles, so moving a person moves the access without a role edit. Every signed-in person also holds `employee_self` (own record) and `all_staff` (the directory: `person` only). Each class is its own table (`person` internal, `person_contact` and `person_relationship` contact, `person_identity` gov_id, `person_statutory` statutory, `person_special_category` special_category, `employment`/`assignment`/`org_assignment` employment), so table policies are the field-class projection; `sensitivity_register` records the mapping. `explain_access(person, 'table.column')` returns the role, scope and class chain or `no grant`. Tasks are seen by their initiator and assignee; roles are managed by `security_admin` only.
- **Who you are.** The API layer verifies the token and sets `request.jwt.claims` (PostgREST and Supabase do this); `core_person_id()` maps its `sub` to `person.auth_user_id`, and `core_via_agent()` reads the agent's name from the claim `via_agent`, which the tool layer puts in the token it mints for an agent (SEC-028; the old `app.via_agent` setting is no longer read, because any session can set it). Never give end users a database login with `core_app`: whoever can set `request.jwt.claims` can claim to be anyone. On Supabase, run `blueprint/core/supabase/setup.sql` after migrating: it removes Supabase's default grants to `anon` and `authenticated` (TRUNCATE included, which row-level security does not cover) and grants `core_app` to `authenticated`.
- **Leak suite.** `blueprint/core/tests/test_access.py` signs in as each role, as that person and as an agent for them, and checks every class for self, an in-scope and an out-of-scope person against a matrix written in the test. CI uploads its report as the `core-access-leak-report` artefact.
- **The server sets the audit columns (SEC-028).** Migration `0012`. `core_app` has no `INSERT` on `event_log` and no `UPDATE` on `bp_task`: it appends with `core_append_event(event_type, subject_type, subject_id, ...)` and decides with `core_decide_task(task, decision, comment)`, which only the assignee may call and which refuses an agent session (and writes a `bp_task.decided` event). Whenever the request carries token claims, triggers set `event_log.actor_person_id`, `via_agent` and `recorded_at`, `bp_instance.initiator_person_id`, `via_agent` and `created_at`, `bp_task.decided_by`, `decided_at` and `via_agent`, and the start of `recorded_during` from the session, for every writer, security definer functions included. A decided step names a person (`decided_by`) or a rule (`rule_id`, `rule_version`), never neither or both, and a decided approval or review never carries `via_agent`. `bp_definition` changes by migration only. Tests: `blueprint/core/tests/test_server_set_audit.py`.
- **The signed-in person acts (SEC-001).** `actor_person_id` is the person, also when an agent acted for them; `via_agent` names the agent; `rationale` holds the agent's explanation. `actor_service` names a service account for unattended jobs, which SEC-001 leaves open: every event has a person or a service account.

- **Hire and Change Job are events with a dry run (HR-002).** Migration `0026`. `hr_event(type, input, dry_run default true, idempotency_key)` is the only write path for `assignment`, `org_assignment` and `compensation` (`core_app` reads them and writes none; `compensation` and `pay_grade` move into the core from `blueprint/hr/schema.sql`). A dry run returns the person (name, public id, worker number, team), the effective date, each field before and after, pay against the grade range with a compa-ratio, the approval route from the `bp_definition` row, and warnings; it writes nothing. Each warning has `rule_id`, `check_ref` (the assessment catalogue id, such as RW-03 for pay outside the range), `severity`, `threshold` and `message`; `error` blocks the submit. Who may start each process is `bp_action_policy` (initiate rows by role, within the role assignment's org scope); nobody changes their own job. A submit starts the process through the inbox and posts each approval on the route: the line manager (HR-026 for a job change, the hiring org's manager for a hire), and an HR partner when pay is outside the grade (the definition step's `condition`). The same key from the same person returns the first submission. When every step on the route is approved the change is applied in the approver's transaction: one `worker.hired` or `job.changed` event (no pay figures in its payload) and the projection rows that carry its id; a change splits the current assignment and base pay versions at the effective date, so a future-dated change leaves `worker_current` alone until then. A change before an already planned one is refused. Thresholds: `hr_event_setting` (payroll cut-off day). Follow-ups: a future hire stays `pre_hire` until a daily job moves it; HR-019 maps the assessment rules onto this hook.
- **Personal details change only through events (HR-024).** Migration `0022`. `core_app` cannot insert, update or delete `person_contact`, `person_identity`, `person_relationship`, `person_statutory` or `person_special_category`, nor update or delete `person`. Changes go through one command per change type, each checking write access to that person and class: `person_set_contact`, `person_set_identity`, `person_set_relationship`, `person_end_relationship` (a relationship is ended, never deleted), `person_set_names`, `person_set_statutory`, `person_set_special_category`, and `person_detail_restore(event_id)`, which puts back the values from before that change as a new event with `rescinds_event_id`. Every change, from a command or from a load run by the owner (`actor_service` `load`), writes one `person.detail.changed` event and stamps the row's `event_id`. The event names the table, key and changed fields, never a value. Before and after values live in a history table of the same class (`person_history`, `person_contact_history`, `person_identity_history`, `person_relationship_history`; 0019's statutory and special-category histories gain `event_id`). A change closes the previous version's `recorded_during` (set by the server) and adds a new one; history is append-only for every role. `person_detail_history(person)` lists the versions the caller may read; an employee sees their own. A restore puts back the whole row as it was before that change, so it also undoes any later change to the same row. Only the triggers write `person.detail.changed` events (subject type `person_detail`, readable by their actor; HR reads history by class): `core_append_event` cannot write one or rescind one. Erasure (SEC-011) is the planned exception to append-only; its owner-run function must cover `data` and `row_key` (which holds `related_person_id`) in the four history tables, the typed columns of 0019's two histories, and the live rows. Event payloads hold no values.

## Effective dating

`assignment` and `org_assignment` carry two ranges: `valid_during` (business time) and `recorded_during` (when the database believed it). Two current versions of one employment may not overlap; an exclusion constraint rejects them. A correction closes `recorded_during` on the old version and inserts a new one, so both questions have answers. `core_app` can insert and update versions but not delete them. Since SEC-028, an application session (one with token claims) cannot choose recorded time: inserts record `now()`, and an update may only close the current version, which closes it at `now()`; any other change to a recorded version is refused. FIN-023 (migration `0013`) closes the rest. Any login that is a member of `core_app` counts as an application session even without claims, so a security definer function cannot pass a back-dated value on its behalf, and without claims it cannot write an event at all, because there is no person to record. The rule is: **only the database sets recorded time, except inside a logged load.**

A load runs as a login granted `core_loader`, a role that is never granted to `core_app` or `authenticated`. It calls `core_open_load_batch(run_by, source)` first, which writes a `load_batch` row with who ran it, the source and the start time, and every `event_log`, `assignment` and `org_assignment` row it writes carries that `load_batch_id`. A loader with no open batch writes nothing, and it reads only its open batch's rows. `core_close_load_batch()` stamps the finish time and the row count. The view `core_loaded_rows` lists every row whose recorded time came from a load, with its batch; on a database loaded only by `seed.sh` it is empty, because the seed is demo data loaded by the owner, not a load. Owner sessions with no claims are unchanged: a superuser, a BYPASSRLS login, or the owner of `event_log`. These checks come before `core_app` membership, because on Postgres 16+ the non-superuser that runs migrate.sh (Supabase's `postgres`) becomes a member of `core_app` by creating it.

```sql
-- Jane's job on 2024-06-01, as we know it today
select * from assignment_as_of(:employment_id, date '2024-06-01');
-- ...as we believed it on 2024-02-01, before a later correction
select * from assignment_as_of(:employment_id, date '2024-06-01', timestamptz '2024-02-01');
```

## Agents: runs, keys, rules and recommendations (AI-028)

Migration `0023` gives the write contract what AI-002, SEC-002 and AI-011 need before the first application event:

- **`agent_run`**: one run of an agent for a person, with model, prompt version, tool-schema version, input and output tokens, and cost. `core_record_agent_run(model, prompt_version, tool_schema_version, input_tokens, output_tokens, cost)` writes it from an agent session only; the person and the agent come from the token. A person reads only their own runs.
- **Idempotent events.** `core_append_event(..., p_idempotency_key, p_agent_run_id)`: the same key from the same actor returns the first event when it is the same write and is refused when it is not, and a unique index on (actor, key) holds for every writer.
- **Rules.** `event_log.rule_id` and `rule_version` come as a pair, and an event whose payload says `completed_by.kind = rule` must name both. An application session cannot set them.
- **Recommendations.** `bp_task.recommendation` (`{summary, evidence: [{source, ref, note}]}`), `checks_passed`, `checks_failed` and `agent_run_id` are set only by `core_recommend(task, recommendation, passed, failed, run)`, from an agent session on an open step in a process the person is part of. A step with a recommendation is decided with `core_decide_recommended(task, decision, outcome, comment)`, outcome accepted, edited or rejected, which decides through `core_decide_task` (HR-003's inbox rules and event) and records the outcome on the step. Every other decide path refuses a recommended step, and a plain step takes no outcome. `ai_recommendation` (0005) stays for free text.
- **`core_agent_draft_outcomes`** gives, per agent, model and prompt version, the recommendations decided, the share accepted, edited and rejected, and the cost per accepted one. It is not granted to `core_app`.

**Upgrades.** `blueprint/core/upgrade_check.sh [base-ref]` builds the core at the base (the released core: a PR's base, or main before a push) with its seed, applies this branch's migrations, prints every core table's row count before and after and fails if one changed, requires the upgraded schema to equal a fresh build, and runs the core, Finance and PSA database tests on cores built that way (`CORE_UPGRADE_FROM`). CI runs it as the `upgrade` job of blueprint-schemas. `blueprint/core/supabase/check.sh [base-ref]` repeats the upgrade on Supabase's own Postgres image (the `supabase` job), as its postgres role, which is not a superuser, with `supabase/setup.sql` applied before and after. It then checks that anon reaches no core table or sequence, that authenticated reaches them only through core_app, and that a person signed in through `request.jwt.claims` reads their own employment row and not everyone's.

## Unattended jobs: service accounts (SEC-029)

A scheduled job has no signed-in person, so it runs as a **service account** from `service_account` (migration 0028).

- **Registration.** A security admin registers each account with `core_register_service_account`, never through an agent. An account has:
  - a purpose and one named owner;
  - the database login the job connects as;
  - the autonomy commands and the tables it may use;
  - row and amount ceilings;
  - an expiry within a year;
  - a secret rotation date.

  The deployer creates that login and grants it `core_service`.
- **Grants.** `core_service` cannot log in. On each row-secured table it mirrors the application, column by column: it reads what `core_app` reads, and inserts or updates only the columns `core_app` may insert or update. A table the application changes only through commands stays read-only to a job. Because a job's policy covers every row of a listed table, the tables that say who a person is, what they hold and who approves for them (`person`, `employment`, `position`, `org_unit`, `org_closure`, `party`, `job_profile`, the role tables and the approval settings) are always read-only to a job. A job never reads or writes `auth_user_id`, and on `outbox` it sees, queues and marks processed only messages that carry one of its own events. Every such table has a `core_service_access` policy, so an account reaches only the tables on its list, and nothing once it expires. It is never given delete, special category tables, the security tables, `event_log`, the process and approval tables, bank account details, the core's internal `*_writing` markers or the bitemporal assignment tables. `core_service_sync()` revokes and regrants on every run, so a table added, narrowed or forbidden later is handled, and `migrate.sh` runs it.
- **The login.** A job's login must be its own. Registration refuses, and the session check ignores, a login that is a superuser, holds BYPASSRLS, is or belongs to the schema owner, or belongs to `core_app` or `core_loader`. `core_writer_kind()` reports a job as `service`, never `owner`, so owner-only paths refuse it.
- **Events.** A job appends events with `core_service_append_event`. The event type must be `svc.<account>.<what>`, so a job's event is never read as a business event (a hire, a job change, a decision, a personal detail) that the core's own commands record. A job queues outbox messages only for its own events, stamped now and unprocessed. In a service session the database sets `actor_service` to the account, with no person, no agent and server time. `event_log.actor_service` references the register, so an event that names an unknown or expired account is refused, whoever writes it. Built-in accounts (`seed`, `load`, `finance_journal_load`) cover the core's owner-run seeds and loads.
- **Before a write.** A job calls `core_service_gate(command, rows, amount)`. It refuses:
  - a human_only command;
  - a command not on the account's list;
  - a command missing from the autonomy policy;
  - anything over the account's or the command's ceiling.

  A service session can never decide a process step.
- **Review.** `core_service_account_review` lists each account with its owner, grants, ceilings, last use and days to expiry. It flags no owner, expired, expiring within 30 days, rotation overdue and never used. A security admin sees every account; an owner sees their own.

## Who is the manager (HR-026)

One source: the person holding, today, the manager position (`org_unit.manager_position_id`) of the worker's supervisory org. When the worker holds that position themselves, it is the manager of the parent org. `assignment.manager_employment_id` is a projection of that answer for reporting; the view `manager_source_disagreement` lists every current employment where the two differ without a reason in `manager_source_exception`, and a test keeps it empty on the seed.

Every task routed to role `manager` gets its named assignee from `resolve_approver(role, subject_employment_id, initiator_person_id)` (migration `0011`) when it is created. Walking up the supervisory tree through `org_closure`, it skips a seat that is vacant (`vacant`), held by a terminated employment (`manager_terminated`), held by the subject (`manager_is_subject`) or by the initiator (`manager_is_initiator`); past the top it goes to the HR owner in `approval_setting` (`top_of_tree`, or `no_assignment` for a worker with no current assignment), who must still be employed; with no active HR owner it is an error, never a task for nobody. These functions, and the leave functions from 0010, run with `search_path` pinned to the core schema and `pg_temp` last, so a caller's temporary table cannot stand in for a core table. `bp_task` records `fallback_reason` and `normal_assignee_person_id`, and has `on_behalf_of_person_id` for HR-003 delegation. A trigger refuses an open approval task that has a role and no `assignee_person_id`.

## The approvals inbox (HR-003)

Every area sends its approvals and to-dos to one inbox over `bp_task` (migration `0020`). The interface, all as the signed-in person:

| Call | What it does |
|---|---|
| `inbox_start(bp_type, subject_type, subject_id, input)` | Start a process (latest active definition). Initiator and agent come from the session. |
| `inbox_post_task(instance, step_key, step_type, summary, assignee_person_id, assignee_role, diff, context, waiting_on, owning_role, due_at)` | Post a task. `diff` is `[{field, before, after}]`; `context` is an optional panel `{label, figures: [{label, value}], result}` the area computes, shown unchanged. An approval addressed to the initiator or the subject goes to the HR-026 fallback approver. Server-side area code (an owner session: a privileged login with no person's token) names the assignee and audit fields. A requester may post only steps their process's definition lists: a manager approval goes to the person `resolve_approver` names, whatever they pass; HR or finance steps are the area's to post; a to-do goes to themselves; system steps, integration steps and other roles' to-dos are the area's. When the requester wrote the summary, diff and context, `requester_written` is set and the inbox shows the process input beside them. core_app starts processes only through `inbox_start` (0020 drops the direct insert policy); a person subject needs employment access, like an employment subject. Only a privileged login with no person's token counts as an owner: a security definer function called by a person, or a Supabase `service_role` call through PostgREST, is a requester. Known follow-up: `inbox_start` does not yet check `input` against the definition's `input_schema`. |
| `inbox_my_tasks()` | Open tasks the person may decide: their own, their role's, and those delegated to them today, with the decisions taken so far. |
| `inbox_decide(task, 'approved' \| 'denied' \| 'sent_back' \| 'done', comment)` | Decide. Writes a `bp_task.decided` event (decider, on whose behalf, owning role, waiting party) and moves the process on: approved when no step is open, denied (others cancelled), or sent back to the initiator as a to-do. Agents cannot decide. |
| `inbox_delegate(person, from, to, bp_types)` / `inbox_revoke_delegation(id)` | Hand your tasks to someone for a date range (inclusive). Refused if they have a request waiting for you. The delegate must be a current employee; at most a year, starting within the next year. The delegate sees the delegated tasks' summaries (and, for requester-written tasks, the process input) while it runs. |
| `inbox_waiting_time(instance)` | Elapsed time per waiting party (approver, HR or finance partner, employee) for one process. |

Nobody decides an approval for a process they started or that is about them, directly or by delegation. Leave tasks decided in the inbox update the leave request and ledger as `leave_decide` does. The page is `/inbox` in `apps/leave`.

## Organisation

`org_unit.org_type` covers supervisory, company, cost_center, region, location, pay_group, business_unit, practice, team, matrix and custom. `org_closure` holds every ancestor and descendant pair and is rebuilt by trigger on any insert, delete or parent change, one writer at a time; any change that would make a cycle is refused. The rebuild runs as the function owner with its search_path pinned, so a temporary table cannot stand in for `org_unit`. A legal entity is a `company` row plus, where it sits in a tree, an `org_unit` with `org_type = company` and `company_id` set.

## What each area does next

| Item | Change |
|---|---|
| PSA-001 | Point `worker` at `person` and `employment`; write PSA events and approvals to `event_log` and `bp_task`; use `org_type` values team, practice and business_unit |
| FIN-005 | Done: cost center `dimension_value` rows point at `org_unit`; `party` is in the core; worker payees are parties with the worker role and a `person_id`, paid to HR `person_bank_account` (`party_bank_account` holds counterparty accounts only). Writing `approval_policy` as `bp_definition` moved to FIN-021 |
| PSA (next) | Point PSA `customer` at the core `party` (roles include customer), then drop the transitional table |
| AI-002 | Build the write contract on `core_append_event` (with `p_idempotency_key` and `p_agent_run_id`), `core_decide_task`, `core_decide_recommended` (with the recommendation's outcome), `core_recommend`, `core_record_agent_run` and `bp_instance`, with the agent named in the token claim `via_agent` and `rationale` from the tool layer (SEC-028) |
| HR-003 | Build the inbox on `bp_task` |
| SEC-004 | Extend `sensitivity_register` to column level for the area tables (compensation and bank live in HR-002 tables) |

## Demo data

`seed.sh` loads a fictional organisation: 3 companies (a group and two subsidiaries), 3 locations, 8 cost centers, a supervisory tree four levels deep (1 executive office, 4 divisions, 12 departments, 24 teams) and 209 people, each with a position, employment, assignment, company and cost center membership and a `worker.hired` event. Ids are md5 hashes of a label and a number, so every run produces the same rows. `seed/expected_counts.csv` holds the expected counts and `seed.sh` fails if they differ.

On top of those, 25 more people in a division of their own (`SUP-042`) carry the awkward cases (HR-023): a leaver, a rehire, two employments at once, part-time and term-time, long leave, a pre-hire, a future-dated transfer, a retro-dated correction, a vacant manager seat, a manager of one, a project manager who is not the line manager, a manager on leave with a dated delegation, a manager change mid-month and a team of fewer than five. `seed/cases.json` holds the expected answer for each and `tests/test_seed_cases.py` checks them; the table is in `README.md`. PSA-001 and AI-014 extend this seed and that file, and do not build their own.

## Running it

```
blueprint/core/migrate.sh -d mydb     # apply migrations; again = no-op
blueprint/core/seed.sh -d mydb        # demo organisation, prints and checks row counts
PGHOST=... python -m pytest blueprint/core/tests -q
blueprint/core/upgrade_check.sh origin/main   # the released core with data, upgraded to this branch (AI-028)
```

Both scripts take any `psql` connection arguments and read `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD` and `PGDATABASE`. On Supabase, run `psql "$SUPABASE_DB_URL" -f blueprint/core/supabase/setup.sql` after migrating (SEC-005).
