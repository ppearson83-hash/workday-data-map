# Operating model (OPM-001)

A layer on top of the process map. It answers "which teams run this, where do they overlap, and what is the operating
model around them" for HR, Finance and PSA. Shown on the site as **Build, Operating model** (`#opmodel`). The
Architecture tab is unchanged; this is a separate view of the business, not of the software.

## What it holds

| Part | How it is made |
|---|---|
| **Teams** | `teams.json` groups the delivered Workday security groups by role into 24 teams (AP, AR and collections, accounting and close, controllership, compensation and benefits, talent acquisition, HR business partners, HR operations, payroll, project delivery and so on). Roles only, never people or tenant group names. |
| **Service tiers** | Six tiers: self service, managers and project leaders, business partners, centres of excellence, shared services, systems and security. Each team sits in one, and each tier says how an agent fits. |
| **Team by process area grid** | Every process-to-group link in the map (`data/processes.parquet`, `data/sod_matrix.parquet`, `data/process_steps.parquet`) becomes a team-to-process link: starts, approves, consulted (review and to-do steps) or informed (notification steps). Process areas come from the catalogue's subarea, or from the process name (`areas.name_rules`), marked inferred. |
| **Overlaps** | Team pairs that act on the same processes, and how many of those are hand-offs (one starts, the other approves). |
| **RACI per process area** | Responsible: teams with at least 20% of the area's starts. Accountable: the same for approvals. Consulted: review and to-do steps plus smaller approvers. Informed: notifications. |
| **Segregation of duties** | The blueprint's toxic pairs (core migration 0021, `security/sod`) mapped to the teams whose groups carry each duty, and every process one group can both start and approve (SEC-009 matrix), money events first. |
| **Agent slots** | For each team, the processes it starts split by the autonomy policy tier (`security/autonomy/commands.csv`): an agent drafts and a person submits, an agent completes under a rule, or people only. |

## How sure it is

Every link says whether it comes from Workday documentation (`docs`) or was inferred by a knowledge base
(`inferred`). None is checked against a tenant yet, and earlier work found that documented approval chains were often
wrong against the demo tenant. Treat the page as the starting design. The next step is a private overlay from the
tenant's own step history (WQL `businessProcessSteps`, see the approval mapping notes), kept off the public site.

## Changing it

1. Edit `teams.json` (a new group from the map must join a team, or `tests/test_opmodel.py` fails).
2. Run `python3 opmodel/build.py` and commit `operating_model.json`. Do the same after any change to data/: `tests/test_opmodel.py` fails while the file is stale. (It is not in `pipeline/run.sh`, so adding it did not change the pipeline hash in data/manifest.json.)
3. `python3 -m pytest tests/test_opmodel.py tests/test_architecture.py`.

## Private tenant overlay (OPM-002)

`opmodel/overlay.py` checks the documented model against what a tenant actually routed. It reads business process
step history (WQL `businessProcessSteps`: process definition, step type, and the security group each step was routed
to), maps each routed group to a team, and compares per process: teams **confirmed**, **documented only** (never
routed), **tenant only** (routed but not documented), or **not recorded** (the steps carried no group). It also gives
a tenant RACI per area, processes with a documented approver where no approval step ever ran, and processes one group
both started and approved.

```
python3 opmodel/overlay.py <private out dir> <input> [<input> ...]
```

- **Private only.** The output folder goes through `assessment/snapshots/store.py`'s guard, which refuses the
  repository, any git work tree and any `public/` folder. Nothing it writes is published (SEC-003).
- **Inputs.** A gated pull's store (`extract/wql_any-*.jsonl`, read by the assessment connector through
  `security/pull_gate`), or the demo tenant's GET-only capture (`bp_step_routing_order.*.jsonl.gz`). Older records
  matter: a pull's 90-day window may miss rarely run processes.
- **Tenant group names** that `teams.json` does not hold go in `aliases.json` in the same private folder
  (`{"<tenant group>": "<team id>"}`), since those names are tenant data. The report lists every unclaimed group.
- **Gated pulls and the routed group (SEC-043).** Security approved reading the roles a step waits on
  (`awaitingRoles`, plan field `event_record.awaiting_roles` in `security/pull_gate/source_fields.json`) at role
  level only, with a line in the staff notice. The event shaper turns each role into a fixed code (manager,
  hr_partner, finance_partner, employee, other) and never writes the label.
- **Teams from a customer pull (OPM-004).** The overlay reads the pull's raw extract in the private store and turns
  each awaiting role into a team: by the group names in `teams.json` (most roles are named like the groups, such as
  HR Partner or Accounts Payable Specialist), then `aliases.json` (team ids only). A role neither claims may match a
  whole shaper role word via `role_codes` (words that name no one team, such as manager or finance, are left out);
  that is reported apart as "role word only" and never confirms or contradicts the documented model. It writes team
  ids and counts only: no role name, no ' for <organization>' suffix, and roles no team claims are counted, not
  named. A gated extract and the capture are refused in one run. To claim them, read the names from the raw extract and add them to
  `aliases.json`. A completed step may carry no awaiting role, so expect more "not recorded" than from the capture.

## Role task calendar (OPM-005)

What each team does every day, week, month, quarter and year, as standard operating procedures tied to Workday. Shown
on the Operating model page under **Role task calendar** (`#opmodel/calendar`, one task at `#opmodel/task:<id>`, and on
each team's card).

- **Source.** `tasks.json`: one entry per recurring task with its team, timing, reason, the business processes it runs
  (`bps`, ids from the map), the Workday tasks and reports it uses (delivered names as generally known, not read from a
  tenant), the blueprint backlog items that rebuild it, an optional close checklist task (FIN-009 codes), separation of
  duties rule, approving team, controls, what an agent does, and a redesign idea.
- **Agent fit.** `automate` (runs by rule; people see a digest and the exceptions), `agent_assist` (an agent prepares,
  a named person decides) or `human_only`. `build.py` refuses `automate` unless every linked process is
  `rule_completed` in `security/autonomy/commands.csv`, and refuses it for any task under a separation of duties rule.
  It also refuses unknown teams, processes, backlog items, close tasks and rules.
- **Timing is assumptions, not dates.** Each task has an anchor and working-day offsets: `month_end` (-1 is the last
  working day, +1 the first one after), `close_day` (the books close on working day `close_days`), `pay_date`
  (`cutoff` is `payroll_input_cutoff` working days before payday), `quarter_end` and `year_end` (from
  `fiscal_year_start_month`), `month` (a month named by an assumption such as `merit_month`), `weekday`, `daily` and
  `event`. The defaults sit in `tasks.json` under `assumptions`; on the page a reader changes them (kept in their
  browser only) and every date moves. `explorer/view-opmodel-calendar.js` does the date arithmetic;
  `opmodel/test/calendar.test.mjs` checks it (`npm test`).
- **Public and invented.** Roles only, invented defaults, no tenant data (SEC-003). A customer's own calendar would be
  a private copy of the assumptions, never committed.

After editing `tasks.json`, run `python3 opmodel/build.py` and commit `operating_model.json`.

### Roles, security groups and cycles (OPM-006)

- Each task names the **business role** (`role`) and the **Workday security groups** assumed to do it (`groups`).
  `build.py` refuses a group that is not in the map's catalogue (`data/security_groups.parquet`) or not held by the
  task's team (or its approving team) in `teams.json`. The page marks a group "(assumed)" when the map does not link
  it to the task's business processes.
- `manual` lists the activities outside Workday (calls, meetings, portals, sign-offs), so a task reads as its agent
  step, its Workday steps (business processes, tasks and reports) and its manual steps in one list.
- `cycles` join tasks into end-to-end cycles (month-end close, payroll, procure to pay, order to cash, project
  delivery, reward, benefits year, leave year, year end and planning, access governance). Each names its value chain
  in the process map (`data/process_model.json` L1, validated), its APQC PCF category, trigger, outcome and SIPOC.
  The page draws each as a swimlane by team (`#opmodel/cycle:<id>`), with SIPOC, a RACI built from the task owners,
  approvers and the map's consulted and informed teams, and a BPMN 2.0 download. The process map links back: a
  business process (`#flows/bp:<id>`) lists the tasks and cycles that use it, and a value chain lists its cycles.

### Workday tasks, not only business processes (OPM-007)

Each entry in a task's `workday` list is `{name, kind, domain}`: `kind` is `task` (a Workday task that runs or starts something), `setup` (configuration kept up to date on a cycle, such as pay group periods or period status) or `report`. `domain` is optional; when given it must be in `data/domains.parquet` or the build fails. The build adds `group_has_domain`, true when one of the task's security groups lists the domain among its typical domains, so the page can flag access to check. Task names are Workday's delivered names as generally known: the map's catalogue has domains, not task names, so names are not validated. Recurring set-up work with no business process (next year's pay periods, completing the pay period, opening the next accounting period, daily currency rates, organisation upkeep) is on the calendar and in its cycles; `pay_calendar_month` sets when pay periods are created.

### Lenses and drill-down (OPM-008)

The calendar is the macro timeline; the same tasks can be looked at through four lenses on the page: by month (the agenda), by team, by security group and by business role. The last three open as a year-at-a-glance grid (tasks per month for each team, group or role). `calendar.lenses` in the built file indexes tasks by group (`#opmodel/group:<slug>`) and by role (`#opmodel/role:<slug>`), with the business process steps whose lane is that group. Each task's processes carry their value chain (L1), process group (L2) and steps (L5) from `data/process_model.json`, so a task drills down from L1 to L5 and every level links to `#flows`.

### Personas (OPM-009)

`opmodel/personas.json` names jobs as people hold them, each a bundle of catalogued security groups (a payroll manager holds payroll partner, administrator and settlement groups; a finance lead in a small company holds ledger, payables, receivables and cash groups). The build gives each persona its tasks (every task done through one of its groups), teams, roles and cycles, and two clash checks: it holds a group of the team that approves one of its own tasks, or its teams carry both duties of a toxic pair from `teams.json`. The page adds a persona lens and `#opmodel/persona:<id>`, and lists personas on task, group and role pages.
