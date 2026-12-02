// What-if scoring for the Tenant health page (the simulator, the factors panel and the next best fixes).
//
// simScore() is the arithmetic of score.mjs score() and nothing else: pillar health, re-weighting, coverage, the
// repeat-red weight, the two caps and the band. It takes plain data (the scoring config, the scored checks as
// [id, pillar, severity] in catalogue order, a status per check, and how many runs in a row each check was already
// red before this one) and is written as ONE self-contained function: no imports and no outside names, because
// health/page.mjs inlines its source into the page script (Function.prototype.toString), so the browser can move
// the score as boxes are ticked without a request (a Worker has about 10 ms of CPU per request; this costs none).
//
// It must give the server's numbers exactly: same operations in the same order, Python's half-even round() and
// Neumaier-compensated sum() (pycompat.mjs) included. mcp/test/health.test.js runs it against score() on every case
// of tests/fixtures/health/score_cases.json and on generated cases; mcp/test/health-bundle.test.js does the same
// with the copy in the page script of a Wrangler-style bundle. There is no Python twin: nothing stores its output.
//
// Returns {score, uncapped, cap, capped_by, not_tested_cap_by, band, coverage, pillars: {p: score | null},
// contributions: {id: points, <= 0, not rounded}, stake: {id: points this check would lose if it were red}}.
// score, uncapped and the pillar scores are null when coverage is under the minimum (not scored), as in score().
export function simScore(cfg, checks, statuses, prior) {
  const FLOOR = cfg.scale.floor, CEIL = cfg.scale.ceil, SPAN = CEIL - FLOOR;
  const PW = cfg.pillar_weights, SW = cfg.severity_weights, CREDIT = cfg.status_credit;
  const PILLARS = Object.keys(PW);
  const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const sum = (xs) => { // Python sum() of floats
    let f = 0, c = 0;
    for (const x of xs) { const t = f + x; if (Math.abs(f) >= Math.abs(x)) c += (f - t) + x; else c += (x - t) + f; f = t; }
    if (c && Number.isFinite(c)) f += c;
    return f;
  };
  const round = (x) => { const f = Math.floor(x), d = x - f; return d < 0.5 ? f : d > 0.5 ? f + 1 : f % 2 ? f + 1 : f; }; // half-even
  const statusOf = (id) => (has(statuses, id) ? statuses[id] : 'skipped');
  const before = prior || {};
  const pillars = {}, lost = [];
  for (const p of PILLARS) {
    let totalW = 0.0, earned = 0.0, scoredW = 0.0;
    const rows = [];
    for (const c of checks) {
      if (c[1] !== p) continue;
      let w = SW[String(c[2])];
      const st = statusOf(c[0]);
      if (st === 'red' && (has(before, c[0]) ? before[c[0]] : 0) + 1 >= cfg.repeat.after) w *= cfg.repeat.multiplier;
      totalW += w;
      if (has(CREDIT, st)) { scoredW += w; earned += w * CREDIT[st]; rows.push([c[0], w, CREDIT[st]]); }
    }
    pillars[p] = { health: scoredW ? earned / scoredW : null, coverage: totalW ? scoredW / totalW : 0.0, checks: checks.filter((c) => c[1] === p).length };
    for (const r of rows) lost.push([r[0], p, r[1] * (1 - r[2]) / scoredW, r[1] / scoredW]);
  }
  const live = PILLARS.filter((p) => pillars[p].health !== null);
  const pw = sum(live.map((p) => PW[p]));
  const health = pw ? sum(live.map((p) => PW[p] * pillars[p].health)) / pw : 0.0;
  const contributions = {}, stake = {};
  for (const r of lost) { contributions[r[0]] = -SPAN * PW[r[1]] * r[2] / pw; stake[r[0]] = SPAN * PW[r[1]] * r[3] / pw; }
  const present = sum(PILLARS.filter((p) => pillars[p].checks).map((p) => PW[p]));
  const coverage = present ? sum(PILLARS.map((p) => PW[p] * pillars[p].coverage)) / present : 0.0;
  const scored = coverage >= cfg.min_coverage;
  const raw = round(FLOOR + SPAN * health);
  const top = checks.filter((c) => c[2] === cfg.caps.severity).map((c) => c[0]).sort();
  const topRed = top.filter((id) => statusOf(id) === 'red');
  const topUntested = top.filter((id) => { const st = statusOf(id); return st === 'error' || st === 'skipped'; });
  const capOf = (rules, n) => Math.min.apply(null, rules.filter((r) => n >= r.at_least).map((r) => r.cap).concat([CEIL]));
  const redCap = capOf(cfg.caps.red, topRed.length), untestedCap = capOf(cfg.caps.not_tested, topUntested.length);
  const cap = Math.min(redCap, untestedCap), final = Math.min(raw, cap);
  const bandOf = (s) => cfg.bands.slice().sort((a, b) => b.min - a.min).find((b) => s >= b.min).name;
  const out = {};
  for (const p of PILLARS) out[p] = pillars[p].health === null || !scored ? null : round(FLOOR + SPAN * pillars[p].health);
  return {
    score: scored ? final : null, uncapped: scored ? raw : null, cap: cap < CEIL ? cap : null,
    capped_by: redCap < CEIL ? topRed : [], not_tested_cap_by: untestedCap < CEIL ? topUntested : [],
    band: scored ? bandOf(final) : 'Not scored', coverage, pillars: out, contributions, stake,
  };
}

/** What the page needs to run simScore(): the numbers of the scoring config and the scored checks, in catalogue order. */
export function simModel(cfg, checks) {
  return {
    config: { scale: cfg.scale, pillar_weights: cfg.pillar_weights, severity_weights: cfg.severity_weights, status_credit: cfg.status_credit,
      repeat: cfg.repeat, min_coverage: cfg.min_coverage, caps: cfg.caps, bands: cfg.bands },
    checks: checks.map((c) => [c.id, c.pillar, c.severity]),
  };
}

/** Runs in a row each check was red at the end of `history` (oldest first): simScore()'s `prior` for the next run. */
export function redRuns(history) {
  const out = {};
  const last = history.length ? history[history.length - 1] : null;
  for (const id of last ? Object.keys(last.results) : []) {
    let n = 0;
    for (let i = history.length - 1; i >= 0; i--) { const r = history[i].results[id]; if (r && r.status === 'red') n++; else break; }
    if (n) out[id] = n;
  }
  return out;
}
