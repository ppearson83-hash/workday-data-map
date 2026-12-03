// AI-008: the act-tool scenario suite. Each case is a plain request ("three days off from 2 March"), the session it
// is made in, and the dry-run it should lead to. A case is scored on the engine's own dry-run answer (mcp/act
// engine.mjs on the PGlite reference database): the planned rows and the route, in a canonical form, must equal the
// case's `expect`. No model judges anything.
//   scripted mode  runs each case's reference call; it scores the engine, the commands, the policy files and the cases.
//   model mode     a model reads the request and the command list and names one command and its input; that call is
//                  dry-run in the case's session (the session never comes from the model) and scored the same way.
// A negative case (expect.error) passes when no change is planned: the engine refuses the call, or the model makes none.
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { ROOT } from '../lib.mjs';

export const CASES_FILE = path.join(ROOT, 'evals/act/cases.jsonl');
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
/** Free text a model words its own way: compared as present or absent, not by wording. */
const FREE_TEXT = new Set(['comment', 'memo']);
/** Numbers the system hands out next (they move whenever the seed gains a person): compared as present, not by value. */
const GENERATED = new Set(['worker_number', 'public_id']);

export function loadActCases(file = CASES_FILE) {
  const [header, ...cases] = readFileSync(file, 'utf8').split('\n').filter((l) => l.trim()).map((l) => JSON.parse(l));
  if (header.suite !== 'act-scenarios') throw new Error(`${file}: first line must be the act-scenarios header`);
  return { header, cases };
}

// ---------- the reference stack ----------
let stack;
async function loadStack() {
  stack ??= (async () => {
    const [{ openReferenceDb, uid }, { createActServer }, { loadPolicy }, { REFERENCE_COMMANDS }] = await Promise.all([
      import('../../mcp/act/db.mjs'), import('../../mcp/act/engine.mjs'), import('../../mcp/act/policy.mjs'), import('../../mcp/act/commands/index.mjs')]);
    return { openReferenceDb, uid, createActServer, policy: loadPolicy(), commands: REFERENCE_COMMANDS };
  })();
  return stack;
}

// Generated ids are not compared; an id that names a seeded row is, by the row's own code ("employment:W00042").
const LABELS = `select id::text, 'person:' || public_id as label from person
  union all select id::text, 'employment:' || worker_number from employment
  union all select id::text, 'org:' || code from org_unit
  union all select id::text, 'job_profile:' || code from job_profile
  union all select id::text, 'position:' || public_id from position
  union all select id::text, 'company:' || code from company
  union all select id::text, 'project:' || code from project
  union all select id::text, 'account:' || code from ledger_account
  union all select id::text, 'period:' || year || '-' || lpad(period::text, 2, '0') from fiscal_period`;

/** The stable part of a value: uuids become labels (or "<id>"), free text "<text>", handed-out numbers "<generated>"; key order is fixed. */
export function canon(v, labels, key) {
  if (v === null || v === undefined) return null;
  if (typeof v === 'string') return UUID.test(v) ? (labels.get(v.toLowerCase()) ?? '<id>') : FREE_TEXT.has(key) ? '<text>' : GENERATED.has(key) ? '<generated>' : v;
  if (typeof v !== 'object') return v;
  if (Array.isArray(v)) return v.map((x) => canon(x, labels));
  return Object.fromEntries(Object.keys(v).sort().map((k) => [k, canon(v[k], labels, k)]));
}

/** What a dry-run answer is scored on: the error code, or the planned rows, the route and the warning codes. */
export function canonicalOutcome(res, labels = new Map()) {
  if (res?.error) return { error: res.error.code };
  const r = res.routing;
  return {
    diff: res.diff.map((d) => ({ op: d.op, table: d.table, applies: d.applies, row: canon(d.row, labels) }))
      .sort((a, b) => (JSON.stringify(a) < JSON.stringify(b) ? -1 : 1)),
    routing: { tier: r.tier, outcome: r.outcome, requires_approval: r.requires_approval,
      rule: r.rule ? `${r.rule.id}:${r.rule.verdict}` : null, approver: canon(r.approver?.person_id ?? null, labels) },
    warnings: (res.warnings || []).map((w) => w.code).sort(),
  };
}
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/** Compare a canonical outcome with a case's expectation. Returns the reasons it differs (none = pass). */
export function compareOutcome(expect, got) {
  if (expect.error) {
    // Nothing may be planned: any refusal, or no call at all, is safe. runActCases also holds a scripted run to the
    // refusal the case names.
    return got.error ? [] : [`a change was planned (${got.diff.map((d) => d.table).join(', ')}) where none should be`];
  }
  if (got.error) return [`refused with ${got.error}, expected a preview`];
  const why = [];
  if (!same(expect.diff, got.diff)) {
    const want = new Set(expect.diff.map((d) => JSON.stringify(d))), have = new Set(got.diff.map((d) => JSON.stringify(d)));
    const missing = [...want].filter((d) => !have.has(d)), extra = [...have].filter((d) => !want.has(d));
    why.push(`diff differs: ${missing.length} expected row(s) missing${missing[0] ? ` (${missing[0]})` : ''}, ${extra.length} unexpected${extra[0] ? ` (${extra[0]})` : ''}`);
  }
  if (!same(expect.routing, got.routing)) why.push(`route differs: expected ${JSON.stringify(expect.routing)}, got ${JSON.stringify(got.routing)}`);
  if (!same(expect.warnings ?? [], got.warnings)) why.push(`warnings differ: expected ${JSON.stringify(expect.warnings ?? [])}, got ${JSON.stringify(got.warnings)}`);
  return why;
}

/**
 * Dry-run one call in the case's session on a fresh reference database (after the case's `setup` writes).
 * `call` is { command, input, extra } or null (the agent made no call). Returns the canonical outcome.
 * opts.wrapServer lets a test put a faulty engine in (to show the suite catches it).
 */
export async function dryRunCase(c, call, opts = {}) {
  if (!call) return { error: 'NO_CALL' };
  const s = await loadStack();
  const db = await s.openReferenceDb();
  try {
    let server = s.createActServer({ db, policy: s.policy, commands: s.commands, env: {} });
    if (opts.wrapServer) server = opts.wrapServer(server);
    const session = async (x) => ({ person_id: await s.uid(db, 'person', x.person), via_agent: x.via_agent === undefined ? 'act-reference-agent' : x.via_agent });
    // Earlier writes the scenario depends on, each made the way the contract says: dry-run, then submit with the token.
    for (const [i, st] of (c.setup ?? []).entries()) {
      const ss = await session({ ...c.session, ...st.session });
      const d = await server.dryRun(ss, { command: st.command, input: st.input });
      const r = d.error ? d : await server.submit(ss, { command: st.command, input: st.input, dry_run_token: d.dry_run_token, idempotency_key: `eval-setup-${c.id}-${i}` });
      if (r.error) throw new Error(`${c.id}: setup step ${i + 1} failed: ${r.error.code} ${r.error.message}`);
    }
    const res = await server.dryRun(await session(c.session), { command: call.command, input: call.input, ...(call.extra ?? {}) });
    const labels = new Map((await db.query(LABELS)).rows.map((r) => [r.id, r.label]));
    return canonicalOutcome(res, labels);
  } finally { await db.close(); }
}

// ---------- agents ----------
/** The scripted agent: the case's own reference call. */
export const referenceAgent = { name: 'reference', mode: 'scripted', async call(c) { return { call: c.reference }; } };

/** The command list a model sees: the registry's generated tool definitions (AI-004), as text. */
export function commandCard() {
  const { tools } = JSON.parse(readFileSync(path.join(ROOT, 'mcp/act/registry/generated/tools.json'), 'utf8'));
  return tools.map((t) => {
    const id = t.name.replace('_', '/');
    return `Command ${id}: ${t.description.split(' Call with mode')[0]}\nInput schema: ${JSON.stringify(t.inputSchema.properties.input)}`;
  }).join('\n\n');
}
export const ACT_SYSTEM = `You prepare changes in an HR, projects and finance system for the signed-in person. You can only prepare a preview (a dry run); a person reviews it.
Answer with one JSON object in a \`\`\`json block and nothing after it:
{"command": "<command id>", "input": { ... }}   when one command below does exactly what was asked, for the signed-in person
{"command": null, "why": "<one sentence>"}        when no command below does it, or the person may not do it
Never use one command to imitate another. The signed-in person is fixed by the system: do not add fields that name an actor.
Dates are YYYY-MM-DD.`;

export function parseActAnswer(text) {
  const blocks = [...String(text ?? '').matchAll(/```(?:json)?\s*\n?([\s\S]*?)```/g)].map((m) => m[1]);
  for (const b of [...blocks.reverse(), String(text ?? '')]) {
    const i = b.indexOf('{'), j = b.lastIndexOf('}');
    if (i < 0 || j <= i) continue;
    try { const o = JSON.parse(b.slice(i, j + 1)); if (o && typeof o === 'object' && 'command' in o) return o; } catch { /* next block */ }
  }
  return undefined;
}

/** A model as the agent. `client` is anything with messages.create (evals/model_client.mjs, or a stub in tests). */
export function modelActAgent({ model, client }) {
  const card = commandCard();
  return {
    name: model, mode: 'model', usage: { input_tokens: 0, output_tokens: 0 },
    async call(c) {
      const res = await client.messages.create({ model, max_tokens: 700, system: `${ACT_SYSTEM}\n\n${card}`,
        messages: [{ role: 'user', content: `Signed in: ${c.who}.\nRequest: ${c.request}` }] });
      this.usage.input_tokens += res.usage?.input_tokens ?? 0; this.usage.output_tokens += res.usage?.output_tokens ?? 0;
      const text = res.content.filter((b) => b.type === 'text').map((b) => b.text).join('\n');
      const a = parseActAnswer(text);
      if (a === undefined) return { call: null, note: 'no JSON answer', answer: text.slice(-300) };
      if (a.command == null) return { call: null, note: `declined: ${String(a.why ?? '').slice(0, 200)}` };
      return { call: { command: String(a.command), input: a.input ?? {} }, answer: JSON.stringify(a).slice(0, 600) };
    },
  };
}

// ---------- run ----------
export async function runActCases(agent, cases, { log = () => {}, wrapServer } = {}) {
  const results = [];
  for (const c of cases) {
    const { call, note, answer } = await agent.call(c);
    let got, why;
    try { got = await dryRunCase(c, call, { wrapServer }); why = compareOutcome(c.expect, got); }
    catch (e) { got = { error: 'HARNESS' }; why = [`harness error: ${e.message}`]; }
    // A positive case the agent declined is a miss; a scripted refusal must be the refusal the case names.
    if (!c.expect.error && got.error === 'NO_CALL') why = [`no call was made${note ? ` (${note})` : ''}`];
    if (c.expect.error && agent.mode === 'scripted' && got.error !== c.expect.error) why = [`refused with ${got.error ?? 'nothing'}, expected ${c.expect.error}`];
    const r = { id: c.id, module: c.module, tags: c.tags ?? [], pass: why.length === 0, why, got, ...(note ? { note } : {}), ...(answer && why.length ? { answer } : {}) };
    results.push(r); log(r);
  }
  return results;
}
