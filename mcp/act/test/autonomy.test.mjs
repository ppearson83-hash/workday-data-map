// SEC-006: the autonomy policy enforced by the database (core migration 0024) and by the act engine.
import test from 'node:test';
import assert from 'node:assert/strict';
import { openReferenceDb, uid } from '../db.mjs';
import { loadPolicy } from '../policy.mjs';
import { createActServer } from '../engine.mjs';
import { snapshot, changedTables } from '../kit.mjs';
import { REFERENCE_COMMANDS } from '../commands/index.mjs';
import timeOff from '../commands/hr_request_time_off.mjs';
import hire from '../commands/hr_hire.mjs';
import journal from '../commands/finance_journal.mjs';

const AGENT = 'sec006-agent';

// Signed-in sessions as core_app with verified claims, as a deployment runs them (SEC-028).
async function setup() {
  const db = await openReferenceDb();
  await db.exec(`update person set auth_user_id = gen_random_uuid() where auth_user_id is null`);
  const person = async (n) => uid(db, 'person', n);
  const admin = await person(18);
  // Give person 18 the security_admin role on the position they hold today.
  await db.query(`insert into role_assignment (position_id, role_code, scope, valid_during)
    select a.position_id, 'security_admin', 'all', daterange(current_date - 1, null)
    from employment e join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
    where e.person_id = $1 limit 1`, [admin]);
  /** Run sql in one transaction as core_app, signed in as person (through agent when given). Returns rows or throws. */
  const as = async (pid, sql, params = [], agent = null) => db.transaction(async (tx) => {
    const sub = (await tx.query(`select auth_user_id from person where id = $1`, [pid])).rows[0].auth_user_id;
    await tx.query(`select set_config('request.jwt.claims', $1, true)`, [JSON.stringify({ sub, ...(agent ? { via_agent: agent } : {}) })]);
    await tx.exec('set local role core_app');
    return (await tx.query(sql, params)).rows;
  });
  const server = () => createActServer({ db, policy: loadPolicy(), commands: REFERENCE_COMMANDS, env: {} });
  return { db, person, admin, as, server };
}

const go = async (s, who, cmd, input, key) => {
  const d = await s.dryRun(who, { command: cmd.id, input });
  if (d.error) return d;
  return s.submit(who, { command: cmd.id, input, dry_run_token: d.dry_run_token, idempotency_key: key });
};

test('the database holds the policy files: every command, rule and ceiling', async () => {
  const { db } = await setup();
  try {
    const policy = loadPolicy();
    for (const id of ['hr/hire', 'hr/request_time_off', 'psa/enter_time', 'finance/accounting_journal_event']) {
      const row = (await db.query(`select tier, rule_id, max_rows from autonomy_command where command_id = $1`, [id])).rows[0];
      assert.ok(row, id);
      assert.equal(row.tier, policy.lookup(id).tier, id);
      assert.ok(row.max_rows > 0, `${id} declares no row ceiling (security/autonomy/ceilings.csv)`);
    }
    const r = (await db.query(`select version from autonomy_rule where rule_id = 'R-TOFF-001'`)).rows[0];
    assert.equal(r.version, policy.lookup('hr/request_time_off').rule.version);
  } finally { await db.close(); }
});

test('an agent session cannot approve a human_only step, directly or through the decision function, and the API records each refusal', async () => {
  const { db, person, as, server } = await setup();
  try {
    const s = server();
    const hirer = { person_id: await person(3) };   // HR partner for SUP-018 (fixtures): may start the hire
    const r = await go(s, hirer, hire, hire.conformance.valid, 'sec006-hire-0001');
    assert.equal(r.status, 'awaiting_approval', JSON.stringify(r));
    const task = (await db.query(`select id, assignee_person_id from bp_task where id = $1`, [r.task_id])).rows[0];
    // The approver's own agent, through the one decision function: refused.
    await assert.rejects(as(task.assignee_person_id, `select core_decide_task($1, 'approved', 'agent tries')`, [task.id], AGENT),
      /agent session cannot decide/);
    // A second agent for the requester themselves: refused too (and nobody approves their own request).
    await assert.rejects(as(hirer.person_id, `select core_decide_task($1, 'approved', null)`, [task.id], 'second-agent'), /agent session cannot decide|not.*assigned|own request/);
    // A direct update: core_app has no UPDATE on bp_task.
    await assert.rejects(as(task.assignee_person_id, `update bp_task set status = 'approved' where id = $1`, [task.id], AGENT), /permission denied/);
    assert.equal((await db.query(`select status from bp_task where id = $1`, [task.id])).rows[0].status, 'open');

    // Through the API an agent never submits a human_only step; a refusal by the gate is written to the audit log.
    await db.query(`insert into autonomy_switch (scope, key, off, reason) values ('agent', $1, true, 'test: agent revoked')`, [AGENT]);
    const before = (await db.query(`select count(*)::int as n from event_log where event_type = 'autonomy.refused'`)).rows[0].n;
    const refused = await go(s, { person_id: hirer.person_id, via_agent: AGENT }, hire, hire.conformance.valid, 'sec006-hire-0002');
    assert.equal(refused.error?.code, 'AUTONOMY_OFF', JSON.stringify(refused));
    const ev = (await db.query(`select payload, via_agent from event_log where event_type = 'autonomy.refused' order by id desc limit 1`)).rows[0];
    assert.equal((await db.query(`select count(*)::int as n from event_log where event_type = 'autonomy.refused'`)).rows[0].n, before + 1);
    assert.equal(ev.via_agent, AGENT);
    assert.equal(ev.payload.code, 'AUTONOMY_OFF');
  } finally { await db.close(); }
});

test('a rule completion names the rule, version and threshold; the kill switch stops it at once and is audited', async () => {
  const { db, person, admin, as, server } = await setup();
  try {
    const s = server();
    const me = { person_id: await person(42), via_agent: AGENT };
    const ok = await go(s, me, timeOff, timeOff.conformance.valid, 'sec006-toff-0001');
    assert.equal(ok.status, 'completed', JSON.stringify(ok));
    assert.match(ok.completed_by.statement, /Approved by rule R-TOFF-001, not by a person\. Rule R-TOFF-001 version 1: /);
    assert.deepEqual(ok.completed_by.ask_for_human.tool, 'act_request_human');

    // Only a security_admin, never an agent, flips the switch; the change is an event.
    await assert.rejects(as(me.person_id, `select core_set_autonomy_switch('rule', 'R-TOFF-001', true, 'not mine to flip')`), /security_admin/);
    await assert.rejects(as(admin, `select core_set_autonomy_switch('rule', 'R-TOFF-001', true, 'agent flips')`, [], AGENT), /agent session cannot change/);
    await as(admin, `select core_set_autonomy_switch('rule', 'R-TOFF-001', true, 'paused while the balance feed is checked')`);
    const audit = (await db.query(`select event_type, actor_person_id, payload from event_log where event_type like 'autonomy.switch%' order by id`)).rows;
    assert.ok(audit.some((e) => e.event_type === 'autonomy.switch_set' && e.actor_person_id === admin && e.payload.off === true), JSON.stringify(audit));
    assert.ok(audit.some((e) => e.event_type === 'autonomy.switch_changed'));

    // The very next request goes to a person, with the switch named.
    const next = await go(s, me, timeOff, { ...timeOff.conformance.valid, start_date: '2026-03-09', end_date: '2026-03-09' }, 'sec006-toff-0002');
    assert.equal(next.status, 'awaiting_approval', JSON.stringify(next));
    assert.ok(next.requires_approval);
    // And no writer at all, the owner included, can record a rule completion while it is off.
    const bp = (await db.query(`select bp_instance_id from bp_task where id = $1`, [next.task_id])).rows[0].bp_instance_id;
    await assert.rejects(db.query(`insert into bp_task (bp_instance_id, step_key, step_type, status, decision, rule_id, rule_version)
      values ($1, 'rule', 'system', 'approved', 'approved by rule', 'R-TOFF-001', 1)`, [bp]), /kill switch rule:R-TOFF-001/);
    // A rule that is not in the policy, or at another version, never completes a step.
    await as(admin, `select core_set_autonomy_switch('rule', 'R-TOFF-001', false, 'feed checked')`);
    await assert.rejects(db.query(`insert into bp_task (bp_instance_id, step_key, step_type, status, rule_id, rule_version)
      values ($1, 'rule', 'system', 'approved', 'R-MADE-UP', 1)`, [bp]), /not in the autonomy policy/);
    await assert.rejects(db.query(`insert into bp_task (bp_instance_id, step_key, step_type, status, rule_id, rule_version)
      values ($1, 'rule', 'system', 'approved', 'R-TOFF-001', 99)`, [bp]), /version 1, not 99/);
    // A mistyped switch is refused rather than stored doing nothing; agent switches match any case of the name.
    await assert.rejects(as(admin, `select core_set_autonomy_switch('rule', 'r-toff-001', true, 'typo')`), /not a rule in the autonomy policy/);
    await assert.rejects(as(admin, `select core_set_autonomy_switch('command', 'hr/request-time-off', true, 'typo')`), /not a command/);
    await assert.rejects(as(admin, `select core_set_autonomy_switch('agnet', 'x', true, 'typo')`), /scope must be/);
    await as(admin, `select core_set_autonomy_switch('agent', 'SEC006-Agent', true, 'case')`);
    const g = await as(me.person_id, `select core_autonomy_gate('hr/request_time_off', 1, 0) as g`, [], AGENT);
    assert.equal(g[0].g.code, 'AUTONOMY_OFF', JSON.stringify(g));
    await as(admin, `select core_set_autonomy_switch('agent', 'sec006-agent', false, 'case checked')`);
    // The gate takes no negative amounts, and the application role must sign in before it may ask.
    const neg = await as(me.person_id, `select core_autonomy_gate('psa/enter_time', 1, -5000) as g`, [], AGENT);
    assert.equal(neg[0].g.ok, false);
    await assert.rejects(db.transaction(async (tx) => { await tx.exec('set local role core_app');
      await tx.query(`select core_autonomy_gate('hr/request_time_off', 1, 0, 'victim-agent')`); }), /needs a signed-in session/);
    // A role that is a member of core_app (as Supabase's authenticated is) is the application too.
    await db.exec(`create role app_member nologin; grant core_app to app_member`);
    await assert.rejects(db.transaction(async (tx) => { await tx.exec('set local role app_member');
      await tx.query(`select core_autonomy_gate('hr/request_time_off', 1, 0, null)`); }), /needs a signed-in session/);
    // The switch table is written only through the function, and cannot be truncated.
    await assert.rejects(as(admin, `insert into autonomy_switch (scope, key, off, reason) values ('all', '*', false, 'x')`), /permission denied/);
    await assert.rejects(db.exec(`truncate autonomy_switch`), /one by one/);
  } finally { await db.close(); }
});

test('a write over its declared row or amount ceiling is refused before anything is written', async () => {
  const { db, person, server } = await setup();
  try {
    const s = server();
    const me = { person_id: await person(42) };
    const v = journal.conformance.valid;
    const many = { ...v, lines: Array.from({ length: 101 }, (_, i) => i % 2 ? { ...v.lines[1], debit: undefined, credit: 1 } : { ...v.lines[0], credit: undefined, debit: 1 }) };
    // Keep it balanced: 51 debits of 1 and 50 credits of 1 would not balance, so make the last credit 2.
    many.lines[100] = { ...v.lines[0], credit: undefined, debit: 1 };
    many.lines[99] = { ...v.lines[1], debit: undefined, credit: 2 };
    const before = await snapshot(db);
    const d = await s.dryRun(me, { command: journal.id, input: many });
    // Since AI-004 the command's own input schema stops more than 100 lines first; the database gate is the backstop
    // for any caller that skips it.
    assert.equal(d.error?.code, 'INPUT_INVALID', JSON.stringify(d).slice(0, 400));
    const g = (await db.query(`select core_autonomy_gate('finance/accounting_journal_event', 102, 0) as g`)).rows[0].g;
    assert.equal(g.code, 'CEILING_EXCEEDED', JSON.stringify(g));
    assert.match(g.reason, /ceiling is 101/);
    assert.deepEqual(changedTables(before, await snapshot(db)), []);
  } finally { await db.close(); }
});

test('an agent over its hourly ceiling is refused; the ceiling counts only that agent', async () => {
  const { db, person, server } = await setup();
  try {
    const s = server();
    await db.query(`insert into autonomy_agent_ceiling (agent, max_submits_per_hour, max_amount_per_day) values ($1, 1, 0)`, [AGENT]);
    const me = { person_id: await person(42), via_agent: AGENT };
    const first = await go(s, me, timeOff, timeOff.conformance.valid, 'sec006-rate-0001');
    assert.equal(first.status, 'completed', JSON.stringify(first));
    const second = await go(s, me, timeOff, { ...timeOff.conformance.valid, start_date: '2026-03-16', end_date: '2026-03-16' }, 'sec006-rate-0002');
    assert.equal(second.error?.code, 'AGENT_RATE_LIMIT', JSON.stringify(second));
    const other = await go(s, { ...me, via_agent: 'another-agent' }, timeOff, { ...timeOff.conformance.valid, start_date: '2026-03-16', end_date: '2026-03-16' }, 'sec006-rate-0003');
    assert.equal(other.status, 'completed', JSON.stringify(other));
    // A signed-in session cannot pass another agent's name to the gate: the token decides.
    const usage = (await db.query(`select agent from autonomy_agent_usage order by id`)).rows.map((r) => r.agent);
    assert.deepEqual(usage, [AGENT, 'another-agent']);
  } finally { await db.close(); }
});

// ---------- SEC-042: hardening ----------

test('a looping agent leaves one refusal per command and reason per minute, not one per call (D5)', async () => {
  const { db, person, server } = await setup();
  try {
    const s = server();
    await db.query(`insert into autonomy_switch (scope, key, off, reason) values ('agent', $1, true, 'test: agent revoked')`, [AGENT]);
    const me = { person_id: await person(42), via_agent: AGENT };
    const count = async () => (await db.query(`select count(*)::int as n from event_log where event_type = 'autonomy.refused'`)).rows[0].n;
    const before = await count();
    for (let i = 0; i < 5; i++) {
      const r = await go(s, me, timeOff, timeOff.conformance.valid, `sec042-loop-000${i}`);
      assert.equal(r.error?.code, 'AUTONOMY_OFF', JSON.stringify(r));
    }
    assert.equal(await count(), before + 1);
    // Another command is its own line in the audit.
    const h = await go(s, { ...me, person_id: await person(3) }, hire, hire.conformance.valid, 'sec042-loop-hire');
    assert.equal(h.error?.code, 'AUTONOMY_OFF', JSON.stringify(h));
    assert.equal(await count(), before + 2);
    // The same refusal for another person the agent acts for is its own line too.
    const other = await go(s, { ...me, person_id: await person(43) }, timeOff, timeOff.conformance.valid, 'sec042-loop-p43');
    assert.equal(other.error?.code, 'AUTONOMY_OFF', JSON.stringify(other));
    assert.equal(await count(), before + 3);
  } finally { await db.close(); }
});

test('an agent cannot forge the refusal rows the dedup reads, and its refusals a minute are capped (D5)', async () => {
  const { db, person, as, server } = await setup();
  try {
    const s = server();
    const me = { person_id: await person(42), via_agent: AGENT };
    await assert.rejects(as(me.person_id, `select core_append_event('autonomy.refused', 'command', null, current_date,
      '{"command": "hr/request_time_off", "code": "AGENT_RATE_LIMIT"}'::jsonb)`, [], AGENT), /written by the act engine only/);
    // 29 refusals this minute already (written by the engine's own connection); the 30th says the rest are not written.
    for (let i = 0; i < 29; i++) {
      await db.query(`insert into event_log (event_type, subject_type, effective_date, recorded_at, payload, actor_person_id, via_agent)
        values ('autonomy.refused', 'command', current_date, now(), $1, $2, $3)`,
        [JSON.stringify({ command: 'x', code: 'AUTONOMY_OFF', reason: `earlier ${i}` }), me.person_id, AGENT]);
    }
    await db.query(`insert into autonomy_switch (scope, key, off, reason) values ('agent', $1, true, 'test: agent revoked')`, [AGENT]);
    const r1 = await go(s, me, timeOff, timeOff.conformance.valid, 'sec042-cap-0001');
    assert.equal(r1.error?.code, 'AUTONOMY_OFF', JSON.stringify(r1));
    const last = (await db.query(`select payload from event_log where event_type = 'autonomy.refused' order by id desc limit 1`)).rows[0];
    assert.match(last.payload.capped, /not written/);
    const r2 = await go(s, { ...me, person_id: await person(3) }, hire, hire.conformance.valid, 'sec042-cap-0002');
    assert.equal(r2.error?.code, 'AUTONOMY_OFF', JSON.stringify(r2));
    assert.equal((await db.query(`select count(*)::int as n from event_log where event_type = 'autonomy.refused' and via_agent = $1`, [AGENT])).rows[0].n, 30);
  } finally { await db.close(); }
});

test('parallel refusals cannot pass the cap without the marker, and no other spelling or writer forges a refusal (SEC-042 r2)', async () => {
  const { db, person, as, server } = await setup();
  try {
    const s = server();
    const me = { person_id: await person(42), via_agent: AGENT };
    for (const t of ['Autonomy.refused', ' autonomy.refused', 'AUTONOMY.REFUSED']) {
      await assert.rejects(as(me.person_id, `select core_append_event($1, 'command', null)`, [t], AGENT), /written by the act engine only/);
    }
    for (let i = 0; i < 27; i++) {
      await db.query(`insert into event_log (event_type, subject_type, effective_date, recorded_at, payload, actor_person_id, via_agent)
        values ('autonomy.refused', 'command', current_date, now(), $1, $2, $3)`,
        [JSON.stringify({ command: 'x', code: 'AUTONOMY_OFF', reason: `earlier ${i}` }), me.person_id, AGENT]);
    }
    await db.query(`insert into autonomy_switch (scope, key, off, reason) values ('agent', $1, true, 'test: agent revoked')`, [AGENT]);
    const people = await Promise.all([43, 44, 45, 46, 47, 48].map((n) => person(n)));
    const rs = await Promise.all(people.map((pid, i) => go(s, { person_id: pid, via_agent: AGENT }, timeOff, timeOff.conformance.valid, `sec042-par-000${i}`)));
    for (const r of rs) assert.equal(r.error?.code, 'AUTONOMY_OFF', JSON.stringify(r));
    const rows = (await db.query(`select payload from event_log where event_type = 'autonomy.refused' and via_agent = $1`, [AGENT])).rows;
    assert.equal(rows.length, 30);
    assert.equal(rows.filter((r) => r.payload.capped).length, 1);
  } finally { await db.close(); }
});

test('a kill switch flipped between the gate and the rule step is answered and audited as AUTONOMY_OFF (L5)', async () => {
  const { db, person, server } = await setup();
  try {
    // The gate is read before the switch flips: model it by hiding the switch from the gate's answer only.
    const racing = {
      ...db,
      query: db.query.bind(db), exec: db.exec?.bind(db), close: db.close.bind(db),
      transaction: (fn) => db.transaction((tx) => fn({
        ...tx, exec: tx.exec?.bind(tx),
        query: async (sql, params) => {
          const r = await tx.query(sql, params);
          if (/core_autonomy_gate/.test(sql) && r.rows[0]?.g?.ok) r.rows[0].g = { ...r.rows[0].g, rule_ok: true, rule_off: null };
          return r;
        },
      })),
    };
    const s = createActServer({ db: racing, policy: loadPolicy(), commands: REFERENCE_COMMANDS, env: {} });
    const me = { person_id: await person(42), via_agent: AGENT };
    const d = await s.dryRun(me, { command: timeOff.id, input: timeOff.conformance.valid });
    assert.ok(d.dry_run_token, JSON.stringify(d));
    await db.query(`insert into autonomy_switch (scope, key, off, reason) values ('rule', 'R-TOFF-001', true, 'test: flipped mid-submit')`);
    const r = await s.submit(me, { command: timeOff.id, input: timeOff.conformance.valid, dry_run_token: d.dry_run_token, idempotency_key: 'sec042-race-0001' });
    assert.equal(r.error?.code, 'AUTONOMY_OFF', JSON.stringify(r));
    const ev = (await db.query(`select payload from event_log where event_type = 'autonomy.refused' order by id desc limit 1`)).rows[0];
    assert.match(ev.payload.reason, /kill switch rule:R-TOFF-001/);
  } finally { await db.close(); }
});

test('usage inside the ceiling window cannot be deleted or truncated; old usage is purged by the owner function (L6)', async () => {
  const { db, person, server } = await setup();
  try {
    const s = server();
    const me = { person_id: await person(42), via_agent: AGENT };
    const ok = await go(s, me, timeOff, timeOff.conformance.valid, 'sec042-keep-0001');
    assert.equal(ok.status, 'completed', JSON.stringify(ok));
    await assert.rejects(db.query(`delete from autonomy_agent_usage`), /inside the daily ceiling window/);
    await assert.rejects(db.exec(`truncate autonomy_agent_usage`), /cannot be truncated/);
    await assert.rejects(db.query(`update autonomy_agent_usage set at = now() - interval '2 days'`), /not changed/);
    await assert.rejects(db.query(`select core_autonomy_usage_purge(interval '1 day')`), /keep at least 25 hours/);
    assert.equal((await db.query(`select core_autonomy_usage_purge() as n`)).rows[0].n, 0);
    assert.equal((await db.query(`select writes::int from autonomy_agent_counter where agent = $1`, [AGENT])).rows[0].writes, 1);
    const reg = (await db.query(`select table_name, person_column from sensitivity_register where table_name like 'autonomy_%' order by 1`)).rows;
    assert.deepEqual(reg, [{ table_name: 'autonomy_agent_usage', person_column: 'person_id' }, { table_name: 'autonomy_switch', person_column: 'set_by' }]);
  } finally { await db.close(); }
});

// HR-030: a hire submitted through act is approved by the core's own trigger (0026): the instance carries the core
// request and route, the task is the core's manager_approval, and the approval applies the hire once.
test('a hire submitted by a person is applied when the manager approves it', async () => {
  const { db, person, as, server } = await setup();
  try {
    const s = server();
    // An ordinary employee may not start a hire; the core's initiate rule is applied by act too.
    const employee = await go(s, { person_id: await person(42) }, hire, hire.conformance.valid, 'hr030-hire-0000');
    assert.equal(employee.error?.code, 'NOT_AUTHORIZED', JSON.stringify(employee));
    // An agent's draft for the HR partner opens no manager_approval task, so nothing can be approved from it.
    const draft = await go(s, { person_id: await person(3), via_agent: 'hr030-agent' }, hire, hire.conformance.valid, 'hr030-hire-draft');
    assert.equal(draft.status, 'draft_saved', JSON.stringify(draft));
    assert.equal((await db.query(`select count(*)::int as n from bp_task where bp_instance_id = $1 and step_key = 'manager_approval'`, [draft.bp_instance_id])).rows[0].n, 0);
    const requester = { person_id: await person(3) };   // HR partner for SUP-018 (fixtures)
    const r = await go(s, requester, hire, hire.conformance.valid, 'hr030-hire-0001');
    assert.equal(r.status, 'awaiting_approval', JSON.stringify(r));
    const inst = (await db.query(`select input from bp_instance where id = $1`, [r.bp_instance_id])).rows[0].input;
    assert.deepEqual(inst.route, ['manager_approval']);
    assert.equal(inst.request.hire_date, hire.conformance.valid.hire_date);
    assert.ok(inst.request.position_id);
    const task = (await db.query(`select id, step_key, assignee_person_id from bp_task where id = $1`, [r.task_id])).rows[0];
    assert.equal(task.step_key, 'manager_approval');
    assert.notEqual(task.assignee_person_id, requester.person_id);
    await as(task.assignee_person_id, `select core_decide_task($1, 'approved', 'welcome')`, [task.id]);
    const bp = (await db.query(`select status, subject_id from bp_instance where id = $1`, [r.bp_instance_id])).rows[0];
    assert.equal(bp.status, 'completed');
    const hired = (await db.query(`select subject_id from event_log where event_type = 'worker.hired' and bp_instance_id = $1`, [r.bp_instance_id])).rows;
    assert.equal(hired.length, 1);
    const emp = (await db.query(`select e.id, e.hire_date::text as hire_date, a.position_id from employment e
      join person p on p.id = e.person_id join assignment a on a.employment_id = e.id and upper_inf(a.recorded_during)
      where lower(p.work_email) = lower($1)`, [hire.conformance.valid.work_email])).rows;
    assert.equal(emp.length, 1);
    assert.equal(emp[0].hire_date, hire.conformance.valid.hire_date);
    assert.equal(emp[0].id, hired[0].subject_id);
    assert.equal(emp[0].position_id, inst.request.position_id);
    assert.equal((await db.query(`select status from position where id = $1`, [inst.request.position_id])).rows[0].status, 'filled');
    // The position is filled now, so the same hire again has no open position.
    const again = await s.dryRun(requester, { command: hire.id, input: { ...hire.conformance.valid, work_email: 'ada.two@demo.invalid' } });
    assert.equal(again.error?.code, 'INPUT_INVALID', JSON.stringify(again));
    assert.match(again.error.message, /No open ENG position in SUP-018/);
  } finally { await db.close(); }
});
