// Golden-question eval for the map MCP (AI-003): case loading, MCP clients, id extraction and scoring.
// No npm dependencies. Model mode (run.mjs --model) uses evals/model_client.mjs: the free Workers AI model
// (--model workers-ai, AI-039), or Claude through @anthropic-ai/sdk from evals/node_modules when a key is given.
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
export const CASES_FILE = path.join(ROOT, 'evals/golden/cases.jsonl');
export const MODULES = ['hr', 'psa', 'finance', 'cross', 'negative'];
export const ORIGINS = ['hand-written', 'persona_run', 'miss_log'];
// Typed references follow kb/kb-contract.md ("<kind>:<canonical id>"). `target:` is eval-only: a table of the
// free system's target schema, as compare_to_target_schema returns it.
export const REF_KINDS = ['table', 'bp', 'op', 'domain', 'group', 'target'];
export const MAX_PAGES = 30; // per scripted call; a chain page holds ~8-40 rows (half since AI-019 sends structuredContent too), so this covers every chain in the map

// ---------- cases ----------
export function loadCases(file = CASES_FILE) {
  const lines = readFileSync(file, 'utf8').split('\n').filter(l => l.trim() && !l.startsWith('//'));
  const [header, ...rows] = lines.map(l => JSON.parse(l));
  if (!header.suite) throw new Error(`${file}: first line must be the suite header ({"suite": ..., "version": ...})`);
  return { header, cases: rows };
}

export function parseRef(ref) {
  const i = ref.indexOf(':');
  if (i < 1) throw new Error(`Bad typed reference "${ref}"`);
  const kind = ref.slice(0, i), id = ref.slice(i + 1);
  if (!REF_KINDS.includes(kind)) throw new Error(`Unknown reference kind "${kind}" in "${ref}"`);
  return { kind, id };
}
// op ids resolve case-insensitively (kb-contract.md); everything else is exact.
export const normRef = ref => { const { kind, id } = parseRef(ref); return `${kind}:${kind === 'op' ? id.toLowerCase() : id}`; };

// ---------- MCP clients ----------
// Local: calls mcp/server.js in-process through its JSON-RPC handler, so the same code path as HTTP.
export async function localClient({ wrap } = {}) {
  const { handleRpc, TOOLS } = await import('../mcp/server.js');
  let id = 0;
  const rpc = async (method, params) => handleRpc({ jsonrpc: '2.0', id: ++id, method, params });
  return makeClient(rpc, 'local:mcp/server.js', wrap, TOOLS);
}
export function httpClient(url, { wrap, headers = {} } = {}) {
  let id = 0;
  const rpc = async (method, params) => {
    for (let attempt = 0; ; attempt++) {
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'content-type': 'application/json', accept: 'application/json, text/event-stream', ...headers },
        body: JSON.stringify({ jsonrpc: '2.0', id: ++id, method, params }),
      });
      if (res.status === 429 && attempt < 5) { // the map MCP allows 60 requests a minute per client
        const wait = Number(res.headers.get('retry-after'));
        await new Promise(r => setTimeout(r, 1000 * (Number.isFinite(wait) && wait > 0 ? wait : 5)));
        continue;
      }
      const text = await res.text();
      if (!res.ok) throw new Error(`${url}: HTTP ${res.status} ${text.slice(0, 200)}`);
      // Streamable HTTP may answer with a single SSE event
      if (!/^\s*[[{]/.test(text)) { // Streamable HTTP may answer with SSE: take the event that carries our response
        const events = text.split(/\r?\n\r?\n/).map(e => e.split(/\r?\n/).filter(l => l.startsWith('data:')).map(l => l.slice(5).trim()).join('\n')).filter(Boolean);
        const msgs = events.map(e => { try { return JSON.parse(e); } catch { return null; } }).filter(m => m && 'id' in m && ('result' in m || 'error' in m));
        if (!msgs.length) throw new Error(`${url}: no JSON-RPC response in the event stream`);
        return msgs[msgs.length - 1];
      }
      return JSON.parse(text);
    }
  };
  return makeClient(rpc, url, wrap);
}
function makeClient(rpc, label, wrap = (tool, env) => env, tools) {
  return {
    label,
    async listTools() { return tools ?? (await rpc('tools/list', {})).result.tools; },
    // Returns { ok, env, text, bytes }. A tool error (isError) is ok:false with its message in text.
    async call(tool, args) {
      let r;
      try { r = await rpc('tools/call', { name: tool, arguments: args }); }
      catch (e) { return { ok: false, transport: true, text: `transport: ${e.message}`, bytes: 0 }; } // fails the case, not the run
      if (r.error) return { ok: false, transport: true, text: r.error.message, bytes: 0 };
      const text = r.result.content?.[0]?.text ?? '';
      const bytes = Buffer.byteLength(text);
      if (r.result.isError) return { ok: false, text, bytes };
      let env; try { env = JSON.parse(text); } catch { return { ok: false, text: `Not a JSON envelope: ${text.slice(0, 200)}`, bytes }; }
      env = wrap(tool, env);
      return { ok: true, env, text: JSON.stringify(env), bytes };
    },
  };
}

// ---------- id extraction ----------
// Every typed reference a tool envelope's rows name. The subject is left out on purpose: it can echo the input
// (trace_chain puts the raw start in subject.op_id), so an answer must come from rows.
export function refsOf(env) {
  const out = new Set();
  const add = (kind, v) => { if (typeof v === 'string' && v) out.add(normRef(`${kind}:${v}`)); };
  const fromObj = o => {
    if (!o || typeof o !== 'object') return;
    add('table', o.table_id); add('table', o.table); add('table', o.workday_table);
    for (const t of o.table_ids ?? []) add('table', t);
    add('bp', o.bp_id); add('op', o.op_id); add('domain', o.domain); add('domain', o.policy_domain);
    add('group', o.group); add('target', o.target_table);
    if (o.kind === 'table') add('table', o.id);
    for (const d of Array.isArray(o.domains) ? o.domains : []) add('domain', d);
  };
  for (const r of env.rows ?? []) fromObj(r);
  return out;
}
// A negative case passes when no call found the name: a tool error ("Nothing ... matches", "Unknown ..."),
// or rows of which none is an exact or prefix match.
// Anything else (a transport or JSON-RPC error, an unknown tool, rows without a `match` field) fails the case,
// so a broken endpoint cannot score the negatives for free.
const isHit = r => r.match === 'exact' || r.match === 'prefix';
const NOT_FOUND = /^(Nothing in the chain matches|Unknown |No target table)/;

// ---------- scripted run ----------
// Runs each case's reference tool calls (paging to the end, up to MAX_PAGES) and checks the expected ids appear.
// It scores the server and its data, not a model: tool calls and bytes are what an ideal agent would spend.
export async function runScripted(client, cases) {
  const results = [];
  for (const c of cases) {
    const t0 = Date.now();
    const seen = new Set(); let calls = 0, bytes = 0, found = false, answered = false, unscorable = false; const errors = [];
    for (const [tool, args] of c.plan) {
      let cursor, pages = 0;
      do {
        const r = await client.call(tool, cursor ? { ...args, cursor } : args);
        calls++; bytes += r.bytes;
        if (!r.ok) {
          errors.push(`${tool}: ${r.text.slice(0, 160)}`);
          if (!r.transport && NOT_FOUND.test(r.text)) answered = true; else unscorable = true;
          break;
        }
        answered = true;
        const rows = r.env.rows ?? [];
        for (const ref of refsOf(r.env)) seen.add(ref);
        if (tool === 'find_object' && rows.some(x => !('match' in x))) unscorable = true;
        if (rows.some(isHit)) found = true;
        cursor = r.env.next_cursor; pages++;
      } while (cursor && pages < MAX_PAGES);
    }
    let pass, missing = [];
    if (c.negative) {
      pass = answered && !found && !unscorable;
      if (found) missing = ['(answer must say the object does not exist, but a tool found a match)'];
      else if (!pass) missing = ['(no usable not-found answer from the tools)'];
    } else {
      missing = c.expect.filter(e => !seen.has(normRef(e)));
      pass = missing.length === 0;
    }
    results.push({ id: c.id, module: c.module, pass, missing, errors, tool_calls: calls, response_bytes: bytes,
      est_tokens: Math.ceil(bytes / 4), input_tokens: 0, output_tokens: 0, ms: Date.now() - t0 });
  }
  return results;
}

// ---------- model run ----------
// Gives a Claude model the MCP tools, asks the question, and scores the final structured answer.
export const ANSWER_INSTRUCTIONS = `You answer questions about Workday using the map tools. Use the tools; do not answer from memory.
Finish with one fenced JSON block and nothing after it:
\`\`\`json
{"exists": true, "ids": ["table:<table_id>", "bp:<bp_id>", "op:<Service.Operation>", "domain:<domain name>", "group:<group name>", "target:<target table>"]}
\`\`\`
"ids" lists every id that answers the question, in exactly the form the tools return them (bp_id snake_case, op_id Service.Operation).
If the business process, operation or object the question names does not exist in Workday, answer {"exists": false, "ids": []}.`;

export function parseAnswer(text) {
  const blocks = [...text.matchAll(/```(?:json)?\s*([\s\S]*?)```/g)];
  const raw = blocks.length ? blocks[blocks.length - 1][1] : text.slice(text.lastIndexOf('{'));
  try { const a = JSON.parse(raw.trim()); return { exists: a.exists !== false, ids: Array.isArray(a.ids) ? a.ids : [] }; }
  catch { return null; }
}

// trace (AI-011): a tracer from mcp/act/trace.mjs; each case becomes one traced agent run (model calls budget-checked,
// tool calls timed and counted, outcome passed or failed). anthropic: a model client to use instead of modelClient().
export async function runModel(client, cases, { model = 'claude-opus-5-5', effort = 'medium', maxTurns = 8, log = () => {}, trace = null, anthropic: given = null } = {}) {
  const { modelClient } = await import('./model_client.mjs'); // Claude (own key) or the free Workers AI model (AI-039)
  const base = given ?? await modelClient(model);
  const tools = (await client.listTools()).map(t => ({ name: t.name, description: t.description, input_schema: t.inputSchema }));
  const results = [];
  for (const c of cases) {
    const t0 = Date.now();
    let run = null;
    try {
    run = trace ? await trace.start(c.id) : null;
    const anthropic = run ? run.wrapModel(base) : base;
    const messages = [{ role: 'user', content: c.question }];
    let calls = 0, bytes = 0, inTok = 0, outTok = 0, final = '', stop = '', toolErrors = 0;
    for (let turn = 0; turn < maxTurns; turn++) {
      const resp = await anthropic.messages.create({
        model, max_tokens: 16000, system: ANSWER_INSTRUCTIONS, tools, messages,
        output_config: { effort },
      });
      inTok += (resp.usage.input_tokens ?? 0) + (resp.usage.cache_read_input_tokens ?? 0) + (resp.usage.cache_creation_input_tokens ?? 0);
      outTok += resp.usage.output_tokens ?? 0;
      stop = resp.stop_reason;
      messages.push({ role: 'assistant', content: resp.content });
      if (resp.stop_reason !== 'tool_use') {
        final = resp.content.filter(b => b.type === 'text').map(b => b.text).join('\n');
        break;
      }
      const toolResults = [];
      for (const b of resp.content.filter(b => b.type === 'tool_use')) {
        const r = run ? await run.tool(b.name, () => client.call(b.name, b.input ?? {})) : await client.call(b.name, b.input ?? {});
        calls++; bytes += r.bytes; if (!r.ok) toolErrors++;
        toolResults.push({ type: 'tool_result', tool_use_id: b.id, content: r.text, is_error: !r.ok });
      }
      messages.push({ role: 'user', content: toolResults });
    }
    const answer = parseAnswer(final);
    let pass = false, missing = [], extra = [], unread = [];
    if (!answer) missing = [`(no parseable JSON answer; stop_reason ${stop})`];
    else if (c.negative) { pass = answer.exists === false; if (!pass) missing = ['(answer should say the object does not exist)']; }
    else {
      const got = new Set(answer.ids.flatMap(i => { try { return [normRef(i)]; } catch { unread.push(String(i)); return []; } }));
      missing = c.expect.filter(e => !got.has(normRef(e)));
      const want = new Set(c.expect.map(normRef));
      extra = [...got].filter(g => !want.has(g));
      // Listing everything seen is not an answer: more than twice the expected ids plus two fails the case.
      pass = answer.exists && missing.length === 0 && got.size <= 2 * want.size + 2;
      if (missing.length === 0 && !pass) missing = [`(answer lists ${got.size} ids for ${want.size} expected)`];
    }
    const r = { id: c.id, module: c.module, pass, missing, extra_ids: extra, errors: [], tool_calls: calls, response_bytes: bytes,
      est_tokens: Math.ceil(bytes / 4), input_tokens: inTok, output_tokens: outTok, ms: Date.now() - t0, tool_errors: toolErrors,
      // AI-043: what the model actually answered, so a failure can be put down to a cause (catalogue ids only)
      stop_reason: stop, answer_exists: answer ? answer.exists : null, answer_ids: answer ? answer.ids.slice(0, 20).map(String) : null, unread_ids: unread.slice(0, 20),
      answer_excerpt: pass ? undefined : final.slice(-400) };
    r.cause = pass ? null : failureCause(r, c);
    if (run) { await run.finish(pass ? 'passed' : 'failed'); r.trace_run_id = run.id; }
    log(r); results.push(r);
    } catch (e) {
      if (run) await run.finish(e?.code === 'MODEL_BUDGET_EXCEEDED' ? 'budget_refused' : 'error').catch(() => {});
      // AI-046: the allowance or this pack's slice ran out part way: score the cases already finished, and say why
      // the rest did not run. With none finished it is a skip, as before.
      if (results.length && e?.name === 'ModelUnavailable') { results.stopped = { after: results.length, of: cases.length, why: e.message }; break; }
      throw e;
    }
  }
  return results;
}

// AI-043: one cause per failed case, so a scorecard says why the score is low and not only which cases failed.
export const CAUSES = {
  turn_limit: 'Still calling tools when the turn limit ran out',
  no_json: 'Final answer had no JSON block',
  said_missing: 'Said the object does not exist',
  negative_wrong: 'Gave ids for something that does not exist',
  empty_ids: 'JSON answer with no ids',
  unread_ids: 'Ids not in kind:id form (for example a bare name)',
  wrong_ids: 'Ids in the right form, none of them expected',
  partial: 'Some expected ids, not all',
  too_many: 'Listed far more ids than asked for',
  tool_error: 'A tool call failed and no answer followed',
};
export function failureCause(r, c = {}) {
  if (r.pass) return null;
  if (r.errors?.length || (r.tool_errors && r.answer_ids == null)) return 'tool_error';
  if (r.answer_ids == null) return r.stop_reason === 'tool_use' ? 'turn_limit' : 'no_json';
  if (c.negative) return 'negative_wrong';
  if (r.answer_exists === false) return 'said_missing';
  if (r.missing?.[0]?.startsWith('(answer lists')) return 'too_many';
  const expected = (c.expect ?? []).length;
  const missed = (r.missing ?? []).length;
  if (expected && missed < expected) return 'partial';
  if (!r.answer_ids.length) return 'empty_ids';
  if (r.unread_ids?.length === r.answer_ids.length) return 'unread_ids';
  return 'wrong_ids';
}

// ---------- scorecard ----------
// USD per million input / output tokens (Claude API list prices, 2026-11). Cache reads are counted at the input
// price and cache writes (about 1.25x) are not marked up, so this is an estimate. Unknown models get no cost.
export const PRICES = { 'claude-opus-5-5': [4, 20], 'claude-sonnet-5-5': [2, 10], 'claude-haiku-5-5': [0.1, 0.5], 'claude-fable-5-2': [8, 40] };
// AI-011: the price a traced run is costed at. The site's Workers AI model runs on the free plan, so it costs 0;
// a model with no price cannot be traced (a trace never has a null cost).
export function priceFor(model, { isFree = false } = {}) {
  if (isFree) return { input_per_mtok: 0, output_per_mtok: 0, currency: 'USD' };
  const p = PRICES[model];
  return p ? { input_per_mtok: p[0], output_per_mtok: p[1], currency: 'USD' } : null;
}
export function scorecard({ header, results, endpoint, mode, model, map_version }) {
  const by = {};
  for (const r of results) { (by[r.module] ??= { cases: 0, passed: 0 }).cases++; if (r.pass) by[r.module].passed++; }
  for (const m of Object.values(by)) m.score = +(m.passed / m.cases).toFixed(4);
  const sum = k => results.reduce((a, r) => a + r[k], 0);
  const passed = results.filter(r => r.pass).length;
  return {
    suite: header.suite, suite_version: header.version, mode, model: model ?? null, endpoint, map_version: map_version ?? null,
    generated_at: new Date().toISOString(),
    cases: results.length, passed, score: +(passed / results.length).toFixed(4), by_module: by,
    tool_calls: { total: sum('tool_calls'), per_question: +(sum('tool_calls') / results.length).toFixed(2) },
    tokens: { input: sum('input_tokens'), output: sum('output_tokens'), tool_result_estimate: sum('est_tokens') },
    cost_usd: PRICES[model] ? +((sum('input_tokens') * PRICES[model][0] + sum('output_tokens') * PRICES[model][1]) / 1e6).toFixed(4) : null,
    causes: results.filter(r => !r.pass).reduce((a, r) => { const k = r.cause ?? 'missing_ids'; a[k] = (a[k] ?? 0) + 1; return a; }, {}),
    results,
  };
}

export function scorecardMarkdown(s) {
  const lines = [
    `# Map eval scorecard: ${s.suite} v${s.suite_version}`, '',
    `- Mode: ${s.mode}${s.model ? ` (model ${s.model})` : ''}`, `- Endpoint: ${s.endpoint}`, `- Map version: ${s.map_version ?? 'unknown'}`,
    `- **Score: ${s.passed}/${s.cases} (${(s.score * 100).toFixed(1)}%)**`,
    `- Tool calls: ${s.tool_calls.total} (${s.tool_calls.per_question} per question)`,
    `- Tokens: ${s.tokens.input} in, ${s.tokens.output} out, about ${s.tokens.tool_result_estimate} in tool results${s.cost_usd != null ? `, about USD ${s.cost_usd}` : ''}`, '',
    '| Module | Passed | Score |', '|---|---|---|',
    ...Object.entries(s.by_module).map(([m, v]) => `| ${m} | ${v.passed}/${v.cases} | ${(v.score * 100).toFixed(0)}% |`), '',
  ];
  const failed = s.results.filter(r => !r.pass);
  const causes = Object.entries(s.causes ?? {}).sort((a, b) => b[1] - a[1]);
  if (causes.length) {
    lines.push('## Failures by cause', '', '| Cause | Cases |', '|---|---|',
      ...causes.map(([k, n]) => `| ${CAUSES[k] ?? (k === 'missing_ids' ? 'Expected ids missing' : k)} | ${n} |`), '');
  }
  if (failed.length) {
    lines.push('## Failed cases', '', '| Case | Missing | Errors |', '|---|---|---|');
    for (const r of failed) lines.push(`| ${r.id} | ${r.missing.join(', ').replace(/\|/g, '\\|')} | ${r.errors.join('; ').replace(/\|/g, '\\|').slice(0, 200)} |`);
  } else lines.push('All cases passed.');
  return lines.join('\n') + '\n';
}

// AI-039: a fixed-size subset that changes with the seed (the date in CI), so runs on the free model stay inside its
// daily allowance and still cover every case over a few days. Deterministic for a given seed.
// AI-043: stratified. Cases are shuffled within their group (module, or kind for the live pack) and the groups are
// taken in turn, so a sample of 8 from five modules has at least one case from each. The hash is FNV-1a with a
// murmur finaliser: plain FNV-1a over seed + id ordered by the id's prefix, which once gave 13 PSA cases out of 16.
export function caseHash(s) {
  let x = 2166136261;
  for (const ch of s) x = Math.imul(x ^ ch.charCodeAt(0), 16777619) >>> 0;
  x ^= x >>> 16; x = Math.imul(x, 0x85ebca6b) >>> 0; x ^= x >>> 13; x = Math.imul(x, 0xc2b2ae35) >>> 0; x ^= x >>> 16;
  return x >>> 0;
}
export function sampleCases(cases, n, seed = '') {
  if (!n || n >= cases.length) return cases;
  const order = (a, b) => caseHash(seed + a.id) - caseHash(seed + b.id) || (a.id < b.id ? -1 : 1);
  const groups = new Map();
  for (const c of cases) { const g = c.module ?? c.kind ?? ''; if (!groups.has(g)) groups.set(g, []); groups.get(g).push(c); }
  const lanes = [...groups.entries()].map(([g, cs]) => ({ g, cs: cs.sort(order) }))
    .sort((a, b) => caseHash(seed + '|' + a.g) - caseHash(seed + '|' + b.g) || (a.g < b.g ? -1 : 1));
  const out = [];
  for (let i = 0; out.length < n; i++) for (const l of lanes) if (i < l.cs.length && out.length < n) out.push(l.cs[i]);
  return out;
}
