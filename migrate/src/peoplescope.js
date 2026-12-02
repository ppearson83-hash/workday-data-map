// INT-025: the people-data scope. Which worker fields the migration may move, checked against the sensitivity
// register, and the sign-off without which no person-related entity is loaded for real.
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';

const here = p => new URL(p, import.meta.url);
export const loadScope = (path = here('../config/people_scope.json')) => JSON.parse(readFileSync(path, 'utf8'));
export function loadRegister(path = here('../../security/sensitivity/register.csv')) {
  const classes = new Map();
  for (const line of readFileSync(path, 'utf8').split('\n').slice(1)) { const [area, table, column, cls] = line.split(','); if (cls) classes.set(`${area}.${table}.${column}`, cls); }
  return classes;
}

// The sign-off covers exactly this scope: any change to what may move makes it void.
export const scopeHash = scope => createHash('sha256').update(JSON.stringify([scope.recipient, scope.allowed_classes, scope.entities])).digest('hex').slice(0, 16);
export const isPersonEntity = (e, scope) => !!e.person_data || (scope.person_resources || []).includes(e.target?.resource);
export function signedOff(scope) {
  const s = scope.sign_off;
  return !!(s && s.by && /^\d{4}-\d{2}-\d{2}$/.test(s.date || '') && s.scope === scopeHash(scope));
}

// Every reason a person-related entity is outside the scope. Empty means the config may run.
export function scopeProblems(cfg, scope, register) {
  const problems = [];
  for (const e of cfg.entities || []) {
    if (!isPersonEntity(e, scope)) continue;
    const allow = scope.entities?.[e.id];
    if (!allow) { problems.push(`entity ${e.id} moves worker data but is not in the people scope`); continue; }
    const wdOk = new Set(allow.workday_fields || []);
    const read = new Set();
    const select = /\bSELECT\s+([\s\S]*?)\s+FROM\b/i.exec(e.source?.query || '');
    if (select) for (const part of select[1].split(',')) read.add(part.trim().split(/\s+AS\s+/i)[0].trim());
    else if (e.source?.kind !== 'wql') problems.push(`entity ${e.id}: only a WQL source with a field list can be checked against the people scope`);
    for (const f of e.fields) {
      if (f.src) read.add(String(f.src).split('.')[0]);
      for (const op of f.ops || []) if (Array.isArray(op) && ['employee_status', 'debit_minus_credit', 'concat'].includes(op[0])) for (const a of op.slice(1)) if (typeof a === 'string') read.add(a.replace(/^\$/, '').split('.')[0]);
      const col = allow.fields?.[f.dst];
      if (!col) { problems.push(`entity ${e.id}: field ${f.dst} is not on the people scope allow list`); continue; }
      const cls = register.get(col);
      if (!cls) problems.push(`entity ${e.id}: field ${f.dst} maps to ${col}, which has no sensitivity class (treated as excluded)`);
      else if (!(scope.allowed_classes || []).includes(cls)) problems.push(`entity ${e.id}: field ${f.dst} maps to ${col}, class ${cls}, which is excluded`);
    }
    for (const w of read) if (w && !wdOk.has(w)) problems.push(`entity ${e.id}: Workday field ${w} is not on the people scope allow list`);
  }
  return problems;
}
