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
// Shares in neurons per UTC day; the 500 left over is headroom for estimates that come in low. The daily eval run
// holds about 420-575 neurons a call (2,048 output tokens at the llama-3.3 rate, tool schemas in) over ~30-50 calls,
// so it gets the larger share; the plain-English box needs ~200 a question, about a dozen questions a day.
export const DEFAULT_SHARES = { eval: 7_000, nl2sql: 2_500 };
// AI-043: part of a share kept for the runs that report on it. The daily scored run is started by the schedule or
// by hand (workflow_dispatch); a run on a push to main, which can come many times a day, may use the share only down
// to this reserve, so the nightly scorecards are never starved by the day's merges. AI_BUDGET_EVAL_RESERVE changes it.
export const DEFAULT_RESERVES = { eval: { neurons: 2_000, tags: ['schedule', 'workflow_dispatch'] } };

// Rates are neurons per million tokens [input, output], from Cloudflare's Workers AI price list (1,000 neurons =
// USD 0.011). Each caller passes the rate of its own model, defined beside the model id (WORKERS_AI_RATE in
// nl2sql/server.mjs, EVAL_RATES in evals/proxy/eval_model.mjs). A call with no rate is charged DEAREST, the
// dearest of the listed models, so a model added without its rate never looks cheap.
export const DEAREST = [60_000, 204_805];
export const neurons = (rate, inTokens, outTokens) => {
  const [i, o] = rate ?? DEAREST;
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

export function reservesFrom(env = {}) {
  const out = structuredClone(DEFAULT_RESERVES);
  for (const k of Object.keys(out)) {
    const raw = env[`AI_BUDGET_${k.toUpperCase()}_RESERVE`];
    const v = Number(raw);
    if (raw !== undefined && String(raw).trim() !== '' && Number.isFinite(v) && v >= 0) out[k].neurons = v;
  }
  return out;
}
// The most a call tagged `tag` may bring the caller's day to: the whole share for a reserved tag, else the share
// less the reserve.
export function capFor(shares, reserves, caller, tag) {
  const share = shares[caller] ?? 0, r = reserves[caller];
  if (!r || (tag && r.tags.includes(tag))) return share;
  return Math.max(0, share - r.neurons);
}

export function sharesFrom(env = {}) {
  const out = { ...DEFAULT_SHARES };
  for (const k of Object.keys(out)) {
    const raw = env[`AI_BUDGET_${k.toUpperCase()}`];
    const v = Number(raw);
    if (raw !== undefined && String(raw).trim() !== '' && Number.isFinite(v) && v >= 0) out[k] = v;
  }
  return out;
}

export class BudgetCore {
  constructor(exec) {
    this.exec = exec;
    exec(`create table if not exists ai_use (day text not null, caller text not null, calls integer not null default 0,
      refused integer not null default 0, neurons real not null default 0, held real not null default 0,
      primary key (day, caller))`);
    // AI-043: the same counts split by what started the call (for eval, the GitHub event: schedule, push,
    // workflow_dispatch), so a spent share names its spender. Counts only, no identity.
    exec(`create table if not exists ai_use_tag (day text not null, caller text not null, tag text not null,
      calls integer not null default 0, refused integer not null default 0, neurons real not null default 0,
      held real not null default 0, primary key (day, caller, tag))`);
  }
  row(day, caller) {
    return this.exec('select calls, refused, neurons, held from ai_use where day = ? and caller = ?', day, caller)[0]
      ?? { calls: 0, refused: 0, neurons: 0, held: 0 };
  }
  // Hold the most a call can cost; refuse when that would pass the caller's share, or `cap` (a lower limit for a
  // tag outside the reserve, see capFor). Returns { ok, used, share, cap, tags }.
  take(caller, share, maxNeurons, now = Date.now(), { tag = 'other', cap = share } = {}) {
    const day = utcDay(now);
    this.exec('insert into ai_use (day, caller) values (?, ?) on conflict do nothing', day, caller);
    this.exec('insert into ai_use_tag (day, caller, tag) values (?, ?, ?) on conflict do nothing', day, caller, tag);
    // Keep a fortnight: enough to look back on a bad day, no growth.
    this.exec("delete from ai_use where day < date(?, '-14 days')", day);
    this.exec("delete from ai_use_tag where day < date(?, '-14 days')", day);
    const r = this.row(day, caller);
    const used = r.neurons + r.held;
    const limit = Math.min(share, cap);
    if (used + maxNeurons > limit) {
      this.exec('update ai_use set refused = refused + 1 where day = ? and caller = ?', day, caller);
      this.exec('update ai_use_tag set refused = refused + 1 where day = ? and caller = ? and tag = ?', day, caller, tag);
      return { ok: false, day, used: Math.round(used), share, cap: limit, tags: this.tags(day, caller) };
    }
    this.exec('update ai_use set held = held + ? where day = ? and caller = ?', maxNeurons, day, caller);
    this.exec('update ai_use_tag set held = held + ? where day = ? and caller = ? and tag = ?', maxNeurons, day, caller, tag);
    return { ok: true, day, used: Math.round(used), share, cap: limit };
  }
  // Release the hold and record what the call cost (0 when it failed before the model ran).
  settle(caller, day, maxNeurons, actualNeurons, tag = 'other') {
    this.exec(`update ai_use set held = max(0, held - ?), neurons = neurons + ?, calls = calls + 1
      where day = ? and caller = ?`, maxNeurons, Math.max(0, actualNeurons), day, caller);
    this.exec(`update ai_use_tag set held = max(0, held - ?), neurons = neurons + ?, calls = calls + 1
      where day = ? and caller = ? and tag = ?`, maxNeurons, Math.max(0, actualNeurons), day, caller, tag);
  }
  // Per tag: spent and still held (a hold that is never settled, such as a request cancelled mid-call, stays here).
  tags(day, caller) {
    return Object.fromEntries(this.exec('select tag, calls, refused, neurons, held from ai_use_tag where day = ? and caller = ? order by tag', day, caller)
      .map((t) => [t.tag, { calls: t.calls, refused: t.refused, neurons: Math.round(t.neurons), held: Math.round(t.held) }]));
  }
  usage(now = Date.now()) {
    const day = utcDay(now);
    const rows = this.exec('select caller, calls, refused, neurons, held from ai_use where day = ? order by caller', day);
    return { day, callers: Object.fromEntries(rows.map((r) => [r.caller, { calls: r.calls, refused: r.refused,
      neurons: Math.round(r.neurons), held: Math.round(r.held), tags: this.tags(day, r.caller) }])) };
  }
}

// A budget over a Durable Object stub (worker) or a BudgetCore (tests, local server). Missing binding: no budget,
// every call allowed, as before AI-044 (the account's own allowance still applies).
export function budgetFrom(env = {}) {
  const shares = sharesFrom(env), reserves = reservesFrom(env);
  const target = env.AI_BUDGET_CORE ?? (env.AI_BUDGET ? env.AI_BUDGET.get(env.AI_BUDGET.idFromName('allowance')) : null);
  if (!target) return null;
  return {
    shares,
    take: (caller, maxNeurons, now, tag) => target.take(caller, shares[caller] ?? 0, maxNeurons, now,
      { tag: tag ?? 'other', cap: capFor(shares, reserves, caller, tag) }),
    settle: (caller, day, maxNeurons, actual, tag) => target.settle(caller, day, maxNeurons, actual, tag ?? 'other'),
    usage: (now) => target.usage(now),
  };
}

// Run one model call under the budget. ask() returns { text?, usage? } (Workers AI's usage has prompt_tokens and
// completion_tokens). promptText is what the call sends, for the estimate when the model reports no usage.
// Returns { refused: { used, share, resets } } or { out }. A call that throws is charged what was held, because
// it may have run before it failed.
// tag says what started the call (budget.take); a refusal carries the day's counts per tag.
export async function underBudget(budget, caller, rate, { promptText, maxOut, tag }, ask, now = Date.now()) {
  if (!budget) return { out: await ask() };
  const max = neurons(rate, tokensOf(promptText), maxOut);
  const t = await budget.take(caller, max, now, tag);
  if (!t.ok) return { refused: { used: t.used, share: t.share, cap: t.cap ?? t.share, tags: t.tags ?? {}, resets: resetsInWords(now) } };
  let cost = max;
  try {
    const out = await ask();
    const u = out?.usage ?? {};
    const inT = Number(u.prompt_tokens ?? u.input_tokens);
    const outT = Number(u.completion_tokens ?? u.output_tokens);
    cost = Number.isFinite(inT) && Number.isFinite(outT) ? neurons(rate, inT, outT)
      : neurons(rate, tokensOf(promptText), tokensOf(out?.text ?? out?.response ?? ''));
    return { out };
  } finally {
    // A failed settle must not lose an answer the model already gave; the hold then stays counted for the day,
    // which errs on the safe side. So does a request cancelled mid-call, whose settle never runs.
    try { await budget.settle(caller, t.day, max, cost, tag); }
    catch (e) { console.error(JSON.stringify({ ai_budget: 'settle_failed', caller, why: String(e?.message || e).slice(0, 80) })); }
  }
}

// One line for a refusal: what each tag spent and still holds, e.g. "push 4,800 (1 held), schedule 0".
export const tagsInWords = (tags = {}) => Object.entries(tags)
  .map(([k, v]) => `${k} ${v.neurons.toLocaleString('en-GB')}${v.held ? ` (+${v.held.toLocaleString('en-GB')} held)` : ''}`).join(', ');
