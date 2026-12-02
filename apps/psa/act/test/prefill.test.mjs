// PSA-013 acceptance: pre-filled timesheets from assignments and calendar, and the missing-time list.
//   npm ci --prefix mcp/act && npm ci --prefix apps/psa/act && node --test apps/psa/act/test/prefill.test.mjs
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import { openPsaDb, psaDemoServer, consultant } from '../server.mjs';

const open = [];
after(async () => { for (const db of open) await db.close(); });
async function demo() { const db = await openPsaDb(); open.push(db); return { db, server: psaDemoServer(db) }; }
let key = 0;
const newKey = () => `psa-013-test-${++key}-${Date.now()}`;
const WEEK = '2026-11-23', AS_OF = '2026-11-27';

/** A demo consultant with one hard booking and a 37.5-hour forecast in WEEK (grade 1), and nothing logged that week. */
async function fullyBooked(db) {
  const r = (await db.query(`select e.worker_number, p.code, al.hours::float8 as planned
    from resource_assignment ra join employment e on e.id = ra.employment_id join project p on p.id = ra.project_id
    join resource_allocation al on al.resource_assignment_id = ra.id and al.period_start = $1
    where e.worker_number like 'PSA-%' and al.hours = 37.5
      and (select count(*) from resource_assignment x where x.employment_id = e.id) = 1
    order by e.worker_number limit 1`, [WEEK])).rows[0];
  return { ...r, n: Number(r.worker_number.slice(4)) };
}

async function go(server, me, command, input) {
  const d = await server.dryRun(me, { command, input });
  assert.ok(!d.error, JSON.stringify(d.error));
  const s = await server.submit(me, { command, input, dry_run_token: d.dry_run_token, idempotency_key: newKey() });
  assert.ok(!s.error, JSON.stringify(s.error));
  return { d, s };
}

const weekRows = (db, wn) => db.query(`select te.id, p.code, te.work_date::text as d, te.hours::float8 as h, te.status, te.source, te.comment
  from time_entry te join employment e on e.id = te.employment_id join project p on p.id = te.project_id
  where e.worker_number = $1 and te.work_date between $2 and ($2::date + 6) order by te.work_date, te.source`, [wn, WEEK]).then((x) => x.rows);
const sum = (rows) => Math.round(rows.reduce((a, r) => a + r.h, 0) * 100) / 100;

test('with assignments only, the draft matches the planned hours per project and stays a draft until the worker submits', async () => {
  const { db, server } = await demo();
  const w = await fullyBooked(db);
  const me = consultant(w.n);
  const { d, s } = await go(server, me, 'psa/prefill_week', { week_of: WEEK, as_of: AS_OF });
  assert.equal(s.status, 'completed', JSON.stringify(s));
  assert.match(d.summary, new RegExp(`37.5h ${w.code}`));
  const rows = await weekRows(db, w.worker_number);
  assert.equal(rows.length, 5);
  assert.equal(sum(rows.filter((r) => r.code === w.code)), w.planned);
  assert.ok(rows.every((r) => r.status === 'draft' && r.source === 'ai_drafted' && r.h === 7.5));
  const sheet = (await db.query(`select t.status from timesheet t join employment e on e.id = t.employment_id
    where e.worker_number = $1 and t.period_start = $2`, [w.worker_number, WEEK])).rows[0];
  assert.equal(sheet, undefined, 'pre-filling opened or submitted a timesheet');
  // Pre-filling again finds nothing left to add.
  const again = await server.dryRun(me, { command: 'psa/prefill_week', input: { week_of: WEEK, as_of: AS_OF } });
  assert.equal(again.error?.code, 'INPUT_INVALID');
  // The worker confirms by submitting the week themselves.
  await go(server, me, 'psa/submit_timesheet', { week_of: WEEK });
  assert.ok((await weekRows(db, w.worker_number)).every((r) => r.status === 'submitted'));
});

test('a draft never overwrites entries the worker already made: it only adds what the forecast still needs', async () => {
  const { db, server } = await demo();
  const w = await fullyBooked(db);
  const me = consultant(w.n);
  await go(server, me, 'psa/log_time', { entries: [{ project_code: w.code, work_date: '2026-11-23', hours: 5, comment: 'mine' },
    { project_code: 'INT-001', task: 'Training', work_date: '2026-11-24', hours: 3 }] });
  const mine = await weekRows(db, w.worker_number);
  const { d, s } = await go(server, me, 'psa/prefill_week', { week_of: WEEK, as_of: AS_OF });
  assert.equal(s.status, 'completed', JSON.stringify(s));
  assert.match(d.warnings.map((x) => x.message).join(' '), /3 of the 37.5 forecast hours did not fit/);
  const rows = await weekRows(db, w.worker_number);
  for (const m of mine) assert.deepEqual(rows.find((r) => r.id === m.id), m, 'an entry the worker made was changed');
  // The forecast fills the scheduled days around the worker's own time; the 3 hours that do not fit are reported.
  assert.equal(sum(rows.filter((r) => r.code === w.code)), w.planned - 3);
  const day = (d) => sum(rows.filter((r) => r.d === d));
  assert.equal(day('2026-11-23'), 7.5);
  assert.equal(day('2026-11-24'), 7.5, 'the day with internal time was filled past the scheduled day');
});

test('calendar events are drafts marked calendar, count toward the forecast, and are removed in one action', async () => {
  const { db, server } = await demo();
  const w = await fullyBooked(db);
  const me = consultant(w.n);
  const events = [
    { date: '2026-11-23', hours: 2, title: 'Steering committee', project_code: w.code },
    { date: '2026-11-25', hours: 1.5, title: 'Design review', project_code: w.code },
    { date: '2026-11-26', hours: 1, title: 'Dentist' },
  ];
  const { d } = await go(server, me, 'psa/prefill_week', { week_of: WEEK, as_of: AS_OF, calendar_events: events });
  assert.deepEqual(d.warnings.map((x) => x.code), ['EVENT_NOT_PLACED']);
  let rows = await weekRows(db, w.worker_number);
  assert.deepEqual(rows.filter((r) => r.source === 'calendar').map((r) => [r.d, r.h, r.comment]),
    [['2026-11-23', 2, 'Steering committee'], ['2026-11-25', 1.5, 'Design review']]);
  assert.equal(sum(rows), w.planned);
  const rm = await go(server, me, 'psa/prefill_week', { week_of: WEEK, remove: 'calendar' });
  assert.match(rm.d.summary, /Remove 2 calendar draft entries/);
  // AI-034: the rule's yes on a removal says what happened, not that time was recorded or approved.
  assert.match(rm.s.completed_by.statement, /^Drafts removed by rule R-TIME-001, not by a person\./);
  const rt = (await db.query(`select status, decision from bp_task where bp_instance_id = $1 and step_key = 'rule'`, [rm.s.bp_instance_id])).rows[0];
  assert.deepEqual({ ...rt }, { status: 'done', decision: 'drafts removed by rule R-TIME-001 v1' });
  rows = await weekRows(db, w.worker_number);
  assert.equal(rows.filter((r) => r.source === 'calendar').length, 0);
  assert.equal(sum(rows), w.planned - 3.5, 'removing calendar drafts touched other entries');
  // Reading the calendar again drafts each event once.
  await go(server, me, 'psa/prefill_week', { week_of: WEEK, as_of: AS_OF, calendar_events: events.slice(0, 1) });
  const twice = await server.dryRun(me, { command: 'psa/prefill_week', input: { week_of: WEEK, as_of: AS_OF, calendar_events: events.slice(0, 1) } });
  assert.ok(twice.error || twice.warnings.some((x) => x.code === 'EVENT_ALREADY_DRAFTED'), JSON.stringify(twice));
  assert.equal((await weekRows(db, w.worker_number)).filter((r) => r.source === 'calendar').length, 1);
  await go(server, me, 'psa/prefill_week', { week_of: WEEK, remove: 'calendar' });
  const none = await server.dryRun(me, { command: 'psa/prefill_week', input: { week_of: WEEK, remove: 'calendar' } });
  assert.match(none.error?.message ?? '', /no calendar drafts/);
});

test('days the worker is away are not filled, and an event after as_of is left for later', async () => {
  const { db, server } = await demo();
  const w = await fullyBooked(db);
  await db.query(`insert into worker_unavailability (employment_id, start_date, end_date, reason)
    select id, date '2026-11-23', date '2026-11-24', 'holiday' from employment where worker_number = $1`, [w.worker_number]);
  const { d } = await go(server, consultant(w.n), 'psa/prefill_week', { week_of: WEEK, as_of: '2026-11-26',
    calendar_events: [{ date: '2026-11-27', hours: 1, title: 'Retro', project_code: w.code }] });
  assert.ok(d.warnings.some((x) => /after 2026-11-26/.test(x.message)));
  const rows = await weekRows(db, w.worker_number);
  assert.deepEqual(rows.map((r) => [r.d, r.h]), [['2026-11-25', 7.5], ['2026-11-26', 7.5]]);
});

test('the missing-time list for a period is the assigned workers with no submitted timesheet', async () => {
  const { db, server } = await demo();
  // The same set, written independently: hard bookings on active customer projects in the week, forecast that week
  // or none at all, employment covering the week, not the project's own manager, no submitted or approved sheet.
  const expected = async (ws) => (await db.query(`select distinct e.worker_number || ' ' || p.code as k
    from resource_assignment ra join project p on p.id = ra.project_id join employment e on e.id = ra.employment_id
    where ra.booking_type = 'hard' and p.customer_id is not null and p.status in ('active', 'on_hold')
      and coalesce(p.start_date, $1) <= $1::date + 6 and coalesce(p.end_date, $1) >= $1
      and coalesce(e.hire_date, $1) <= $1::date + 6 and coalesce(e.termination_date, $1) >= $1
      and p.manager_person_id <> e.person_id
      and ((select count(*) from resource_allocation a where a.resource_assignment_id = ra.id) = 0
           or exists (select 1 from resource_allocation a where a.resource_assignment_id = ra.id and a.period_start = $1 and a.hours > 0))
      and not exists (select 1 from timesheet t where t.employment_id = e.id and t.period_start = $1 and t.status in ('submitted', 'approved'))
    order by 1`, [ws])).rows.map((r) => r.k);
  const listed = async (ws) => (await db.query(`select distinct worker_number || ' ' || project_code as k from missing_time($1, $1::date + 6) order by 1`, [ws])).rows.map((r) => r.k);

  // Week 8 of the seeded history: every consultant who books time submitted it.
  assert.deepEqual(await listed('2026-10-26'), await expected('2026-10-26'));
  // A forecast week with no timesheets yet: everyone expected to book time is missing.
  const before = await listed(WEEK);
  assert.deepEqual(before, await expected(WEEK));
  assert.ok(before.length >= 40, `only ${before.length} missing`);
  const managers = (await db.query(`select count(distinct manager_person_id)::int as n from missing_time($1, $1::date + 6)`, [WEEK])).rows[0].n;
  assert.ok(managers >= 5, 'the list is not split by project manager');
  // A worker who pre-fills and submits drops off; one who only pre-fills does not.
  const w = await fullyBooked(db);
  await go(server, consultant(w.n), 'psa/prefill_week', { week_of: WEEK, as_of: AS_OF });
  assert.ok((await listed(WEEK)).includes(`${w.worker_number} ${w.code}`), 'drafts alone took the worker off the list');
  await go(server, consultant(w.n), 'psa/submit_timesheet', { week_of: WEEK });
  const after = await listed(WEEK);
  assert.deepEqual(after, before.filter((k) => !k.startsWith(`${w.worker_number} `)));
  assert.deepEqual(after, await expected(WEEK));
  // A week sent but waiting for the project manager (here: its project went on hold after the time was logged) is not
  // missing either.
  const other = (await db.query(`select e.worker_number, p.code from missing_time($1, $1::date + 6) m join employment e on e.id = m.employment_id
    join project p on p.id = m.project_id where e.worker_number <> $2 order by 1 limit 1`, [WEEK, w.worker_number])).rows[0];
  const me = consultant(Number(other.worker_number.slice(4)));
  await go(server, me, 'psa/log_time', { entries: ['2026-11-23', '2026-11-24', '2026-11-25', '2026-11-26', '2026-11-27']
    .map((d) => ({ project_code: other.code, work_date: d, hours: 7.5 })) });
  await db.query(`update project set status = 'on_hold' where code = $1`, [other.code]);
  const sent = await go(server, me, 'psa/submit_timesheet', { week_of: WEEK });
  assert.equal(sent.s.status, 'awaiting_approval');
  assert.ok(!(await listed(WEEK)).some((k) => k.startsWith(`${other.worker_number} `)), 'a week waiting for the PM was listed as missing');
});
