// OPM-005: the role task calendar's dates (explorer/view-opmodel-calendar.js) and the tasks' anchors (opmodel/tasks.json).
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fromPeriodEnd, payDate, occurrences, quarterEnds, yearEnd, when, shift } from '../../explorer/view-opmodel-calendar.js';

const cfg = JSON.parse(readFileSync(new URL('../tasks.json', import.meta.url)));
const A = Object.fromEntries(Object.entries(cfg.assumptions).filter(([k]) => !k.startsWith('_')).map(([k, v]) => [k, v.value]));
const iso = d => d.toISOString().slice(0, 10);

test('working days from period end skip weekends and holidays', () => {
  // January 2027 ends on a Sunday: the last working day is Friday 29th, WD+1 is Monday 1 February.
  assert.equal(iso(fromPeriodEnd(2027, 1, -1)), '2027-01-29');
  assert.equal(iso(fromPeriodEnd(2027, 1, -3)), '2027-01-27');
  assert.equal(iso(fromPeriodEnd(2027, 1, 1)), '2027-02-01');
  assert.equal(iso(fromPeriodEnd(2027, 1, 5)), '2027-02-05');
  assert.equal(iso(fromPeriodEnd(2027, 1, 1, ['2027-02-01'])), '2027-02-02');
  assert.throws(() => fromPeriodEnd(2027, 1, 0));
  assert.equal(iso(shift(new Date(Date.UTC(2027, 1, 5)), 1)), '2027-02-08');
});

test('payday moves back to the working day before a weekend', () => {
  assert.equal(iso(payDate(2027, 4, { payroll_pay_day: 25 })), '2027-04-23'); // 25 April 2027 is a Sunday
  assert.equal(iso(payDate(2027, 2, { payroll_pay_day: 31 })), '2027-02-26'); // short month: last day, a Sunday
});

test('fiscal quarters and year end follow the first month of the year', () => {
  assert.deepEqual(quarterEnds({ fiscal_year_start_month: 1 }), [3, 6, 9, 12]);
  assert.deepEqual(quarterEnds({ fiscal_year_start_month: 4 }), [6, 9, 12, 3]);
  assert.equal(yearEnd({ fiscal_year_start_month: 4 }), 3);
  assert.equal(yearEnd({ fiscal_year_start_month: 1 }), 12);
});

test('changing the close day moves the close tasks', () => {
  const pc = cfg.tasks.filter(t => t.id === 'period_close');
  const at = a => occurrences(pc, a, 2027, 2)[0].start;
  assert.equal(at({ ...A, close_days: 5 }), '2027-02-05');
  assert.equal(at({ ...A, close_days: 3 }), '2027-02-03');
  assert.equal(occurrences(pc, A, 2027, 2)[0].period, '2027-01');
});

test('changing payday or the cut-off moves the payroll tasks', () => {
  const ts = cfg.tasks.filter(t => ['payroll_inputs', 'payroll_approve'].includes(t.id));
  const got = a => Object.fromEntries(occurrences(ts, a, 2027, 3).map(o => [o.task.id, o.start]));
  assert.deepEqual(got(A), { payroll_inputs: '2027-03-18', payroll_approve: '2027-03-23' });
  assert.deepEqual(got({ ...A, payroll_pay_day: 15, payroll_input_cutoff: 3 }), { payroll_inputs: '2027-03-10', payroll_approve: '2027-03-11' });
});

test('yearly tasks land in the month their assumption names', () => {
  const merit = cfg.tasks.filter(t => t.id === 'merit_cycle');
  assert.equal(occurrences(merit, A, 2027, 3).length, 1);
  assert.equal(occurrences(merit, { ...A, merit_month: 4 }, 2027, 3).length, 0);
  const perf = cfg.tasks.filter(t => t.id === 'performance_review');
  assert.equal(occurrences(perf, A, 2027, 12).length, 1);
  assert.match(when(perf[0], A), /June and December/);
});

test('weekly tasks follow the chosen weekday', () => {
  const run = cfg.tasks.filter(t => t.id === 'payment_release');
  const days = a => occurrences(run, a, 2027, 2).map(o => new Date(o.start).getUTCDay());
  assert.ok(days(A).every(d => d === 4) && days(A).length === 4);
  assert.ok(days({ ...A, payment_run_weekday: 'Tue' }).every(d => d === 2));
});

test('every task gets a date or an event under the defaults', () => {
  const seen = new Set();
  for (let m = 1; m <= 12; m++) for (const o of occurrences(cfg.tasks, A, 2027, m)) seen.add(o.task.id);
  const undated = cfg.tasks.filter(t => !seen.has(t.id) && t.at.anchor !== 'event').map(t => t.id);
  assert.deepEqual(undated, []);
  for (const t of cfg.tasks) assert.ok(when(t, A).length > 3, t.id);
});

test('payroll tasks stay on the calendar when payday is early in the month', () => {
  const ts = cfg.tasks.filter(t => t.at.anchor === 'pay_date');
  for (const day of [1, 3]) {
    const seen = new Set();
    for (let m = 1; m <= 12; m++) for (const o of occurrences(ts, { ...A, payroll_pay_day: day }, 2027, m)) seen.add(`${o.task.id}|${o.period}`);
    for (const t of ts) for (let m = 2; m <= 11; m++) assert.ok(seen.has(`${t.id}|2027-${String(m).padStart(2, '0')}`), `${t.id} ${m} payday ${day}`);
  }
});

test('a late close day still lands every close task', () => {
  const pc = cfg.tasks.filter(t => t.id === 'period_close');
  const got = [];
  for (let m = 1; m <= 12; m++) got.push(...occurrences(pc, { ...A, close_days: 15 }, 2027, m).map(o => o.period));
  for (let m = 1; m <= 11; m++) assert.ok(got.includes(`2027-${String(m).padStart(2, '0')}`), m);
});

test('a cycle lays out one lane per team and exports as BPMN 2.0', async () => {
  const M = JSON.parse(readFileSync(new URL('../operating_model.json', import.meta.url))).calendar;
  const { cycleLayout, cycleBpmn, wrap } = await import('../../explorer/view-opmodel-calendar.js');
  const byId = Object.fromEntries(M.tasks.map(t => [t.id, t]));
  for (const c of M.cycles) {
    const L = cycleLayout(c, byId);
    assert.deepEqual(L.lanes, c.lanes, c.id);
    assert.equal(L.edges.filter(e => e.handoff).length, c.handoffs, c.id);
    const x = cycleBpmn(c, byId, id => id);
    assert.equal((x.match(/<sequenceFlow /g) || []).length, c.tasks.length + 1, c.id);
    assert.equal((x.match(/<lane /g) || []).length, c.lanes.length, c.id);
    assert.equal((x.match(/<bpmndi:BPMNEdge /g) || []).length, c.tasks.length + 1, `${c.id}: every flow is drawn`);
    for (const id of c.tasks) assert.ok(x.includes(`id="t_${id}"`), id);
    assert.ok(!/[<>]/.test(x.replace(/<[^>]*>/g, '')), `${c.id}: unescaped text`);
  }
  assert.deepEqual(wrap('one two three four five', 9, 2), ['one two', 'three…']);
  assert.ok(wrap('Supercalifragilisticexpialidocious', 10, 5).every(l => l.length <= 10), 'long words are cut');
});
