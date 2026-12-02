// AI-011: the trace store for an eval run. Each case is one agent run in the core's agent_run and agent_tool_call
// tables (migration 0032), in the PGlite reference database the act engine uses (mcp/act/db.mjs; needs
// "npm ci --prefix mcp/act"). The runs are made as the demo person through the agent "eval-runner".
import crypto from 'node:crypto';

export const TRACE_FIELDS = ['person_id', 'agent', 'model', 'model_version', 'prompt_version', 'tool_schema_version', 'process',
  'case_ref', 'input_tokens', 'output_tokens', 'cost', 'cost_currency', 'outcome', 'latency_ms', 'started_at', 'completed_at'];

export const toolSchemaVersion = (tools) =>
  'tools-' + crypto.createHash('sha256').update(JSON.stringify(tools.map((t) => [t.name, t.inputSchema ?? t.input_schema ?? null]))).digest('hex').slice(0, 12);

export async function openTraceStore({ model, model_version, prompt_version, process, price, tools = [], db: given = null, person = 42 }) {
  if (!price) throw new Error(`--trace: no price for model ${model}; add it to PRICES in evals/lib.mjs`);
  const { openReferenceDb, uid } = await import('../mcp/act/db.mjs');
  const { tracer, budgetUsed, signInEveryone } = await import('../mcp/act/trace.mjs');
  const db = given ?? await openReferenceDb();
  await signInEveryone(db);
  const session = { person_id: await uid(db, 'person', person), via_agent: 'eval-runner' };
  const base = { model, model_version, prompt_version, tool_schema_version: toolSchemaVersion(tools), process, price };
  return {
    db, session,
    tracer: tracer(db, session, base),
    /** One trace per case, each complete; problems lists what is not. */
    async report(results) {
      const ids = results.map((r) => r.trace_run_id).filter(Boolean);
      const runs = (await db.query(`select r.*, coalesce((select json_agg(json_build_object('seq', c.seq, 'tool', c.tool,
          'latency_ms', c.latency_ms, 'row_count', c.row_count, 'ok', c.ok, 'error_code', c.error_code) order by c.seq)
          from agent_tool_call c where c.run_id = r.id), '[]') as tool_calls
        from agent_run r where r.id = any($1::uuid[]) order by r.started_at`, [ids])).rows;
      const problems = [];
      if (runs.length !== results.length) problems.push(`${runs.length} traces for ${results.length} cases`);
      const byCase = new Map(runs.map((r) => [r.case_ref, r]));
      for (const res of results) if (!byCase.has(res.id)) problems.push(`case ${res.id} has no trace`);
      for (const r of runs) {
        for (const f of TRACE_FIELDS) if (r[f] === null || r[f] === undefined) problems.push(`trace ${r.case_ref}: ${f} is empty`);
        if (r.tool_call_count !== r.tool_calls.length) problems.push(`trace ${r.case_ref}: ${r.tool_calls.length} tool calls recorded, count says ${r.tool_call_count}`);
      }
      const traces = runs.map((r) => ({ ...Object.fromEntries(TRACE_FIELDS.map((f) => [f, r[f] instanceof Date ? r[f].toISOString() : r[f]])),
        tool_call_count: r.tool_call_count, tool_calls: r.tool_calls }));
      return { traces, problems, budget_used: await budgetUsed(db) };
    },
  };
}
