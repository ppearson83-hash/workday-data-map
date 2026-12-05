// AI-039: the model behind the eval runners (run.mjs, live/run.mjs). It is one of two:
//   - Claude, through the Anthropic SDK, when the model id is a Claude id. This needs ANTHROPIC_API_KEY, which this
//     project does not hold (no paid services), so it is for anyone who runs the evals with a key of their own.
//   - The site's free Workers AI model, through POST /api/eval-model (evals/proxy/eval_model.mjs), when the model is
//     'workers-ai' or a Workers AI model id. In GitHub Actions the call carries the job's OIDC token
//     (permissions: id-token: write); the Worker accepts only the evals workflow on main. No secret is involved.
//   - AI-013: a model on your own machine, when the model id is 'local:<name>' (for example local:qwen2.5-coder:7b,
//     the routing's local tier). It goes to an OpenAI-compatible chat endpoint (Ollama, llama.cpp server, LM
//     Studio) at LOCAL_MODEL_URL, default http://127.0.0.1:11434/v1/chat/completions. Nothing leaves the machine
//     and nothing is paid; it never runs in CI, which has no local model.
// All return the same shape as the Anthropic SDK's messages.create, so the runners do not care which it is.
import { DEFAULT_EVAL_MODEL, EVAL_AUDIENCE, EVAL_RATES } from './proxy/eval_model.mjs';
import { neurons, tokensOf } from '../nl2sql/budget.mjs';
import { modelsOff } from '../ai/router.mjs';

export const EVAL_MODEL_URL = 'https://workday-data-map.wdmap.workers.dev/api/eval-model';

export const isWorkersAiModel = (m) => m === 'workers-ai' || /^@(cf|hf)\//.test(String(m || ''));
export const LOCAL_MODEL_URL = 'http://127.0.0.1:11434/v1/chat/completions';
export const isLocalModel = (m) => /^local:./.test(String(m || ''));
export const resolveModel = (m) => (m === 'workers-ai' ? DEFAULT_EVAL_MODEL : m);

// The model call was refused for want of capacity (the free daily allowance, or the model down): the run is skipped.
export class ModelUnavailable extends Error { get name() { return 'ModelUnavailable'; } }

export async function githubOidcToken(audience = EVAL_AUDIENCE, env = process.env, fetchImpl = globalThis.fetch) {
  const url = env.ACTIONS_ID_TOKEN_REQUEST_URL, bearer = env.ACTIONS_ID_TOKEN_REQUEST_TOKEN;
  if (!url || !bearer) throw new Error('Workers AI runs need a GitHub Actions OIDC token (permissions: id-token: write), or EVAL_MODEL_TOKEN.');
  const r = await fetchImpl(`${url}&audience=${encodeURIComponent(audience)}`, { headers: { authorization: `bearer ${bearer}` } });
  if (!r.ok) throw new Error(`OIDC token request failed: HTTP ${r.status}`);
  return (await r.json()).value;
}

// Anthropic-style request -> the proxy's messages. Tool calls and results become plain text turns, which every
// Workers AI chat model accepts; the tool list goes as function definitions.
export function toWorkersAi({ system, messages, tools = [] }) {
  const out = [];
  if (system) out.push({ role: 'system', content: typeof system === 'string' ? system : system.map((b) => b.text).join('\n') });
  for (const m of messages) {
    if (typeof m.content === 'string') { out.push({ role: m.role, content: m.content }); continue; }
    const parts = [];
    for (const b of m.content) {
      if (b.type === 'text') parts.push(b.text);
      else if (b.type === 'tool_use') parts.push(`[call ${b.id}: ${b.name} with ${JSON.stringify(b.input ?? {})}]`);
      else if (b.type === 'tool_result') {
        const body = typeof b.content === 'string' ? b.content : (b.content || []).map((x) => x.text ?? '').join('\n');
        parts.push(`[result of call ${b.tool_use_id}${b.is_error ? ' (error)' : ''}]\n${body}`);
      }
    }
    out.push({ role: m.role, content: parts.join('\n\n') });
  }
  return {
    messages: out,
    tools: tools.map((t) => ({ name: t.name, description: t.description || '', parameters: t.input_schema || { type: 'object', properties: {} } })),
  };
}

// The proxy's answer -> an Anthropic-style message.
export function fromWorkersAi(res, model, seq = { n: 0 }) {
  const content = [];
  if (res.response && String(res.response).trim()) content.push({ type: 'text', text: String(res.response) });
  for (const c of res.tool_calls || []) content.push({ type: 'tool_use', id: `wai_${++seq.n}`, name: c.name, input: c.arguments ?? {} });
  return {
    model, content,
    stop_reason: (res.tool_calls || []).length ? 'tool_use' : 'end_turn',
    usage: { input_tokens: res.usage?.prompt_tokens ?? 0, output_tokens: res.usage?.completion_tokens ?? 0 },
  };
}

// AI-046: a pack's slice of the eval share, in neurons (EVAL_PACK_NEURONS; unset or 0 = no slice). The nightly gives
// each pack its own slice, so one pack cannot spend the share the next pack needs (on 2026-12-05 the live pack used
// 6,546 of 7,000 and the map pack was skipped). The client counts what each call cost from the usage the proxy
// reports, and refuses a call whose most possible cost would pass the slice; the runner then scores the cases it
// finished. The Worker's own share and reserve (nl2sql/budget.mjs) still apply on top.
export function packSlice(env = process.env) {
  const v = Number(env.EVAL_PACK_NEURONS);
  return Number.isFinite(v) && v > 0 ? v : 0;
}

export function workersAiClient({ url = process.env.EVAL_MODEL_URL || EVAL_MODEL_URL, token, fetchImpl = globalThis.fetch, slice = packSlice() } = {}) {
  const seq = { n: 0 };
  const spent = { neurons: 0 };
  return { spent, slice, messages: { async create({ model, max_tokens, system, tools, messages }) {
    const m = resolveModel(model);
    const maxOut = Math.min(max_tokens || 1024, 2048);
    const payload = toWorkersAi({ system, messages, tools });
    const rate = EVAL_RATES[m];
    if (slice) {
      const most = neurons(rate, tokensOf(JSON.stringify(payload.messages) + JSON.stringify(payload.tools ?? [])), maxOut);
      if (spent.neurons + most > slice) {
        throw new ModelUnavailable(`this pack's slice of the eval share is used (${Math.round(spent.neurons)} of ${slice} neurons spent; the next call could cost up to ${Math.round(most)})`);
      }
    }
    const bearer = token || process.env.EVAL_MODEL_TOKEN || await githubOidcToken(EVAL_AUDIENCE, process.env, fetchImpl);
    for (let attempt = 0; ; attempt++) {
      const r = await fetchImpl(url, {
        method: 'POST',
        headers: { 'content-type': 'application/json', authorization: `Bearer ${bearer}` },
        body: JSON.stringify({ model: m, max_tokens: maxOut, ...payload }),
      });
      if (r.status === 503) {
        const body = await r.clone().text();
        if (/model_unavailable/.test(body)) {
          // AI-043: say which (the allowance, a rate limit or the model being down), so a skipped day can be explained
          let detail = ''; try { detail = String(JSON.parse(body).detail ?? ''); } catch { /* older Worker: no detail */ }
          throw new ModelUnavailable(`The free Workers AI model is unavailable (daily allowance used, or the model is down)${detail ? `: ${detail}` : '.'}`);
        }
      }
      if (r.status === 429 && attempt < 3) { await new Promise((res) => setTimeout(res, 5000 * (attempt + 1))); continue; }
      const text = await r.text();
      if (!r.ok) throw new Error(`eval-model: HTTP ${r.status} ${text.slice(0, 200)}`);
      const res = JSON.parse(text);
      spent.neurons += neurons(rate, Number(res.usage?.prompt_tokens) || tokensOf(JSON.stringify(payload)),
        Number(res.usage?.completion_tokens) || tokensOf(res.response ?? ''));
      return fromWorkersAi(res, m, seq);
    }
  } } };
}

// AI-013: a local model behind an OpenAI-compatible chat endpoint. Same request and answer shapes as the Workers AI
// proxy (toWorkersAi / fromWorkersAi), with the tool list as OpenAI function tools. The endpoint must be on this
// machine (localhost, 127.0.0.1 or ::1), so a prompt never leaves it by mistake.
export function localClient({ url = process.env.LOCAL_MODEL_URL || LOCAL_MODEL_URL, fetchImpl = globalThis.fetch } = {}) {
  const host = new URL(url).hostname;
  if (!['localhost', '127.0.0.1', '[::1]', '::1'].includes(host)) throw new Error(`LOCAL_MODEL_URL must point at this machine (localhost), not ${host}`);
  // A redirect could carry the prompt to another host, so none is followed; Ollama's "-cloud" models run on ollama.com
  // even through a local server, so they are refused.
  const seq = { n: 0 };
  return { messages: { async create({ model, max_tokens, system, tools, messages }) {
    const name = String(model).replace(/^local:/, '');
    if (/(^|[-:])cloud$/i.test(name)) throw new Error(`local:${name} is a cloud model (it runs off this machine); pick a model that runs locally`);
    const { messages: msgs, tools: fns } = toWorkersAi({ system, messages, tools });
    let r;
    try {
      r = await fetchImpl(url, { method: 'POST', redirect: 'error', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ model: name, max_tokens: max_tokens || 1024, temperature: 0, messages: msgs,
          ...(fns.length ? { tools: fns.map((f) => ({ type: 'function', function: f })) } : {}) }) });
    } catch (e) { throw new ModelUnavailable(`The local model at ${url} did not answer (${e.message}). Start it, or set LOCAL_MODEL_URL.`); }
    const text = await r.text();
    if (!r.ok) throw new Error(`local model: HTTP ${r.status} ${text.slice(0, 200)}`);
    const out = JSON.parse(text), msg = out.choices?.[0]?.message ?? {};
    const tool_calls = (msg.tool_calls ?? []).map((c) => ({ name: c.function?.name ?? c.name,
      arguments: (() => { const a = c.function?.arguments ?? c.arguments ?? {}; if (typeof a !== 'string') return a; try { return JSON.parse(a); } catch { return {}; } })() }));
    return fromWorkersAi({ response: msg.content ?? "", tool_calls, usage: out.usage }, model, seq);
  } } };
}

// The client for a model id: Workers AI for 'workers-ai' and @cf/@hf ids, a local model for 'local:<name>', else
// Claude through the SDK.
export async function modelClient(model) {
  // AI-013: with model calls off (AI_MODELS=off, or ai/routing.json models: off) no runner calls any model
  if (modelsOff({ env: process.env })) throw new ModelUnavailable('Model calls are off (AI_MODELS=off or ai/routing.json models: off).');
  if (isWorkersAiModel(model)) return workersAiClient();
  if (isLocalModel(model)) return localClient();
  let Anthropic;
  try { ({ default: Anthropic } = await import('@anthropic-ai/sdk')); }
  catch { throw new Error('Claude runs need the Anthropic SDK ("npm ci --prefix evals") and ANTHROPIC_API_KEY; or use --model workers-ai.'); }
  return new Anthropic();
}
