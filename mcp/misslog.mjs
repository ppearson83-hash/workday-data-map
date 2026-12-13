// AI-019 miss log report and draft cases.
//   node mcp/misslog.mjs report <log.jsonl>             counts by tool and normalised query: calls, empty, errors, deepest page
//   node mcp/misslog.mjs draft <log.jsonl> [--top 20]    writes the top misses as draft golden cases (evals/golden/drafts/miss_log.jsonl)
// Input: the map_mcp log lines with miss_log=1 (Workers Logs, exported). The miss log is off unless MCP_MISS_LOG=on.
import { readFileSync, appendFileSync, existsSync, mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';
import { QUERY_ARG } from './server.js';

export function report(lines) {
  const by = new Map();
  for (const l of lines) {
    if (l?.event !== 'map_mcp' || l.miss_log !== 1 || !l.tool) continue;
    const k = `${l.tool}\u0000${l.q ?? ''}`;
    const e = by.get(k) || { tool: l.tool, q: l.q ?? null, calls: 0, empty: 0, errors: 0, max_offset: 0, pages: 0 };
    e.calls++; if (l.outcome === 'empty') e.empty++; if (l.outcome === 'error') e.errors++;
    if (l.offset > 0) e.pages++;
    e.max_offset = Math.max(e.max_offset, l.offset || 0);
    by.set(k, e);
  }
  const rows = [...by.values()];
  const misses = rows.filter(r => r.empty + r.errors > 0 && r.q && !r.q.startsWith('[')).sort((x, y) => (y.empty + y.errors) - (x.empty + x.errors) || x.tool.localeCompare(y.tool) || x.q.localeCompare(y.q));
  return { calls: rows.reduce((s, r) => s + r.calls, 0), by_query: rows, misses };
}

// Draft cases in the evals/golden/cases.jsonl format: origin miss_log, draft true, no expected answer yet, so evals/run.mjs
// does not score them until a person fills in expect and justified_by and moves them into cases.jsonl.
export function drafts(rep, top = 20) {
  // The id is a hash of tool and query, so the same miss keeps its id across runs and two misses never share one.
  return rep.misses.slice(0, top).map(r => ({
    id: `MISS-${createHash('sha256').update(`${r.tool}\u0000${r.q}`).digest('hex').slice(0, 8)}`, module: 'cross', question: `(from miss log) ${r.tool}: "${r.q}"`, origin: 'miss_log', draft: true,
    expect: [], plan: [[r.tool, { [QUERY_ARG[r.tool]]: r.q }]],
    justified_by: null, miss: { tool: r.tool, q: r.q, empty: r.empty, errors: r.errors, calls: r.calls },
  }));
}

const readLines = f => readFileSync(f, 'utf8').split('\n').filter(Boolean).map(l => { try { return JSON.parse(l); } catch { return null; } });

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [cmd, file, ...rest] = process.argv.slice(2);
  if (!['report', 'draft'].includes(cmd) || !file) { console.error('usage: node mcp/misslog.mjs report|draft <log.jsonl> [--top N]'); process.exit(2); }
  const rep = report(readLines(file));
  if (cmd === 'report') console.log(JSON.stringify({ calls: rep.calls, misses: rep.misses, deep_paging: rep.by_query.filter(r => r.pages > 0) }, null, 2));
  else {
    const ti = rest.indexOf('--top'), top = ti >= 0 && Number.isInteger(Number(rest[ti + 1])) ? Number(rest[ti + 1]) : 20;
    const golden = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'evals', 'golden');
    const out = path.join(golden, 'drafts', 'miss_log.jsonl');
    mkdirSync(path.dirname(out), { recursive: true });
    // Append only: drafts someone is filling in, and cases already moved into cases.jsonl, are never written again.
    const have = new Set([...(existsSync(out) ? readLines(out) : []), ...readLines(path.join(golden, 'cases.jsonl'))].map(c => c?.id));
    const fresh = drafts(rep, top).filter(d => !have.has(d.id));
    if (fresh.length) appendFileSync(out, fresh.map(d => JSON.stringify(d)).join('\n') + '\n');
    console.log(`added ${fresh.length} draft cases to ${path.relative(process.cwd(), out)} (not scored until a person sets expect)`);
  }
}
