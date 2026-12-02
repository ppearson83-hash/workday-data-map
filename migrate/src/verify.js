// INT-030: after a load, compare every record field by field, source against target, and answer the question a
// person asks first: "is this named person there?". Read only. The report holds counts per field, never a value.
// The person is asked for by a hash of their name, so no name sits in a request file or a report. The hash only
// keeps the name out of plain sight: without a key it can be guessed from a list of names, so the answer about
// the person never reaches the public status, and a run on a real tenant should set a key (MIGRATE_NAME_KEY).
import { createHash, createHmac } from 'node:crypto';
import { extract } from './workday.js';
import { transformAll, getPath } from './transforms.js';

const same = (a, b) => (typeof a === 'number' || typeof b === 'number' ? Number(a) === Number(b) : String(a ?? '') === String(b ?? ''));
const tidy = name => String(name ?? '').normalize('NFKC').toLowerCase().replace(/\s+/g, ' ').trim();
// The name in lower case with single spaces ("given family"), sha256, or HMAC-sha256 when a key is set.
// Accents and punctuation are kept as typed: "Zoë" and "Zoe" are different names here.
export const nameHash = (name, key) => (key ? createHmac('sha256', String(key)) : createHash('sha256')).update(tidy(name)).digest('hex');
const HASH = /^[0-9a-f]{64}$/;
const NAME = ['givenName', 'surname'];

export async function verify({ bc, wd }, cfg, { entities = ['employee'], person, via, nameKey, extra = {} } = {}) {
  if (via != null && via !== 'staging' && via !== 'direct') { const err = new Error('unknown route'); err.code = 'unknown_route'; throw err; }
  if (person != null && (!HASH.test(String(person)) || person === nameHash('', nameKey))) { const err = new Error('person must be the hash of a name (64 hex characters), never a name'); err.code = 'person_not_a_hash'; throw err; }
  await bc.useCompany();
  const report = { mode: 'read_only', steps: [] }; let asked = false;
  for (const e of cfg.entities) {
    if (!entities.includes(e.id)) continue;
    let rows = await extract(wd, e.source, { ...(cfg.params || {}), ...extra });
    const sourceRows = rows.length;
    const blank = [].concat(e.source.skip_blank || []);
    if (blank.length) rows = rows.filter(r => blank.some(p => { const v = getPath(r, p); return v != null && v !== ''; }));
    const ctx = { crosswalks: cfg.crosswalks || {} };
    const { records, rejects } = transformAll(e, rows, ctx);
    const t = e.target, held = await bc.list(t.resource, { api: t.api });
    const target = new Map(held.map(r => [String(r[t.key]), r]));
    // Compared: what a load would have written and could still correct. A field written only when the record is
    // created is left alone afterwards, and a load through staging sends only the fields staging holds.
    const sent = via === 'staging' ? new Set((e.staging_fields || []).map(f => f.dst)) : null;
    const skip = f => (t.create_only || []).includes(f) || (sent && !sent.has(f));
    const fields = {}; let missing = 0, equal = 0, differ = 0;
    const tally = (f, k) => { (fields[f] ||= { same: 0, different: 0, not_compared: 0 })[k]++; };
    const compare = (rec, count = true) => { const cur = target.get(rec.key); let ok = true; for (const [f, v] of Object.entries(rec.payload)) { const k = skip(f) || !(f in cur) ? 'not_compared' : same(cur[f], v) ? 'same' : 'different'; if (count) tally(f, k); if (k === 'different') ok = false; } return ok; };
    for (const rec of records) { if (!target.has(rec.key)) { missing++; continue; } if (compare(rec)) equal++; else differ++; }
    const sourceKeys = new Set(records.map(r => r.key));
    const step = { entity: e.id, records: { source_rows: sourceRows, source: records.length, rejected: rejects.length, in_target: target.size, missing_in_target: missing, every_compared_field_equal: equal, with_a_difference: differ, only_in_target: [...target.keys()].filter(k => !sourceKeys.has(k)).length }, fields,
      status: missing || differ || rejects.length ? 'fail' : 'pass' };
    // The person: looked for by the name as the source holds it (before any shortening) and as it was sent.
    const nameSrc = NAME.map(d => (e.fields || []).find(f => f.dst === d)?.src);
    if (person && nameSrc.every(Boolean)) {
      asked = true;
      const is = parts => nameHash(parts.map(p => p ?? '').join(' '), nameKey) === person;
      // A source row with that name counts only if it is the row the load would send: a row refused on its own, or
      // one that lost its key to another row, is counted apart and never compared with someone else's record.
      const found = new Map(), byKey = new Map(records.map(r => [r.key, r])); let refused = 0;
      for (const row of rows) { if (!is(nameSrc.map(p => getPath(row, p)))) continue; const one = transformAll(e, [row], ctx).records[0]; if (one && byKey.get(one.key)?.hash === one.hash) found.set(one.key, one); else refused++; }
      for (const rec of records) if (is(NAME.map(f => rec.payload[f]))) found.set(rec.key, rec);
      const there = [...found.values()].filter(r => target.has(r.key));
      step.person = { keyed: !!nameKey, in_source: found.size, refused_in_source: refused, in_target: there.length, every_compared_field_equal: found.size ? there.length === found.size && there.every(r => compare(r, false)) : null,
        same_name_only_in_target: held.filter(r => is(NAME.map(f => r[f])) && !found.has(String(r[t.key]))).length };
      step.person.status = found.size && step.person.every_compared_field_equal ? 'pass' : 'fail';
    }
    report.steps.push(step);
  }
  if (!report.steps.length) { report.status = 'failed'; report.reason = 'no_such_entity'; return report; }
  if (person && !asked) { report.status = 'failed'; report.reason = 'person_needs_an_entity_with_names'; return report; }
  // The overall status is about the records only. Whether the named person is there stays inside the step,
  // which a public log never prints, so a guessed hash cannot be confirmed from outside.
  report.status = report.steps.every(s => s.status === 'pass') ? 'pass' : 'fail';
  return report;
}
