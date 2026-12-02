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

## 2. Rules as data (core migration 0020)

| Table | What it holds |
|---|---|
| `sod_duty` | things a role lets its holder do: change_bank_details, run_payroll, create_rate_card, approve_invoice, assign_roles, hold_hr_data |
| `sod_role_duty` | which roles carry which duties |
| `sod_rule` | `no_self_approval`, and toxic pairs: bank_and_payroll, rate_card_and_invoice, roles_and_hr_data |
| `sod_override` | a logged exception for one person or agent and one rule: a reason, approved by someone else, at most 90 days |
| `sod_agent_duty` | the narrow grant of a named agent or unattended job, with its accountable owner |

- **Self-approval**: approving a `bp_task` is refused when the person deciding, or the person they act for
  (`on_behalf_of_person_id`, delegation), started the process.
- **Toxic pairs**: a `role_assignment` that gives someone both duties of an active pair is refused unless an override
  for that person and rule covers the whole assignment. The assignment must therefore end by the override's end, so
  when the override expires the role has gone too. Agent grants are checked the same way.
- **Report**: `v_sod_conflict` lists every person or agent holding both duties of an active pair today, through which
  roles or grants, and the override that allows it. A pair added later shows existing holders straight away.
- **Rules are rows**: a new pair is an insert into `sod_duty`, `sod_role_duty` and `sod_rule`; switching one off is an
  update. The test adds a pair and shows the next role assignment refused, with no migration.
- All five tables have row-level security: only `security_admin` reads or changes them.

Demo: `security/sod/seed.sql` (after `blueprint/core/seed.sh`) seeds a small-team override, a pair added after the
roles were given, an agent under an override, and an expired override that no longer shows.

## Open for the Security thread

- `payroll_admin` holds bank write in 0009 but carries only `run_payroll` here, so the role alone is not a toxic pair.
  Decide whether payroll keeps bank write.
- Moving a person into a position that already carries roles (`assignment`) is not checked; the report still lists it.
- Commands are checked where they write: decisions through `bp_task`, roles through `role_assignment`. The act layer
  does not pre-check yet, so a refused decision surfaces as a database error.
