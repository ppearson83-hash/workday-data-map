// AI-011: the model gateway. Every agent run is traced in the core (agent_run, agent_tool_call; migration 0032) and
// every model call is checked against the model budgets first.
//
//   const run = await startRun(db, session, { model, model_version, prompt_version, tool_schema_version, process,
//                                            case_ref, price })
//   const client = run.wrapModel(modelClient)          // messages.create: budget check, then the call, tokens counted
//   const r = await run.tool('find_object', () => call(...))   // latency, row count, ok, error code
//   await run.finish('answered')                       // tokens, cost from price, outcome, latency; once
//
// The trace holds metadata only. Prompts, responses, tool arguments and tool results are never passed to the
// database, and the core refuses anything but identifiers in the trace's text columns, so a special-category
// answer in a prompt cannot reach the trace store.
// session is { person_id, via_agent } from the sign-in, as for the act engine.

import crypto from 'node:crypto';

export class BudgetExceeded extends Error {
  constructor(message) { super(message); this.name = 'BudgetExceeded'; this.code = 'MODEL_BUDGET_EXCEEDED'; }
}

const IDENT = /^[A-Za-z0-9@/._:+-]{1,200}$/;
// An identifier passes as it is. Anything else (free text) is never stored, not even cleaned up: it becomes
// "redacted-" and a short hash, so two runs with the same odd value still group together.
export const ident = (s) => {
  const v = String(s ?? '');
  return IDENT.test(v) ? v : `redacted-${crypto.createHash('sha256').update(v).digest('hex').slice(0, 12)}`;
};

// Rows in a tool result: an array, or the first array among its top-level values (rows, results, items, ...).
export function rowCount(result) {
  let v = result;
  if (v && typeof v === 'object' && typeof v.text === 'string') { try { v = JSON.parse(v.text); } catch { return v.text ? 1 : 0; } }
  if (Array.isArray(v)) return v.length;
  if (v && typeof v === 'object') {
    if (Array.isArray(v.rows)) return v.rows.length;
    for (const x of Object.values(v)) if (Array.isArray(x)) return x.length;
    return 1;
  }
  return v == null ? 0 : 1;
}

/** Cost of tokens under a price { input_per_mtok, output_per_mtok, currency }. */
export const costOf = (price, inTok, outTok) =>
  Math.round(((inTok * price.input_per_mtok + outTok * price.output_per_mtok) / 1e6) * 1e6) / 1e6;

// Run fn inside a transaction as the person through the agent (the same claims a verified token carries).
export async function asSession(db, session, fn) {
  if (!session?.person_id || !session?.via_agent) throw new Error('a traced run needs a person and an agent');
  const auth = (await db.query(`select auth_user_id as a from person where id = $1`, [session.person_id])).rows[0]?.a;
  if (!auth) throw new Error(`person ${session.person_id} has no sign-in (auth_user_id)`);
  return db.transaction(async (tx) => {
    await tx.query(`select set_config('request.jwt.claims', $1, true)`, [JSON.stringify({ sub: auth, via_agent: session.via_agent })]);
    await tx.exec('set local role core_app');   // the application's grants, as in production
    return fn(tx);
  });
}

const budgetError = (e) => (/MODEL_BUDGET_EXCEEDED/.test(e?.message || '') ? new BudgetExceeded(e.message.replace(/^.*?MODEL_BUDGET_EXCEEDED: /, 'MODEL_BUDGET_EXCEEDED: ')) : e);

export async function checkBudget(db, session) {
  try { await asSession(db, session, (tx) => tx.query('select core_model_budget_check()')); }
  catch (e) { throw budgetError(e); }
}

const paid = (price) => Boolean(price.input_per_mtok || price.output_per_mtok);

// A paid model is refused outright once the budgets allow nothing more (a 0 budget: free models only), so no
// paid call is made at all.
export async function checkPaidAllowed(db, session, price) {
  if (!paid(price)) return;
  const left = (await asSession(db, session, (tx) => tx.query('select core_model_budget_remaining() as r'))).rows[0].r;
  if (left != null && Number(left) <= 0)
    throw new BudgetExceeded('MODEL_BUDGET_EXCEEDED: the model budget allows no paid model spend this month; use a free model or do the task without one');
}

/** Tenant model spend this month over the tenant budget (1 = used up); null when no tenant budget is set. */
export async function budgetUsed(db) {
  const v = (await db.query('select core_model_budget_used() as v')).rows[0].v;
  return v == null ? null : Number(v);
}

export async function startRun(db, session, { model, model_version, prompt_version, tool_schema_version, process, case_ref = null, price }) {
  if (!price || !Number.isFinite(price.input_per_mtok) || !Number.isFinite(price.output_per_mtok))
    throw new Error(`no price for model ${model}: a traced run needs one (0 for a free model)`);
  await checkPaidAllowed(db, session, price);
  const t0 = Date.now();
  let run_id;
  try {
    run_id = (await asSession(db, session, (tx) => tx.query(
      `select core_begin_agent_run($1, $2, $3, $4, $5, $6, $7) as id`,
      [ident(model), ident(model_version || model), ident(prompt_version), ident(tool_schema_version), ident(process),
       case_ref == null ? null : ident(case_ref), price.currency || 'USD']))).rows[0].id;
  } catch (e) { throw budgetError(e); }
  let inTok = 0, outTok = 0, closed = false, overBudget = false;
  const run = {
    id: run_id,
    get tokens() { return { input: inTok, output: outTok }; },
    /** A model client whose messages.create checks the budget first and counts the tokens. */
    wrapModel(client) {
      return { ...client, messages: { ...client.messages, create: async (req) => {
        await checkBudget(db, session);
        await checkPaidAllowed(db, session, price);
        if (overBudget) throw new BudgetExceeded('MODEL_BUDGET_EXCEEDED: a budget was used up during this run');
        const resp = await client.messages.create(req);
        // A priced model that reports no usage cannot be costed; stop rather than record it as free.
        if (!resp.usage && (price.input_per_mtok || price.output_per_mtok)) throw new Error(`model ${model} returned no token usage; the call cannot be costed`);
        const u = resp.usage || {};
        const i = (u.input_tokens ?? 0) + (u.cache_read_input_tokens ?? 0) + (u.cache_creation_input_tokens ?? 0), o = u.output_tokens ?? 0;
        inTok += i; outTok += o;
        // Spend is recorded as it happens, so the next budget check (this run's or another's) sees it.
        const ok = (await asSession(db, session, (tx) => tx.query(`select core_add_agent_run_usage($1, $2, $3, $4) as ok`,
          [run_id, inTok, outTok, costOf(price, inTok, outTok)]))).rows[0].ok;
        if (!ok) overBudget = true;
        return resp;
      } } };
    },
    /** Call a tool and record its name, latency, row count and outcome (never its arguments or result). */
    async tool(name, fn) {
      const t = Date.now();
      let result, err;
      try { result = await fn(); } catch (e) { err = e; }
      const ok = !err && result?.ok !== false;
      await asSession(db, session, (tx) => tx.query(`select core_record_agent_tool_call($1, $2, $3, $4, $5, $6)`,
        [run_id, ident(name), Date.now() - t, ok ? rowCount(result) : 0, ok, ok ? null : ident(err?.code || result?.code || 'TOOL_ERROR')]));
      if (err) throw err;
      return result;
    },
    async finish(outcome) {
      if (closed) return;
      closed = true;
      await asSession(db, session, (tx) => tx.query(`select core_complete_agent_run($1, $2, $3, $4, $5, $6)`,
        [run_id, inTok, outTok, costOf(price, inTok, outTok), outcome, Date.now() - t0]));
    },
  };
  return run;
}

/** Demo and test databases: give every person a sign-in id, as a deployment's auth does (SEC-028). */
export const signInEveryone = (db) => db.exec(`update person set auth_user_id = gen_random_uuid() where auth_user_id is null`);

/** A tracer for many runs that share a model, versions and process (an eval run: one run per case). */
export function tracer(db, session, base) {
  return { start: (case_ref, extra = {}) => startRun(db, session, { ...base, ...extra, case_ref }) };
}
