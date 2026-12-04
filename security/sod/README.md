# Segregation of duties (SEC-009)

Two parts: a conflict lens on the map, and rules as data in the shared core.

## 1. Conflict matrix

`conflict_matrix.csv` (and `data/sod_matrix.parquet`, table `sod` in the explorer's SQL box) lists every business
process in the pinned KB snapshot: 24 PSA processes (psa-kb `security/bp_security.csv`; the backlog item says 26, the
KB holds 24), 40 HR processes (hr-kb `business_processes_hr.csv`) and 268 Finance processes (finance-kb
`security/bp_security.csv`). For each: the groups that can initiate, the groups that can approve, the groups that can
do both (`both_groups`, `conflict = yes`), and where each fact comes from:

| Column | Values |
|---|---|
| `bp_source` | `docs` (Workday documentation), `tenant` (captured from the demo tenant's policy list), or both |
| `initiate_source`, `approve_source` | `docs`, or `inferred` (PSA groups the KB inferred; Finance approvers derived from a group's description, FIN-024; HR rows of low confidence) |
| `conflict` | `yes`, `no`, `no_approval` (starters known, no approver), `unknown` (no groups in the KB) |
| `assessment_checks` | the consultant-in-a-box checks that already test the row: `CTL-SEC-01` (record and pay), `CTL-SEC-03` (too many starters), `CTL-BP-04a/b` (money events with no approval, or started and approved by one group) |

The money-event list and the check parameters are read from `assessment/packs/controls.json`, not restated here.
Rebuild with `python3 security/sod/build_matrix.py` (pipeline/run.sh does it). `security/tests/test_sod.py` fails if
the CSV is stale.

A group appearing on both sides is not by itself a breach: Workday, and this blueprint, stop one person approving
their own event. It shows where that rule is the only control.

## 2. Rules as data (core migration 0021)

| Table | What it holds |
|---|---|
| `sod_duty` | things a role lets its holder do: change_bank_details, run_payroll, create_rate_card, approve_invoice, assign_roles, hold_hr_data |
| `sod_role_duty` | which roles carry which duties |
| `sod_rule` | `no_self_approval`, and toxic pairs: bank_and_payroll, rate_card_and_invoice, roles_and_hr_data; rate_card_and_revenue (PSA-008, added by psa migration 0019) |
| `sod_override` | a logged exception for one person or agent and one rule: a reason, approved by someone else, at most 90 days |
| `sod_agent_duty` | the narrow grant of a named agent or unattended job, with its accountable owner |

- **Self-approval**: approving a `bp_task` is refused when the person deciding, or the person they act for
  (`on_behalf_of_person_id`, delegation), started the process.
- **Toxic pairs**: giving someone both duties of an active pair is refused, whether by a `role_assignment` on their
  position or by an `assignment` that moves them into a position carrying roles (a vacant position can be given
  roles; whoever moves in is checked). It passes only when an override for that person and rule covers every date
  they would hold both, so the roles must end by the override's end. Agent grants are checked the same way. Checks
  for one person or position take a transaction advisory lock, so two concurrent grants cannot both pass.
- **Toxic roles on different days (SEC-038, core 0029)**: holding one duty of a pair within `sod_rule.cooling_off_days`
  (30 days for the delivered pairs) of the other counts as holding both, so admin, then a finance role, then admin
  again is refused like holding both at once. Each duty's dates are merged across role rows, and the days a logged
  override covers are set aside on both sides before the window is applied (`sod_conflict_days`): cover during a
  colleague's leave needs an override for the cover days only, and one day of override cannot waive the window
  around it. Only override days on which both duties are held are set aside before the window is applied, so an
  override over one duty's days alone waives nothing. Conflict days before today are history and are not rechecked;
  a change counts the conflicts within the window of its dates from today on. Overrides for one person and rule
  combine, so a role can run longer than one override's 90 days on a chain of overrides, each approved by someone
  else; `v_sod_conflict` shows the end of the override current today. Approvers should know that an override on a day both
  duties are held sets that day aside, so a one-day override at the start of a long role waives the window around
  that day only; the rest of the long role still counts. Agent grants get the same window, counted the same way.
  Deleting a role row or moving its dates away is checked too, because it can leave the other duty inside the window
  of days an override no longer pairs with; a removal is refused only for the conflict days it adds, so a person with an older
  conflict can still lose a role. Raising a window from the app is allowed; lowering it is a reviewed
  migration. Conflicts already in the data before 0029 surface on the person's next role change, not in
  `v_sod_conflict` (which shows today).
- **Your own position (SEC-038)**: nobody signed in changes the role assignments (insert, update or delete) of a
  position they are in today, from today on or on any day of the change, on any employment, directly or through an
  agent; another security admin does. Nobody grants duties to an agent they own.
- **Role history is kept (SEC-038)**: from the app, a role row that started before today can only be ended from
  today (not deleted, moved or backdated), a new row starts today or later, no row is moved to start before
  today, and a row that ended before today is not reopened; history is what the window reads. Every role assignment change is written to `sod_audit` with the
  signed-in person and agent, so a role given and removed on the same day still leaves a trace. Removing or
  shortening an override rechecks the dates its window reaches from today. Agent grants are audited but have no
  history rule (accepted: only a security admin writes them, and not for an agent they own).
- **Why not**: `explain_access(position, role, during)` tells a security admin whether a role could be given to a
  position for those dates and, if not, why: `own position`, or `toxic pair` with the holder, rule, duties, dates
  and cooling-off window, or `starts before today` for backdated dates. Anyone else gets `not security_admin` and no detail.
- **Overrides**: the approver is the signed-in person (stamped from the session), never the beneficiary or an
  agent's owner (checked both when the override is written and when the agent's grant or its owner changes). An edit keeps the approver and may only shorten the override or reword its reason. An override cannot be deleted or shortened while the roles it covers still conflict from today on.
- **Audit**: every change to the five tables goes to `sod_audit` (append-only, no update, delete or truncate), with the signed-in person and agent.
- **Report**: `v_sod_conflict` lists every person or agent holding both duties of an active pair today, through which
  roles or grants, and the override that allows it. A pair added later shows existing holders straight away. It
  reads through a security definer function (the people and positions it joins are row-level secured) and returns
  rows only to a `security_admin` session or the database owner.
- **Payroll and bank**: `payroll_admin` now reads bank details but no longer changes them (its bank grant moves from
  write to read), so changing bank details and running payroll sit with different people.
- **Rules are rows**: a new pair is an insert into `sod_duty`, `sod_role_duty` and `sod_rule`, from the app, with no
  migration; existing holders show in the report at once. Weakening (switching a rule off, changing its duties,
  deleting a rule, duty or mapping) is refused from the app and done in a reviewed migration, so a security admin
  cannot switch a rule off, give themselves a role and switch it back on.
- **Employment changes**: a person becoming active or on leave again (pre-hire to active, a rehire) is checked for
  every position they hold from today.
- All six tables have row-level security: only `security_admin` reads or changes the rules and reads the audit.

Demo: `security/sod/seed.sql` (after `blueprint/core/seed.sh`) seeds a small-team override, a pair added after the
roles were given (assign roles + approve project time), an agent under an override, and an expired override that no
longer shows.

## Review (Security thread, PR #178)

Fixed with a test each: H1 (move into a position with roles), H2 (override approver is the session, audit; rule
weakening is migration-only), H3 (report as owner, security_admin only), M1 (advisory lock), M2 (override removal),
payroll bank write, employment status changes, override edits keep their approver, and no truncate on the audit.

Left for the backlog: switching a rule on or adding a mapping does not refuse people who already hold both duties
(they show in the report instead); a second admin can approve 90-day overrides back to back; the act layer does not pre-check (a refused decision or grant surfaces as a database error),
and the review's other medium and low items.
