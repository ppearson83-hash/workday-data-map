#!/usr/bin/env node
// JavaScript twin of backlog/health/score.py (score + explain), same numbers to the last bit:
// Python's half-even round(), compensated float sum() and '{:.0%}' come from pycompat.mjs.
// tests/test_health_conformance.py runs both on the cases of tests/test_health_score.py. Design: backlog/health/SCORE.md.
import { pyErr, pyRound, pySum, pyPercent0 } from './pycompat.mjs';

export const SCORING_VERSION = '1.0';
export const FLOOR = 300, CEIL = 850;
export const PILLAR_WEIGHTS = { config: 0.40, data: 0.35, integration: 0.25 };
export const SEVERITY_WEIGHT = { 1: 1, 2: 2, 3: 4, 4: 7, 5: 10 };
export const STATUS_CREDIT = { green: 1.0, amber: 0.5, red: 0.0 };
export const VALID_STATUS = new Set([...Object.keys(STATUS_CREDIT), 'error', 'skipped']);
const REPEAT_AFTER = 3, REPEAT_MULT = 1.5, MIN_COVERAGE = 0.6;
const CAPS = [[3, 579], [1, 669]];
const BANDS = [[800, 'Exceptional'], [740, 'Very good'], [670, 'Good'], [580, 'Fair'], [FLOOR, 'Poor']];
const PILLARS = Object.keys(PILLAR_WEIGHTS);

export const band = (s) => BANDS.find(([lo]) => s >= lo)[1];
const results = (snap) => snap.results;
const statusOf = (snap, cid, dflt) => {
  const r = Object.hasOwn(results(snap), cid) ? results(snap)[cid] : {};
  return r !== null && Object.hasOwn(r, 'status') ? r.status : dflt;
};
const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

function redStreak(cid, snapshot, history) {
  let n = 0;
  for (const snap of [snapshot, ...[...history].reverse()]) {
    if (statusOf(snap, cid, null) === 'red') n++; else break;
  }
  return n;
}

export function score(catalogue, snapshot, history = []) {
  history = [...history];
  for (const c of catalogue) {
    const sev = c.severity;
    if (!Object.hasOwn(PILLAR_WEIGHTS, c.pillar) || typeof sev !== 'number' || !Number.isInteger(sev) || !Object.hasOwn(SEVERITY_WEIGHT, sev))
      throw pyErr('ValueError', `check ${c.id}: unknown pillar ${JSON.stringify(c.pillar)} or severity ${JSON.stringify(sev)}`);
  }
  for (const [cid, r] of Object.entries(results(snapshot))) {
    const st = r && Object.hasOwn(r, 'status') ? r.status : null;
    if (!VALID_STATUS.has(st)) throw pyErr('ValueError', `check ${cid}: unknown status ${JSON.stringify(st)}`);
  }
  const checks = new Map(catalogue.map((c) => [c.id, c]));
  const pillars = {}, lost = new Map();
  for (const p of PILLARS) {
    const rows = catalogue.filter((c) => c.pillar === p);
    let totalW = 0.0, earned = 0.0, scoredW = 0.0;
    const weights = new Map();
    for (const c of rows) {
      let w = SEVERITY_WEIGHT[c.severity];
      const st = statusOf(snapshot, c.id, 'skipped');
      if (st === 'red' && redStreak(c.id, snapshot, history) >= REPEAT_AFTER) w *= REPEAT_MULT;
      totalW += w;
      if (Object.hasOwn(STATUS_CREDIT, st)) {
        scoredW += w;
        earned += w * STATUS_CREDIT[st];
        weights.set(c.id, [w, STATUS_CREDIT[st]]);
      }
    }
    const health = scoredW ? earned / scoredW : null;
    pillars[p] = { health, coverage: totalW ? scoredW / totalW : 0.0, checks: rows.length, scored: weights.size };
    for (const [cid, [w, credit]] of weights) lost.set(cid, [p, w * (1 - credit) / scoredW]);
  }
  const live = PILLARS.filter((p) => pillars[p].health !== null);
  const pw = pySum(live.map((p) => PILLAR_WEIGHTS[p]));
  const health = pw ? pySum(live.map((p) => PILLAR_WEIGHTS[p] * pillars[p].health)) / pw : 0.0;
  const contrib = new Map([...lost].map(([cid, [p, share]]) => [cid, -(CEIL - FLOOR) * PILLAR_WEIGHTS[p] * share / pw]));
  const present = pySum(PILLARS.filter((p) => pillars[p].checks).map((p) => PILLAR_WEIGHTS[p]));
  const coverage = present ? pySum(PILLARS.map((p) => PILLAR_WEIGHTS[p] * pillars[p].coverage)) / present : 0.0;
  const raw = pyRound(FLOOR + (CEIL - FLOOR) * health);
  const sev5Red = [...checks].filter(([cid, c]) => c.severity === 5 && statusOf(snapshot, cid, null) === 'red').map(([cid]) => cid).sort(cmp);
  const cap = (CAPS.find(([n]) => sev5Red.length >= n) || [0, CEIL])[1];
  const final = Math.min(raw, cap);
  for (const p of PILLARS) pillars[p].score = pillars[p].health === null ? null : pyRound(FLOOR + (CEIL - FLOOR) * pillars[p].health);
  const scored = coverage >= MIN_COVERAGE;
  return {
    run_id: snapshot.run_id ?? null, extracted_at: snapshot.extracted_at ?? null,
    scoring_version: SCORING_VERSION, score: scored ? final : null,
    uncapped: raw, cap: cap < CEIL ? cap : null, capped_by: cap < CEIL ? sev5Red : [],
    band: scored ? band(final) : 'Not scored (coverage too low)',
    coverage: pyRound(coverage, 3), pillars,
    reason_codes: [...contrib].sort((a, b) => a[1] - b[1]).filter(([, v]) => v < 0).slice(0, 4).map(([cid]) => cid),
    contributions: Object.fromEntries([...contrib].map(([k, v]) => [k, pyRound(v, 2)])),
  };
}

/** What moved the score between two extracts, scored with the same catalogue (as score.py explain). */
export function explain(catalogue, prevSnap, curSnap, history = []) {
  history = [...history];
  const a = score(catalogue, prevSnap, history);
  const b = score(catalogue, curSnap, [...history, prevSnap]);
  const ca = a.contributions, cb = b.contributions;
  const moves = [];
  for (const cid of [...new Set([...Object.keys(ca), ...Object.keys(cb)])].sort(cmp)) {
    const d = (Object.hasOwn(cb, cid) ? cb[cid] : 0) - (Object.hasOwn(ca, cid) ? ca[cid] : 0);
    const sa = statusOf(prevSnap, cid, 'skipped'), sb = statusOf(curSnap, cid, 'skipped');
    if (Math.abs(d) >= 0.5 || sa !== sb) moves.push({ check: cid, from: sa, to: sb, points: pyRound(d, 1) + 0.0 });
  }
  moves.sort((x, y) => Math.abs(y.points) - Math.abs(x.points));
  const notes = [];
  if (a.cap !== b.cap) {
    let note = `cap changed from ${a.cap || 'none'} to ${b.cap || 'none'}`;
    const cleared = a.capped_by.filter((c) => !b.capped_by.includes(c)).sort(cmp);
    const added = b.capped_by.filter((c) => !a.capped_by.includes(c)).sort(cmp);
    if (cleared.length) note += `; lifted because ${cleared.join(', ')} no longer red`;
    if (added.length) note += `; set because ${added.join(', ')} turned red`;
    notes.push(note);
  }
  if (Math.abs(a.coverage - b.coverage) >= 0.05)
    notes.push(`coverage moved from ${pyPercent0(a.coverage)} to ${pyPercent0(b.coverage)}, which changes how much the remaining checks weigh`);
  const sa = a.score, sb = b.score, both = sa !== null && sb !== null;
  return { from: sa, to: sb, delta: both ? sb - sa : null, uncapped_delta: both ? b.uncapped - a.uncapped : null, moves, notes };
}

if (typeof process !== 'undefined' && process.argv?.[1] && import.meta.url === `file://${process.argv[1]}`) { // CLI only: never runs when imported
  const fs = await import('node:fs');
  const args = process.argv.slice(2);
  if (args[0] === '--cases') {
    // conformance: [{"fn": "score"|"explain", "args": [...]}] -> [result | {"error": "ValueError"}]
    const cases = JSON.parse(fs.readFileSync(args[1], 'utf8'));
    const out = cases.map(({ fn, args: a }) => { try { return fn === 'score' ? score(...a) : explain(...a); } catch (e) { return { error: e.name }; } });
    process.stdout.write(JSON.stringify(out));
  } else {
    // usage: score.mjs catalogue.json snap1.json [snap2.json ...]  -> time series with explanations (as score.py)
    let cat = JSON.parse(fs.readFileSync(args[0], 'utf8'));
    const snaps = args.slice(1).map((p) => JSON.parse(fs.readFileSync(p, 'utf8')));
    const series = snaps.map((s, i) => { const row = score(cat, s, snaps.slice(0, i)); if (i) row.moved_by = explain(cat, snaps[i - 1], s, snaps.slice(0, i - 1)); return row; });
    process.stdout.write(JSON.stringify(series, null, 1));
  }
}
