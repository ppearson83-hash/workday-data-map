// INT-029: what a target must offer. A target adapter reads rows that came out of a staging run and never talks
// to the source. Business Central is the first; a second target is added by writing these five calls and nothing
// else: the extract, the staging run, the reject rules and the stop conditions stay where they are.
//
//   capabilities()            what this target can take: { target, entities: { <id>: { resource, key, fields } }, cannot: [...] }
//   inspect()                 what the target holds now, as counts only
//   plan(entity, rows)        compare the rows with the target: { entity, counts, actions, rejects, hash }; writes nothing
//   apply(entity, plan)       carry out a plan: { create, update, failed: [{ key, action, status, code }] }
//   reconcile(entity, keys)   read back: { status: 'pass' | 'fail', source, in_target, missing }
//
// Every call returns counts, codes and statuses only, never record values.
import { planEntity, applyPlan } from './plan.js';
import { reconcileCounts } from './reconcile.js';

export const TARGET_CALLS = ['capabilities', 'inspect', 'plan', 'apply', 'reconcile'];

export function checkAdapter(a) {
  const missing = TARGET_CALLS.filter(c => typeof a?.[c] !== 'function');
  if (missing.length) throw Object.assign(new Error(`target adapter lacks: ${missing.join(', ')}`), { code: 'adapter_incomplete' });
  return a;
}

// The Business Central target. `staged` picks the mapping that reads staged (blueprint) columns.
export function businessCentral(bc, cfg) {
  let ready;
  const open = () => (ready ||= bc.useCompany());
  const mapped = (e, staged) => (staged ? { ...e, fields: e.staging_fields } : e);
  return checkAdapter({
    // Optional sixth hook: connect before any source read, so a target that is not reachable stops the run early.
    open,
    capabilities() {
      return { target: 'business_central',
        entities: Object.fromEntries(cfg.entities.map(e => [e.id, { resource: e.target.resource, key: e.target.key, fields: e.fields.map(f => f.dst), staged_fields: (e.staging_fields || []).map(f => f.dst), from_staging: !!e.staging_fields }])),
        cannot: ['line memos on ledger history', 'invoice totals and payments on open items', 'job title from staging'] };
    },
    async inspect() {
      await open();
      const out = {};
      for (const resource of [...new Set(cfg.entities.map(e => e.target.resource))]) {
        try { out[resource] = { count: (await bc.list(resource, { select: cfg.entities.find(e => e.target.resource === resource).target.key })).length }; } catch (e) { out[resource] = { error: true, http_status: e.status || null }; }
      }
      return out;
    },
    async plan(entity, rows, { staged = false } = {}) { await open(); return planEntity(mapped(entity, staged), rows, bc, { crosswalks: cfg.crosswalks || {} }); },
    async apply(entity, plan, { staged = false } = {}) { await open(); return applyPlan(mapped(entity, staged), plan, bc); },
    async reconcile(entity, keys) {
      await open();
      const r = await reconcileCounts(bc, entity, keys);
      return { ...r, in_target: r.in_bc };
    },
  });
}
