// Tenant Health Score (TH-001): health/score.mjs must give exactly the checked-in expectations of
// tests/fixtures/health/score_cases.json, the same file backlog/health/score.py is tested against
// (tests/test_health_score.py), so the two implementations stay in lockstep. "@real" is the trimmed catalogue the
// Worker bundles (health/catalogue.json); Python scores the full backlog/health/checks.json against the same numbers.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { FUNCTIONS, DEFAULT_CONFIG, SCORING_VERSION, DISCLAIMER, score, runRecord, restate, explainRuns, checkParameterSet } from '../../health/score.mjs';
import CATALOGUE from '../../health/catalogue.mjs';
import { simScore, simModel, redRuns } from '../../health/whatif.mjs';
import { pyRound } from '../../health/pycompat.mjs';

const read = (rel) => JSON.parse(fs.readFileSync(new URL(`../../${rel}`, import.meta.url), 'utf8'));
const DOC = read('tests/fixtures/health/score_cases.json');
const REFS = { ...DOC.refs, real: CATALOGUE };
const clone = (x) => JSON.parse(JSON.stringify(x));
const isObj = (x) => x !== null && typeof x === 'object' && !Array.isArray(x);

function merge(base, patch) {
  const out = clone(base);
  for (const [k, v] of Object.entries(patch)) out[k] = isObj(v) && isObj(out[k]) ? merge(out[k], v) : clone(v);
  return out;
}
function resolve(x) {
  if (typeof x === 'string' && x.startsWith('@')) return clone(REFS[x.slice(1)]);
  if (Array.isArray(x)) return x.map(resolve);
  if (isObj(x)) {
    if ('$call' in x) return FUNCTIONS[x.$call.fn](...resolve(x.$call.args));
    if ('$config' in x) return merge(DEFAULT_CONFIG, x.$config);
    if ('$all' in x) {
      const snap = Object.fromEntries(Object.entries(x).filter(([k]) => !k.startsWith('$')));
      snap.results = Object.fromEntries(resolve(x.$of).checks.map((c) => [c.id, { status: x.$all }]));
      for (const [cid, v] of Object.entries(x.$set || {})) {
        if (v === null) delete snap.results[cid]; else snap.results[cid] = typeof v === 'string' ? { status: v } : v;
      }
      return snap;
    }
    return Object.fromEntries(Object.entries(x).map(([k, v]) => [k, resolve(v)]));
  }
  return x;
}
function runCase(c) {
  let out;
  try { out = FUNCTIONS[c.fn](...resolve(c.args)); } catch (e) { return { error: e.name }; }
  out = clone(out);
  return c.only ? Object.fromEntries(c.only.map((k) => [k, out[k]])) : out;
}
const expectOf = (prefix) => {
  const hits = DOC.cases.filter((c) => c.name.startsWith(prefix));
  assert.equal(hits.length, 1, prefix);
  return runCase(hits[0]);
};

for (const c of DOC.cases) {
  // clone() on both sides: Python writes -0.0 for a check that lost nothing, JSON.stringify writes 0
  test(`score fixture: ${c.name}`, () => assert.deepEqual(runCase(c), clone(c.expect)));
}

test('scoring config: the embedded module is health/scoring.json, and the catalogue carries the same version', () => {
  assert.deepEqual(DEFAULT_CONFIG, read('health/scoring.json'));
  assert.equal(SCORING_VERSION, read('backlog/health/checks.json').scoring_version);
  assert.equal(CATALOGUE.checks.length, 87);
  assert.ok(CATALOGUE.checks.every((c) => Array.isArray(c.frameworks) && typeof c.domain === 'string'));
});

test('acceptance: 850 all green, caps at 669 and 579, Not scored under 60%, untested severity-5 capped and listed', () => {
  const green = expectOf('real: all 87 green');
  assert.deepEqual([green.score, green.band, green.coverage, green.catalogue_version, green.scoring_version], [850, 'Exceptional', 1, CATALOGUE.catalogue_version, SCORING_VERSION]);
  assert.equal(expectOf('real: one open severity-5 red').score, 669);
  assert.equal(expectOf('real: three open severity-5 reds').score, 579);
  const thin = expectOf('real: under 60%');
  assert.deepEqual([thin.score, thin.uncapped, thin.band], [null, null, 'Not scored']);
  assert.ok(thin.coverage > 0 && thin.coverage < 0.6);
  const skipped = expectOf('real: all that ran is green but one severity-5 check is skipped');
  assert.ok(skipped.score <= 669);
  assert.deepEqual(skipped.not_tested, [{ check: 'HC-D-014', pillar: 'data', severity: 5, status: 'skipped', reason: 'skipped: no consent or no data source', caps: true }]);
  const mixed = expectOf('real: mixed run');
  assert.ok(mixed.frameworks.some((r) => r.framework === 'SOX 404' && r.failed >= 1 && r.not_tested >= 1 && r.checks === r.tested + r.not_tested));
  assert.match(mixed.not_run.line, /^People and payroll checks not run: Payroll: HC-D-030, HC-D-031\.$/);
  assert.equal(mixed.disclaimer, DISCLAIMER);
});

test('acceptance: changing the config changes the score without touching code', () => {
  const cat = REFS.small, snap = resolve({ $all: 'green', $of: '@small', $set: { D1: 'amber', C2: 'amber' } });
  const cfg = merge(DEFAULT_CONFIG, { scoring_version: '2.0-test', status_credit: { amber: 0.25 } });
  const a = score(cat, snap), b = score(cat, snap, [], cfg);
  assert.ok(b.score < a.score);
  assert.deepEqual([a.scoring_version, b.scoring_version], [SCORING_VERSION, '2.0-test']);
  assert.throws(() => score(cat, snap, [], { ...cfg, pillar_weights: {} }), { name: 'ValueError' });
});

test('acceptance: records carry versions and the parameter set; restating writes a new row and leaves the original', () => {
  const snap = resolve({ $all: 'green', $of: '@small', $set: { C1: 'red' }, run_id: 'r1' });
  const original = runRecord(REFS.small, snap, REFS.p1);
  assert.deepEqual([original.catalogue_version, original.scoring_version, original.restated, original.parameter_set.currency], ['t1', SCORING_VERSION, false, 'GBP']);
  const before = structuredClone(original);
  const byCatalogue = restate(original, REFS.small_v2, null, [], null, '2026-12-02T10:00:00Z');
  const byParams = restate(original, REFS.small, REFS.p2);
  assert.deepEqual(original, before);
  assert.deepEqual([byCatalogue.restated, byCatalogue.catalogue_version, byCatalogue.restates.catalogue_version, byCatalogue.restated_at], [true, 't2', 't1', '2026-12-02T10:00:00Z']);
  assert.notEqual(byCatalogue.results, original.results);
  assert.deepEqual([byParams.restated, byParams.parameter_set.materiality.overall, byParams.restates.parameter_set.materiality.overall], [true, 25000, 50000]);
  const next = runRecord(REFS.small, resolve({ $all: 'green', $of: '@small', run_id: 'r2' }), REFS.p2);
  assert.throws(() => explainRuns(REFS.small, original, next), { name: 'NotComparable' });
  assert.ok(explainRuns(REFS.small, byParams, next).delta > 0);
  for (const bad of [null, {}, { ...REFS.p1, currency: 'gbp' }, { ...REFS.p1, set_by: ' ' }, { ...REFS.p1, set_at: 'yesterday' }, { ...REFS.p1, materiality: { overall: '1' } }])
    assert.throws(() => checkParameterSet(bad), { name: 'ValueError' });
  assert.equal(Object.hasOwn(checkParameterSet({ ...REFS.p1, materiality: { overall: 1, per_company: JSON.parse('{"__proto__": 5}') } }).materiality.per_company, '__proto__'), true);
});

test('scoring stays cheap: the 87-check catalogue with 12 runs of history scores in well under 10 ms', () => {
  const snap = resolve({ $all: 'red', $of: '@real' });
  const history = Array(12).fill(snap);
  score(CATALOGUE, snap, history); // warm up
  const t0 = performance.now();
  for (let i = 0; i < 20; i++) score(CATALOGUE, snap, history);
  const each = (performance.now() - t0) / 20;
  assert.ok(each < 10, `score() took ${each.toFixed(2)} ms`);
});

test('parameter set: per_company is capped in size and key length', () => {
  const base = () => ({ materiality: { overall: 1 }, currency: 'GBP', set_by: 'controller', set_at: '2026-12-01' });
  const fill = (n, key = (i) => `C${i}`) => Object.fromEntries(Array.from({ length: n }, (_, i) => [key(i), 1]));
  const ok = base(); ok.materiality.per_company = fill(200);
  assert.equal(Object.keys(checkParameterSet(ok).materiality.per_company).length, 200);
  const many = base(); many.materiality.per_company = fill(201);
  assert.throws(() => checkParameterSet(many), /at most 200/);
  const long = base(); long.materiality.per_company = { ['x'.repeat(65)]: 1 };
  assert.throws(() => checkParameterSet(long), /up to 64/);
});

// ---- what-if (health/whatif.mjs): the page's own copy of the arithmetic must give the server's numbers exactly.
test('whatif: simScore matches score() on every score fixture case, and on statuses with repeat reds', () => {
  const run = (catalogue, snapshot, history, config) => {
    const cfg = config || DEFAULT_CONFIG, checks = catalogue.checks || catalogue;
    const model = simModel(cfg, checks);
    const statuses = Object.fromEntries(Object.entries(snapshot.results).map(([id, r]) => [id, r.status]));
    const mine = simScore(model.config, model.checks, statuses, redRuns(history || []));
    const theirs = score(catalogue, snapshot, history || [], config || null);
    assert.deepEqual([mine.score, mine.uncapped, mine.cap, mine.band, mine.capped_by, mine.not_tested_cap_by],
      [theirs.score, theirs.uncapped, theirs.cap, theirs.band, theirs.capped_by, theirs.not_tested_cap_by], snapshot.run_id || '');
    assert.equal(pyRound(mine.coverage, 3), theirs.coverage);
    for (const [cid, v] of Object.entries(theirs.contributions)) assert.equal(pyRound(mine.contributions[cid], 2) + 0, v + 0, cid);
    for (const [p, v] of Object.entries(theirs.pillars)) assert.equal(mine.pillars[p], v.score, p);
    return mine;
  };
  let seen = 0;
  for (const c of DOC.cases) {
    if (c.fn !== 'score') continue;
    let args;
    try { args = resolve(c.args); } catch { continue; }
    try { score(args[0], args[1], args[2], args[3]); } catch { continue; } // the ValueError cases have nothing to compare
    run(args[0], args[1], args[2], args[3]);
    seen++;
  }
  assert.ok(seen >= 15, `${seen} score cases compared`);
  // a red open long enough to carry the repeat weight, and snapshots with every status in them
  const ids = CATALOGUE.checks.map((c) => c.id);
  const mix = ['green', 'amber', 'red', 'error', 'skipped'];
  const snapAt = (k) => ({ run_id: 'r' + k, results: Object.fromEntries(ids.map((id, i) => [id, { status: mix[(i * 7 + k) % 5] }])) });
  const red = { run_id: 'allred', results: Object.fromEntries(ids.map((id) => [id, { status: 'red' }])) };
  for (const history of [[], [red], [red, red], [red, red, red], [snapAt(1), red, red, red, red]])
    for (const snap of [red, snapAt(2), snapAt(3)]) run(CATALOGUE, snap, history);
  // stake: the points a check would lose if it turned red, so over a fully green run they add up to the whole scale
  const allGreen = { run_id: 'g', results: Object.fromEntries(ids.map((id) => [id, { status: 'green' }])) };
  const out = run(CATALOGUE, allGreen, []);
  assert.ok(Math.abs(Object.values(out.stake).reduce((t, v) => t + v, 0) - 550) < 1e-9, 'the stake of every check adds up to the whole scale');
});

test('whatif: redRuns counts the trailing red runs of each check', () => {
  const h = (statuses) => ({ results: Object.fromEntries(Object.entries(statuses).map(([id, st]) => [id, { status: st }])) });
  assert.deepEqual(redRuns([]), {});
  assert.deepEqual(redRuns([h({ A: 'red' }), h({ A: 'red' }), h({ A: 'green' })]), {});
  assert.deepEqual(redRuns([h({ A: 'red', B: 'green' }), h({ A: 'red', B: 'red' })]), { A: 2, B: 1 });
  assert.deepEqual(redRuns([h({ A: 'green' }), h({ A: 'error' }), h({ A: 'red' })]), { A: 1 });
});
