#!/usr/bin/env node
// JavaScript twin of backlog/health/score.py (score, explain, run records, restatement), same numbers to the last bit:
// Python's half-even round(), compensated float sum() and '{:.0%}' come from pycompat.mjs.
// Both score the shared cases in tests/fixtures/health/score_cases.json (tests/test_health_score.py and
// mcp/test/score.test.js); tests/test_health_conformance.py also runs both on generated cases. Design: backlog/health/SCORE.md.
// Weights, caps and thresholds come from health/scoring.json, embedded as scoring.mjs by pipeline/health_modules.py
// (no file system at runtime); pass another config object to score with other numbers.
import { pyErr, pyEq, pyRound, pySum, pyPercent0 } from './pycompat.mjs';
import DEFAULT_CONFIG from './scoring.mjs';

export { DEFAULT_CONFIG };
export const SCORING_VERSION = DEFAULT_CONFIG.scoring_version;
const CREDIT_KEYS = ['green', 'amber', 'red'];
const NOT_TESTED = ['error', 'skipped'];
export const VALID_STATUS = new Set([...CREDIT_KEYS, ...NOT_TESTED]);
export const DISCLAIMER = 'This score is a diagnostic of the checks that ran. It is not an audit opinion.';
export const NOT_SCORED = 'Not scored';
const REASONS = { skipped: 'skipped: no consent or no data source', error: 'error: the query failed', none: 'no result in this run' };
const CURRENCY_RE = /^[A-Z]{3}$/;
export const SET_AT_RE = /^[0-9]{4}-[0-9]{2}-[0-9]{2}(T[0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]{1,6})?)?(Z|[+-][0-9]{2}:[0-9]{2})?)?$/;

const isDict = (x) => x !== null && typeof x === 'object' && !Array.isArray(x);
const isNum = (x) => typeof x === 'number' && Number.isFinite(x);
const isInt = (x) => typeof x === 'number' && Number.isInteger(x);
const isText = (x) => typeof x === 'string' && x.trim().length > 0;
const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
const clone = (x) => JSON.parse(JSON.stringify(x));

/** Throws ValueError when the config is not usable; returns it unchanged otherwise (as score.py check_config). */
export function checkConfig(cfg) {
  const need = (ok, what) => { if (!ok) throw pyErr('ValueError', `scoring config: ${what}`); };
  need(isDict(cfg), 'must be an object');
  need(isText(cfg.scoring_version), 'scoring_version must be a non-empty string');
  const sc = cfg.scale;
  need(isDict(sc) && isNum(sc.floor) && isNum(sc.ceil) && sc.floor < sc.ceil, 'scale needs floor < ceil');
  for (const key of ['pillar_weights', 'severity_weights']) {
    const w = cfg[key];
    need(isDict(w) && Object.keys(w).length > 0 && Object.values(w).every((v) => isNum(v) && v > 0), `${key} must be positive numbers`);
  }
  const cr = cfg.status_credit;
  need(isDict(cr) && pyEq(Object.keys(cr).sort(cmp), [...CREDIT_KEYS].sort(cmp)) && Object.values(cr).every((v) => isNum(v) && v >= 0 && v <= 1),
    'status_credit needs green, amber and red between 0 and 1');
  const rp = cfg.repeat;
  need(isDict(rp) && isInt(rp.after) && rp.after >= 1 && isNum(rp.multiplier) && rp.multiplier >= 1, 'repeat needs after >= 1 and multiplier >= 1');
  need(isNum(cfg.min_coverage) && cfg.min_coverage >= 0 && cfg.min_coverage <= 1, 'min_coverage must be between 0 and 1');
  const caps = cfg.caps;
  need(isDict(caps) && isInt(caps.severity), 'caps.severity must be an integer');
  for (const key of ['red', 'not_tested'])
    need(Array.isArray(caps[key]) && caps[key].every((r) => isDict(r) && isInt(r.at_least) && r.at_least >= 1 && isNum(r.cap)), `caps.${key} must be a list of {at_least, cap}`);
  const bands = cfg.bands;
  need(Array.isArray(bands) && bands.length > 0 && bands.every((b) => isDict(b) && isNum(b.min) && isText(b.name)), 'bands must be a list of {min, name}');
  need(Math.min(...bands.map((b) => b.min)) <= sc.floor, 'the lowest band must start at or below the floor');
  const fams = cfg.framework_families;
  need(Array.isArray(fams) && fams.every((f) => isDict(f) && isText(f.name) && Array.isArray(f.prefixes) && f.prefixes.every(isText)), 'framework_families must be a list of {name, prefixes}');
  need(isText(cfg.other_frameworks), 'other_frameworks must be a non-empty string');
  const nr = cfg.not_run;
  need(isDict(nr) && isText(nr.title) && Array.isArray(nr.groups) && nr.groups.every((g) => isDict(g) && isText(g.label) && Array.isArray(g.domains)), 'not_run needs a title and groups of {label, domains}');
  return cfg;
}

const checked = new WeakSet([checkConfig(DEFAULT_CONFIG)]);
function configOf(config) {
  if (config === undefined || config === null) return DEFAULT_CONFIG;
  if (!isDict(config) || !checked.has(config)) { checkConfig(config); checked.add(config); } // validate each config object once
  return config;
}
/** [catalogue_version or null, checks] from {catalogue_version, checks} or a bare list of checks. */
const catalogueOf = (catalogue) => (Array.isArray(catalogue) ? [null, catalogue] : [catalogue.catalogue_version ?? null, catalogue.checks]);

export function band(s, config = null) {
  const cfg = configOf(config);
  return [...cfg.bands].sort((a, b) => b.min - a.min).find((b) => s >= b.min).name;
}
const resultOf = (snap, cid) => (Object.hasOwn(snap.results, cid) ? snap.results[cid] : null);
const statusOf = (snap, cid, dflt) => {
  const r = resultOf(snap, cid);
  return isDict(r) && Object.hasOwn(r, 'status') ? r.status : dflt;
};

function redStreak(cid, snapshot, history) {
  let n = 0;
  for (const snap of [snapshot, ...[...history].reverse()]) {
    if (statusOf(snap, cid, null) === 'red') n++; else break;
  }
  return n;
}
const capOf = (rules, n, ceil) => Math.min(...rules.filter((r) => n >= r.at_least).map((r) => r.cap), ceil);

export function score(catalogue, snapshot, history = [], config = null) {
  const cfg = configOf(config);
  let catalogueVersion;
  [catalogueVersion, catalogue] = catalogueOf(catalogue);
  history = [...(history || [])];
  const FLOOR = cfg.scale.floor, CEIL = cfg.scale.ceil;
  const PW = cfg.pillar_weights, SW = cfg.severity_weights, CREDIT = cfg.status_credit;
  const PILLARS = Object.keys(PW);
  for (const c of catalogue) {
    const sev = c.severity;
    if (!Object.hasOwn(PW, c.pillar) || !isInt(sev) || !Object.hasOwn(SW, String(sev)))
      throw pyErr('ValueError', `check ${c.id}: unknown pillar ${JSON.stringify(c.pillar)} or severity ${JSON.stringify(sev)}`);
  }
  for (const [cid, r] of Object.entries(snapshot.results)) {
    if (!isDict(r) || !VALID_STATUS.has(Object.hasOwn(r, 'status') ? r.status : null)) throw pyErr('ValueError', `check ${cid}: unknown status`);
  }
  const checks = new Map(catalogue.map((c) => [c.id, c]));
  const pillars = {}, lost = new Map();
  for (const p of PILLARS) {
    const rows = catalogue.filter((c) => c.pillar === p);
    let totalW = 0.0, earned = 0.0, scoredW = 0.0;
    const weights = new Map();
    for (const c of rows) {
      let w = SW[String(c.severity)];
      const st = statusOf(snapshot, c.id, 'skipped');
      if (st === 'red' && redStreak(c.id, snapshot, history) >= cfg.repeat.after) w *= cfg.repeat.multiplier;
      totalW += w;
      if (Object.hasOwn(CREDIT, st)) {
        scoredW += w;
        earned += w * CREDIT[st];
        weights.set(c.id, [w, CREDIT[st]]);
      }
    }
    const health = scoredW ? earned / scoredW : null;
    pillars[p] = { health, coverage: totalW ? scoredW / totalW : 0.0, checks: rows.length, scored: weights.size };
    for (const [cid, [w, credit]] of weights) lost.set(cid, [p, w * (1 - credit) / scoredW]);
  }
  const live = PILLARS.filter((p) => pillars[p].health !== null);
  const pw = pySum(live.map((p) => PW[p]));
  const health = pw ? pySum(live.map((p) => PW[p] * pillars[p].health)) / pw : 0.0;
  // points each check lost versus a perfect pass, on the score scale, using the same re-weighting as health
  const contrib = new Map([...lost].map(([cid, [p, share]]) => [cid, -(CEIL - FLOOR) * PW[p] * share / pw]));
  const present = pySum(PILLARS.filter((p) => pillars[p].checks).map((p) => PW[p]));
  const coverage = present ? pySum(PILLARS.map((p) => PW[p] * pillars[p].coverage)) / present : 0.0;
  const scored = coverage >= cfg.min_coverage;
  const raw = pyRound(FLOOR + (CEIL - FLOOR) * health);

  // caps: an open top-severity red, and a top-severity check that was not tested, both stop the score looking good
  const top = cfg.caps.severity;
  const topIds = [...checks].filter(([, c]) => c.severity === top).map(([cid]) => cid).sort(cmp);
  const topRed = topIds.filter((cid) => statusOf(snapshot, cid, null) === 'red');
  const topUntested = topIds.filter((cid) => NOT_TESTED.includes(statusOf(snapshot, cid, 'skipped')));
  const redCap = capOf(cfg.caps.red, topRed.length, CEIL);
  const untestedCap = capOf(cfg.caps.not_tested, topUntested.length, CEIL);
  const cap = Math.min(redCap, untestedCap);
  const final = Math.min(raw, cap);

  const notTested = [];
  for (const cid of [...checks.keys()].sort((a, b) => checks.get(b).severity - checks.get(a).severity || cmp(a, b))) {
    const r = resultOf(snapshot, cid);
    const st = r !== null ? r.status : null;
    if (st !== null && Object.hasOwn(CREDIT, st)) continue;
    let reason = REASONS[st ?? 'none'];
    if (r !== null && isText(r.detail)) reason += ` (${r.detail})`;
    const c = checks.get(cid);
    notTested.push({ check: cid, pillar: c.pillar, severity: c.severity, status: st ?? 'skipped', reason, caps: c.severity === top && untestedCap < CEIL });
  }

  for (const p of PILLARS) pillars[p].score = pillars[p].health === null || !scored ? null : pyRound(FLOOR + (CEIL - FLOOR) * pillars[p].health);
  return {
    run_id: snapshot.run_id ?? null, extracted_at: snapshot.extracted_at ?? null,
    catalogue_version: catalogueVersion, scoring_version: cfg.scoring_version,
    score: scored ? final : null, uncapped: scored ? raw : null,
    cap: cap < CEIL ? cap : null,
    capped_by: redCap < CEIL ? topRed : [],
    not_tested_cap_by: untestedCap < CEIL ? topUntested : [],
    band: scored ? band(final, cfg) : NOT_SCORED,
    coverage: pyRound(coverage, 3), pillars,
    reason_codes: [...contrib].sort((a, b) => a[1] - b[1] || cmp(a[0], b[0])).filter(([, v]) => v < 0).slice(0, 4).map(([cid]) => cid),
    contributions: Object.fromEntries([...contrib].map(([k, v]) => [k, pyRound(v, 2)])),
    not_tested: notTested, frameworks: frameworksOf(cfg, catalogue, snapshot),
    not_run: notRunOf(cfg, catalogue, snapshot), disclaimer: DISCLAIMER,
  };
}

/** Per framework family: checks mapped to it, tested (green, amber or red), passed, amber, failed, not tested. */
function frameworksOf(cfg, catalogue, snapshot) {
  const names = [...cfg.framework_families.map((f) => f.name), cfg.other_frameworks];
  const rows = new Map(names.map((n) => [n, { framework: n, checks: 0, tested: 0, passed: 0, amber: 0, failed: 0, not_tested: 0 }]));
  const field = { green: 'passed', amber: 'amber', red: 'failed' };
  for (const c of catalogue) {
    const hit = new Set();
    for (const fw of c.frameworks || []) {
      const fams = cfg.framework_families.filter((f) => f.prefixes.some((p) => String(fw).startsWith(p))).map((f) => f.name);
      for (const n of fams.length ? fams : [cfg.other_frameworks]) hit.add(n);
    }
    const st = statusOf(snapshot, c.id, 'skipped');
    for (const n of hit) {
      const row = rows.get(n);
      row.checks++;
      if (NOT_TESTED.includes(st)) row.not_tested++; else { row.tested++; row[field[st]]++; }
    }
  }
  return names.map((n) => rows.get(n)).filter((r) => r.checks);
}

/** The people and payroll checks that were not run, as groups and as one line of text. */
function notRunOf(cfg, catalogue, snapshot) {
  const groups = cfg.not_run.groups.map((g) => ({
    label: g.label,
    checks: catalogue.filter((c) => g.domains.includes(c.domain) && NOT_TESTED.includes(statusOf(snapshot, c.id, 'skipped'))).map((c) => c.id).sort(cmp),
  }));
  const parts = groups.filter((g) => g.checks.length).map((g) => `${g.label}: ${g.checks.join(', ')}`);
  return { groups, line: `${cfg.not_run.title}: ${parts.length ? parts.join('; ') : 'none'}.` };
}

/** What moved the score between two extracts, scored with the same catalogue (as score.py explain). */
export function explain(catalogue, prevSnap, curSnap, history = [], config = null) {
  history = [...(history || [])];
  const a = score(catalogue, prevSnap, history, config);
  const b = score(catalogue, curSnap, [...history, prevSnap], config);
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
    for (const [key, gone, came] of [['capped_by', 'no longer red', 'turned red'], ['not_tested_cap_by', 'now tested', 'not tested']]) {
      const cleared = a[key].filter((c) => !b[key].includes(c)).sort(cmp);
      const added = b[key].filter((c) => !a[key].includes(c)).sort(cmp);
      if (cleared.length) note += `; lifted because ${cleared.join(', ')} ${gone}`;
      if (added.length) note += `; set because ${added.join(', ')} ${came}`;
    }
    notes.push(note);
  }
  if (Math.abs(a.coverage - b.coverage) >= 0.05)
    notes.push(`coverage moved from ${pyPercent0(a.coverage)} to ${pyPercent0(b.coverage)}, which changes how much the remaining checks weigh`);
  const sa = a.score, sb = b.score, both = sa !== null && sb !== null;
  return { from: sa, to: sb, delta: both ? sb - sa : null, uncapped_delta: both ? b.uncapped - a.uncapped : null, moves, notes };
}

// ---- parameter sets, run records and restatement (as score.py) ----

/** The parameter set a run used: {materiality: {overall, per_company: {company: amount}}, currency, set_by, set_at}.
 *  Returns a clean copy; ValueError when malformed. */
export const PER_COMPANY_MAX = 200;
export const COMPANY_KEY_MAX = 64;
export function checkParameterSet(p) {
  const bad = (what) => { throw pyErr('ValueError', `parameter set: ${what}`); };
  if (!isDict(p)) bad('must be an object');
  const m = p.materiality;
  if (!isDict(m) || !isNum(m.overall) || m.overall < 0) bad('materiality.overall must be a number >= 0');
  const per = m.per_company === undefined ? {} : m.per_company;
  if (!isDict(per) || !Object.entries(per).every(([k, v]) => isText(k) && isNum(v) && v >= 0)) bad('materiality.per_company must map company to a number >= 0');
  if (Object.keys(per).length > PER_COMPANY_MAX || Object.keys(per).some((k) => [...k].length > COMPANY_KEY_MAX)) bad(`materiality.per_company allows at most ${PER_COMPANY_MAX} companies with names up to ${COMPANY_KEY_MAX} characters`);
  if (typeof p.currency !== 'string' || !CURRENCY_RE.test(p.currency)) bad('currency must be a three-letter code');
  if (!isText(p.set_by) || p.set_by.length > 120) bad('set_by must say who set it');
  if (typeof p.set_at !== 'string' || !SET_AT_RE.test(p.set_at)) bad('set_at must be an ISO date or date-time');
  const perOut = Object.create(null);
  for (const k of Object.keys(per).sort(cmp)) perOut[k] = per[k];
  return { materiality: { overall: m.overall, per_company: { ...perOut } }, currency: p.currency, set_by: p.set_by, set_at: p.set_at };
}

/** True when two parameter sets give comparable runs: same materiality (overall and per company) and currency.
 *  Who set it and when do not change the numbers. Two missing sets are the same; one missing is not. */
export function sameParameterSet(a, b) {
  if (a === null || a === undefined || b === null || b === undefined) return (a ?? null) === null && (b ?? null) === null;
  return pyEq(a.materiality, b.materiality) && a.currency === b.currency;
}

/** One stored run: versions, parameter set, the results as stored and their score. */
export function runRecord(catalogue, snapshot, parameterSet, history = [], config = null) {
  const [version] = catalogueOf(catalogue);
  if (!isText(version)) throw pyErr('ValueError', 'run record: the catalogue must carry catalogue_version');
  const params = checkParameterSet(parameterSet);
  const s = score(catalogue, snapshot, history, config);
  return { run_id: snapshot.run_id ?? null, extracted_at: snapshot.extracted_at ?? null,
    catalogue_version: version, scoring_version: s.scoring_version, parameter_set: params,
    restated: false, restates: null, restated_at: null, results: clone(snapshot.results), score: s };
}

/** Re-score a stored run from its stored results under another catalogue, scoring config or parameter set.
 *  Returns a new record marked restated; `record` is not changed. The caller stores both rows. */
export function restate(record, catalogue, parameterSet = null, history = [], config = null, restatedAt = null) {
  const snapshot = { run_id: record.run_id ?? null, extracted_at: record.extracted_at ?? null, results: record.results };
  const next = runRecord(catalogue, snapshot, parameterSet === null || parameterSet === undefined ? record.parameter_set : parameterSet, history, config);
  next.restated = true;
  next.restates = { catalogue_version: record.catalogue_version, scoring_version: record.scoring_version, parameter_set: clone(record.parameter_set) };
  next.restated_at = restatedAt ?? null;
  return next;
}

/** explain() for two run records. Refuses (NotComparable) to compare runs that are not like for like. */
export function explainRuns(catalogue, prevRecord, curRecord, history = [], config = null) {
  const cfg = configOf(config);
  if (!sameParameterSet(prevRecord.parameter_set, curRecord.parameter_set))
    throw pyErr('NotComparable', "the two runs used different parameter sets: restate one under the other's parameter set first");
  const [version] = catalogueOf(catalogue);
  for (const r of [prevRecord, curRecord])
    if ((r.catalogue_version ?? null) !== version || (r.scoring_version ?? null) !== cfg.scoring_version)
      throw pyErr('NotComparable', 'a run was scored under another catalogue or scoring version: restate it first');
  return explain(catalogue, prevRecord, curRecord, history, config);
}

export const FUNCTIONS = { score, explain, run_record: runRecord, restate, explain_runs: explainRuns };

if (typeof process !== 'undefined' && process.argv?.[1] && import.meta.url === `file://${process.argv[1]}`) { // CLI only: never runs when imported
  const fs = await import('node:fs');
  const args = process.argv.slice(2);
  if (args[0] === '--cases') {
    // conformance: [{"fn": one of FUNCTIONS, "args": [...]}] -> [result | {"error": "ValueError"}]
    const cases = JSON.parse(fs.readFileSync(args[1], 'utf8'));
    const out = cases.map(({ fn, args: a }) => { try { return FUNCTIONS[fn](...a); } catch (e) { return { error: e.name }; } });
    process.stdout.write(JSON.stringify(out));
  } else {
    // usage: score.mjs catalogue.json snap1.json [snap2.json ...]  -> time series with explanations (as score.py)
    let cat = JSON.parse(fs.readFileSync(args[0], 'utf8'));
    const snaps = args.slice(1).map((p) => JSON.parse(fs.readFileSync(p, 'utf8')));
    const series = snaps.map((s, i) => { const row = score(cat, s, snaps.slice(0, i)); if (i) row.moved_by = explain(cat, snaps[i - 1], s, snaps.slice(0, i - 1)); return row; });
    process.stdout.write(JSON.stringify(series, null, 1));
  }
}
