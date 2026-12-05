// AI-002: the reference commands pass the conformance kit, and the kit fails commands and servers that break the contract.
//   npm ci --prefix mcp/act && node --test mcp/act/test/act.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { openReferenceDb, uid } from '../db.mjs';
import { loadPolicy, parseCsv } from '../policy.mjs';
import { createActServer, ERROR_CODES } from '../engine.mjs';
import { runConformance, snapshot, changedTables } from '../kit.mjs';
import { REFERENCE_COMMANDS } from '../commands/index.mjs';
import timeOff, { workingDays } from '../commands/hr_request_time_off.mjs';
import hire from '../commands/hr_hire.mjs';
import enterTime from '../commands/psa_enter_time.mjs';

const failed = (report, id) => report.checks.find((c) => c.id === id && !c.pass);
// Wrap the reference server to break one part of the contract.
const wrap = (command, patch) => async (db, o) => {
  const s = createActServer({ db, policy: loadPolicy(), commands: [command], env: o.env });
  return { ...s, ...patch(s, db) };
};

for (const command of REFERENCE_COMMANDS) {
  test(`${command.id} passes the conformance kit`, async () => {
    const r = await runConformance(command);
    const bad = r.checks.filter((c) => !c.pass).map((c) => `${c.id}: ${c.detail.join('; ')}`);
    assert.deepEqual(bad, [], bad.join('\n'));
    assert.equal(r.tier, loadPolicy().lookup(command.id).tier);
  });
}

test('every reference command is listed in the SEC-002 policy and none declares its own tier', () => {
  const policy = loadPolicy();
  const tiers = Object.fromEntries(REFERENCE_COMMANDS.map((c) => [c.id, policy.lookup(c.id)?.tier]));
  assert.deepEqual(tiers, { 'hr/hire': 'human_only', 'psa/enter_time': 'rule_completed',
    'finance/accounting_journal_event': 'human_only', 'hr/request_time_off': 'rule_completed' });
  for (const c of REFERENCE_COMMANDS) assert.ok(!('tier' in c) && !('rule_id' in c), `${c.id} declares a tier`);
});

// ---------- the kit must fail broken commands ----------
test('kit fails a server that lets a rule complete an outcome against the person', async () => {
  // The reference engine routes an adverse change to a person whatever the rule says (next test), so simulate an
  // implementation without that guard: it writes a refusal when the request is outside the rule.
  const r = await runConformance(timeOff, { only: ['K09'], makeServer: wrap(timeOff, (s, db) => ({
    async submit(session, req) {
      const out = await s.submit(session, req);
      if (out.status === 'awaiting_approval') await db.query(`insert into time_off_request (employment_id, plan_code, days, quantity, status)
        select id, 'PTO', daterange('2026-04-06', '2026-04-15', '[]'), 8, 'denied' from employment where person_id = $1`, [session.person_id]);
      return out;
    } })) });
  const f = failed(r, 'K09');
  assert.ok(f && f.detail.some((d) => /denied/.test(d)), f?.detail.join('; '));
});

test('the engine never lets a rule complete a change against the person', async () => {
  const db = await openReferenceDb();
  try {
    const refusing = { ...timeOff, async plan(tx, i, a) { const p = await timeOff.plan(tx, i, a); p.changes[0].row.status = 'denied'; return p; },
      async rule() { return { pass: true, reasons: [] }; } };
    const s = createActServer({ db, policy: loadPolicy(), commands: [refusing], env: {} });
    const d = await s.dryRun({ person_id: await uid(db, 'person', 42), via_agent: 'a' }, { command: timeOff.id, input: timeOff.conformance.valid });
    assert.equal(d.routing.outcome, 'awaiting_approval');
    assert.match(d.routing.rule.reasons[0], /against the person/);
  } finally { await db.close(); }
});

test('kit fails a server whose submit omits requires_approval or the rule statement', async () => {
  const r = await runConformance(timeOff, { only: ['K07'], makeServer: wrap(timeOff, (s) => ({
    async submit(session, req) {
      const out = await s.submit(session, req);
      delete out.requires_approval;
      if (out.completed_by) out.completed_by = { kind: 'rule', rule_id: out.completed_by.rule_id };
      return out;
    } })) });
  const f = failed(r, 'K07');
  assert.ok(f && f.detail.some((d) => /requires_approval/.test(d)) && f.detail.some((d) => /not by a person/.test(d)), f?.detail.join('; '));
});

test('kit fails a server that takes via_agent from the caller', async () => {
  const r = await runConformance(enterTime, { only: ['K08'], makeServer: wrap(enterTime, (s) => ({
    dryRun: (session, req) => s.dryRun({ ...session, via_agent: req.via_agent ?? session.via_agent }, req),
    submit: (session, req) => s.submit({ ...session, via_agent: req.via_agent ?? session.via_agent }, req),
  })) });
  const f = failed(r, 'K08');
  assert.ok(f && f.detail.some((d) => /via_agent/.test(d)), f?.detail.join('; '));
});

test('kit fails a server that ignores the idempotency key', async () => {
  const r = await runConformance(timeOff, { only: ['K06'], makeServer: wrap(timeOff, (s, db) => ({
    async submit(session, req) {
      // Re-runs the dry-run on every call and submits under a fresh key: a retry becomes a second request.
      const d = await s.dryRun(session, req);
      return s.submit(session, { ...req, dry_run_token: d.dry_run_token ?? req.dry_run_token, idempotency_key: `k-${Math.random()}` });
    } })) });
  assert.ok(failed(r, 'K06'), 'K06 should fail');
});

test('kit fails a dry-run that writes, and a submit that skips the stale check', async () => {
  const r = await runConformance(hire, { only: ['K03', 'K05'], makeServer: wrap(hire, (s, db) => ({
    async dryRun(session, req) {
      await db.query(`insert into outbox (topic, payload) values ('preview', '{}')`);
      return s.dryRun(session, req);
    },
    async submit(session, req) {
      const d = await s.dryRun(session, req);                    // fresh token, so the preview the person saw is never compared
      return s.submit(session, { ...req, dry_run_token: d.dry_run_token ?? req.dry_run_token });
    } })) });
  assert.ok(failed(r, 'K03'), 'K03 should fail');
  assert.ok(failed(r, 'K05'), 'K05 should fail');
});

test('kit fails a command that declares a tier other than the policy, or is not in the policy', async () => {
  const r1 = await runConformance({ ...hire, tier: 'rule_completed' }, { only: ['K01'] });
  assert.ok(failed(r1, 'K01'));
  const r2 = await runConformance({ ...hire, id: 'hr/not_in_policy' }, { only: ['K01', 'K02'] });
  assert.ok(failed(r2, 'K01') && failed(r2, 'K02'));
});

// ---------- engine details ----------
test('tokens expire, rules have a kill switch, requestHuman is for the requester only, undeclared writes are refused', async () => {
  const db = await openReferenceDb();
  try {
    const p42 = await uid(db, 'person', 42), p43 = await uid(db, 'person', 43);
    const me = { person_id: p42, via_agent: 'test-agent' };
    const s = createActServer({ db, policy: loadPolicy(), commands: REFERENCE_COMMANDS, env: {} });
    const input = timeOff.conformance.valid;

    const d = await s.dryRun(me, { command: timeOff.id, input });
    await db.query(`update act_dry_run_token set expires_at = now() - interval '1 second'`);
    assert.equal((await s.submit(me, { command: timeOff.id, input, dry_run_token: d.dry_run_token, idempotency_key: 'expired-key-1' })).error.code, 'TOKEN_EXPIRED');

    const d2 = await s.dryRun(me, { command: timeOff.id, input });
    const ok = await s.submit(me, { command: timeOff.id, input, dry_run_token: d2.dry_run_token, idempotency_key: 'good-key-0001' });
    assert.equal(ok.status, 'completed');
    assert.equal((await s.requestHuman({ person_id: p43, via_agent: null }, { event_id: ok.event_id })).error.code, 'NOT_REQUESTER');
    const h1 = await s.requestHuman(me, { event_id: ok.event_id, reason: 'I want my manager to see this' });
    const h2 = await s.requestHuman(me, { event_id: ok.event_id });
    assert.equal(h1.task_id, h2.task_id);
    assert.equal(h2.replayed, true);
    assert.equal(h1.assignee_person_id, await uid(db, 'person', 18));     // the manager of team SUP-018

    const off = createActServer({ db, policy: loadPolicy(), commands: REFERENCE_COMMANDS, env: { 'AUTONOMY_OFF_R-TOFF-001': 'on' } });
    const d3 = await off.dryRun(me, { command: timeOff.id, input: timeOff.conformance.variant });
    assert.equal(d3.routing.outcome, 'awaiting_approval');
    assert.match(d3.routing.rule.reasons[0], /switched off/);

    const sneaky = { ...timeOff, id: 'hr/request_time_off', async plan(tx, i, a) { const p = await timeOff.plan(tx, i, a); p.changes.push({ op: 'insert', table: 'event_log', row: {} }); return p; } };
    const s2 = createActServer({ db, policy: loadPolicy(), commands: [sneaky], env: {} });
    assert.equal((await s2.dryRun(me, { command: sneaky.id, input })).error.code, 'WRITE_NOT_DECLARED');

    assert.equal((await s.dryRun(me, { command: 'hr/nope', input: {} })).error.code, 'UNKNOWN_COMMAND');
    // HR-011: bank details are the person's own, on the self-service page; the refusal says where.
    for (const command of ['hr/change_bank_details', 'hr/maintain_payment_elections', 'finance/payment_election_enrollment_event']) {
      const r = await s.dryRun(me, { command, input: {} });
      assert.equal(r.error.code, 'SELF_SERVICE_ONLY');
      assert.match(r.error.message, /\/me\/bank/);
    }
    assert.equal((await s.dryRun({}, { command: timeOff.id, input })).error.code, 'NOT_SIGNED_IN');
    assert.equal((await s.dryRun(me, { command: timeOff.id, input: { ...input, surprise: 1 } })).error.code, 'INPUT_INVALID');
    assert.equal((await s.dryRun(me, { command: enterTime.id, input: { ...enterTime.conformance.valid, work_date: '2026-02-31' } })).error.code, 'INPUT_INVALID');
    assert.equal((await s.requestHuman(me, { event_id: 'abc' })).error.code, 'EVENT_NOT_FOUND');
    assert.equal((await s.dryRun(me, { command: timeOff.id, input: { ...input, employment_id: await uid(db, 'employment', 43) } })).error.code, 'NOT_AUTHORIZED');
    // The same key with a different rationale, or from another agent, is a different request.
    const d4 = await s.dryRun(me, { command: timeOff.id, input: timeOff.conformance.variant });
    const first = await s.submit(me, { command: timeOff.id, input: timeOff.conformance.variant, dry_run_token: d4.dry_run_token, idempotency_key: 'rationale-key', rationale: 'one' });
    assert.ok(!first.error);
    assert.equal((await s.submit(me, { command: timeOff.id, input: timeOff.conformance.variant, dry_run_token: d4.dry_run_token, idempotency_key: 'rationale-key', rationale: 'two' })).error.code, 'IDEMPOTENCY_CONFLICT');
    for (const code of ['TOKEN_MISSING', 'STALE_DIFF', 'IDEMPOTENCY_CONFLICT', 'TOKEN_USED']) assert.ok(ERROR_CODES[code]);
  } finally { await db.close(); }
});

test('a rule-completed submit applies the change, records the rule as a system step and tells the manager', async () => {
  const db = await openReferenceDb();
  try {
    const me = { person_id: await uid(db, 'person', 42), via_agent: 'test-agent' };
    const s = createActServer({ db, policy: loadPolicy(), commands: REFERENCE_COMMANDS, env: {} });
    const before = await snapshot(db);
    const d = await s.dryRun(me, { command: timeOff.id, input: timeOff.conformance.valid });
    const r = await s.submit(me, { command: timeOff.id, input: timeOff.conformance.valid, dry_run_token: d.dry_run_token, idempotency_key: 'apply-key-001' });
    const after = await snapshot(db);
    assert.deepEqual(changedTables(before, after).sort(), ['public.act_dry_run_token', 'public.act_idempotency', 'public.audit_chain', 'public.audit_salt', 'public.autonomy_agent_counter',
      'public.autonomy_agent_usage', 'public.bp_instance', 'public.bp_task', 'public.event_log', 'public.outbox', 'public.time_off_ledger', 'public.time_off_request']);
    const req = (await db.query(`select status, bp_instance_id from time_off_request where bp_instance_id = $1`, [r.bp_instance_id])).rows[0];
    assert.equal(req.status, 'approved');
    const led = (await db.query(`select quantity::float as q, event_id from time_off_ledger where entry_type = 'taken'`)).rows[0];
    assert.equal(led.q, -3);
    assert.equal(Number(led.event_id), r.event_id);
    const task = (await db.query(`select step_type, status, decision, decided_by from bp_task where bp_instance_id = $1 and step_key = 'rule'`, [r.bp_instance_id])).rows[0];
    assert.deepEqual({ ...task }, { step_type: 'system', status: 'approved', decision: 'approved by rule R-TOFF-001 v1', decided_by: null });
    const note = (await db.query(`select payload from outbox where topic = 'notify' and event_id = $1`, [r.event_id])).rows[0];
    assert.equal(note.payload.to_person_id, await uid(db, 'person', 18));
    assert.match(note.payload.text, /Approved by rule R-TOFF-001, not by a person/);
  } finally { await db.close(); }
});

test('AI-034: a rule-completed time entry is recorded as submitted, never as approved', async () => {
  const db = await openReferenceDb();
  try {
    const me = { person_id: await uid(db, 'person', 42), via_agent: 'test-agent' };
    const s = createActServer({ db, policy: loadPolicy(), commands: REFERENCE_COMMANDS, env: {} });
    const d = await s.dryRun(me, { command: enterTime.id, input: enterTime.conformance.valid });
    assert.equal(d.routing.outcome, 'completed');
    const r = await s.submit(me, { command: enterTime.id, input: enterTime.conformance.valid, dry_run_token: d.dry_run_token, idempotency_key: 'ai034-key-001' });
    assert.ok(!r.error, JSON.stringify(r.error));
    // The action taken: one time entry written as submitted, nothing approved.
    const rows = (await db.query(`select status from time_entry where project_id = (select id from project where code = $1)
      and work_date = $2 and hours = $3`, [enterTime.conformance.valid.project_code, enterTime.conformance.valid.work_date, enterTime.conformance.valid.hours])).rows;
    assert.deepEqual(rows.map((x) => x.status), ['submitted']);
    // Every record of the rule's yes says the same thing, and none of them claims approval.
    const task = (await db.query(`select step_type, status, decision, comment, decided_by from bp_task where bp_instance_id = $1 and step_key = 'rule'`, [r.bp_instance_id])).rows[0];
    assert.equal(task.status, 'done');
    assert.equal(task.decision, 'recorded as submitted by rule R-TIME-001 v1');
    assert.equal(task.decided_by, null);
    const note = (await db.query(`select payload from outbox where topic = 'notify' and event_id = $1`, [r.event_id])).rows[0];
    assert.match(r.completed_by.statement, /^Recorded as submitted by rule R-TIME-001, not by a person\./);
    for (const text of [task.decision, task.comment, r.completed_by.statement, note.payload.text]) {
      assert.doesNotMatch(text, /\bapproved by\b/i, text);
      assert.match(text, /submitted/i, text);
    }
    assert.match(task.comment, /Approval is a separate step/);
    assert.match(note.payload.text, /Approval is a separate step/);
  } finally { await db.close(); }
});

test('AI-034: a command can only word a rule completion as approved or done', async () => {
  const { ruleCompletion } = await import('../engine.mjs');
  assert.deepEqual(ruleCompletion({ id: 'x' }), { verb: 'Approved', task_status: 'approved', after: '' });
  assert.throws(() => ruleCompletion({ id: 'x', rule_completion: { verb: 'Recorded', task_status: 'denied' } }), /approved or done/);
  assert.throws(() => ruleCompletion({ id: 'x', rule_completion: { verb: '' } }), /needs a verb/);
});

test('nobody approves their own request, and pending time off counts against the balance and dates', async () => {
  const db = await openReferenceDb();
  try {
    const s = createActServer({ db, policy: loadPolicy(), commands: REFERENCE_COMMANDS, env: {} });
    // Person 18 is the project manager of PRJ-001 and is not assigned to it, so the rule routes their time: not to themselves.
    const pm = { person_id: await uid(db, 'person', 18), via_agent: null };
    const d = await s.dryRun(pm, { command: enterTime.id, input: enterTime.conformance.valid });
    assert.equal(d.routing.outcome, 'awaiting_approval');
    assert.notEqual(d.routing.approver.person_id, pm.person_id);
    assert.match(d.routing.approver.role, /manager/);
    // A long request waits for the manager; a short one inside it must not be approved by the rule.
    const me = { person_id: await uid(db, 'person', 42), via_agent: 'a' };
    const long = timeOff.conformance.out_of_policy;
    const dl = await s.dryRun(me, { command: timeOff.id, input: long });
    assert.equal((await s.submit(me, { command: timeOff.id, input: long, dry_run_token: dl.dry_run_token, idempotency_key: 'long-request' })).status, 'awaiting_approval');
    const inside = { plan_code: 'PTO', start_date: '2026-04-08', end_date: '2026-04-09' };
    const di = await s.dryRun(me, { command: timeOff.id, input: inside });
    assert.equal(di.routing.outcome, 'awaiting_approval');
    assert.ok(di.routing.rule.reasons.some((r) => /overlaps/.test(r)));
    assert.equal((await s.dryRun(me, { command: timeOff.id, input: timeOff.conformance.valid })).diff.length, 2);
  } finally { await db.close(); }
});

test('helpers', () => {
  assert.equal(workingDays('2026-03-02', '2026-03-04'), 3);
  assert.equal(workingDays('2026-04-06', '2026-04-15'), 8);
  assert.equal(workingDays('2026-03-07', '2026-03-08'), 0);
  assert.deepEqual(parseCsv('a,b\n"x, y","say ""hi"""\n'), [{ a: 'x, y', b: 'say "hi"' }]);
});
