// AI-013: route each task class to a model tier by configuration (ai/routing.json), with a no-model path for every
// process. The site's Worker (nl2sql/server.mjs) and the eval tooling read the same file, so changing a class's tier
// there changes the model the next call uses and the model its trace records, with no code change.
//
//   route('text_to_sql')                 -> { class, tier, provider, model, rate, budget_caller, off: false }
//   route('drafting')                    -> { class, tier: 'off', off: true, reason }   the form is the path
//   route(cls, { env: { AI_MODELS: 'off' } })   every class off, for one deployment or run
//   lint(config, allowed)                -> [problems]; node ai/check.mjs --check runs it on the shipped file (CI)
//
// Rules the lint holds (each problem names the class or tier and the rule):
//   - every task class AI-013 names is configured, with a tier that exists and a why
//   - no paid model: providers are none, workers-ai (the free daily allowance) and local only, paid_spend_limit is 0
//   - a class with a model has an eval suite that scores it and, on Workers AI, a budget_caller with a share of the
//     free allowance (AI-044, nl2sql/budget.mjs); a Workers AI model is one the eval endpoint allows, at its rate
//   - nothing walled off by SEC-010 is listed as sent to a model (special-category, bank or national ID data)
import routing from './routing.json' with { type: 'json' };

export const CONFIG = routing;
// The task classes AI-013 names. Each must be in routing.json, even when its tier is off.
export const CLASSES = ['extraction', 'classification', 'drafting', 'text_to_sql', 'contract_reading', 'planning'];
export const PROVIDERS = ['none', 'workers-ai', 'local'];
// SEC-010: what may never be sent to a model, whatever the tier.
export const WALLED = /special[ _-]?category|health|medical|sick|disab|ethnic|race|religio|belief|sexual|gender[ _-]?identity|trade[ _-]?union|biometric|genetic|criminal|leave[ _-]?reason|bank|iban|sort[ _-]?code|account[ _-]?number|national[ _-]?id|gov[ _-]?id|tax[ _-]?id|passport|ni[ _-]?number|\bnino\b|ssn|date[ _-]?of[ _-]?birth|\bdob\b|salary|pay\b|compensation/i;
// Classes the site's Worker serves itself: it reaches Workers AI only, never a model on someone's machine.
export const SERVED_BY_WORKER = ['text_to_sql'];

export class ModelsOff extends Error {
  constructor(message) { super(message); this.name = 'ModelsOff'; this.code = 'MODELS_OFF'; }
}

const isOff = (v) => String(v ?? '').trim().toLowerCase() === 'off';

/** True when model calls are off everywhere: the config says so, or this deployment's AI_MODELS=off. */
export const modelsOff = ({ config = CONFIG, env = {} } = {}) => isOff(config.models) || isOff(env.AI_MODELS);

/** The tier for a task class. Unknown classes throw: a call site must name a configured class. */
export function route(cls, { config = CONFIG, env = {} } = {}) {
  const c = config.classes?.[cls];
  if (!c) throw new Error(`ai/routing.json has no task class '${cls}'`);
  if (modelsOff({ config, env })) return { class: cls, tier: 'off', off: true, reason: 'model calls are off (models: off, or AI_MODELS=off)' };
  const t = config.tiers?.[c.tier];
  if (!t) throw new Error(`ai/routing.json: class '${cls}' names tier '${c.tier}', which is not defined`);
  if (t.provider === 'none') return { class: cls, tier: c.tier, off: true, reason: `the ${cls} class is set to tier '${c.tier}'` };
  return { class: cls, tier: c.tier, off: false, provider: t.provider, model: t.model, rate: t.rate ?? null,
    endpoint_env: t.endpoint_env ?? null, budget_caller: c.budget_caller ?? null };
}

/** Like route(), but throws ModelsOff when the class has no model, for call sites with no form of their own. */
export function requireModel(cls, opts) {
  const r = route(cls, opts);
  if (r.off) throw new ModelsOff(`No model for ${cls}: ${r.reason}. Use the form.`);
  return r;
}

/** A free model's price for the trace (AI-011): nothing is paid, so the cost recorded is 0. */
export const priceOf = (r) => ({ input_per_mtok: 0, output_per_mtok: 0, currency: 'USD', paid: false, tier: r.tier });

/** The id the eval runners take for a tier's model (evals/model_client.mjs): local models carry a 'local:' prefix. */
export const evalModelId = (t) => (t.provider === 'local' ? `local:${t.model}` : t.model);

/** Every model the config can route to, by tier: what the side-by-side eval run scores. */
export const tierModels = (config = CONFIG) => Object.entries(config.tiers ?? {})
  .filter(([, t]) => t.provider !== 'none').map(([tier, t]) => ({ tier, provider: t.provider, model: t.model, rate: t.rate ?? null }));

/**
 * Problems with a config, [] when it is sound. `allowed` is what the rest of the repo holds, passed in so this file
 * stays importable by the Worker (ai/check.mjs reads them from the repo): { evalModels: [ids], evalRates: {id: [in, out]}, shares: {caller: neurons},
 * suites: [eval suite names] }.
 */
export function lint(config, allowed = {}) {
  const out = [];
  const tiers = config.tiers ?? {}, classes = config.classes ?? {};
  if (!['on', 'off'].includes(String(config.models))) out.push(`models must be "on" or "off", not ${JSON.stringify(config.models)}`);
  if (config.paid_spend_limit !== 0) out.push(`paid_spend_limit must be 0: this project uses no paid services (owner decision 2026-12-02)`);
  if (!tiers.off || tiers.off.provider !== 'none') out.push('tier "off" (provider none) must exist: it is the no-model path');
  for (const [name, t] of Object.entries(tiers)) {
    if (!PROVIDERS.includes(t.provider)) { out.push(`tier ${name}: provider ${t.provider} is not allowed (only ${PROVIDERS.join(', ')}: no paid model while paid_spend_limit is 0)`); continue; }
    if (t.provider === 'none') continue;
    if (!t.model) out.push(`tier ${name}: no model`);
    if (!Array.isArray(t.rate) || t.rate.length !== 2 || !t.rate.every((x) => Number.isFinite(x) && x >= 0)) out.push(`tier ${name}: rate must be [input, output] neurons per million tokens`);
    if (t.provider === 'workers-ai') {
      if (allowed.evalModels && !allowed.evalModels.includes(t.model)) out.push(`tier ${name}: ${t.model} is not in EVAL_MODELS (evals/proxy/eval_model.mjs), so it cannot be scored`);
      const r = allowed.evalRates?.[t.model];
      if (r && JSON.stringify(r) !== JSON.stringify(t.rate)) out.push(`tier ${name}: rate ${JSON.stringify(t.rate)} differs from EVAL_RATES ${JSON.stringify(r)} for ${t.model}`);
    }
    if (t.provider === 'local') {
      if (!t.endpoint_env) out.push(`tier ${name}: a local tier names the environment variable that holds its endpoint (endpoint_env)`);
      if (t.rate && (t.rate[0] || t.rate[1])) out.push(`tier ${name}: a local model costs nothing, so its rate is [0, 0]`);
    }
  }
  for (const cls of CLASSES) if (!classes[cls]) out.push(`class ${cls}: missing (AI-013 names it; set its tier to "off" if nothing calls it)`);
  for (const [cls, c] of Object.entries(classes)) {
    const t = tiers[c.tier];
    if (!t) { out.push(`class ${cls}: tier ${c.tier} is not defined`); continue; }
    if (!String(c.why ?? '').trim()) out.push(`class ${cls}: no why (say what the tier is chosen on)`);
    for (const s of c.sends ?? []) if (WALLED.test(s)) out.push(`class ${cls}: sends "${s}", which SEC-010 walls off from every model`);
    if (c.eval && allowed.suites && !allowed.suites.includes(c.eval)) out.push(`class ${cls}: eval suite ${c.eval} does not exist`);
    if (t.provider === 'none') continue;
    if (!c.eval) out.push(`class ${cls}: tier ${c.tier} calls a model but no eval suite scores the class (eval)`);
    if (!(c.sends ?? []).length) out.push(`class ${cls}: say what goes to the model (sends)`);
    if (SERVED_BY_WORKER.includes(cls) && t.provider !== 'workers-ai') out.push(`class ${cls}: the site's Worker serves it and reaches only Workers AI, so tier ${c.tier} (${t.provider}) would break it`);
    if (t.provider === 'workers-ai') {
      if (!c.budget_caller) out.push(`class ${cls}: a Workers AI tier needs a budget_caller with a share of the free allowance (AI-044)`);
      else if (allowed.shares && !(allowed.shares[c.budget_caller] > 0)) out.push(`class ${cls}: budget_caller ${c.budget_caller} has no share in nl2sql/budget.mjs DEFAULT_SHARES, so every call would be refused`);
    }
  }
  return out;
}
