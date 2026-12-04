# The write contract for act tools (AI-002)

Every command that changes data in the free HR, PSA or Finance system, whether a person or an agent calls it, follows this one contract: **dry-run, show the person, submit with the token and an idempotency key**. It stops retries and parallel agents from hiring twice, logging time twice or posting two journals, and it makes every write say who asked, which agent carried it, and who or what completed it.

Version `act/1`. Reference implementation: [engine.mjs](engine.mjs) on PGlite over the shared core ([db.mjs](db.mjs)). Conformance kit: [kit.mjs](kit.mjs). Reference commands: [commands/](commands/). Built on [SEC-001](../../backlog/decisions/SEC-001-agent-identity.md) (agents act as the signed-in person) and [SEC-002](../../backlog/decisions/SEC-002-autonomy-policy.md) (three autonomy tiers, read from [security/autonomy](../../security/autonomy)).

```
npm ci --prefix mcp/act
node mcp/act/kit.mjs                      # the kit on the four reference commands; writes mcp/act/out/conformance.{md,json}
node --test mcp/act/test/act.test.mjs     # the kit, plus proof that it fails broken commands and servers
```

## 1. Who the actor is

The server takes the actor from the sign-in, never from the request.

| Field | Set from | Stored in |
|---|---|---|
| `requesting_person_id` | The signed-in person (SEC-001). | `event_log.actor_person_id`, `bp_instance.initiator_person_id`. |
| `via_agent` | The agent's registered client name, set by the tool layer. It is null when the person used the tool directly. | `event_log.via_agent`, `bp_instance.via_agent`, `bp_task.via_agent`. |
| `recorded_at`, `recorded_during` | The database clock in the submit transaction. | `event_log.recorded_at`, the lower bound of every `recorded_during` the submit writes. |

If a request or its input carries any of `via_agent`, `actor_person_id`, `requesting_person_id`, `actor_service`, `actor`, `recorded_at`, `recorded_during`, `initiator_person_id` or `decided_by`, the server drops it and returns the warning `SERVER_FIELD_IGNORED`. `rationale` is the one free-text field the caller supplies. It is stored in `event_log.rationale` for the human reviewer.

**The database enforces this too (SEC-028, core migration 0012).** A deployment connects as `core_app` with the verified
token in `request.jwt.claims`: `sub` is the person and the claim `via_agent` names the agent, both put there by the
tool layer. The only write paths are `core_append_event(...)` for `event_log` (core_app has no INSERT on it) and
`core_decide_task(task, decision, comment)` for `bp_task` (no UPDATE; it refuses an agent session). Whenever a token is
present, triggers overwrite `actor_person_id`, `via_agent`, `recorded_at`, `initiator_person_id`, `decided_by` and the
start of `recorded_during` with the session's values, so a server that forgets to drop a field still records the
truth. A step completed by a rule stores `rule_id` and `rule_version` instead of `decided_by`, and the table rejects a
decided approval or review that carries `via_agent`. `bp_definition` changes by migration only.

## 2. The tier decides the route

A command's tier, and its rule, are read from `security/autonomy/commands.csv` and `rules.csv`. They are never read from the command's code. A command that is not listed there returns `UNKNOWN_COMMAND`. A command that is one step of a listed process, such as `psa/log_time` and `psa/submit_timesheet` within Enter Time (PSA-002), sets `policy_id` to that process's command id (`psa/enter_time`). The engine and the kit then read the tier and rule from that row. Tokens and idempotency keys stay per command.

| Tier | Submitted by an agent | Submitted by the person directly |
|---|---|---|
| `draft_only` | The draft is saved (`status: draft_saved`). A to-do goes to the person to review and submit it themselves. | The step is submitted and goes to the process's approver (`awaiting_approval`). |
| `human_only` | The same as `draft_only`. An agent never submits, approves or completes the step. | `awaiting_approval`. A named person decides. |
| `rule_completed` | If the rule says yes, the step completes now (`completed`). If not, or if the rule's kill switch is on, it goes to the rule's accountable role (`awaiting_approval`) with the rule's reasons attached. | The same. |

**A rule may only say yes.** If a rule does not approve, the step goes to a named person with the rule's reasons. A rule never refuses, denies, cancels or claws back. The kit fails any command where a rule writes an outcome against the person, such as a denied or rejected status, a `.denied`, `.rescinded` or `.clawback` event, or any domain write before a person decides.

**Nobody approves their own request.** If the approver a command names is the requester, the step goes to the requester's own manager instead. If there is no such person, the submit returns `NO_OTHER_APPROVER`.

The engine also checks every row the plan would write. If a status-like column (`status`, `state`, `entry_type`, `decision`) holds an adverse value, a person decides, even when the rule said yes.

Domain rows (for example `time_off_request` or `journal_line`) are written only when the step completes. Until then, the planned rows wait in `bp_instance.input.planned_changes`, and the approver's inbox (HR-003) applies them on approval.

## 3. Dry-run

Request: `dryRun(session, { command, input, rationale? })`

| Response field | Meaning |
|---|---|
| `contract`, `mode` | `act/1` and `dry_run`. |
| `command`, `tier` | The command id and its SEC-002 tier. |
| `summary` | One line for the person, such as "Paid time off for Demo Person 42, 2026-03-02 to 2026-03-04 (3 working days)". |
| `diff[]` | Each change: `op` (insert), `table`, `row`, `as` (a name that later rows refer to as `{"$ref": name}`), and `applies` (`on_submit` or `on_approval`). |
| `routing` | `outcome` (`completed`, `awaiting_approval` or `draft_saved`), `requires_approval`, `rule` (`id`, `version`, `verdict` of `approve` or `route`, `reasons`, `threshold`, `accountable_role`), `approver` (`role`, `person_id`) and `next_step` (`type`, `assignee_person_id`, `role`, `text`). |
| `warnings[]` | Each has a `code` and a `message`, for example `SERVER_FIELD_IGNORED` or `LOW_BALANCE`. |
| `actor` | `requesting_person_id` and `via_agent`. |
| `dry_run_token`, `expires_at` | The token is single-use and lasts 15 minutes. It is bound to this person, this agent, this command, this input and this diff. |
| `next` | What the agent must do next. Show the preview, then submit only after the person says go ahead. |

A dry-run runs its reads in a `READ ONLY` transaction. The only row it writes is the token, and only the token's sha256 is stored. Check K03 proves this with a before/after checksum of every table.

## 4. Submit

Request: `submit(session, { command, input, dry_run_token, idempotency_key, rationale? })`

These checks run in order, in one SERIALIZABLE transaction. Any error leaves the database exactly as it was.

The transaction first takes an advisory lock on (person, command, key), so a retry that races its own original waits and then replays the original's response. If two submits with different keys read the same data, for example the same time off balance, one of them gets a serialization failure. The server re-runs it once, and that run either completes against the committed data or returns `STALE_DIFF`.

1. `idempotency_key` must be a string of 8 to 200 characters. A key the person already used for this command returns the stored response with `replayed: true`, provided the request is the same. The same request means the same input, token, `rationale` and `via_agent`. A different request with the same key returns `IDEMPOTENCY_CONFLICT`.
2. The token must exist, belong to this person, this agent and this command, be unused, be unexpired, and match the input.
3. The server plans the change again from current data. If the diff, the data it read, or the route differs from the dry-run, the submit returns `STALE_DIFF`.
4. The server writes the following in the same transaction:
   - a `bp_instance` row, pinned to the active `bp_definition` version;
   - exactly one `event_log` row;
   - a `bp_task` row: the open task for the next person, or a closed `system` step that names the rule;
   - an `outbox` row;
   - the domain rows, when the step completes now;
   - the token marked as used;
   - the stored response for the idempotency key.

| Response field | Meaning |
|---|---|
| `status` | `completed`, `awaiting_approval` or `draft_saved`. |
| `requires_approval` | `true` or `false`. It is always present. |
| `event_id` | The one `event_log` row for this submit. A replay returns the same id. |
| `bp_instance_id`, `task_id` | The process instance, and the open task when someone still has to act. |
| `actor` | `requesting_person_id`, `via_agent` (null when the person acted directly) and `recorded_at`. All are set by the server. |
| `completed_by` | Set only when a rule completed the step. It holds `kind: "rule"`, `rule_id`, `rule_version`, and the `statement` shown to the person, "Approved by rule R-TOFF-001, not by a person." It also holds `ask_for_human`, a single call `{ tool: "act_request_human", arguments: { event_id } }` that opens a review task for the rule's accountable person. |
| `next_step` | Who acts next, with `task_id`. |
| `summary`, `applied`, `warnings`, `replayed` | As in the dry-run. `applied` is true when the domain rows were written. |

A rule-completed step also does these things:
- It writes a closed `system` task, "approved by rule R v1", with no deciding person. The database refuses that task
  unless the rule is in the loaded policy at that version and no kill switch is on (SEC-006).
- A command whose rule only records something, not approves it, sets `rule_completion` (AI-034). `psa/enter_time`
  records time as submitted, so its task is `done`, "recorded as submitted by rule R-TIME-001 v1", and the statement
  reads "Recorded as submitted by rule R-TIME-001, not by a person ... Approval is a separate step: the weekly PSA
  time rule or the project manager approves it." The log_time, prefill_week and submit_timesheet steps say the same
  for drafts and submitted weeks. The kit checks the statement against the command's own wording.
- It sends a `notify` outbox row to the accountable person, so the manager is told at once.
- At the rule's `review_sample_rate`, it opens a `sample_review` task, chosen deterministically from the event id.

`requestHuman(session, { event_id, reason? })` can be called only by the person the step was done for. It opens a `human_review` task for the rule's accountable person and records a `rule_decision.review_requested` event. Calling it again while that task is open returns the same task.

## 5. Error codes

Every error is returned as `{ contract, error: { code, message } }`, and nothing is written. A database constraint error while the change is applied is returned as `INPUT_INVALID`. Anything else unexpected is thrown to the caller and rolls back.

| Code | When |
|---|---|
| `NOT_SIGNED_IN` | There is no signed-in person in the session. |
| `UNKNOWN_COMMAND` | There is no such command, or `security/autonomy/commands.csv` does not list it. |
| `NOT_AUTHORIZED` | The person tried to act for someone else, for example time off for another worker, before delegation (SEC-005) exists, or does not hold the role a process needs to start it (a hire: HR partner or HR admin over the hiring org). |
| `NO_OTHER_APPROVER` | The approver is the requester, and the requester has no manager to send it to instead. |
| `INPUT_INVALID` | The input fails the command's schema (unknown fields and impossible dates included), or the data it refers to. Examples: no such project, a closed period, an unbalanced journal, or an email already in use. |
| `WRITE_NOT_DECLARED` | The command planned a write to a table it does not declare, or to a table the contract owns (`event_log`, `bp_*`, `outbox`, `act_*`). |
| `TOKEN_MISSING` | The submit has no `dry_run_token`. |
| `TOKEN_INVALID` | The token is unknown, or was issued to another person, agent or command. |
| `TOKEN_EXPIRED` | The token is more than 15 minutes old. |
| `TOKEN_USED` | The token was already spent by a submit with a different idempotency key. |
| `TOKEN_INPUT_MISMATCH` | The input differs from the input the token was issued for. |
| `STALE_DIFF` | The data changed after the dry-run, so the preview the person saw is no longer what would happen. Run the dry-run again and show the new preview. |
| `IDEMPOTENCY_KEY_MISSING` | There is no idempotency key, or it is not 8 to 200 characters. |
| `IDEMPOTENCY_CONFLICT` | The key was already used for a different request. |
| `EVENT_NOT_FOUND`, `NOT_REQUESTER`, `NOT_RULE_DECISION` | `requestHuman` was called on a missing event, by someone other than the requester, or on an event a rule did not complete. |
| `CEILING_EXCEEDED` | The plan writes more rows or moves more than the command declares in `security/autonomy/ceilings.csv` (SEC-006). Nothing is written. |
| `AUTONOMY_OFF` | A kill switch is on for this agent, this command or everything (SEC-006). A kill switch flipped mid-submit (agent or rule switch) is answered the same way. An agent's refusal is written as an `autonomy.refused` event: the same refusal once a minute, at most 30 a minute per agent (SEC-042). |
| `AGENT_RATE_LIMIT`, `AGENT_AMOUNT_LIMIT` | The agent is over its writes per hour or amount per day in `security/autonomy/agents.csv` (SEC-006). Also written as `autonomy.refused`. |

## 6. Worked examples

These are real responses from the reference implementation, with ids shortened. Person 42 is a team member in SUP-018. Person 18 is the team's manager and the project manager of PRJ-001. Person 6 holds the Accountant role. Person 3 is a division head. The agent is `claude`.

### HR: hire (human_only, employment), drafted by an agent

Person 3 asks the agent to hire Ada Example into team SUP-018.

```json
{ "command": "hr/hire", "input": { "given_name": "Ada", "family_name": "Example", "work_email": "ada.example@demo.invalid",
  "job_profile_code": "ENG", "supervisory_org_code": "SUP-018", "hire_date": "2027-01-04", "worker_type": "employee" } }
```

Dry-run:

```json
{ "tier": "human_only", "summary": "Hire Ada Example as Engineer in Team 18 (position POS-900001) from 2027-01-04",
  "diff": [
    { "op": "insert", "table": "person", "as": "person", "applies": "on_approval",
      "row": { "public_id": "P-000210", "preferred_name": "Ada Example", "legal_name": { "given": "Ada", "family": "Example" }, "work_email": "ada.example@demo.invalid" } },
    { "op": "insert", "table": "employment", "as": "employment", "applies": "on_approval",
      "row": { "person_id": { "$ref": "person" }, "worker_number": "W00210", "worker_type": "employee", "status": "pre_hire", "hire_date": "2027-01-04", "original_hire_date": "2027-01-04" } },
    { "op": "insert", "table": "assignment", "applies": "on_approval",
      "row": { "employment_id": { "$ref": "employment" }, "position_id": "…", "job_profile_id": "…", "supervisory_org_id": "…", "manager_employment_id": "…", "time_type": "full_time", "fte": 1, "location_id": "…", "valid_during": "[2027-01-04,)" } } ],
  "routing": { "outcome": "draft_saved", "requires_approval": true, "rule": null,
    "approver": { "role": "Manager", "person_id": "<person 18>" },
    "next_step": { "type": "todo", "assignee_person_id": "<person 3>", "role": "requester",
      "text": "Drafted by claude. Review it and submit it yourself; it then goes to Manager for approval." } },
  "actor": { "requesting_person_id": "<person 3>", "via_agent": "claude" }, "dry_run_token": "…", "expires_at": "…" }
```

Submit, after person 3 says go ahead, returns `status: "draft_saved"`, `requires_approval: true`, one `worker.hire.drafted` event, `completed_by: null`, and an open to-do for person 3. No `person`, `employment` or `assignment` row is written. The assignment's `recorded_during` is set by the server when the hire is approved and applied.

The core applies a hire (HR-030). `hr/hire` picks the open position in the team with that job profile (lowest position id, there on the hire date, held by nobody from then on) and plans it with the core's `hr_event_plan`, so the approver, the blocking checks and the warnings are the core's. The instance input carries the core's `request` and `route` beside the contract's own fields (a command's `plan.bp_input`), and the approval task is the core's `manager_approval` step (`plan.approval_step_key`). When the manager approves it with `core_decide_task`, the core's triggers write the person, employment, position assignment and one `worker.hired` event and complete the instance; the diff above is the preview of those rows. A hire whose route needs more than the manager (pay outside the grade) is submitted with `hr_event` instead. Only a person the core lets start a hire may submit one: an HR partner or HR admin whose role reaches the hiring org (`bp_action_policy` hire/initiate); anyone else gets `NOT_AUTHORIZED`. The worker number and person id in the preview are the next free ones at the dry-run; the core allocates its own when it applies the hire. Two hires can pick the same open position: the second approval then fails in the core (`HR-002-POSITION-FILLED`), the approver sees that error, and the requester submits again (into the next open position).

### PSA: enter_time (rule_completed, R-TIME-001), outside the rule

```json
{ "command": "psa/enter_time", "input": { "project_code": "PRJ-001", "work_date": "2026-11-25", "hours": 10 } }
```

Dry-run:

```json
{ "tier": "rule_completed", "summary": "10 hours on PRJ-001 Demo implementation for Demo Person 42 on 2026-11-25",
  "diff": [ { "op": "insert", "table": "time_entry", "applies": "on_approval",
    "row": { "employment_id": "…", "project_id": "…", "work_date": "2026-11-25", "hours": 10, "time_type": "project", "is_billable": true, "status": "approved", "source": "ai_drafted" } } ],
  "routing": { "outcome": "awaiting_approval", "requires_approval": true,
    "rule": { "id": "R-TIME-001", "version": 1, "verdict": "route", "reasons": ["10 hours that day is more than the scheduled 7.5."], "accountable_role": "Project Manager" },
    "approver": { "role": "Project Manager", "person_id": "<person 18>" },
    "next_step": { "type": "approval", "assignee_person_id": "<person 18>", "role": "Project Manager",
      "text": "Outside rule R-TIME-001: 10 hours that day is more than the scheduled 7.5. Project time approval step: the Project Manager approves anything outside the threshold" } } }
```

Submit:

```json
{ "status": "awaiting_approval", "requires_approval": true, "event_id": 233, "task_id": "…",
  "actor": { "requesting_person_id": "<person 42>", "via_agent": "claude", "recorded_at": "2026-12-02T00:48:18.869Z" },
  "completed_by": null, "next_step": { "type": "approval", "assignee_person_id": "<person 18>", "task_id": "…" }, "applied": false }
```

The rule did not refuse the 10 hours. It sent them to the project manager with its reason. Seven hours on the same day would have completed by rule, as `hr/request_time_off` does below.

### Finance: draft a manual journal (human_only, journals) against blueprint/finance/schema.sql

```json
{ "command": "finance/accounting_journal_event", "input": { "company_code": "DEMO-UK", "accounting_date": "2026-11-30",
  "memo": "Accrue November travel", "lines": [ { "account_code": "6100", "debit": 120 }, { "account_code": "2100", "credit": 120 } ] } }
```

Dry-run. The plan checks that the period is open, that the accounts exist and that the journal balances; otherwise it returns `INPUT_INVALID`.

```json
{ "tier": "human_only", "summary": "Manual journal for Demo Group UK on 2026-11-30, 120.00 GBP: Accrue November travel",
  "diff": [
    { "op": "insert", "table": "journal", "as": "journal", "applies": "on_approval",
      "row": { "company_id": "…", "fiscal_period_id": "…", "journal_source": "manual", "accounting_date": "2026-11-30", "memo": "Accrue November travel" } },
    { "op": "insert", "table": "journal_line", "applies": "on_approval",
      "row": { "journal_id": { "$ref": "journal" }, "ledger_account_id": "<6100>", "debit": 120, "credit": 0, "currency": "GBP", "txn_amount": 120, "base_amount": 120 } },
    { "op": "insert", "table": "journal_line", "applies": "on_approval",
      "row": { "journal_id": { "$ref": "journal" }, "ledger_account_id": "<2100>", "debit": 0, "credit": 120, "currency": "GBP", "txn_amount": 120, "base_amount": -120 } } ],
  "routing": { "outcome": "draft_saved", "requires_approval": true, "approver": { "role": "Accountant", "person_id": "<person 6>" },
    "next_step": { "type": "todo", "assignee_person_id": "<person 42>",
      "text": "Drafted by claude. Review it and submit it yourself; it then goes to Accountant for approval." } } }
```

Submit returns `status: "draft_saved"` and one `journal.drafted` event. Nothing is written to `journal` or `journal_line`, which are append-only once posted. The Accountant's posting step applies the planned rows.

### HR: time off completed by a rule (rule_completed, R-TOFF-001)

```json
{ "command": "hr/request_time_off", "input": { "plan_code": "PTO", "start_date": "2026-03-02", "end_date": "2026-03-04" } }
```

Dry-run. The request is 3 working days against a balance of 20, does not overlap, and person 42 asked for themselves.

```json
{ "tier": "rule_completed", "summary": "Paid time off for Demo Person 42, 2026-03-02 to 2026-03-04 (3 working days)",
  "diff": [
    { "op": "insert", "table": "time_off_request", "as": "request", "applies": "on_submit",
      "row": { "employment_id": "…", "plan_code": "PTO", "days": "[2026-03-02,2026-03-04]", "quantity": 3, "status": "approved" } },
    { "op": "insert", "table": "time_off_ledger", "applies": "on_submit",
      "row": { "employment_id": "…", "plan_code": "PTO", "entry_type": "taken", "quantity": -3, "effective_date": "2026-03-02", "source_request_id": { "$ref": "request" } } } ],
  "routing": { "outcome": "completed", "requires_approval": false,
    "rule": { "id": "R-TOFF-001", "version": 1, "verdict": "approve", "reasons": [] },
    "approver": { "role": "Manager", "person_id": "<person 18>" }, "next_step": null } }
```

Submit:

```json
{ "status": "completed", "requires_approval": false, "event_id": 235, "task_id": null, "applied": true,
  "actor": { "requesting_person_id": "<person 42>", "via_agent": "claude", "recorded_at": "2026-12-02T00:48:18.893Z" },
  "completed_by": { "kind": "rule", "rule_id": "R-TOFF-001", "rule_version": 1,
    "statement": "Approved by rule R-TOFF-001, not by a person.",
    "ask_for_human": { "tool": "act_request_human", "arguments": { "event_id": 235 }, "label": "Ask a person to look at this" } } }
```

The manager (person 18) gets a `notify` outbox row at once. The `time_off_ledger` row carries `event_id` 235, and the `bp_task` records "approved by rule R-TOFF-001 v1" with no deciding person.

An 8-day request, or one beyond the balance, goes to person 18 as `awaiting_approval` with the rule's reason, for example "It is 8 working days; the rule allows at most 5." It is never refused by the rule.

## 7. Conformance kit

`runConformance(command, { makeServer?, only? })` runs nine checks. Each check uses a fresh copy of the reference database. `makeServer(db, { command, env })` lets a module run the kit against its own server instead of the reference one.

| Check | What fails it |
|---|---|
| K01 | The command is not in the policy file, declares a tier different from the policy, or reports a different tier or rule. |
| K02 | A dry-run response field from section 3 is missing. |
| K03 | A dry-run changes any table in schemas `public` and `psa` except `act_dry_run_token`. The output shows the before and after checksums. |
| K04 | A submit with no token, a made-up token, another input's token, another person's token or another agent's token is not refused with its code, or it writes anything. Row checksums must be identical before and after. |
| K05 | A submit after `perturb()` changed the data the dry-run read is not refused as `STALE_DIFF`, or it writes anything. |
| K06 | One key, submitted twice or twice at the same moment, does not give one event and the same event id. Also fails if a spent token is accepted with a new key (`TOKEN_USED`), or a reused key with a different request is accepted (`IDEMPOTENCY_CONFLICT`). |
| K07 | A submit response lacks `requires_approval`, the actor fields or `event_id`. For a rule completion, it also fails without `rule_id`, the statement "<verb> by rule R, not by a person", where the verb is the command's own (`rule_completion`, default "Approved"), or a working `ask_for_human`. For a pending step, it fails without an open task for a named person. A `draft_only` or `human_only` command that completes without approval also fails. |
| K08 | A caller-supplied `via_agent`, `actor_person_id`, `recorded_at` or `recorded_during` reaches any new row (the spoofed person id included). The kit checks this both via an agent and by the person directly. |
| K09 | For `rule_completed`: a rule writes an adverse status or event, an out-of-policy request is not routed to a named person other than the requester with the rule's reasons on the task, domain rows are written before a person decides, or the kill switch does not stop the rule. For `draft_only` and `human_only`: an agent's submit writes domain rows, or closes or decides a task. |

The test file shows the kit failing a server that writes a refusal, a response without `requires_approval`, a server that trusts the caller's `via_agent`, a server that ignores the idempotency key, a dry-run that writes, a submit that skips the stale check, and a command that is not in the policy.

## 8. What the reference implementation does not do yet

- It runs as the database owner with no token, so the SEC-028 stamps (section 1) do not apply to it and it writes `event_log` and `bp_task` directly. In production, the server's writes go through `core_app`, `core_append_event` and `core_decide_task` (SEC-028). Moving the reference engine onto those functions is a follow-up for this module.
- Approving a step and applying its planned rows belong to the inbox (HR-003). Command registration and the MCP tool shape belong to AI-004: see [registry/README.md](registry/README.md). Hire, enter time and the journal draft take their input schema, validator and conformance examples from the registry.
- `act_dry_run_token` and `act_idempotency` live in [schema.sql](schema.sql). They move into a core migration with AI-004.
- PSA has no time period table yet, so R-TIME-001's "open period" is checked as a past or current date inside the project's dates.
- PGlite has no pgvector build, so the reference database loads the HR schema's one embedding column as `real[]`.
- PGlite runs one transaction at a time, so K06's concurrent case and the serialization retry are not tested against real Postgres concurrency there. The advisory lock and the SERIALIZABLE retry are the Postgres path. A Postgres run of the kit is a follow-up, using the `blueprint-schemas` service.

## Traces and budgets (AI-011)

The tool layer opens a traced run through the model gateway ([trace.mjs](trace.mjs)) and passes its id as
`session.agent_run_id` (never from the request). The engine checks it is the session's own open run and records it
on the event, so cost per accepted draft can be read from the trace and the event log. When the model budget is used
up the gateway refuses model calls with `MODEL_BUDGET_EXCEEDED`; every command here still works when the person calls
it directly.

## The HTTP surface and the event stream (AI-005)

The registry generates one OpenAPI 3.1 document ([registry/generated/openapi.json](registry/generated/openapi.json)).
Each command has `POST /commands/{module}/{name}/dry-run` and `/submit`, with the idempotency key in
the body (`idempotency_key`), as the engine takes it. The registry also generates one event catalogue
([registry/generated/events.json](registry/generated/events.json)), with every event type, its schema version and
an example. [events.mjs](events.mjs) reads `event_log` from a cursor as CloudEvents (`GET /events?after=<cursor>`).
The choices, and how they settle the differences between the HR and PSA designs, are in
[docs/decisions/AI-005-api-and-events.md](../../docs/decisions/AI-005-api-and-events.md).
A new system-emitted event type needs a line in [registry/events/system.json](registry/events/system.json). The
events test fails on any event the reference stack writes, or any blueprint SQL file or act command can write, that
the catalogue does not list. Only the engine writes command events (core 0036 refuses them from a session).
