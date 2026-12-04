#!/usr/bin/env node
// AI-013: score and cost per task class for every model tier, from a side-by-side release run.
//   node evals/release/run.mjs --models ...     writes release-<suite>-<model>.json per suite and model
//   node evals/release/tiers.mjs [--dir evals/scorecards/out]
// Each routed class names the eval suite that scores it (ai/routing.json "eval"); each tier names a model. For every
// class and tier this reports the suite's score on that model, its tokens, and its cost in Workers AI neurons at the
// tier's rate (the free allowance's unit: 10,000 a day) per scored case. Paid spend is 0 for every tier, so the
// cost that matters is how much of the free allowance a case takes. The chosen tier is marked, so the "why" in
// routing.json can be checked against the numbers. Writes tiers.md and tiers.json beside the cards.
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { ROOT } from '../lib.mjs';
import { CONFIG, evalModelId, tierModels } from '../../ai/router.mjs';

// The routing's eval names and the suite each case file's header names, which is what run.mjs names its cards after.
const header = (f) => JSON.parse(readFileSync(path.join(ROOT, f), 'utf8').split('\n')[0]).suite;
export const SUITE_OF = { act: header('evals/act/cases.jsonl'), sql: header('evals/sql/cases.jsonl') };
// The same name writeRelease (run.mjs) gives a card: release-<header suite>-<model with odd characters as ->.
export const cardFile = (dir, evalName, model) =>
  path.join(dir, `release-${SUITE_OF[evalName] ?? evalName}-${String(model).replace(/[^A-Za-z0-9_.-]+/g, '-')}.json`);
const neurons = (rate, i, o) => (rate ? (i * rate[0] + o * rate[1]) / 1e6 : null);

/** One row per class with an eval suite and per tier with a model; a tier with no card is "not run". */
export function tierRows({ dir, config = CONFIG, read = (f) => (existsSync(f) ? JSON.parse(readFileSync(f, 'utf8')) : null) }) {
  const rows = [];
  for (const [cls, c] of Object.entries(config.classes)) {
    if (!c.eval) continue;
    for (const t of tierModels(config)) {
      const card = read(cardFile(dir, c.eval, evalModelId(t)));
      const row = { class: cls, suite: c.eval, tier: t.tier, model: t.model, chosen: c.tier === t.tier, run: Boolean(card) };
      if (card) {
        const u = card.usage ?? { input_tokens: 0, output_tokens: 0 };
        const n = neurons(t.rate, u.input_tokens, u.output_tokens);
        // Cases the model answered: the sql suite's wall checks run without a model, so they take no neurons
        const answered = Array.isArray(card.results) ? card.results.filter((x) => !x.pending && x.module !== 'wall').length : card.scored;
        Object.assign(row, { date: card.date, score: card.score, passed: card.passed, scored: card.scored, sampled: card.sampled ?? null,
          input_tokens: u.input_tokens, output_tokens: u.output_tokens,
          neurons: n == null ? null : Math.round(n), answered, neurons_per_case: n == null || !answered ? null : Math.round(n / answered), paid_usd: 0 });
      }
      rows.push(row);
    }
    if (c.tier === 'off') rows.push({ class: cls, suite: c.eval, tier: 'off', model: null, chosen: true, run: false, no_model: true });
  }
  return rows;
}

export function tiersMarkdown(rows) {
  const out = ['# Score and cost per task class and model tier (AI-013)', '',
    'From the latest side-by-side release run. Cost is in Workers AI neurons (the free allowance is 10,000 a day); paid spend is 0 for every tier. The chosen tier (ai/routing.json) is marked.', '',
    '| Class | Suite | Tier | Model | Chosen | Score | Cases | Tokens in / out | Neurons | Neurons per case |', '|---|---|---|---|---|---|---|---|---|---|'];
  for (const r of rows) {
    if (r.no_model) { out.push(`| ${r.class} | ${r.suite} | off | no model (form) | yes | | | | 0 | 0 |`); continue; }
    out.push(`| ${r.class} | ${r.suite} | ${r.tier} | ${r.model} | ${r.chosen ? 'yes' : ''} | ${r.run ? `${(r.score * 100).toFixed(1)}%` : 'not run'} | ${r.run ? `${r.passed}/${r.scored}` : ''} | ${r.run ? `${r.input_tokens} / ${r.output_tokens}` : ''} | ${r.run ? r.neurons ?? '' : ''} | ${r.run ? r.neurons_per_case ?? '' : ''} |`);
  }
  if (!rows.some((r) => r.run)) out.push('', 'No tier has a scored run yet: run the evals workflow by hand on main with release_models ticked, after the free allowance resets (00:00 UTC).');
  return out.join('\n') + '\n';
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  const { values: o } = parseArgs({ options: { dir: { type: 'string', default: path.join(ROOT, 'evals/scorecards/out') } } });
  const rows = tierRows({ dir: o.dir });
  const md = tiersMarkdown(rows);
  mkdirSync(o.dir, { recursive: true });
  writeFileSync(path.join(o.dir, 'tiers.md'), md);
  writeFileSync(path.join(o.dir, 'tiers.json'), JSON.stringify({ routing_version: CONFIG.version, rows }, null, 1) + '\n');
  process.stdout.write(md);
}
