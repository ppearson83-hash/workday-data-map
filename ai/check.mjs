#!/usr/bin/env node
// AI-013: lint ai/routing.json against the repo and print where each task class goes.
//   node ai/check.mjs            the table
//   node ai/check.mjs --check    also exit 1 on any lint problem (CI)
//   AI_MODELS=off node ai/check.mjs   what this deployment would do with model calls off
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { CONFIG, lint, modelsOff, route } from './router.mjs';
import { EVAL_MODELS, EVAL_RATES } from '../evals/proxy/eval_model.mjs';
import { DEFAULT_SHARES } from '../nl2sql/budget.mjs';

// The eval suites a class can name: the release suites (evals/release/run.mjs) and the daily packs.
export const SUITES = ['act', 'sql', 'map', 'live', 'nl2sql'];
export const repoAllowed = () => ({ evalModels: EVAL_MODELS, evalRates: EVAL_RATES, shares: DEFAULT_SHARES, suites: SUITES });

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  const problems = lint(CONFIG, repoAllowed());
  for (const p of problems) console.error(`ai/routing.json: ${p}`);
  console.log(`Model calls: ${modelsOff({ env: process.env }) ? 'OFF (every process runs through its form)' : 'on'}`);
  for (const cls of Object.keys(CONFIG.classes)) {
    const r = route(cls, { env: process.env });
    console.log(`  ${cls.padEnd(17)} ${r.off ? `off: ${r.reason}` : `${r.tier}: ${r.model} (${r.provider})`}`);
  }
  console.log(problems.length ? `${problems.length} problem(s).` : 'Lint: clean.');
  if (process.argv.includes('--check') && problems.length) process.exit(1);
}
