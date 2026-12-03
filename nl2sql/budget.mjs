// AI-044: share the Cloudflare Workers AI free daily allowance (10,000 neurons a day for the account, reset at
// 00:00 UTC) between the callers in this Worker, so one of them cannot use it all by morning.
//
// Every model call goes through take() before it runs and settle() after: take() refuses when the caller's share
// for the UTC day would be passed by the most the call can cost, settle() records what it did cost (from the
// model's reported token usage, or an estimate from the text length). The evals' share is reserved first, so the
// daily scored run (AI-039/AI-043) still runs when the public plain-English box has used its own share.
//
// Paid spend stays 0: a refusal never falls back to anything paid. The counts are only this Worker's; anything
// else on the same Cloudflare account (another Worker, a dashboard playground) also draws on the account's
// allowance, so give it a share by lowering these with the AI_BUDGET_* Worker variables.
//
// The state is one row per UTC day and caller in a SQLite Durable Object (class AiBudget in worker/index.js).
// BudgetCore holds the logic over an exec(sql, ...args) -> rows function, so tests run it on node:sqlite.

export const DAILY_ALLOWANCE = 10_000;
// Shares in neurons per UTC day. eval first; the 500 left over is headroom for estimates that come in low.
export const DEFAULT_SHARES = { eval: 4_500, nl2sql: 5_000 };

// Neurons per million tokens [input, output], from Cloudflare's Workers AI price list (1,000 neurons = USD 0.011).
// A model not listed is charged at the dearest rate below, so an unknown model never looks cheap.
export const RATES = {
  '@cf/meta/llama-3.3-70b-instruct-fp8-fast': [26_668, 204_805],
  '@cf/qwen/qwen2.5-coder-32b-instruct': [60_000, 90_909],
};
const DEAREST = [60_000, 204_805];

export const rateFor = (model) => RATES[model] ?? DEAREST;
export const neurons = (model, inTokens, outTokens) => {
  const [i, o] = rateFor(model);
  return (Math.max(0, inTokens) * i + Math.max(0, outTokens) * o) / 1e6;
};
// Tokens from text when the model reports no usage: about 4 characters a token, rounded up.
export const tokensOf = (text) => Math.ceil(String(text ?? '').length / 4);

export const utcDay = (now = Date.now()) => new Date(now).toISOString().slice(0, 10);
export const resetsIn = (now = Date.now()) => {
  const next = Date.UTC(new Date(now).getUTCFullYear(), new Date(now).getUTCMonth(), new Date(now).getUTCDate() + 1);
  return Math.max(0, next - now);
};
export const resetsInWords = (now = Date.now()) => {
  const m = Math.ceil(resetsIn(now) / 60_000);
  return m >= 120 ? `about ${Math.round(m / 60)} hours` : m >= 60 ? 'about an hour' : `${m} minute${m === 1 ? '' : 's'}`;
};

export function sharesFrom(env = {}) {
  const out = { ...DEFAULT_SHARES };
  for (const k of Object.keys(out)) {
    const v = Number(env[`AI_BUDGET_${k.toUpperCase()}`]);
    if (Number.isFinite(v) && v >= 0) out[k] = v;
  }
  return out;
}

export class BudgetCore {
  constructor(exec) {
    this.exec = exec;
    exec(`create table if not exists ai_use (day text not null, caller text not null, calls integer not null default 0,
      refused integer not null default 0, neurons real not null default 0, held real not null default 0,
      primary key (day, caller))`);
  }
  row(day, caller) {
    return this.exec('select calls, refused, neurons, held from ai_use where day = ? and caller = ?', day, caller)[0]
      ?? { calls: 0, refused: 0, neurons: 0, held: 0 };
  }
  // Hold the most a call can cost; refuse when that would pass the caller's share. Returns { ok, used, share }.
  take(caller, share, maxNeurons, now = Date.now()) {
    const day = utcDay(now);
    this.exec('insert into ai_use (day, caller) values (?, ?) on conflict do nothing', day, caller);
    const r = this.row(day, caller);
    const used = r.neurons + r.held;
    if (used + maxNeurons > share) {
      this.exec('update ai_use set refused = refused + 1 where day = ? and caller = ?', day, caller);
      return { ok: false, day, used: Math.round(used), share };
    }
    this.exec('update ai_use set held = held + ? where day = ? and caller = ?', maxNeurons, day, caller);
    return { ok: true, day, used: Math.round(used), share };
  }
  // Release the hold and record what the call cost (0 when it failed before the model ran).
  settle(caller, day, maxNeurons, actualNeurons) {
    this.exec(`update ai_use set held = max(0, held - ?), neurons = neurons + ?, calls = calls + 1
      where day = ? and caller = ?`, maxNeurons, Math.max(0, actualNeurons), day, caller);
  }
  usage(now = Date.now()) {
    const day = utcDay(now);
    const rows = this.exec('select caller, calls, refused, neurons from ai_use where day = ? order by caller', day);
    // Keep a fortnight: enough to look back on a bad day, no growth.
    this.exec("delete from ai_use where day < date(?, '-14 days')", day);
    return { day, callers: Object.fromEntries(rows.map((r) => [r.caller, { calls: r.calls, refused: r.refused, neurons: Math.round(r.neurons) }])) };
  }
}

// A budget over a Durable Object stub (worker) or a BudgetCore (tests, local server). Missing binding: no budget,
// every call allowed, as before AI-044 (the account's own allowance still applies).
export function budgetFrom(env = {}) {
  const shares = sharesFrom(env);
  const target = env.AI_BUDGET_CORE ?? (env.AI_BUDGET ? env.AI_BUDGET.get(env.AI_BUDGET.idFromName('allowance')) : null);
  if (!target) return null;
  return {
    shares,
    take: (caller, maxNeurons, now) => target.take(caller, shares[caller] ?? 0, maxNeurons, now),
    settle: (caller, day, maxNeurons, actual) => target.settle(caller, day, maxNeurons, actual),
    usage: (now) => target.usage(now),
  };
}

// Run one model call under the budget. ask() returns { text?, usage? } (Workers AI's usage has prompt_tokens and
// completion_tokens). promptText is what the call sends, for the estimate when the model reports no usage.
// Returns { refused: { used, share, resets } } or { out }. A call that throws is charged what was held, because
// it may have run before it failed.
export async function underBudget(budget, caller, model, { promptText, maxOut }, ask, now = Date.now()) {
  if (!budget) return { out: await ask() };
  const max = neurons(model, tokensOf(promptText), maxOut);
  const t = await budget.take(caller, max, now);
  if (!t.ok) return { refused: { used: t.used, share: t.share, resets: resetsInWords(now) } };
  let cost = max;
  try {
    const out = await ask();
    const u = out?.usage ?? {};
    const inT = Number(u.prompt_tokens ?? u.input_tokens);
    const outT = Number(u.completion_tokens ?? u.output_tokens);
    cost = Number.isFinite(inT) && Number.isFinite(outT) ? neurons(model, inT, outT)
      : neurons(model, tokensOf(promptText), tokensOf(out?.text ?? out?.response ?? ''));
    return { out };
  } finally {
    await budget.settle(caller, t.day, max, cost);
  }
}
