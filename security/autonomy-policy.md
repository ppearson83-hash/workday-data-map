# Autonomy policy (SEC-002)

**Status:** decided 2026-12-01 under the owner's standing approval to take the recommended option; sign-off recorded in `security/autonomy/policy.json` for the owner to confirm. Decision record: `backlog/decisions/SEC-002-autonomy-policy.md`.

## The rule in one line

Every command has exactly one tier, and **an agent is never the deciding actor in any tier**.

| Tier | What an agent may do | Who decides |
|---|---|---|
| `draft_only` | Prepare and draft. The draft is saved, not submitted. | A person submits or decides in the system. |
| `rule_completed` | Submit a step that a **named deterministic rule** may complete. No model is in the decision. | The rule, within its threshold and amount limit. Anything outside goes to the rule's exception route, where a person decides. |
| `human_only` | Prepare information only. Never submits, approves or completes. | A named person, in the system, as themselves. |

`human_only` covers these families whatever the process is called: employment (hire, termination, job change, leave), identity records (legal name, government ids), pay and benefits, bank details (supplier, customer and worker bank accounts), payments and settlements, journals and accounting, customer invoices and billing, supplier invoices, revenue and the contracts behind it, and security role assignment. PSA auto-approval of invoices and revenue is rejected.

## The data (machine-readable, read by the tools)

| File | What it holds |
|---|---|
| `security/autonomy/policy.json` | Tiers, the human_only families, the files, the owner sign-off. |
| `security/autonomy/commands.csv` | One row per business process in the HR, PSA and Finance knowledge bases (254): `command_id` (`kb/bp_id`), tier, family, rule. |
| `security/autonomy/rules.csv` | Each rule: id, version, what it applies to, threshold, amount limit and currency, accountable role, exception route, review sample rate, kill switch. |
| `security/autonomy/workday_write_ops.csv` | The tier of each Workday operation the live tenant MCP may send (SEC-024). Must match `mcp/write_allowlist.js`. |

The check holds the family rules itself (by process name, plus a short pinned list such as onboarding, which collects bank and withholding elections), so a row can't leave human_only by editing its own family column. A rule_completed row must name a rule whose `applies_to` lists it. A test checks that `mcp/write_allowlist.js` carries the same tiers as `workday_write_ops.csv`. The PSA snapshot's `bp_security.csv` has 24 processes (the backlog item said 26); all are covered.

`python security/check_policy.py` fails when a knowledge-base process has no tier, a tier is unknown, a row in a human_only family is anything but human_only, a rule_completed row names no rule or its rule misses a field, or the sign-off has no name and date. It runs in CI through `pytest` (`security/tests/`). When a knowledge base gains a process, the check fails until someone gives it a tier.

## Rules in force (version 1)

| Rule | Completes | Threshold | Amount limit | Accountable | Sampled |
|---|---|---|---|---|---|
| R-TIME-001 | PSA time entry | within scheduled hours, at most 40 a week, open project the worker is on, open period | 2,000 billable per entry | Project Manager | 10% |
| R-TOFF-001 | Request time off (HR, PSA) | within balance, at most 5 days, no overlap, for oneself | 0 (no pay change) | Manager | 10% |
| R-EXP-001 | Expense report (PSA, Finance) | every line within its item limit, receipt over 25, for oneself | 250 report total | Manager | 20% |
| R-SETUP-001 | Live tenant setup writes (location, project task, job family, job family group, organisation) | demo or sandbox tenant only, after the person confirms the preview | 0 | Tenant owner | 100% |
| R-SETUP-002 | Tenant Build only: Create Job Profile (`Submit_Job_Profile`, draft_only everywhere else) | a tenant listed in `demo_tenants` on `tenantbuild/ops.json` before its `expires` date, after a reviewed plan run | 0 | Tenant owner | 100% |

Each completion is logged with the rule id and version. Each rule has its own kill switch (`kill_switch` column); switching it off turns the step back into draft_only.

**Draft_only with a demo exception.** `Submit_Job_Profile` is draft_only in `workday_write_ops.csv` and on the live MCP, where Auto_Complete is always false. R-SETUP-002 lets Tenant Build alone send Auto_Complete true, and only when `tenantbuild/ops.json` marks the operation `demo_auto_complete` with `rule: R-SETUP-002`, the configured tenant's fingerprint is in `demo_tenants` and not past its `expires` date, and the repository variable `AUTONOMY_OFF_R_SETUP_002` is unset. The client re-checks this on the parsed request before sending, and the run ledger records `rule`, `rule_version` and `auto_complete` on each write it covers. The demo list lives in the repository until SEC-032 moves the guard out of reach of a branch push; no non-demo tenant may be configured before then.

## Enforced by the database (SEC-006)

The policy is not only read by the tools: core migration `0024_autonomy_guard.sql` holds it in the database and
enforces it for every writer.

| What | Where |
|---|---|
| The policy in the database: `autonomy_command` (tier, rule, declared ceilings), `autonomy_rule`, `autonomy_agent_ceiling` | Generated from this folder by `security/autonomy/build_policy_sql.py` into `blueprint/core/policy/autonomy_policy.sql`, which `blueprint/core/migrate.sh` applies after every run. A test fails when the file is stale. |
| Declared ceilings per act command: rows and amount per call | `security/autonomy/ceilings.csv`; every act command must have a row, and its `amount(plan)` hook gives the amount. |
| Per-agent ceilings: writes per rolling hour, amount per rolling day (drafts count) | `security/autonomy/agents.csv` (`*` is the default); usage in `autonomy_agent_usage`. Every recorded write also bumps the agent's row in `autonomy_agent_counter`, so a caller counting from an older snapshot (REPEATABLE READ or SERIALIZABLE) fails with 40001 instead of slipping under the ceiling (SEC-042, 0031). Usage inside the daily window (25 hours) cannot be deleted, changed or truncated; `core_autonomy_usage_purge(keep)` (owner, at least 25 hours) is the retention path. |
| Kill switches per agent, per command, per rule, or all | `autonomy_switch`, changed only through `core_set_autonomy_switch(scope, key, off, reason)` by a person holding security_admin, never in an agent session. Every change is an `autonomy.switch_set` and `autonomy.switch_changed` event; the table cannot be truncated. |
| The gate a command layer calls before any write | `core_autonomy_gate(command, rows, amount, ...)`: unknown command, a ceiling exceeded, a kill switch, or an agent over its ceilings is refused (`UNKNOWN_COMMAND`, `CEILING_EXCEEDED`, `AUTONOMY_OFF`, `AGENT_RATE_LIMIT`, `AGENT_AMOUNT_LIMIT`). In a signed-in session the agent and person come from the token. The act engine calls it on every dry run and submit; an agent's refusal is written as an `autonomy.refused` event: the same refusal (person, command, code and reason) once a minute, and at most 30 a minute per agent, the 30th marked `capped`, so a looping agent cannot flood the log (SEC-042). The cap is per agent name, shared by every person that agent serves. Only the engine writes `autonomy.refused` rows: a signed-in session, a load or a service account cannot. A kill switch flipped between the gate and the rule's step (agent or rule switch) is answered and audited as `AUTONOMY_OFF`; nothing is written. |
| Rule completions | A `bp_task` completed by a rule must name a rule in `autonomy_rule` at its current version, and no switch may be on for the rule, a command that uses it, the agent that carried it, or all. This trigger runs for every writer, the owner included, so a switch stops rule completions from the next statement. |
| Agents never decide | Unchanged from SEC-028 (0012): `core_decide_task` refuses an agent session, and core_app has no UPDATE on `bp_task`. |

The environment switches (`kill_switch` column, for example `AUTONOMY_OFF_R-TIME-001`) still work in the act engine;
the database switch is the one that stops every path, the PSA time routing included.

What is not done yet: the act engine still connects as the owner and passes the person and agent to the gate as
arguments; running it as `core_app` with verified token claims is AI-004. A refusal of a direct database call rolls
back with the call, so it is in the Postgres log, not in `event_log`.

Accepted, with reasons (SEC-042, from the SEC-006 review):
- Ceilings are per agent name, with no per-person or global ceiling. The agent name comes from the signed token, not
  from the caller, so only whoever issues tokens can mint new names; an unlisted name gets the `*` default. A person
  with several agents gets that default once per agent. A per-person cap is left for when agents are registered
  self-service (noted on SEC-042).
- The owner role can disable the triggers on `autonomy_agent_usage` or set `session_replication_role = replica`,
  which skips the counter. That role runs migrations and today the act engine (AI-004 moves the engine to
  `core_app`); it needs BYPASSRLS, as `autonomy_agent_counter` forces row-level security with no policy.
- `autonomy.switch_*` events can still be appended by a signed-in person through `core_append_event`; they are
  stamped with that person and agent, and the switch itself changes only through `core_set_autonomy_switch`.
- The API tests exercise `hr/hire` as the human_only example, not every human_only command. The tier comes from the
  same policy row for every command, and `test_autonomy_db.py` checks every command is in the policy.

## How assessment check BP-04 tells these apart

BP-04 (auto-approval on a money event) reports three cases separately:

1. **No approval step** on a money process: a finding.
2. **The initiator can also approve:** a finding.
3. **The step is completed by a rule:** not a finding when the rule is in `rules.csv`, the process is `rule_completed` in `commands.csv`, the amount is within `amount_limit`, and the completion log carries the rule id and version. Any auto-completion on a `human_only` process is always a finding, and one with no rule id is case 1.

## Knowledge-base passages that must change to agree

- `psa-kb/business_processes/ai_native_notes.md` and `psa-kb/security/security.md` ("Agent allowed to submit" list): remove auto-approval of invoices, revenue and billable transactions; time and expenses complete only under R-TIME-001 and R-EXP-001.
- `hr-kb/docs/ai-native-design.md` s7.2 ("approvals stay human; decide_task cannot be auto-called") stands and agrees.
- These are master-KB edits followed by `python -m kb.refresh` in their own PR; they are listed here and not made in `security/`.

## Live tenant tools

The live MCP write tools apply this policy to Workday (SEC-024, AI-024): they send only the operations in `workday_write_ops.csv` and `mcp/write_allowlist.js`, never a human_only family, and every write is a person-confirmed preview then submit. See `mcp/LIVE.md`.
