import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { JOBS, dueJobs, dispatchDue, TICK_MINUTES } from './dispatch.mjs';

const at = (iso) => Date.parse(iso);

test('each job fires exactly once a day (or once a week) across all ticks', () => {
  for (const day of ['2026-12-07', '2026-12-08']) { // a Monday and a Tuesday
    const fired = {};
    const id = (j) => j.workflow + (j.hourly ? ':hourly' : '');
    for (let m = 0; m < 24 * 60; m += TICK_MINUTES) {
      for (const j of dueJobs(at(`${day}T00:00:00Z`) + m * 60_000)) fired[id(j)] = (fired[id(j)] || 0) + 1;
    }
    for (const j of JOBS) {
      const want = j.hourly ? 24 : j.dow === undefined || new Date(day).getUTCDay() === j.dow ? 1 : 0;
      assert.equal(fired[id(j)] || 0, want, `${day} ${id(j)}`);
    }
  }
});

test('the 05:30 tick dispatches the 05:17 job; evals runs at 00:23, just after the AI allowance resets (AI-044)', () => {
  assert.deepEqual(dueJobs(at('2026-12-08T05:30:00Z')).map((j) => j.workflow), ['tenant-daily.yml']);
  assert.deepEqual(dueJobs(at('2026-12-08T00:30:00Z')).map((j) => j.workflow), ['evals.yml']);
});

test('the hourly tenant snapshot fires at :47 with the hourly input (TH-031)', () => {
  const due = dueJobs(at('2026-12-08T13:00:00Z'));
  assert.deepEqual(due.map((j) => [j.workflow, j.inputs]), [['tenant-daily.yml', { frequency: 'hourly' }]]);
  assert.equal(dueJobs(at('2026-12-08T13:45:00Z')).filter((j) => j.hourly).length, 0);
});

test('times match the cron lines in the workflows', () => {
  for (const j of JOBS) {
    const wf = fs.readFileSync(new URL(`../workflows/${j.workflow}`, import.meta.url), 'utf8');
    if (j.hourly) {
      assert.ok(wf.includes(`cron: '${j.minute} * * * *'`), `${j.workflow} has an hourly cron line`);
      continue;
    }
    const m = wf.match(/cron:\s*'(\d+) (\d+) \* \* (\S+)'/);
    assert.ok(m, `${j.workflow} has a cron line`);
    assert.equal(+m[1], j.minute); assert.equal(+m[2], j.hour);
    assert.equal(m[3] === '*' ? undefined : +m[3], j.dow, j.workflow);
  }
});

test('no token: nothing is called', async () => {
  let calls = 0;
  assert.deepEqual(await dispatchDue({}, at('2026-12-08T05:30:00Z'), async () => { calls++; }), []);
  assert.equal(calls, 0);
});

test('dispatches on main with the token, and reports only status', async () => {
  const seen = [];
  const out = await dispatchDue({ GH_DISPATCH_TOKEN: 'x' }, at('2026-12-08T04:30:00Z'), async (url, init) => {
    seen.push({ url, body: JSON.parse(init.body), auth: init.headers.Authorization });
    return { status: 204 };
  });
  assert.deepEqual(out, [{ workflow: 'leave-accrue.yml', status: 204 }]);
  assert.match(seen[0].url, /actions\/workflows\/leave-accrue\.yml\/dispatches$/);
  assert.deepEqual(seen[0].body, { ref: 'main' });
  assert.equal(seen[0].auth, 'Bearer x');
});

test('evals is dispatched with daily=true (AI-043)', async () => {
  const seen = [];
  await dispatchDue({ GH_DISPATCH_TOKEN: 'x' }, at('2026-12-08T00:30:00Z'), async (url, init) => { seen.push(JSON.parse(init.body)); return { status: 204 }; });
  assert.deepEqual(seen, [{ ref: 'main', inputs: { daily: 'true' } }]);
});

test('a failed dispatch does not stop the others in the tick', async () => {
  let n = 0;
  const two = [{ workflow: 'a.yml', hour: 5, minute: 17 }, { workflow: 'b.yml', hour: 5, minute: 23 }];
  const out = await dispatchDue({ GH_DISPATCH_TOKEN: 'x' }, at('2026-12-08T05:30:00Z'), async () => {
    if (n++ === 0) throw new Error('connection reset');
    return { status: 204 };
  }, two);
  assert.deepEqual(out, [{ workflow: 'a.yml', error: 'connection reset' }, { workflow: 'b.yml', status: 204 }]);
});
