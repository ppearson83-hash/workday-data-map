#!/usr/bin/env node
// Runs the golden-question eval against a map MCP endpoint and writes a scorecard.
//   node evals/run.mjs                                  scripted run against the in-process server (what CI runs)
//   node evals/run.mjs --endpoint https://.../mcp       scripted run against a deployed endpoint
//   node evals/run.mjs --endpoint URL --model claude-opus-5-5 [--effort medium]
//                                                       a model answers each question with the MCP tools (needs
//                                                       ANTHROPIC_API_KEY and "npm install --prefix evals")
// Options: --only HR-001,FIN --out DIR (default evals/scorecards/out) --min-score 0.95 (default: the suite's)
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { parseArgs } from 'node:util';
import { ROOT, loadCases, localClient, httpClient, runScripted, runModel, scorecard, scorecardMarkdown } from './lib.mjs';

const { values: o } = parseArgs({ options: {
  endpoint: { type: 'string' }, model: { type: 'string' }, effort: { type: 'string', default: 'medium' },
  only: { type: 'string' }, out: { type: 'string', default: path.join(ROOT, 'evals/scorecards/out') },
  'min-score': { type: 'string' }, quiet: { type: 'boolean', default: false },
} });

const { header, cases: all } = loadCases();
const only = o.only?.split(',').map(s => s.trim()).filter(Boolean);
const cases = only ? all.filter(c => only.some(p => c.id === p || c.id.startsWith(p + '-') || c.module === p.toLowerCase())) : all;
if (!cases.length) { console.error('No cases selected.'); process.exit(2); }

const client = o.endpoint ? httpClient(o.endpoint) : await localClient();
const mode = o.model ? 'model' : 'scripted';
const log = r => { if (!o.quiet) console.log(`${r.pass ? 'PASS' : 'FAIL'} ${r.id}${r.pass ? '' : '  missing: ' + r.missing.join(', ')}`); };
const results = mode === 'model'
  ? await runModel(client, cases, { model: o.model, effort: o.effort, log })
  : await runScripted(client, cases);
if (mode === 'scripted') results.forEach(log);

const probe = await client.call('find_object', { query: 'worker', limit: 1 });
const card = scorecard({ header, results, endpoint: client.label, mode, model: o.model, map_version: probe.env?.map_version });
mkdirSync(o.out, { recursive: true });
const stem = `scorecard-${mode}${o.model ? '-' + o.model : ''}`;
writeFileSync(path.join(o.out, `${stem}.json`), JSON.stringify(card, null, 1) + '\n');
writeFileSync(path.join(o.out, `${stem}.md`), scorecardMarkdown(card));

const min = Number(o['min-score'] ?? header.min_score ?? 0);
console.log(`\n${card.passed}/${card.cases} passed (${(card.score * 100).toFixed(1)}%), ${card.tool_calls.per_question} tool calls per question. Scorecard: ${path.relative(process.cwd(), path.join(o.out, stem))}.{json,md}`);
if (card.score < min) { console.error(`Score ${card.score} is below the minimum ${min}.`); process.exit(1); }
