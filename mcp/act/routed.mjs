// AI-013: an agent run whose model comes from the task-class routing (ai/routing.json) instead of the call site.
//
//   const run = await startRoutedRun(db, session, { taskClass: 'drafting', process: 'hr/hire', ... })
//   if (!run) -> the class has no model (its tier is off, or model calls are off): the person uses the form, and no
//                agent run or model call is recorded
//   else      -> an AI-011 traced run (trace.mjs startRun) whose model, model_version and free price are the
//                class's tier, so the trace records the routed model; run.route says which tier
//
// The routing is read on every call, so a changed routing.json takes effect on the next run with no code change.
import { route, priceOf } from '../../ai/router.mjs';
import { startRun } from './trace.mjs';

export async function startRoutedRun(db, session, { taskClass, process, prompt_version, tool_schema_version, case_ref = null },
  { config, env = {} } = {}) {
  const r = route(taskClass, { ...(config ? { config } : {}), env });
  if (r.off) return null;
  const run = await startRun(db, session, { model: r.model, model_version: r.model, prompt_version, tool_schema_version,
    process, case_ref, price: priceOf(r) });
  return Object.assign(run, { route: r });
}
