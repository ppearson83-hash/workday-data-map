// AI-032: POST /api/nl2sql {question} -> {ok, sql, provider, model}. Turns a plain-English question about the map
// into one read-only DuckDB SELECT over the explorer's views. The browser shows the SQL in the editor, checks it again
// with DuckDB's parser (nl2sql/guard.mjs checkParsed) and only then runs it, in the browser, on public data.
//
// What goes to the model: the schema in nl2sql/schema.mjs (names, types, allowed values) and the question. Never data
// rows, never anything about the caller. The reply is untrusted: it is cut to the first SQL block and must pass guardSql.
//
// Providers (swappable, env):
//   NL2SQL_PROVIDER   'claude' | 'workers-ai' | 'off'. Default: 'claude' when ANTHROPIC_API_KEY is set, else
//                     'workers-ai' when the AI binding exists (wrangler.jsonc "ai"), else off.
//   ANTHROPIC_API_KEY Worker secret (never in the repo). NL2SQL_CLAUDE_MODEL overrides the model.
//   NL2SQL_MODEL      Workers AI model id; overrides the routing for this deployment.
// AI-013: the Workers AI model is the text_to_sql class's tier in ai/routing.json, so it changes there with no code
// change. Model calls off (routing.json "models": "off", or the Worker variable AI_MODELS=off) switch the box off
// for every provider; people write the SQL themselves, which the SQL tab always allows.
// Claude is called over HTTPS with fetch rather than the SDK: the Worker bundles only what worker/index.js imports and
// the deploy installs nothing but wrangler (.github/deploy), so there is no node_modules for the SDK to come from.
// Logs carry provider, outcome and time only: no question text, SQL or address (as for /mcp).
import schema from './schema.mjs';
import { guardSql, extractSql } from './guard.mjs';
import { budgetFrom, underBudget } from './budget.mjs';
import { route } from '../ai/router.mjs';
import { redact } from '../security/wall/redact.mjs';

export const VIEWS = schema.views.map((v) => v.name);
export const CLAUDE_MODEL = 'claude-opus-5-5';
// The routed model and its Workers AI price in neurons per million tokens [input, output], for the allowance share
// (AI-044). Both come from ai/routing.json (null when the class is off).
const ROUTED = route('text_to_sql');
export const WORKERS_AI_MODEL = ROUTED.off ? null : ROUTED.model;
export const WORKERS_AI_RATE = ROUTED.off ? null : ROUTED.rate;
const MAX_Q = 500, TIMEOUT_MS = 25_000;

// AI-047: the column(s) that name one row of each view. The free model answered "which checks / health checks /
// columns" with titles or field labels only, so the result had no ids and could not be checked or followed.
export const KEYS = {
  tbl: ['table_name'], col: ['table_name', 'column_name'], rel: ['from_table', 'from_column', 'to_table'], dom: ['domain', 'table_name', 'column_name'],
  api: ['name'], proc: ['bp_id'], proc_tbl: ['bp_id', 'table_name'], proc_api: ['bp_id', 'op_id'], proc_step: ['bp_id', 'step_order'],
  sgroup: ['group_name', 'area'], hc: ['id'], chain: ['id'], cov: ['table_name'], cov_area: ['area'], chk: ['check_id'],
  setup: ['setup_id'], fld: ['op_id', 'direction', 'field_path'], xwalk: ['kb', 'domain'], xplan: ['table_name'], mig: ['area', 'target_table', 'target_column'],
};

function schemaText() {
  const lines = [];
  for (const v of schema.views) {
    lines.push(`${v.name} (${v.rows} rows): ${v.about}${KEYS[v.name] ? ` [key: ${KEYS[v.name].join(', ')}]` : ''}`);
    for (const c of v.columns) lines.push(`  ${c.name} ${c.type}${c.values ? ` -- one of: ${c.values.map((x) => `'${x}'`).join(', ')}` : ''}`);
  }
  return lines.join('\n');
}

export const SYSTEM = `You write one DuckDB SQL query that answers a question about a map of Workday's data model: tables, columns, relationships, security domains, web service operations, business processes, security groups, health checks and assessment checks. The data is a catalogue of Workday itself, not any customer's data.

Rules:
- Reply with exactly one read-only SELECT (a WITH ... SELECT is fine) inside a \`\`\`sql code block, then nothing else.
- Use only the views and columns listed below. Never read files or URLs, never use PRAGMA, SET, ATTACH, COPY, INSERT, UPDATE, DELETE, CREATE or any other statement.
- DuckDB 1.1 dialect: lists (TYPE[]) use list_contains(), len(), and unnest() in the SELECT list (select table_name, unnest(domains) as domain from tbl), never unnest in FROM; ILIKE for case-insensitive matching; GROUP BY ALL and ORDER BY ALL are fine; string_agg(x, ', ').
- Match names loosely: Workday names are snake_case ids in table_name and bp_id (e.g. 'worker', 'hire') and words in name/field/description columns, so use ILIKE '%word%' on the readable column when the user gives words.
- When a column lists its allowed values, use those exact values.
- Double-quote column names that are SQL keywords, such as "check" in chk and "group" in proc_step.
- "Which X ..." asks for X's own identifier, first and unrenamed: health checks -> hc.id, assessment checks -> chk.check_id, tables -> table_name (or from_table/to_table in rel), processes -> proc.bp_id, name, operations -> api.name, domains -> domain. Add one readable column (a title or name) after it only when that column is listed for the same view; rel has none, so a rel answer is the identifier alone.
- When the view holds several rows per X (rel has one row per column, dom one row per column, proc_tbl one per table), SELECT DISTINCT the identifier and its readable name only (for processes join proc: distinct p.bp_id, p.name), leaving out per-row columns such as from_column, column_name or access, so each X appears once.
- Otherwise, when the answer lists rows of a view, put its key column(s) (shown as [key: ...]) first, unrenamed. Select only the columns that answer the question; never aggregate list columns.
- A negated condition on a column with allowed values ("not supported", "not active") means every other value: write column <> 'value', not one of the other values.
- Return the columns a person needs to read the answer. Add ORDER BY, breaking ties by the identifier. Add LIMIT 1000 unless the question asks for a count or a top N (then LIMIT N).
- If the question cannot be answered from these views, reply with a SQL block containing: select 'This map has no data for that question' as answer

Views:
${schemaText()}

Joins:
${schema.joins.map((j) => `- ${j}`).join('\n')}`;

export function pickProvider(env) {
  const p = String(env?.NL2SQL_PROVIDER || '').toLowerCase();
  // AI-013: the text_to_sql class set to off (or model calls off) switches the box off for every provider, Claude too
  const routed = route('text_to_sql', { env: env ?? {} });
  if (p === 'off' || routed.off) return null;
  if (p === 'claude') return env?.ANTHROPIC_API_KEY ? 'claude' : null;
  const wai = Boolean(env?.AI) && routed.provider === 'workers-ai';   // the Worker reaches no other provider
  if (p === 'workers-ai') return wai ? 'workers-ai' : null;
  if (env?.ANTHROPIC_API_KEY) return 'claude';
  if (wai) return 'workers-ai';
  return null;
}

async function askClaude(question, env, fetchImpl) {
  const model = env.NL2SQL_CLAUDE_MODEL || CLAUDE_MODEL;
  const r = await fetchImpl('https://api.anthropic.com/v1/messages', {
    method: 'POST',
    signal: AbortSignal.timeout(TIMEOUT_MS),
    headers: {
      'content-type': 'application/json',
      'x-api-key': env.ANTHROPIC_API_KEY,
      'anthropic-version': '2023-06-01',
      'anthropic-beta': 'server-side-fallback-2026-07-01',
    },
    body: JSON.stringify({
      model,
      max_tokens: 4000,
      output_config: { effort: 'low' },
      fallbacks: 'default', // a policy decline is retried server-side on the fallback model
      system: [{ type: 'text', text: SYSTEM, cache_control: { type: 'ephemeral' } }],
      messages: [{ role: 'user', content: question }],
    }),
  });
  if (!r.ok) throw Object.assign(new Error(`claude ${r.status}`), { upstream: r.status });
  const msg = await r.json();
  if (msg.stop_reason === 'refusal') return { text: '', model: msg.model || model, refused: true };
  const text = (msg.content || []).filter((b) => b.type === 'text').map((b) => b.text).join('\n');
  return { text, model: msg.model || model };
}

// AI-044: a Workers AI call runs under the 'nl2sql' share of the free daily allowance (nl2sql/budget.mjs), so the
// public box cannot spend the evals' share. A spent share answers { budget } and the call is not made.
async function askWorkersAi(question, env, now = Date.now()) {
  const routed = route('text_to_sql', { env });
  const model = env.NL2SQL_MODEL || routed.model;
  const messages = [{ role: 'system', content: SYSTEM }, { role: 'user', content: question }];
  const r = await underBudget(budgetFrom(env), routed.budget_caller, model === routed.model ? routed.rate : null, { promptText: SYSTEM + question, maxOut: 800 },
    () => env.AI.run(model, { messages, max_tokens: 800, temperature: 0 }), now);
  if (r.refused) return { budget: r.refused, model };
  const out = r.out;
  const text = typeof out?.response === 'string' ? out.response
    : out?.choices?.[0]?.message?.content ?? (typeof out === 'string' ? out : '');
  return { text, model };
}

const HEAD = { 'Content-Type': 'application/json', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' };
const reply = (status, obj, log) => ({ status, headers: HEAD, body: JSON.stringify(obj), log });

// Transport-agnostic: worker/index.js and local/serve.mjs call it. `limited` is the shared rate limiter's answer.
export async function handleNl2Sql({ method, body, limited = false }, env = {}, fetchImpl = globalThis.fetch) {
  const provider = pickProvider(env);
  if (method === 'GET') return reply(200, { enabled: !!provider, provider });
  if (method !== 'POST') return reply(405, { error: 'method_not_allowed' });
  if (!provider) return reply(503, { error: 'not_configured', message: 'Plain-English questions are not switched on for this site.' }, { nl2sql: 'off' });
  if (limited) return reply(429, { error: 'rate_limited', message: 'Too many questions. Wait a minute and try again.' }, { nl2sql: 'limited' });
  if (typeof body === 'string' && body.length > 4000) return reply(413, { error: 'too_large' });
  let question;
  try { question = JSON.parse(body || '{}').question; } catch { return reply(400, { error: 'bad_json' }); }
  question = typeof question === 'string' ? question.replace(/[\u0000-\u001f]+/g, ' ').trim() : '';
  if (!question) return reply(400, { error: 'no_question', message: 'Type a question first.' });
  if (question.length > MAX_Q) return reply(400, { error: 'too_long', message: `Keep the question under ${MAX_Q} characters.` });
  // SEC-010: a bank or national ID value typed into the question never reaches the model.
  question = redact(question).text;
  const t0 = Date.now();
  try {
    const a = provider === 'claude' ? await askClaude(question, env, fetchImpl) : await askWorkersAi(question, env);
    const ms = Date.now() - t0;
    if (a.budget) return reply(503, { error: 'daily_limit', message: `Plain-English questions have used today's free allowance. It resets in ${a.budget.resets} (midnight UTC). You can still write SQL yourself.` },
      { nl2sql: provider, ok: false, why: 'budget', ms });
    if (a.refused) return reply(200, { ok: false, sql: '', provider, model: a.model, reason: 'The model declined this question.' }, { nl2sql: provider, ok: false, why: 'refusal', ms });
    const g = guardSql(extractSql(a.text));
    return reply(200, { ok: g.ok, sql: g.sql, provider, model: a.model, ...(g.ok ? {} : { reason: g.reason }) },
      { nl2sql: provider, model: a.model, ok: g.ok, ms });   // AI-013: the routed model, for the class's trace
  } catch (e) {
    return reply(502, { error: 'model_unavailable', message: 'The model did not answer. Try again in a minute.' },
      { nl2sql: provider, ok: false, why: e?.upstream || e?.name || 'error', ms: Date.now() - t0 });
  }
}
