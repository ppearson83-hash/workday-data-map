// INT-029: source -> staging. Turns extracted Workday rows into rows of the blueprint tables, as SQL for a
// throwaway Postgres that staging/writer.py then writes out as a staging run. Targets read that run only.
// Every id is derived from the source key, so the same extract always gives the same staging run.
import { createHash } from 'node:crypto';
import { getPath } from './transforms.js';

// A stable uuid (version 5 layout) from a namespace-like label and a source key.
export function stableId(kind, key) {
  const h = createHash('sha1').update(JSON.stringify(['workday-data-map', kind, String(key)])).digest('hex');
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-5${h.slice(13, 16)}-${((parseInt(h.slice(16, 18), 16) & 0x3f) | 0x80).toString(16)}${h.slice(18, 20)}-${h.slice(20, 32)}`;
}
const lit = v => (v == null || v === '' ? 'null' : `'${String(v).replace(/\u0000/g, '').replace(/'/g, "''")}'`);
// A date is blank (null), a real calendar day, or bad (undefined): a value that cannot be read is never blanked.
const day = v => {
  if (v == null || String(v).trim() === '') return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:T[0-9:.]+)?(?:Z|[+-]\d{2}:\d{2})?$/.exec(String(v).trim()); if (!m) return undefined;
  const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
  return d.getUTCFullYear() === +m[1] && d.getUTCMonth() === +m[2] - 1 && d.getUTCDate() === +m[3] ? `${m[1]}-${m[2]}-${m[3]}` : undefined;
};
const truthy = v => v === true || /^(1|y|yes|true)$/i.test(String(v ?? ''));
// Control characters and broken surrogate pairs cannot be stored as text or JSON; they are removed.
const text = v => String(v ?? '').toWellFormed().replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\ufffd]/g, '').trim().replace(/\s+/g, ' ');

// One stager per source entity: rows in, { tables: { table: [row] }, rejects, cannot_map } out.
// cannot_map lists source fields the blueprint has no column for; they are reported, never dropped silently.
// The source fields each stager reads, so the people scope can check them.
export const STAGER_READS = { employee: ['employeeID', 'activeStatus', 'onLeave', 'legalName_FirstName', 'legalName_LastName', 'businessTitle', 'email_PrimaryWork', 'hireDate', 'terminationDate1'] };

export const STAGERS = {
  employee(rows) {
    const tables = { person: [], employment: [], external_ref: [] }, rejects = {}, seen = new Set(), emails = new Set();
    const reject = code => { rejects[code] = (rejects[code] || 0) + 1; };
    let titles = 0;
    for (const r of rows) {
      const number = text(getPath(r, 'employeeID'));
      if (!number) { reject('no_employee_id'); continue; }
      if (seen.has(number)) { reject('duplicate_employee_id'); continue; }
      const active = getPath(r, 'activeStatus');
      if (active == null || active === '') { reject('no_active_flag'); continue; }
      const family = text(getPath(r, 'legalName_LastName')), given = text(getPath(r, 'legalName_FirstName'));
      if (!family) { reject('no_family_name'); continue; }
      const hired = day(getPath(r, 'hireDate')), left = day(getPath(r, 'terminationDate1'));
      if (hired === undefined || left === undefined) { reject('bad_date'); continue; }
      // The blueprint allows one person per work email; a second worker with the same address is not loaded half-way.
      const email = text(getPath(r, 'email_PrimaryWork'));
      if (email && emails.has(email.toLowerCase())) { reject('work_email_already_used'); continue; }
      if (email) emails.add(email.toLowerCase());
      seen.add(number);
      if (text(getPath(r, 'businessTitle'))) titles++;
      const person = stableId('person', number);
      tables.person.push({ id: person, public_id: `P-${number}`, preferred_name: text(`${given} ${family}`), legal_name: JSON.stringify({ given, family }), work_email: email || null, created_at: '1970-01-01T00:00:00Z' });
      tables.employment.push({ id: stableId('employment', number), person_id: person, worker_number: number, worker_type: 'employee',
        status: !truthy(active) ? 'terminated' : truthy(getPath(r, 'onLeave')) ? 'on_leave' : 'active', hire_date: hired, termination_date: left });
      tables.external_ref.push({ system: 'workday', object: 'worker', external_id: number, internal_id: person });
    }
    const cannot_map = titles ? [{ entity: 'employee', source_field: 'businessTitle', rows: titles, reason: 'the blueprint has no column for a worker\'s business title' }] : [];
    return { tables, rejects, cannot_map };
  },
};

const ORDER = ['person', 'employment', 'external_ref'];
export function stageSql(tables) {
  const out = ['begin;'];
  for (const t of ORDER) for (const row of tables[t] || []) {
    const cols = Object.keys(row);
    out.push(`insert into "${t}" (${cols.map(c => `"${c}"`).join(', ')}) values (${cols.map(c => lit(row[c])).join(', ')});`);
  }
  out.push('commit;', '');
  return out.join('\n');
}

// Staged rows back into the shape a target entity maps from: one object per worker, blueprint column names.
export const READERS = {
  employee(run) {
    const people = new Map((run['core.person'] || []).map(p => [p.id, p]));
    return (run['core.employment'] || []).filter(e => e.worker_type === 'employee').map(e => {
      const p = people.get(e.person_id) || {}; let name = {};
      try { name = typeof p.legal_name === 'string' ? JSON.parse(p.legal_name) : p.legal_name || {}; } catch { name = {}; }
      return { worker_number: e.worker_number, status: e.status, hire_date: e.hire_date || '', termination_date: e.termination_date || '', given: name.given || '', family: name.family || '', work_email: p.work_email || '' };
    });
  },
};
export const STAGED_TABLES = { employee: ['core.person', 'core.employment', 'core.external_ref'] };
