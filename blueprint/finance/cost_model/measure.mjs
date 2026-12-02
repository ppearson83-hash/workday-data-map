#!/usr/bin/env node
// AI-012: measured model use per process, for the FIN-004 running-cost model.
//   node blueprint/finance/cost_model/measure.mjs           write measured.json
//   node blueprint/finance/cost_model/measure.mjs --check   fail when measured.json is stale
// Runs the AI-011 traced reference runs (mcp/act/trace_demo.mjs) in a throwaway reference database, then groups
// agent_run by process: runs, and input and output tokens per run. build.py sets these beside the assumed figures
// in model_calls.json and flags a difference over the tolerance. The reference runs use a stand-in model, so the
// figures measure the tracing path, not a real model (meta.stand_in: true, so build.py shows them but does not
// compare them); real traces replace them once runs record them.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { openReferenceDb } from '../../../mcp/act/db.mjs';
import { runDemo } from '../../../mcp/act/trace_demo.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.join(HERE, 'measured.json');

export async function measure() {
  const db = await openReferenceDb();
  try {
    await runDemo(db);
    const rows = (await db.query(`select process, count(*)::int as runs,
        round(avg(input_tokens))::int as input_tokens_per_run, round(avg(output_tokens))::int as output_tokens_per_run
      from agent_run where process is not null group by process order by process`)).rows;
    return {
      meta: {
        item: 'AI-012',
        stand_in: true,
        measured_from: 'reference runs with a stand-in model (mcp/act/trace_demo.mjs); measures the tracing path, not a real model',
        how_to_refresh: 'node blueprint/finance/cost_model/measure.mjs, then python3 blueprint/finance/cost_model/build.py',
      },
      processes: Object.fromEntries(rows.map((r) => [r.process,
        { runs: r.runs, input_tokens_per_run: r.input_tokens_per_run, output_tokens_per_run: r.output_tokens_per_run }])),
    };
  } finally { await db.close(); }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const text = JSON.stringify(await measure(), null, 1) + '\n';
  if (process.argv.includes('--check')) {
    if (!fs.existsSync(OUT) || fs.readFileSync(OUT, 'utf8') !== text) {
      console.error('Stale: measured.json. Run node blueprint/finance/cost_model/measure.mjs, then build.py');
      process.exit(1);
    }
    console.log('measured.json up to date');
  } else {
    fs.writeFileSync(OUT, text);
    console.log(text);
  }
}
