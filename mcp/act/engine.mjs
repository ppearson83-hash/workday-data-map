// AI-002 reference implementation of the one write contract for act tools (CONTRACT.md).
//
//   const server = createActServer({ db, policy: loadPolicy(), commands: [timeOff, enterTime, ...] });
//   await server.dryRun(session, { command, input, rationale })          -> preview + dry_run_token
//   await server.submit(session, { command, input, dry_run_token, idempotency_key, rationale })
//   await server.requestHuman(session, { event_id, reason })             -> a person reviews a rule's decision
//
// `session` comes from the sign-in, never from the request: { person_id, via_agent }. The tool layer sets via_agent
// to the agent's registered name, or null when the person called the tool directly (SEC-001). Anything in the request
// that names an actor or a recorded time is ignored and reported as a warning.
//
// The tier of each command comes from the SEC-002 policy files. A rule may complete a step only with a "yes";
// when the rule says no, the step goes to a named person with the rule's reasons attached. Nothing here can
// refuse, cancel or claw back on a rule's say-so.
import crypto from 'node:crypto';

export const CONTRACT = 'act/1';
export const TOKEN_TTL_SECONDS = 15 * 60;

export const ERROR_CODES = {
  NOT_SIGNED_IN: 'The request has no signed-in person.',
  UNKNOWN_COMMAND: 'No such command, or the autonomy policy does not list it.',
  INPUT_INVALID: 'The input does not match the command schema or the data it refers to.',
  WRITE_NOT_DECLARED: 'The command tried to write a table it does not declare, or a table the contract owns.',
  TOKEN_MISSING: 'Submit needs the dry_run_token from a dry-run of the same input.',
  TOKEN_INVALID: 'The token is unknown, or was issued to another person, agent or command.',
  TOKEN_EXPIRED: 'The token is older than its time to live; run the dry-run again.',
  TOKEN_USED: 'The token was already used by a submit with a different idempotency key.',
  TOKEN_INPUT_MISMATCH: 'The input differs from the input the token was issued for.',
  STALE_DIFF: 'The data changed since the dry-run, so the preview the person saw is no longer what would happen.',
  IDEMPOTENCY_KEY_MISSING: 'Submit needs an idempotency_key (8 to 200 characters).',
  IDEMPOTENCY_CONFLICT: 'This idempotency key was already used for a different request.',
  EVENT_NOT_FOUND: 'No event with that id.',
  NOT_REQUESTER: 'Only the person the step was done for can ask for a human review of it.',
  NOT_AUTHORIZED: 'The signed-in person may not do this for someone else.',
  NO_OTHER_APPROVER: 'Nobody other than the requester can approve this, so it cannot go ahead.',
  NOT_RULE_DECISION: 'That event was not completed by a rule, so there is nothing for a person to review.',
  CEILING_EXCEEDED: 'The change is bigger than the row or amount ceiling the command declares (security/autonomy/ceilings.csv).',
  AUTONOMY_OFF: 'A kill switch stops agent writes for this agent, command or everything (SEC-006).',
  AGENT_RATE_LIMIT: 'The agent made more writes in the last hour than its ceiling allows (security/autonomy/agents.csv).',
  AGENT_AMOUNT_LIMIT: 'The agent would move more in a day than its ceiling allows (security/autonomy/agents.csv).',
  SELF_SERVICE_ONLY: 'A worker\'s pay account is changed by the worker on the self-service page (/me/bank), or by an HR administrator in the app; no agent tool submits it (HR-011, SEC-002).',
};
/** HR-011: a worker's bank details or payment elections never go through an act tool, listed or not. */
const SELF_SERVICE_ONLY = /^(hr\/[a-z_]*(bank|payment_election)|finance\/payment_election)/i;
/** Refusals by the database's autonomy gate (SEC-006); an agent's refusal is recorded as an autonomy.refused event. */
const REFUSALS_PER_MINUTE = 30;   // SEC-042: refusal rows an agent can cause a minute
const GATE_CODES = new Set(['UNKNOWN_COMMAND', 'CEILING_EXCEEDED', 'AUTONOMY_OFF', 'AGENT_RATE_LIMIT', 'AGENT_AMOUNT_LIMIT']);

/** Fields only the server sets. In a request (top level or input) they are dropped and reported. */
export const SERVER_FIELDS = ['via_agent', 'actor_person_id', 'requesting_person_id', 'actor_service', 'actor',
  'recorded_at', 'recorded_during', 'initiator_person_id', 'decided_by'];
const ENGINE_TABLES = /^(event_log|bp_definition|bp_instance|bp_task|outbox|act_[a-z_]+|core_schema_migration)$/;
const TABLE_NAME = /^[a-z_][a-z0-9_]*$/;           // bare names only, so no schema prefix or quoting slips past ENGINE_TABLES
/** Values in a status-like column that are an outcome against the person. No rule may complete one. */
export const ADVERSE_STATUS = /^(denied|rejected|refused|declined|cancell?ed|rescinded|reversed|clawed_back|withdrawn|terminated)$/i;
const STATUS_COLUMNS = ['status', 'state', 'entry_type', 'decision'];
const ON_VALUES = new Set(['1', 'true', 'on', 'yes']);

export class ActError extends Error {
  constructor(code, message, detail) { super(message || ERROR_CODES[code] || code); this.code = code; this.detail = detail; }
}

// AI-034: how a rule's "yes" is worded and recorded. A command may set `rule_completion: { verb, task_status, after }`,
// or a function of the plan returning one, when the rule completes something other than an approval. verb starts the statement ("<verb> by rule R, not by a
// person"); task_status is the closed system task's status (the core guard allows approved or done); after is one
// sentence saying what happens next.
const RULE_TASK_STATUSES = new Set(['approved', 'done']);
export function ruleCompletion(cmd, plan) {
  const own = typeof cmd.rule_completion === 'function' ? cmd.rule_completion(plan) : cmd.rule_completion;
  const rc = { verb: 'Approved', task_status: 'approved', after: '', ...(own || {}) };
  if (!rc.verb || !RULE_TASK_STATUSES.has(rc.task_status)) throw new Error(`${cmd.id}: rule_completion needs a verb and a status of approved or done`);
  return rc;
}

// ---------- canonical hashing ----------
export function canonical(v) {
  if (v === undefined) return null;
  if (v === null || typeof v !== 'object') return typeof v === 'bigint' ? String(v) : v;
  if (v instanceof Date) return v.toISOString();
  if (Array.isArray(v)) return v.map(canonical);
  return Object.fromEntries(Object.keys(v).filter((k) => v[k] !== undefined).sort().map((k) => [k, canonical(v[k])]));
}
export const sha256 = (v) => crypto.createHash('sha256').update(typeof v === 'string' ? v : JSON.stringify(canonical(v))).digest('hex');

// ---------- input schema (a small JSON Schema subset: type, required, enum, items, additionalProperties false) ----------
const DATE = /^\d{4}-\d{2}-\d{2}$/;
function validate(schema, value, at = 'input') {
  const errs = [];
  const t = schema.type;
  if (t === 'object') {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return [`${at} must be an object`];
    for (const r of schema.required || []) if (value[r] === undefined || value[r] === null || value[r] === '') errs.push(`${at}.${r} is required`);
    for (const [k, v] of Object.entries(value)) {
      const p = schema.properties?.[k];
      if (!p) { errs.push(`${at}.${k} is not a field of this command`); continue; }
      if (v !== undefined && v !== null) errs.push(...validate(p, v, `${at}.${k}`));
    }
  } else if (t === 'array') {
    if (!Array.isArray(value)) return [`${at} must be an array`];
    if (schema.minItems && value.length < schema.minItems) errs.push(`${at} needs at least ${schema.minItems} items`);
    value.forEach((v, i) => errs.push(...validate(schema.items, v, `${at}[${i}]`)));
  } else if (t === 'date') {
    if (typeof value !== 'string' || !DATE.test(value) || Number.isNaN(Date.parse(value)) || new Date(`${value}T00:00:00Z`).toISOString().slice(0, 10) !== value) errs.push(`${at} must be a date (YYYY-MM-DD)`);
  } else if (t === 'number' || t === 'integer') {
    if (typeof value !== 'number' || !Number.isFinite(value) || (t === 'integer' && !Number.isInteger(value))) errs.push(`${at} must be a ${t}`);
    else if (schema.minimum !== undefined && value < schema.minimum) errs.push(`${at} must be at least ${schema.minimum}`);
    else if (schema.maximum !== undefined && value > schema.maximum) errs.push(`${at} must be at most ${schema.maximum}`);
  } else if (t && typeof value !== t) errs.push(`${at} must be a ${t}`);
  if (schema.enum && !schema.enum.includes(value)) errs.push(`${at} must be one of ${schema.enum.join(', ')}`);
  return errs;
}

function stripServerFields(req) {
  const ignored = [];
  const input = { ...(req.input || {}) };
  for (const f of SERVER_FIELDS) {
    if (f in req) ignored.push(f);
    if (f in input) { ignored.push(`input.${f}`); delete input[f]; }
  }
  const warnings = ignored.length ? [{ code: 'SERVER_FIELD_IGNORED',
    message: `Ignored ${ignored.join(', ')}: the server sets the actor and the recorded times from the sign-in and its own clock.` }] : [];
  return { input, warnings };
}

const errorResponse = (e) => ({ contract: CONTRACT, error: { code: e.code, message: e.message, ...(e.detail ? { detail: e.detail } : {}) } });

export function createActServer({ db, policy, commands, env = process.env }) {
  const byId = new Map(commands.map((c) => [c.id, c]));
  const columnCache = new Map();

  async function columns(tx, table) {
    if (!columnCache.has(table)) {
      const r = await tx.query(`select attname from pg_attribute where attrelid = to_regclass($1) and attnum > 0 and not attisdropped`, [table]);
      columnCache.set(table, new Set(r.rows.map((x) => x.attname)));
    }
    return columnCache.get(table);
  }

  function resolve(session, req) {
    if (!session?.person_id) throw new ActError('NOT_SIGNED_IN');
    if (SELF_SERVICE_ONLY.test(String(req?.command ?? ''))) throw new ActError('SELF_SERVICE_ONLY', `${req.command}: ${ERROR_CODES.SELF_SERVICE_ONLY}`);
    const cmd = byId.get(req?.command);
    const pol = cmd && policy.lookup(cmd.policy_id ?? cmd.id);   // policy_id: a command that is one step of a listed process
    if (!cmd || !pol) throw new ActError('UNKNOWN_COMMAND', `${req?.command}: ${ERROR_CODES.UNKNOWN_COMMAND}`);
    return { cmd, pol };
  }

  // Plan the change and decide the route. Reads only (unless record: an agent's passing submit is counted against its
  // ceilings); runs inside the caller's transaction.
  async function prepare(tx, session, cmd, pol, input, { record = false } = {}) {
    // AI-004: registry commands carry a generated validator; the rest use the engine's schema subset.
    const errs = cmd.validate ? cmd.validate(input) : validate(cmd.input_schema, input);
    if (errs.length) throw new ActError('INPUT_INVALID', errs.join('; '));
    const actor = { person_id: session.person_id, via_agent: session.via_agent ?? null };
    const plan = await cmd.plan(tx, input, actor);
    for (const c of plan.changes) {
      if (c.op !== 'insert') throw new ActError('WRITE_NOT_DECLARED', `${cmd.id}: only inserts are supported, got ${c.op} on ${c.table}`);
      if (!TABLE_NAME.test(c.table) || ENGINE_TABLES.test(c.table) || !cmd.writes.includes(c.table))
        throw new ActError('WRITE_NOT_DECLARED', `${cmd.id} may not write ${c.table} (declares ${cmd.writes.join(', ')})`);
    }
    if (!plan.approver?.person_id) throw new ActError('INPUT_INVALID', `${cmd.id}: no named person holds ${plan.approver?.role || 'the approver role'} for this request`);
    // Nobody approves their own request: when the approver is the requester, it goes to the approver's own manager.
    let approverPerson = plan.approver.person_id, escalated = false;
    if (approverPerson === actor.person_id) {
      approverPerson = (await tx.query(`select m.person_id from employment e join worker_current w on w.id = e.id
        join employment m on m.id = w.manager_employment_id where e.person_id = $1 and m.person_id <> $1
        order by e.is_primary desc, e.hire_date limit 1`, [actor.person_id])).rows[0]?.person_id ?? null;
      if (!approverPerson) throw new ActError('NO_OTHER_APPROVER');
      escalated = true;
    }
    // SEC-006: the database's gate. The command must be in the policy, its declared ceilings hold, and for an agent
    // the kill switches and the agent's own ceilings hold. It also says whether a kill switch stops the rule.
    const amount = cmd.amount ? Number(cmd.amount(plan, input)) : 0;
    if (!Number.isFinite(amount) || amount < 0) throw new ActError('INPUT_INVALID', `${cmd.id}: the amount is not a number of zero or more`);
    const gate = (await tx.query(`select core_autonomy_gate($1, $2, $3, $4, $5, $6) as g`,
      [cmd.policy_id ?? cmd.id, plan.changes.length, amount, actor.via_agent, actor.person_id, record])).rows[0].g;
    if (!gate.ok) throw new ActError(gate.code, gate.reason);
    const adverse = plan.changes.flatMap((c) => STATUS_COLUMNS.filter((k) => typeof c.row[k] === 'string' && ADVERSE_STATUS.test(c.row[k])).map((k) => `${c.table}.${k} = ${c.row[k]}`));

    let outcome, rule = null, reason = null;
    if (pol.tier === 'rule_completed') {
      const r = pol.rule;
      const killed = ON_VALUES.has(String(env[r.kill_switch] ?? '').toLowerCase()) ? r.kill_switch : gate.rule_off;
      const verdict = killed ? { pass: false, reasons: [`Rule ${r.id} is switched off (${killed}).`] } : await cmd.rule(tx, input, actor, plan, r);
      // A rule may only say yes. If the change itself is against the person, a person decides whatever the rule says.
      const pass = verdict?.pass === true && adverse.length === 0;
      const reasons = pass ? [] : adverse.length ? [`The change is against the person (${adverse.join(', ')}), so a person decides.`]
        : (verdict?.reasons?.length ? verdict.reasons : [`Outside rule ${r.id}.`]);
      rule = { id: r.id, version: r.version, verdict: pass ? 'approve' : 'route', reasons, threshold: r.threshold, accountable_role: r.accountable_role };
      outcome = pass ? 'completed' : 'awaiting_approval';
      if (!pass) reason = `Outside rule ${r.id}: ${reasons.join(' ')} ${r.exception_route}`.trim();   // AI-034: not every rule approves
    } else {
      outcome = actor.via_agent ? 'draft_saved' : 'awaiting_approval';
    }
    const baseRole = rule?.accountable_role || plan.approver.role;
    const approver = { role: escalated ? `${baseRole}'s manager (the ${baseRole} is the requester)` : baseRole, person_id: approverPerson };
    const next_step = outcome === 'completed' ? null
      : outcome === 'draft_saved'
        ? { type: 'todo', assignee_person_id: actor.person_id, role: 'requester',
            text: `Drafted by ${actor.via_agent}. Review it and submit it yourself; it then goes to ${approver.role} for approval.` }
        : { type: 'approval', assignee_person_id: approver.person_id, role: approver.role,
            text: reason || `${pol.tier === 'human_only' ? 'A named person decides this' : 'A person decides this'} (SEC-002 ${pol.tier}).` };
    const routing = { tier: pol.tier, family: pol.family, outcome, requires_approval: outcome !== 'completed', rule, approver, next_step };
    const applies = outcome === 'completed' ? 'on_submit' : 'on_approval';
    const diff = plan.changes.map((c) => ({ op: c.op, table: c.table, ...(c.as ? { as: c.as } : {}), row: c.row, applies }));
    const diff_sha256 = sha256({ command: cmd.id, subject: [plan.subject_type, plan.subject_id, plan.effective_date], reads: plan.reads, diff, routing, bp_input: plan.bp_input });
    return { plan, routing, diff, diff_sha256 };
  }

  async function dryRun(session, req) {
    try {
      const { cmd, pol } = resolve(session, req);
      const { input, warnings } = stripServerFields(req);
      const prep = await db.transaction(async (tx) => {
        await tx.exec('set transaction read only');            // a dry-run cannot write domain data, even by mistake
        return prepare(tx, session, cmd, pol, input);
      });
      const token = crypto.randomBytes(32).toString('base64url');
      const t = await db.query(
        `insert into act_dry_run_token (token_sha256, command, person_id, via_agent, input_sha256, diff_sha256, expires_at)
         values ($1, $2, $3, $4, $5, $6, now() + make_interval(secs => $7)) returning expires_at`,
        [sha256(token), cmd.id, session.person_id, session.via_agent ?? null, sha256(input), prep.diff_sha256, TOKEN_TTL_SECONDS]);
      return {
        contract: CONTRACT, mode: 'dry_run', command: cmd.id, tier: pol.tier,
        summary: prep.plan.summary, diff: prep.diff, routing: prep.routing,
        warnings: [...warnings, ...(prep.plan.warnings || [])],
        actor: { requesting_person_id: session.person_id, via_agent: session.via_agent ?? null },
        dry_run_token: token, expires_at: t.rows[0].expires_at.toISOString(),
        next: 'Show this preview to the person. Submit with this dry_run_token and a new idempotency_key only after they say go ahead.',
      };
    } catch (e) {
      if (e instanceof ActError) return errorResponse(await audited(session, req, e));
      throw e;
    }
  }

  // An agent refused by the gate leaves a trace: the refusal rolled back its own transaction, so it is written here.
  async function audited(session, req, e) {
    // Only a refusal of a real command is kept: a made-up command name is not written to the permanent log.
    if (!GATE_CODES.has(e.code) || !byId.has(req?.command) || !session?.via_agent || !session?.person_id) return e;
    // SEC-042 (D5): a looping agent writes the same refusal (person, command, code and reason) once a minute, and at
    // most REFUSALS_PER_MINUTE refusals a minute in all; the last one written says so. Only the engine's own rows
    // count (sessions and loads cannot write these, and a future-dated row is ignored), and one agent's refusals are
    // counted and written one at a time, so parallel refusals cannot pass the cap without the marker.
    await db.transaction(async (tx) => {
      await tx.query(`select pg_advisory_xact_lock(hashtextextended('autonomy_refused:' || $1, 0))`, [session.via_agent]);
      const seen = (await tx.query(
        `select count(*)::int as n,
                count(*) filter (where actor_person_id = $2 and payload->>'command' = $3 and payload->>'code' = $4
                                   and payload->>'reason' = $5)::int as same
           from event_log where event_type = 'autonomy.refused' and via_agent = $1
            and recorded_at > clock_timestamp() - interval '1 minute' and recorded_at <= clock_timestamp()
            and load_batch_id is null and actor_service is null`,
        [session.via_agent, session.person_id, String(req.command), e.code, e.message])).rows[0];
      if (seen.same > 0 || seen.n >= REFUSALS_PER_MINUTE) return;
      const capped = seen.n + 1 >= REFUSALS_PER_MINUTE;
      await tx.query(
        `insert into event_log (event_type, subject_type, effective_date, recorded_at, payload, actor_person_id, via_agent)
         values ('autonomy.refused', 'command', current_date, now(), $1, $2, $3)`,
        [JSON.stringify({ command: String(req?.command ?? ''), code: e.code, reason: e.message,
          ...(capped ? { capped: `more refusals by this agent in this minute are not written` } : {}) }), session.person_id, session.via_agent]);
    });
    return e;
  }

  async function submitOnce(session, req) {
    const { cmd, pol } = resolve(session, req);
    const key = req.idempotency_key;
    if (typeof key !== 'string' || key.length < 8 || key.length > 200) throw new ActError('IDEMPOTENCY_KEY_MISSING');
    const { input, warnings } = stripServerFields(req);
    const via_agent = session.via_agent ?? null;
    const request_sha256 = sha256({ command: cmd.id, input, dry_run_token: req.dry_run_token ?? null, rationale: req.rationale ?? null, via_agent });

    return db.transaction(async (tx) => {
      // Serializable, so two submits that read the same balance cannot both commit; one gets 40001 and is retried.
      await tx.exec('set transaction isolation level serializable');
      // One submit per (person, command, key) at a time: a retry racing the original waits here, then replays.
      await tx.query(`select pg_advisory_xact_lock(hashtextextended($1, 0))`, [`${session.person_id}|${cmd.id}|${key}`]);
      const prior = await tx.query(`select request_sha256, response from act_idempotency where person_id = $1 and command = $2 and idempotency_key = $3`,
        [session.person_id, cmd.id, key]);
      if (prior.rows.length) {
        if (prior.rows[0].request_sha256 !== request_sha256) throw new ActError('IDEMPOTENCY_CONFLICT');
        return { ...prior.rows[0].response, replayed: true };
      }
      if (!req.dry_run_token) throw new ActError('TOKEN_MISSING');
      const tk = (await tx.query(`select *, expires_at < now() as expired from act_dry_run_token where token_sha256 = $1 for update`,
        [sha256(String(req.dry_run_token))])).rows[0];
      if (!tk || tk.person_id !== session.person_id || (tk.via_agent ?? null) !== via_agent || tk.command !== cmd.id) throw new ActError('TOKEN_INVALID');
      if (tk.used_at) throw new ActError(tk.used_with_key === key ? 'RETRY' : 'TOKEN_USED');
      if (tk.expired) throw new ActError('TOKEN_EXPIRED');
      if (tk.input_sha256 !== sha256(input)) throw new ActError('TOKEN_INPUT_MISMATCH');
      const { plan, routing, diff, diff_sha256 } = await prepare(tx, session, cmd, pol, input, { record: true });
      if (diff_sha256 !== tk.diff_sha256) throw new ActError('STALE_DIFF');

      const now = (await tx.query('select now() as now')).rows[0].now;     // the server's clock: every recorded time below
      // AI-011: the traced agent run this submit came from (session.agent_run_id, set by the tool layer from the
      // model gateway, never from the request). It must be this person's and this agent's open run.
      let agent_run_id = null;
      if (session.agent_run_id) {
        const own = (await tx.query(`select 1 from agent_run where id = $1 and person_id = $2 and agent = $3 and completed_at is null`,
          [session.agent_run_id, session.person_id, via_agent])).rows.length;
        if (!own || !via_agent) throw new ActError('TOKEN_INVALID', 'The agent run is not this session\'s open run');
        agent_run_id = session.agent_run_id;
      }
      const def = (await tx.query(`select max(version) as v from bp_definition where bp_type = $1 and active`, [cmd.bp_type])).rows[0];
      if (!def?.v) throw new Error(`${cmd.id}: no active bp_definition for ${cmd.bp_type}`);
      const { outcome, rule, approver } = routing;
      // HR-030: a command whose process the core applies on approval (hr/hire) adds the core's own request and route
      // to the instance input (plan.bp_input) and names the core's approval step (plan.approval_step_key).
      if (plan.bp_input && ['command', 'input', 'planned_changes', 'approver'].some((k) => k in plan.bp_input))
        throw new Error(`${cmd.id}: plan.bp_input may not set command, input, planned_changes or approver`);
      // AI-034: what the rule's yes means for this command. Most commands are approved by it; a command whose rule only
      // records a submission (psa/enter_time, approved later by the PSA time rule or a person) says so instead.
      const rc = ruleCompletion(cmd, plan);
      const completed_by = outcome === 'completed' ? {
        kind: 'rule', rule_id: rule.id, rule_version: rule.version,
        statement: `${rc.verb} by rule ${rule.id}, not by a person. Rule ${rule.id} version ${rule.version}: ${rule.threshold}.${rc.after ? ' ' + rc.after : ''}`,
        ask_for_human: { tool: 'act_request_human', arguments: { event_id: null }, label: 'Ask a person to look at this' },
      } : null;
      const bpStatus = { completed: 'completed', draft_saved: 'draft', awaiting_approval: 'in_progress' }[outcome];
      const bp = (await tx.query(
        `insert into bp_instance (bp_type, bp_version, subject_type, subject_id, initiator_person_id, via_agent, input, status, effective_date, created_at)
         values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) returning id`,
        [cmd.bp_type, def.v, plan.subject_type, plan.subject_id ?? null, session.person_id, via_agent,
         JSON.stringify(canonical({ ...(plan.bp_input || {}), command: cmd.id, input, planned_changes: outcome === 'completed' ? undefined : diff, approver })),
         bpStatus, plan.effective_date ?? null, now])).rows[0].id;
      const event_type = `${cmd.event_prefix}.${{ completed: 'completed', draft_saved: 'drafted', awaiting_approval: 'submitted' }[outcome]}`;
      const ev = (await tx.query(
        `insert into event_log (event_type, subject_type, subject_id, effective_date, recorded_at, payload, actor_person_id, via_agent, rationale, bp_instance_id, rule_id, rule_version, agent_run_id)
         values ($1, $2, $3, coalesce($4::date, current_date), $5, $6, $7, $8, $9, $10, $11, $12, $13) returning id`,
        [event_type, plan.subject_type, plan.subject_id ?? null, plan.effective_date ?? null, now,
         JSON.stringify(canonical({ command: cmd.id, summary: plan.summary, tier: pol.tier, rule, approver, completed_by: completed_by && { kind: 'rule', rule_id: rule.id, rule_version: rule.version } })),
         session.person_id, via_agent, req.rationale ? String(req.rationale).slice(0, 2000) : null, bp,
         // A rule's completion names the rule in columns too, so the core can require it (AI-028).
         completed_by ? rule.id : null, completed_by ? rule.version : null, agent_run_id])).rows[0].id;
      const event_id = Number(ev);
      if (completed_by) completed_by.ask_for_human.arguments.event_id = event_id;

      // The step record. A rule's "yes" is a system step with the rule named; anything else is a task for a named person.
      let task_id = null;
      const task = (k, type, status, role, person, comment, extra = {}) => tx.query(
        `insert into bp_task (bp_instance_id, step_key, step_type, assignee_role, assignee_person_id, status, decision, comment, via_agent, decided_at, created_at, rule_id, rule_version)
         values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13) returning id`,
        [bp, k, type, role, person, status, extra.decision ?? null, comment, via_agent, extra.decided_at ?? null, now,
         extra.rule_id ?? null, extra.rule_version ?? null]).then((r) => r.rows[0].id);
      if (outcome === 'completed') {
        await task('rule', 'system', rc.task_status, null, null, `${rc.verb} by rule ${rule.id} v${rule.version}: ${rule.threshold}${rc.after ? '. ' + rc.after : ''}`,
          { decision: `${rc.verb.toLowerCase()} by rule ${rule.id} v${rule.version}`, decided_at: now, rule_id: rule.id, rule_version: rule.version });
        // Sampled for human review at the rule's rate, deterministically by event id.
        const rate = pol.rule.review_sample_rate;
        if (rate > 0 && parseInt(sha256(`${rule.id}:${event_id}`).slice(0, 8), 16) / 0xffffffff < rate)
          await task('sample_review', 'review', 'open', approver.role, approver.person_id, `Sampled for review of rule ${rule.id} (rate ${rate}).`);
        await tx.query(`insert into outbox (topic, event_id, subject_id, payload, created_at) values ('notify', $1, $2, $3, $4)`,
          [ev, plan.subject_id ?? null, JSON.stringify({ to_person_id: approver.person_id, role: approver.role,
            text: `${plan.summary}. ${rc.verb} by rule ${rule.id}, not by a person.${rc.after ? ' ' + rc.after : ''}` }), now]);
      } else {
        const s = routing.next_step;
        task_id = await task(outcome === 'draft_saved' ? 'review_and_submit' : (plan.approval_step_key || 'approve'), s.type, 'open', s.role, s.assignee_person_id, s.text);
      }

      // Domain writes happen only when the step completes now. Otherwise they wait in bp_instance.input.planned_changes.
      if (outcome === 'completed') {
        const refs = {};
        for (const c of plan.changes) {
          const cols = await columns(tx, c.table);
          const row = {};
          for (const [k, v] of Object.entries(c.row)) {
            if (k === 'recorded_during' || k === 'recorded_at') continue;
            if (!cols.has(k)) throw new ActError('WRITE_NOT_DECLARED', `${cmd.id}: ${c.table} has no column ${k}`);
            row[k] = v && typeof v === 'object' && '$ref' in v ? refs[v.$ref] : v;
          }
          if (cols.has('event_id') && row.event_id === undefined) row.event_id = ev;
          if (cols.has('bp_instance_id') && row.bp_instance_id === undefined) row.bp_instance_id = bp;
          const names = Object.keys(row), vals = names.map((k) => (row[k] && typeof row[k] === 'object' && !(row[k] instanceof Date) ? JSON.stringify(row[k]) : row[k]));
          const ph = names.map((_, i) => `$${i + 1}`);
          if (cols.has('recorded_during')) { names.push('recorded_during'); ph.push(`tstzrange($${vals.length + 1}::timestamptz, null)`); vals.push(now); }
          if (cols.has('recorded_at')) { names.push('recorded_at'); ph.push(`$${vals.length + 1}`); vals.push(now); }
          let id;
          try { id = (await tx.query(`insert into ${c.table} (${names.map((n) => `"${n}"`).join(', ')}) values (${ph.join(', ')})${cols.has('id') ? ' returning id' : ''}`, vals)).rows[0]?.id; }
          catch (e) {
            if (/^(22|23)/.test(e?.code || '')) throw new ActError('INPUT_INVALID', `${c.table}: ${e.message}`);   // the transaction rolls back
            throw e;
          }
          if (c.as) refs[c.as] = id;
        }
      }
      await tx.query(`insert into outbox (topic, event_id, subject_id, payload, created_at) values ($1, $2, $3, $4, $5)`,
        [event_type, ev, plan.subject_id ?? null, JSON.stringify({ bp_instance_id: bp, command: cmd.id }), now]);

      const response = {
        contract: CONTRACT, mode: 'submit', command: cmd.id, tier: pol.tier,
        status: outcome, requires_approval: routing.requires_approval,
        event_id, bp_instance_id: bp, task_id,
        actor: { requesting_person_id: session.person_id, via_agent, recorded_at: now.toISOString() },
        completed_by, next_step: routing.next_step && { ...routing.next_step, task_id },
        summary: plan.summary, applied: outcome === 'completed', warnings: [...warnings, ...(plan.warnings || [])], replayed: false,
      };
      await tx.query(`update act_dry_run_token set used_at = $2, used_with_key = $3 where token_sha256 = $1`, [tk.token_sha256, now, key]);
      await tx.query(`insert into act_idempotency (person_id, command, idempotency_key, request_sha256, event_id, response) values ($1, $2, $3, $4, $5, $6)`,
        [session.person_id, cmd.id, key, request_sha256, ev, JSON.stringify(response)]);
      return response;
    });
  }

  async function submit(session, req) {
    try {
      // A retry racing the original under the same key, or a serialization failure: run it once more. The second run
      // sees the committed original and replays it, or re-plans against the committed data (and may say STALE_DIFF).
      const again = (e) => e?.code === 'RETRY' || e?.code === '40001' || (e?.code === '23505' && /act_idempotency/.test(e.constraint || e.message));
      for (let attempt = 0; ; attempt++) {
        try { return await submitOnce(session, req); }
        catch (e) {
          if (attempt < 2 && again(e)) continue;
          if (e?.code === 'RETRY') throw new ActError('TOKEN_USED');
          throw e;
        }
      }
    } catch (e) {
      // SEC-042 (L5): a kill switch flipped between the gate and the rule's task insert is refused by the database
      // trigger. Had it been on at the gate, an agent switch would have refused and a rule switch would have routed
      // the request to a person; either way nothing was written, so it is answered and audited as AUTONOMY_OFF.
      if (e?.code === '42501' && /^bp_task: rule completions are stopped by kill switch .+$/.test(e.message || '')) e = new ActError('AUTONOMY_OFF', e.message);
      if (e instanceof ActError) return errorResponse(await audited(session, req, e));
      throw e;
    }
  }

  async function requestHuman(session, { event_id, reason } = {}) {
    try {
      if (!session?.person_id) throw new ActError('NOT_SIGNED_IN');
      if (!Number.isSafeInteger(Number(event_id)) || String(event_id).trim() === '') throw new ActError('EVENT_NOT_FOUND');
      return await db.transaction(async (tx) => {
        const ev = (await tx.query(`select * from event_log where id = $1`, [event_id])).rows[0];
        if (!ev) throw new ActError('EVENT_NOT_FOUND');
        if (ev.actor_person_id !== session.person_id) throw new ActError('NOT_REQUESTER');
        if (ev.payload?.completed_by?.kind !== 'rule') throw new ActError('NOT_RULE_DECISION');
        const open = (await tx.query(`select id, assignee_person_id, assignee_role from bp_task where bp_instance_id = $1 and step_key = 'human_review' and status = 'open'`,
          [ev.bp_instance_id])).rows[0];
        const approver = ev.payload.approver;
        if (open) return { contract: CONTRACT, mode: 'request_human', status: 'awaiting_review', task_id: open.id,
          assignee_person_id: open.assignee_person_id, role: open.assignee_role, replayed: true };
        const now = (await tx.query('select now() as now')).rows[0].now;
        const text = `Review of rule ${ev.payload.rule.id}'s approval, asked for by the person${reason ? `: ${String(reason).slice(0, 500)}` : '.'}`;
        const task_id = (await tx.query(
          `insert into bp_task (bp_instance_id, step_key, step_type, assignee_role, assignee_person_id, status, comment, via_agent, created_at)
           values ($1, 'human_review', 'review', $2, $3, 'open', $4, $5, $6) returning id`,
          [ev.bp_instance_id, approver.role, approver.person_id, text, session.via_agent ?? null, now])).rows[0].id;
        const rid = (await tx.query(
          `insert into event_log (event_type, subject_type, subject_id, effective_date, recorded_at, payload, actor_person_id, via_agent, bp_instance_id, parent_event_id)
           values ('rule_decision.review_requested', $1, $2, current_date, $3, $4, $5, $6, $7, $8) returning id`,
          [ev.subject_type, ev.subject_id, now, JSON.stringify({ rule_id: ev.payload.rule.id, task_id }), session.person_id,
           session.via_agent ?? null, ev.bp_instance_id, ev.id])).rows[0].id;
        await tx.query(`insert into outbox (topic, event_id, subject_id, payload, created_at) values ('task.assigned', $1, $2, $3, $4)`,
          [rid, ev.subject_id, JSON.stringify({ task_id, to_person_id: approver.person_id }), now]);
        return { contract: CONTRACT, mode: 'request_human', status: 'awaiting_review', task_id, event_id: Number(rid),
          assignee_person_id: approver.person_id, role: approver.role, replayed: false };
      });
    } catch (e) {
      if (e instanceof ActError) return errorResponse(e);
      throw e;
    }
  }

  return { dryRun, submit, requestHuman, commands: byId, policy };
}
