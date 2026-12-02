// Plan and apply for master data loaded through the BC API v2.0.
// plan(): extract -> transform -> compare with what BC already holds -> list of create/update/skip.
// apply(): executes a plan. Running the same plan twice writes nothing the second time.
import { createHash } from 'node:crypto';
import { transformAll } from './transforms.js';

const same = (a, b) => (typeof a === 'number' || typeof b === 'number' ? Number(a) === Number(b) : String(a ?? '') === String(b ?? ''));

export async function planEntity(entity, rows, bc, ctx = {}) {
  const { records, rejects } = transformAll(entity, rows, ctx);
  const t = entity.target;
  const existing = new Map((await bc.list(t.resource, { api: t.api })).map(r => [String(r[t.key]), r]));
  const actions = records.map(r => {
    const cur = existing.get(r.key);
    if (!cur) return { action: 'create', key: r.key, hash: r.hash, payload: r.payload };
    const diff = Object.keys(r.payload).filter(k => !(t.create_only || []).includes(k) && k in cur && !same(cur[k], r.payload[k]));
    if (!diff.length) return { action: 'skip', key: r.key, hash: r.hash };
    return { action: 'update', key: r.key, hash: r.hash, id: cur.id, etag: cur['@odata.etag'], payload: Object.fromEntries(diff.map(k => [k, r.payload[k]])) };
  });
  const counts = { source: rows.length, create: 0, update: 0, skip: 0, reject: rejects.length, in_bc: existing.size };
  for (const a of actions) counts[a.action]++;
  return { entity: entity.id, counts, actions, rejects, hash: planHash(entity.id, actions) };
}

export function planHash(entityId, actions) {
  const h = createHash('sha256');
  for (const a of [...actions].sort((x, y) => (x.key < y.key ? -1 : 1))) h.update(`${entityId}|${a.key}|${a.action}|${a.hash}\n`);
  return h.digest('hex').slice(0, 16);
}

export async function applyPlan(entity, plan, bc) {
  const t = entity.target, done = { create: 0, update: 0, skip: 0, failed: [] };
  for (const a of plan.actions) {
    try {
      if (a.action === 'create') await bc.create(t.resource, a.payload, { api: t.api });
      else if (a.action === 'update') await bc.update(t.resource, a.id, a.etag, a.payload, { api: t.api });
      done[a.action]++;
    } catch (e) {
      done.failed.push({ key: a.key, action: a.action, status: e.status, code: e.bcCode, error: String(e.message).slice(0, 200) });
    }
  }
  return done;
}
