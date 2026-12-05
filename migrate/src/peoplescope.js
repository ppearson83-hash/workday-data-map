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

// The sign-off covers exactly this scope: any change to what may move, or to the target it may move to, makes it void.
// `target` is the adapter's own name for the recipient; a scope without one is for Business Central.
export const scopeTarget = scope => scope?.target || 'business_central';
export const scopeHash = scope => createHash('sha256').update(JSON.stringify([scope.recipient, scope.purpose, scope.person_resources, scope.worker_sources, scope.allowed_classes, scope.entities, ...(scope.target ? [scope.target] : [])])).digest('hex').slice(0, 16);
// An entity moves worker data when it says so, when it writes a people resource, or when it reads a worker data
// source (a listed one, or any whose name mentions workers or employees), whatever its target is called.
export function isPersonEntity(e, scope) {
  const target = String(e.target?.resource || '').toLowerCase();
  const from = (/\bFROM\s+(\w+)/i.exec(e.source?.query || '') || [])[1] || '';
  return !!e.person_data || (scope.person_resources || []).some(r => r.toLowerCase() === target) || /employee|worker/i.test(target)
    || (scope.worker_sources || []).includes(from) || /worker|employee/i.test(from);
}
export function signedOff(scope) {
  const s = scope.sign_off;
  const day = /^\d{4}-\d{2}-\d{2}$/.test(s?.date || '') && !Number.isNaN(Date.parse(s.date)) && new Date(s.date).toISOString().slice(0, 10) === s.date;
  return !!(s && typeof s.by === 'string' && s.by.trim() && typeof s.record === 'string' && s.record.trim() && day && s.scope === scopeHash(scope));
}

// Every reason a person-related entity is outside the scope. Empty means the config may run.
export function scopeProblems(cfg, scope, register, stagerReads = {}) {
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
    // The staging route is held to the same list: the stager's reads and the staged mapping's targets.
    for (const w of stagerReads[e.id] || []) read.add(w);
    for (const f of e.staging_fields || []) {
      const col = allow.fields?.[f.dst];
      if (!col) { problems.push(`entity ${e.id}: staged field ${f.dst} is not on the people scope allow list`); continue; }
      // A staged field is held to the register like a direct one: its column needs a class the scope allows.
      const cls = register.get(col);
      if (!cls) problems.push(`entity ${e.id}: staged field ${f.dst} maps to ${col}, which has no sensitivity class (treated as excluded)`);
      else if (!(scope.allowed_classes || []).includes(cls)) problems.push(`entity ${e.id}: staged field ${f.dst} maps to ${col}, class ${cls}, which is excluded`);
    }
    for (const f of e.fields) {
      if (f.src) { if (String(f.src).includes('.')) problems.push(`entity ${e.id}: field ${f.dst} reads a nested value (${f.src}); worker fields must be named directly`); read.add(String(f.src).split('.')[0]); }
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
