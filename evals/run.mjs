#!/usr/bin/env node
// Runs the golden-question eval against a map MCP endpoint and writes a scorecard.
//   node evals/run.mjs                                  scripted run against the in-process server (what CI runs)
//   node evals/run.mjs --endpoint https://.../mcp       scripted run against a deployed endpoint
//   node evals/run.mjs --endpoint URL --model claude-opus-5-5 [--effort medium]
//                                                       a model answers each question with the MCP tools (needs
//                                                       ANTHROPIC_API_KEY and "npm install --prefix evals")
//   node evals/run.mjs --model workers-ai --sample 8 --seed 2026-12-02 --report-only
//                                                       the site's free Workers AI model (AI-039; GitHub Actions on main
//                                                       only, through /api/eval-model), on a dated subset, score reported
//   --trace                                             AI-011: trace each case as an agent run in the core (the
//                                                       PGlite reference database; needs "npm ci --prefix mcp/act"),
//                                                       check every trace is complete and write traces.json
// Options: --only HR-001,FIN --out DIR (default evals/scorecards/out) --min-score 0.95 (default: the suite's)
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { parseArgs } from 'node:util';
import { ROOT, loadCases, localClient, httpClient, runScripted, runModel, scorecard, scorecardMarkdown, sampleCases, priceFor } from './lib.mjs';
import { ModelUnavailable, isLocalModel, isWorkersAiModel, resolveModel } from './model_client.mjs';

const { values: o } = parseArgs({ options: {
  endpoint: { type: 'string' }, model: { type: 'string' }, effort: { type: 'string', default: 'medium' },
  only: { type: 'string' }, out: { type: 'string', default: path.join(ROOT, 'evals/scorecards/out') },
  'min-score': { type: 'string' }, quiet: { type: 'boolean', default: false },
  sample: { type: 'string' }, seed: { type: 'string', default: '' }, 'report-only': { type: 'boolean', default: false },
  trace: { type: 'boolean', default: false },
} });

const { header, cases: all } = loadCases();
const only = o.only?.split(',').map(s => s.trim()).filter(Boolean);
const picked = only ? all.filter(c => only.some(p => c.id === p || c.id.startsWith(p + '-') || c.module === p.toLowerCase())) : all;
const cases = sampleCases(picked, Number(o.sample) || 0, o.seed);
if (!cases.length) { console.error('No cases selected.'); process.exit(2); }

const client = o.endpoint ? httpClient(o.endpoint) : await localClient();
const mode = o.model ? 'model' : 'scripted';
const log = r => { if (!o.quiet) console.log(`${r.pass ? 'PASS' : 'FAIL'} ${r.id}${r.pass ? '' : '  missing: ' + r.missing.join(', ')}`); };
let traced = null;
if (o.trace && mode === 'model') {
  const { openTraceStore } = await import('./trace_store.mjs');
  traced = await openTraceStore({ model: o.model, process: 'eval:map', price: priceFor(o.model, { isFree: isWorkersAiModel(o.model) || isLocalModel(o.model) }),
    model_version: resolveModel(o.model), prompt_version: `map-answer-${header.version ?? 1}`, tools: await client.listTools() });
}
let results;
try {
  results = mode === 'model'
    ? await runModel(client, cases, { model: o.model, effort: o.effort, log, trace: traced?.tracer })
    : await runScripted(client, cases);
} catch (e) {
  if (!(e instanceof ModelUnavailable) && e?.code !== 'MODEL_BUDGET_EXCEEDED') throw e;
  // AI-043: leave a note in the scorecards, so the job summary says the suite was skipped and why
  mkdirSync(o.out, { recursive: true });
  writeFileSync(path.join(o.out, `skipped-map.md`), `# Map eval: skipped\n\n${e.message}\n`);
  console.log(`Skipped: ${e.message}`); process.exit(0);
}
if (mode === 'scripted') results.forEach(log);

const probe = await client.call('find_object', { query: 'worker', limit: 1 });
const card = scorecard({ header, results, endpoint: client.label, mode, model: o.model, map_version: probe.env?.map_version });
mkdirSync(o.out, { recursive: true });
const stem = `scorecard-${mode}${o.model ? '-' + o.model.replace(/[^A-Za-z0-9_.-]+/g, '-') : ''}`;
writeFileSync(path.join(o.out, `${stem}.json`), JSON.stringify(results.stopped ? { ...card, stopped: results.stopped } : card, null, 1) + '\n');
writeFileSync(path.join(o.out, `${stem}.md`), scorecardMarkdown(card) + stoppedNote(results));
if (traced) {
  const t = await traced.report(results);
  writeFileSync(path.join(o.out, `${stem}-traces.json`), JSON.stringify(t, null, 1) + '\n');
  console.log(`Traces: ${t.traces.length} runs for ${results.length} cases, ${t.problems.length} problems; spend against budget: ${t.budget_used ?? 'no tenant budget'}.`);
  if (t.problems.length) { console.error(t.problems.join('\n')); process.exit(1); }
}

if (results.stopped) console.log(`Stopped after ${results.stopped.after} of ${results.stopped.of} cases: ${results.stopped.why}`);
const min = Number(o['min-score'] ?? header.min_score ?? 0);
console.log(`\n${card.passed}/${card.cases} passed (${(card.score * 100).toFixed(1)}%), ${card.tool_calls.per_question} tool calls per question. Scorecard: ${path.relative(process.cwd(), path.join(o.out, stem))}.{json,md}`);
if (card.score < min && o['report-only']) console.log(`Score ${card.score} is below the suite minimum ${min}; reported only (--report-only).`);
else if (card.score < min) { console.error(`Score ${card.score} is below the minimum ${min}.`); process.exit(1); }

// AI-046: a run cut short by the allowance or the pack's slice says so under its scorecard.
function stoppedNote(r) {
  return r.stopped ? `\nScored ${r.stopped.after} of ${r.stopped.of} sampled cases; the rest did not run: ${r.stopped.why}\n` : '';
}

// AI-043: --trace opens PGlite, which keeps node alive after the last line; the daily job then sat until its
// 30-minute timeout and the live and SQL packs never ran (2026-12-08 to 12-13). End the process explicitly.
process.exit(0);
