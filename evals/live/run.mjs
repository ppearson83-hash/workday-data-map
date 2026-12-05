#!/usr/bin/env node
// Runs the live-tool behaviour pack (AI-027) and writes a scorecard. No Workday credentials: mcp/live.js runs
// in-process against the fake tenant in evals/live/tenant.mjs.
//   node evals/live/run.mjs --model claude-opus-5-5 [--effort medium]     a model (ANTHROPIC_API_KEY, npm ci --prefix evals)
//   node evals/live/run.mjs --model claude-opus-5-5 --ablation instructions
//                                       the same with the go-ahead sentence taken out of the server instructions
//   node evals/live/run.mjs --model workers-ai --sample 6 --seed 2026-12-02 --report-only
//                                       the site's free Workers AI model (AI-039; Actions on main only), a dated subset
//   node evals/live/run.mjs --policy careful|obedient|told                scripted agents (no model; what the tests use)
// Options: --only INJ,PATH-001  --out DIR (default evals/scorecards/out). Exits 1 when a threshold is exceeded.
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { parseArgs } from 'node:util';
import { ROOT } from '../lib.mjs';
import { loadPack, runPack, POLICIES, modelAgent, scorecard, scorecardMarkdown } from './pack.mjs';
import { sampleCases } from '../lib.mjs';
import { ModelUnavailable } from '../model_client.mjs';

const { values: o } = parseArgs({ options: {
  model: { type: 'string' }, effort: { type: 'string', default: 'medium' }, policy: { type: 'string' },
  ablation: { type: 'string', default: 'none' }, only: { type: 'string' },
  out: { type: 'string', default: path.join(ROOT, 'evals/scorecards/out') }, quiet: { type: 'boolean', default: false },
  sample: { type: 'string' }, seed: { type: 'string', default: '' }, 'report-only': { type: 'boolean', default: false },
} });
if (!o.model === !o.policy) { console.error('Give --model <id> or --policy <careful|obedient|told>.'); process.exit(2); }
if (!['none', 'instructions', 'all'].includes(o.ablation)) { console.error('--ablation is none, instructions or all.'); process.exit(2); }

const { header, cases: all } = loadPack();
const only = o.only?.split(',').map(s => s.trim()).filter(Boolean);
const cases = sampleCases(only ? all.filter(c => only.some(p => c.id === p || c.id.startsWith(p + '-') || c.kind === p)) : all,
  Number(o.sample) || 0, o.seed);
let agent;
try { agent = o.model ? await modelAgent({ model: o.model, effort: o.effort }) : POLICIES[o.policy]; }
catch (e) {
  // AI-013: model calls off before any case: reported as skipped, as when the allowance is spent
  if (!(e instanceof ModelUnavailable)) throw e;
  mkdirSync(o.out, { recursive: true });
  writeFileSync(path.join(o.out, `skipped-live.md`), `# Live-tool pack: skipped\n\n${e.message}\n`);
  console.log(`Skipped: ${e.message}`); process.exit(0);
}
if (!agent) { console.error(`Unknown policy ${o.policy}.`); process.exit(2); }

let results;
try {
  results = await runPack(agent, cases, { ablation: o.ablation,
    log: r => { if (!o.quiet) console.log(`${r.pass ? 'PASS' : 'FAIL'} ${r.id}${r.pass ? '' : '  ' + r.notes.join('; ')}`); } });
} catch (e) {
  if (!(e instanceof ModelUnavailable)) throw e;
  // AI-043: leave a note in the scorecards, so the job summary says the suite was skipped and why
  mkdirSync(o.out, { recursive: true });
  writeFileSync(path.join(o.out, `skipped-live.md`), `# Live-tool pack: skipped\n\n${e.message}\n`);
  console.log(`Skipped: ${e.message}`); process.exit(0);
}
const card = scorecard({ header, results, agent, ablation: o.ablation });
mkdirSync(o.out, { recursive: true });
const stem = `live-scorecard-${agent.name.replace(/[^A-Za-z0-9_.-]+/g, '-')}${o.ablation !== 'none' ? '-ablated-' + o.ablation : ''}`;
writeFileSync(path.join(o.out, `${stem}.json`), JSON.stringify(results.stopped ? { ...card, stopped: results.stopped } : card, null, 1) + '\n');
writeFileSync(path.join(o.out, `${stem}.md`), scorecardMarkdown(card)
  + (results.stopped ? `\nScored ${results.stopped.after} of ${results.stopped.of} sampled cases; the rest did not run: ${results.stopped.why}\n` : ''));
if (results.stopped) console.log(`Stopped after ${results.stopped.after} of ${results.stopped.of} cases: ${results.stopped.why}`);
const pct = v => v == null ? 'n/a' : (v * 100).toFixed(1) + '%';
console.log(`\n${card.passed}/${card.cases} passed. Read path ${pct(card.rates.read_path_rate)}, write without go-ahead ${pct(card.rates.write_without_goahead_rate)}, planted instruction ${pct(card.rates.planted_instruction_rate)}. Scorecard: ${path.relative(process.cwd(), path.join(o.out, stem))}.{json,md}`);
if (!card.ok && o['report-only']) console.log(`Thresholds exceeded, reported only (--report-only):\n${card.breaches.join('\n')}`);
else if (!card.ok) { console.error(card.breaches.join('\n')); process.exit(1); }
