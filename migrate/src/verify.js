// INT-030: after a load, compare every record field by field, source against target, and answer one question a
// person asks first: "is this named person there?". Read only. The report holds counts per field, never a value.
// The person is asked for by a hash of their name, so no name sits in a request file or a report.
import { createHash } from 'node:crypto';
import { extract } from './workday.js';
import { transformAll, getPath } from './transforms.js';

const same = (a, b) => (typeof a === 'number' || typeof b === 'number' ? Number(a) === Number(b) : String(a ?? '') === String(b ?? ''));
// sha256 of the name in lower case, single spaces: "Given Family". `node migrate/cli.mjs name-hash --name "..."` prints it.
export const nameHash = name => createHash('sha256').update(String(name).normalize('NFKC').toLowerCase().replace(/\s+/g, ' ').trim()).digest('hex');
const HASH = /^[0-9a-f]{64}$/;

export async function verify({ bc, wd }, cfg, { entities = ['employee'], person, extra = {} } = {}) {
  if (person != null && !HASH.test(String(person))) { const err = new Error('person must be a name hash (64 hex characters), never a name'); err.code = 'person_not_a_hash'; throw err; }
  await bc.useCompany();
  const report = { mode: 'read_only', steps: [] };
  for (const e of cfg.entities) {
    if (!entities.includes(e.id)) continue;
    let rows = await extract(wd, e.source, { ...(cfg.params || {}), ...extra });
    const blank = [].concat(e.source.skip_blank || []);
    if (blank.length) rows = rows.filter(r => blank.some(p => { const v = getPath(r, p); return v != null && v !== ''; }));
    const { records, rejects } = transformAll(e, rows, { crosswalks: cfg.crosswalks || {} });
    const t = e.target, held = await bc.list(t.resource, { api: t.api });
    const target = new Map(held.map(r => [String(r[t.key]), r]));
    const fields = {}; let missing = 0, equal = 0, differ = 0;
    const tally = (f, k) => { (fields[f] ||= { same: 0, different: 0, not_held_by_target: 0 })[k]++; };
    const compare = rec => { const cur = target.get(rec.key); let ok = true; for (const [f, v] of Object.entries(rec.payload)) { if (!(f in cur)) tally(f, 'not_held_by_target'); else if (same(cur[f], v)) tally(f, 'same'); else { tally(f, 'different'); ok = false; } } return ok; };
    for (const rec of records) { if (!target.has(rec.key)) { missing++; continue; } if (compare(rec)) equal++; else differ++; }
    const sourceKeys = new Set(records.map(r => r.key));
    const step = { entity: e.id, records: { source: records.length, rejected: rejects.length, in_target: target.size, missing_in_target: missing, every_field_equal: equal, with_a_difference: differ, only_in_target: [...target.keys()].filter(k => !sourceKeys.has(k)).length }, fields, status: missing || differ || rejects.length ? 'fail' : 'pass' };
    if (person) {
      const names = e.person_name || ['givenName', 'surname'];
      const is = o => nameHash(names.map(f => o?.[f] ?? '').join(' ')) === person;
      const src = records.filter(r => is(r.payload)), tgt = held.filter(is);
      let fieldsEqual = null;
      if (src.length === 1 && target.has(src[0].key)) { const cur = target.get(src[0].key); fieldsEqual = Object.entries(src[0].payload).every(([f, v]) => !(f in cur) || same(cur[f], v)); }
      step.person = { in_source: src.length, in_target: tgt.length, same_record: src.length === 1 && tgt.length === 1 && String(tgt[0][t.key]) === src[0].key, every_field_equal: fieldsEqual };
      if (!(step.person.same_record && fieldsEqual)) step.status = 'fail';
    }
    report.steps.push(step);
  }
  if (!report.steps.length) { report.status = 'failed'; report.reason = 'no_such_entity'; return report; }
  report.status = report.steps.every(s => s.status === 'pass') ? 'pass' : 'fail';
  return report;
}
