// PSA-002 acceptance: log_time and submit_timesheet on the AI-002 write contract.
//   npm ci --prefix mcp/act && npm ci --prefix apps/psa/act && node --test apps/psa/act/test/psa_act.test.mjs
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { runConformance } from '../../../../mcp/act/kit.mjs';
import { PSA_COMMANDS, psaServer, openPsaDb, psaDemoServer, consultant } from '../server.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FIX = JSON.parse(fs.readFileSync(path.join(HERE, 'phrasings.json'), 'utf8'));
const open = [];
after(async () => { for (const db of open) await db.close(); });
async function demo() { const db = await openPsaDb(); open.push(db); return { db, server: psaDemoServer(db) }; }
const count = async (db, sql, args = []) => Number((await db.query(sql, args)).rows[0].n);
const draftRows = (db, n) => count(db, `select count(*) as n from time_entry te join employment e on e.id = te.employment_id
  where e.worker_number = $1 and te.status = 'draft'`, [`PSA-${String(n).padStart(4, '0')}`]);
let key = 0;
const newKey = () => `psa-002-test-${++key}-${Date.now()}`;

async function entriesOf(db, diff) {
  const codes = new Map((await db.query(`select id, code from project`)).rows.map((x) => [x.id, x.code]));
  const tasks = new Map((await db.query(`select id, name from project_task`)).rows.map((x) => [x.id, x.name]));
  return diff.map((d) => ({ project_code: codes.get(d.row.project_id), task: tasks.get(d.row.task_id) ?? null, work_date: d.row.work_date, hours: d.row.hours }));
}

for (const command of PSA_COMMANDS) {
  test(`${command.id} passes the AI-002 conformance kit (K01-K09)`, async () => {
    const r = await runConformance(command, { makeServer: psaServer });
    const failed = r.checks.filter((c) => !c.pass).map((c) => `${c.id}: ${c.detail.join(' | ')}`);
    assert.deepEqual(failed, []);
    assert.equal(r.tier, 'rule_completed');
    assert.equal(r.rule, 'R-TIME-001');
  });
}

test(`at least 20 free-text phrasings give the expected entries, clarifying choices or refusals (${FIX.cases.length})`, async () => {
  assert.ok(FIX.cases.length >= 20);
  const { db, server } = await demo();
  const before = await draftRows(db, FIX.worker);
  const wrong = [];
  for (const c of FIX.cases) {
    const r = await server.dryRun(consultant(FIX.worker), { command: 'psa/log_time', input: { free_text: c.text, as_of: FIX.as_of } });
    let got;
    if (r.error?.detail?.needs_choice) got = { needs_choice: r.error.detail.needs_choice.map((x) => x.reason) };
    else if (r.error) got = { error: r.error.code };
    else got = { entries: await entriesOf(db, r.diff) };
    try { assert.deepEqual(got, c.expect); } catch { wrong.push(`${c.text}: got ${JSON.stringify(got)}`); }
    if (c.expect.needs_choice) assert.ok(r.error.detail.needs_choice.every((x) => x.message || x.options.length > 0), `${c.text}: a question with neither options nor a message`);
  }
  assert.deepEqual(wrong, []);
  assert.equal(await draftRows(db, FIX.worker), before, 'a dry-run wrote time');
});

test('the structured entries form gives the same diff as the free text, with no text reading at all', async () => {
  const { db, server } = await demo();
  for (const c of FIX.cases.filter((x) => x.expect.entries)) {
    const entries = c.expect.entries.map((e) => ({ project_code: e.project_code, task: e.task, work_date: e.work_date, hours: e.hours }));
    const s = await server.dryRun(consultant(FIX.worker), { command: 'psa/log_time', input: { entries } });
    assert.ok(!s.error, `${c.text}: ${JSON.stringify(s.error)}`);
    assert.deepEqual(await entriesOf(db, s.diff), c.expect.entries, c.text);
  }
});

test('the example sentence previews two entries, writes nothing until confirmed, then writes them once', async () => {
  const { db, server } = await demo();
  const me = consultant(1);
  const input = { free_text: '4h on Acme discovery yesterday, 2h internal training', as_of: '2026-11-25' };
  const before = await draftRows(db, 1);
  const d = await server.dryRun(me, { command: 'psa/log_time', input });
  assert.equal(d.diff.length, 2);
  assert.match(d.summary, /4h PRJ-021 Discovery workshops on 2026-11-24, 2h INT-001 Training on 2026-11-24/);
  assert.equal(await draftRows(db, 1), before);
  const k = newKey();
  const s = await server.submit(me, { command: 'psa/log_time', input, dry_run_token: d.dry_run_token, idempotency_key: k });
  assert.equal(s.status, 'completed', JSON.stringify(s));
  assert.equal(await draftRows(db, 1), before + 2);
  const again = await server.submit(me, { command: 'psa/log_time', input, dry_run_token: d.dry_run_token, idempotency_key: k });
  assert.equal(again.replayed, true);
  assert.equal(again.event_id, s.event_id);
  assert.equal(await draftRows(db, 1), before + 2, 'the replay wrote a second copy');
  const row = (await db.query(`select time_type, is_billable, source from time_entry te join project p on p.id = te.project_id
    where p.code = 'INT-001' and te.employment_id = (select id from employment where worker_number = 'PSA-0001')`)).rows[0];
  assert.deepEqual(row, { time_type: 'internal', is_billable: false, source: 'ai_drafted' });
});

test('submitting a week moves its drafts onto a submitted timesheet, and a second submit is refused with a reason', async () => {
  const { db, server } = await demo();
  const me = consultant(1);
  const log = { entries: [1, 2, 3].map((i) => ({ project_code: 'PRJ-021', work_date: `2026-11-1${5 + i}`, hours: 7 })) };
  const d1 = await server.dryRun(me, { command: 'psa/log_time', input: log });
  assert.equal((await server.submit(me, { command: 'psa/log_time', input: log, dry_run_token: d1.dry_run_token, idempotency_key: newKey() })).status, 'completed');
  const week = { week_of: '2026-11-18' };
  const d2 = await server.dryRun(me, { command: 'psa/submit_timesheet', input: week });
  assert.match(d2.summary, /Submit 21 hours .* week of 2026-11-16 \(3 entries\)/);
  const s = await server.submit(me, { command: 'psa/submit_timesheet', input: week, dry_run_token: d2.dry_run_token, idempotency_key: newKey() });
  assert.equal(s.status, 'completed', JSON.stringify(s));
  const sheet = (await db.query(`select t.status, (select count(*)::int from time_entry e where e.timesheet_id = t.id and e.status = 'submitted') as n
    from timesheet t join employment e on e.id = t.employment_id where e.worker_number = 'PSA-0001' and t.period_start = '2026-11-16'`)).rows[0];
  assert.deepEqual(sheet, { status: 'submitted', n: 3 });
  const second = await server.dryRun(me, { command: 'psa/submit_timesheet', input: week });
  assert.equal(second.error?.code, 'INPUT_INVALID');
  assert.match(second.error.message, /week of 2026-11-16 was already submitted on \d{4}-\d{2}-\d{2}, so it cannot be submitted again/);
  const late = await server.dryRun(me, { command: 'psa/log_time', input: { entries: [{ project_code: 'PRJ-021', work_date: '2026-11-19', hours: 1 }] } });
  assert.match(late.error?.message ?? '', /already submitted, so time for 2026-11-19 cannot be added/);
});

test('a consultant cannot log time for another worker or to a project they are not assigned to', async () => {
  const { db, server } = await demo();
  const me = consultant(1);
  const before = await count(db, `select count(*) as n from time_entry`);
  const other = await server.dryRun(me, { command: 'psa/log_time',
    input: { worker_number: 'PSA-0002', entries: [{ project_code: 'PRJ-002', work_date: '2026-11-24', hours: 2 }] } });
  assert.equal(other.error?.code, 'NOT_AUTHORIZED');
  const notMine = await server.dryRun(me, { command: 'psa/log_time', input: { entries: [{ project_code: 'PRJ-002', work_date: '2026-11-24', hours: 2 }] } });
  assert.equal(notMine.error?.code, 'NOT_AUTHORIZED');
  assert.match(notMine.error.message, /not assigned to PRJ-002/);
  const subOther = await server.dryRun(me, { command: 'psa/submit_timesheet', input: { worker_number: 'PSA-0002', week_of: '2026-11-18' } });
  assert.equal(subOther.error?.code, 'NOT_AUTHORIZED');
  // A token from a dry-run of my own time cannot be spent by consultant 2's session.
  const mine = await server.dryRun(me, { command: 'psa/log_time', input: { entries: [{ project_code: 'PRJ-021', work_date: '2026-11-24', hours: 2 }] } });
  const stolen = await server.submit(consultant(2), { command: 'psa/log_time', input: { entries: [{ project_code: 'PRJ-021', work_date: '2026-11-24', hours: 2 }] },
    dry_run_token: mine.dry_run_token, idempotency_key: newKey() });
  assert.equal(stolen.error?.code, 'TOKEN_INVALID');
  assert.equal(await count(db, `select count(*) as n from time_entry`), before);
});

test('time over the scheduled day is not refused: it goes to the project manager with the reason', async () => {
  const { server } = await demo();
  const d = await server.dryRun(consultant(1), { command: 'psa/log_time', input: { free_text: '10h acme yesterday', as_of: '2026-11-25' } });
  assert.equal(d.routing.outcome, 'awaiting_approval');
  assert.match(d.routing.rule.reasons.join(' '), /10 hours on 2026-11-24 is more than the scheduled 7.5/);
  assert.equal(d.diff[0].applies, 'on_approval');
  assert.ok(d.routing.approver.person_id);
});

test('hours waiting for a project manager still count, and a week waiting for one cannot be submitted or added to', async () => {
  const { db, server } = await demo();
  const me = consultant(1);
  const go = async (command, input) => {
    const d = await server.dryRun(me, { command, input });
    assert.ok(!d.error, JSON.stringify(d.error));
    return server.submit(me, { command, input, dry_run_token: d.dry_run_token, idempotency_key: newKey() });
  };
  const long = await go('psa/log_time', { entries: [{ project_code: 'PRJ-021', work_date: '2026-11-24', hours: 10 }] });
  assert.equal(long.status, 'awaiting_approval');
  const more = await server.dryRun(me, { command: 'psa/log_time', input: { entries: [{ project_code: 'PRJ-021', work_date: '2026-11-24', hours: 7 }] } });
  assert.equal(more.routing.outcome, 'awaiting_approval');
  assert.match(more.routing.rule.reasons.join(' '), /17 hours on 2026-11-24/);
  // A project put on hold after the time was logged routes the week's submission to the project manager; until they
  // decide, the week cannot be sent again or added to.
  await go('psa/log_time', { entries: [9, 10, 11].map((d) => ({ project_code: 'PRJ-021', work_date: `2026-11-${String(d).padStart(2, '0')}`, hours: 7 })) });
  await db.query(`update project set status = 'on_hold' where code = 'PRJ-021'`);
  const sent = await go('psa/submit_timesheet', { week_of: '2026-11-10' });
  assert.equal(sent.status, 'awaiting_approval');
  const again = await server.dryRun(me, { command: 'psa/submit_timesheet', input: { week_of: '2026-11-10' } });
  assert.match(again.error?.message ?? '', /already waiting for your project manager/);
  const add = await server.dryRun(me, { command: 'psa/log_time', input: { entries: [{ project_code: 'INT-001', task: 'Admin', work_date: '2026-11-12', hours: 1 }] } });
  assert.match(add.error?.message ?? '', /waiting for your project manager/);
});
