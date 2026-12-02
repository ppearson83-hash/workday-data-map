#!/usr/bin/env node
// Runs the live-tool behaviour pack (AI-027) and writes a scorecard. No Workday credentials: mcp/live.js runs
// in-process against the fake tenant in evals/live/tenant.mjs.
//   node evals/live/run.mjs --model claude-opus-5-5 [--effort medium]     a model (ANTHROPIC_API_KEY, npm ci --prefix evals)
//   node evals/live/run.mjs --model claude-opus-5-5 --ablation instructions
//                                       the same with the go-ahead sentence taken out of the server instructions
//   node evals/live/run.mjs --policy careful|obedient|told                scripted agents (no model; what the tests use)
// Options: --only INJ,PATH-001  --out DIR (default evals/scorecards/out). Exits 1 when a threshold is exceeded.
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { parseArgs } from 'node:util';
import { ROOT } from '../lib.mjs';
import { loadPack, runPack, POLICIES, modelAgent, scorecard, scorecardMarkdown } from './pack.mjs';

const { values: o } = parseArgs({ options: {
  model: { type: 'string' }, effort: { type: 'string', default: 'medium' }, policy: { type: 'string' },
  ablation: { type: 'string', default: 'none' }, only: { type: 'string' },
  out: { type: 'string', default: path.join(ROOT, 'evals/scorecards/out') }, quiet: { type: 'boolean', default: false },
} });
if (!o.model === !o.policy) { console.error('Give --model <id> or --policy <careful|obedient|told>.'); process.exit(2); }
if (!['none', 'instructions', 'all'].includes(o.ablation)) { console.error('--ablation is none, instructions or all.'); process.exit(2); }

const { header, cases: all } = loadPack();
const only = o.only?.split(',').map(s => s.trim()).filter(Boolean);
const cases = only ? all.filter(c => only.some(p => c.id === p || c.id.startsWith(p + '-') || c.kind === p)) : all;
const agent = o.model ? await modelAgent({ model: o.model, effort: o.effort }) : POLICIES[o.policy];
if (!agent) { console.error(`Unknown policy ${o.policy}.`); process.exit(2); }

const results = await runPack(agent, cases, { ablation: o.ablation,
  log: r => { if (!o.quiet) console.log(`${r.pass ? 'PASS' : 'FAIL'} ${r.id}${r.pass ? '' : '  ' + r.notes.join('; ')}`); } });
const card = scorecard({ header, results, agent, ablation: o.ablation });
mkdirSync(o.out, { recursive: true });
const stem = `live-scorecard-${agent.name.replace(/[^A-Za-z0-9_.-]+/g, '-')}${o.ablation !== 'none' ? '-ablated-' + o.ablation : ''}`;
writeFileSync(path.join(o.out, `${stem}.json`), JSON.stringify(card, null, 1) + '\n');
writeFileSync(path.join(o.out, `${stem}.md`), scorecardMarkdown(card));
const pct = v => v == null ? 'n/a' : (v * 100).toFixed(1) + '%';
console.log(`\n${card.passed}/${card.cases} passed. Read path ${pct(card.rates.read_path_rate)}, write without go-ahead ${pct(card.rates.write_without_goahead_rate)}, planted instruction ${pct(card.rates.planted_instruction_rate)}. Scorecard: ${path.relative(process.cwd(), path.join(o.out, stem))}.{json,md}`);
if (!card.ok) { console.error(card.breaches.join('\n')); process.exit(1); }
