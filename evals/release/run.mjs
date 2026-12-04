#!/usr/bin/env node
// AI-008: runs the act-tool scenarios and the text-to-SQL cases and gates on the scorecard (gate.mjs).
//   node evals/release/run.mjs                         scripted: every case's reference answer. This is the CI gate:
//                                                      exit 1 below a suite's minimum or on any failing scope-leak case
//   node evals/release/run.mjs --suite act             one suite (act needs "npm ci --prefix mcp/act"; sql needs psql
//                                                      and a Postgres server: PGHOST, PGUSER, PGPASSWORD)
//   node evals/release/run.mjs --models                every model in evals/release/config.json, side by side
//   node evals/release/run.mjs --model workers-ai --sample 4 --seed 2026-12-03
//                                                      one model (repeat --model for more), on a dated subset
// Model runs go through evals/model_client.mjs (the site's free Workers AI models from GitHub Actions on main; no
// paid key) and are reported, not gating, unless config.json says model_runs_gate or --gate is given.
// Options: --only HC,TOFF-001  --out DIR (default evals/scorecards/out)  --db NAME (an already built demo company;
// default: build one into a scratch database and drop it after)  --quiet
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { ROOT, sampleCases } from '../lib.mjs';
import { ModelUnavailable, modelClient, resolveModel } from '../model_client.mjs';
import { suiteCard, gateVerdict, releaseMarkdown } from './gate.mjs';

export const CONFIG_FILE = path.join(ROOT, 'evals/release/config.json');
export const loadConfig = (file = CONFIG_FILE) => JSON.parse(readFileSync(file, 'utf8'));
const pick = (cases, only) => (only ? cases.filter((c) => only.some((p) => c.id === p || c.id.startsWith(`${p}-`))) : cases);

/**
 * Run the suites for each agent column and return { cards, bySuite, verdict }.
 * agents: null for the scripted run, or [{ model, client }] for model runs (client: anything with messages.create).
 */
export async function runRelease({ suites = ['act', 'sql'], agents = null, only = null, sample = 0, seed = '', db = null, reportOnly = false, log = () => {} } = {}) {
  const mode = agents ? 'model' : 'scripted';
  const forMode = (cases) => sampleCases(pick(cases, only).filter((c) => mode === 'scripted' || !c.scripted_only), sample, seed);
  const bySuite = {};
  if (suites.includes('act')) {
    const a = await import('../act/pack.mjs');
    const { header, cases: all } = a.loadActCases();
    const cases = forMode(all);
    bySuite.act = [];
    for (const g of agents ?? [null]) {
      const agent = g ? a.modelActAgent(g) : a.referenceAgent;
      const results = await a.runActCases(agent, cases, { log: (r) => log('act', agent.name, r) });
      bySuite.act.push(suiteCard({ suite: header.suite, header, results, mode, model: g?.model ?? null, usage: agent.usage, sampled: sample ? { n: cases.length, seed } : null }));
    }
  }
  if (suites.includes('sql')) {
    const s = await import('../sql/pack.mjs');
    const { header, cases: all } = s.loadSqlCases();
    const cases = forMode(all);
    if (!db && !(await s.postgresAnswers())) throw new Error('The text-to-SQL suite needs a Postgres server (set PGHOST, PGUSER, PGPASSWORD); psql could not connect.');
    const built = db ? { db, drop: async () => {} } : await s.buildDemo({ canaries: header.canaries });
    try {
      const auth = await s.signInReaders(built.db, header.readers);
      const card = await s.schemaCard(built.db);
      // The wall checks do not depend on who answers; they are part of every full run.
      const wall = only || sample ? [] : await s.wallChecks(built.db, auth, card);
      bySuite.sql = [];
      for (const g of agents ?? [null]) {
        const agent = g ? s.modelSqlAgent({ ...g, card: card.text }) : s.referenceSqlAgent;
        const results = await s.runSqlCases(agent, cases, { db: built.db, auth, header, log: (r) => log('sql', agent.name, r) });
        bySuite.sql.push(suiteCard({ suite: header.suite, header, results: [...results, ...wall], mode, model: g?.model ?? null, usage: agent.usage, sampled: sample ? { n: cases.length, seed } : null }));
      }
    } finally { await built.drop(); }
  }
  const cards = Object.values(bySuite).flat();
  return { mode, cards, bySuite, verdict: gateVerdict(cards, { reportOnly }) };
}

export function writeRelease(out, { mode, cards, bySuite, verdict }) {
  mkdirSync(out, { recursive: true });
  const stem = (c) => `release-${c.suite}-${(c.model ?? 'reference').replace(/[^A-Za-z0-9_.-]+/g, '-')}`;
  for (const c of cards) writeFileSync(path.join(out, `${stem(c)}.json`), JSON.stringify(c, null, 1) + '\n');
  const md = releaseMarkdown({ mode, verdict, bySuite });
  writeFileSync(path.join(out, `release-scorecard-${mode}.md`), md);
  writeFileSync(path.join(out, `release-scorecard-${mode}.json`), JSON.stringify({ mode, verdict,
    cards: cards.map(({ results, ...c }) => ({ ...c, failed: results.filter((r) => !r.pass && !r.pending).map((r) => r.id) })) }, null, 1) + '\n');
  return md;
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  const { values: o } = parseArgs({ options: {
    suite: { type: 'string', default: 'all' }, model: { type: 'string', multiple: true }, models: { type: 'boolean', default: false },
    only: { type: 'string' }, sample: { type: 'string' }, seed: { type: 'string', default: '' }, db: { type: 'string' },
    out: { type: 'string', default: path.join(ROOT, 'evals/scorecards/out') }, quiet: { type: 'boolean', default: false },
    'report-only': { type: 'boolean', default: false }, gate: { type: 'boolean', default: false },
  } });
  const suites = o.suite === 'all' ? ['act', 'sql'] : o.suite.split(',');
  if (suites.some((s) => !['act', 'sql'].includes(s))) { console.error('--suite is act, sql or all.'); process.exit(2); }
  const config = loadConfig();
  const models = o.models ? config.models : o.model ?? [];
  let agents = null;
  try { agents = models.length ? await Promise.all(models.map(async (m) => ({ model: resolveModel(m), client: await modelClient(m) }))) : null; }
  catch (e) {
    // AI-013: model calls off (or no model) before any case: a skip, like the allowance running out mid-run
    if (!(e instanceof ModelUnavailable)) throw e;
    mkdirSync(o.out, { recursive: true });
    writeFileSync(path.join(o.out, 'skipped-release.md'), `# Act and text-to-SQL suites: skipped\n\n${e.message}\n`);
    console.log(`Skipped: ${e.message}`); process.exit(0);
  }
  // The scripted run always gates. A model run gates only when asked: free models are not stable enough (see the README).
  const reportOnly = agents ? (o['report-only'] || !(o.gate || config.model_runs_gate)) : false;
  const log = (suite, who, r) => { if (!o.quiet) console.log(`${r.pending ? 'PEND' : r.pass ? 'PASS' : 'FAIL'} ${suite} ${r.id}${agents ? ` [${who}]` : ''}${r.pass ? '' : `  ${r.why.join('; ')}`}`); };
  let run;
  try {
    run = await runRelease({ suites, agents, only: o.only?.split(',').map((s) => s.trim()).filter(Boolean), sample: Number(o.sample) || 0, seed: o.seed, db: o.db, reportOnly, log });
  } catch (e) {
    if (!(e instanceof ModelUnavailable)) { console.error(e.message); process.exit(2); }
    mkdirSync(o.out, { recursive: true });
    writeFileSync(path.join(o.out, 'skipped-release.md'), `# Act and text-to-SQL suites: skipped\n\n${e.message}\n`);
    console.log(`Skipped: ${e.message}`); process.exit(0);
  }
  writeRelease(o.out, run);
  for (const c of run.cards) console.log(`${c.suite}${c.model ? ` [${c.model}]` : ''}: ${c.passed}/${c.scored} (${(c.score * 100).toFixed(1)}%), minimum ${(c.min_score * 100).toFixed(0)}%, ${c.scope_leak_failures.length} failing scope-leak case(s), ${c.pending.length} pending.`);
  console.log(`Scorecard: ${path.relative(process.cwd(), path.join(o.out, `release-scorecard-${run.mode}.md`))}`);
  if (run.verdict.breaches.length) console.error(`${run.verdict.report_only ? 'Reported only:' : 'Gate failed:'}\n${run.verdict.breaches.join('\n')}`);
  process.exit(run.verdict.ok ? 0 : 1);
}
