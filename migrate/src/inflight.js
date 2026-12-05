// INT-026: extract the approvals and delegations still open in Workday at cutover, in the shape cutover/inflight.py
// reads, and keep them in the private store. Uses the one extract client (workday.js): each kind names any source
// kind (wql, rest, raas, inline) and maps its columns by path. Nothing here writes to Workday or to a target.
//
//   cfg.cutover = { sources: { <kind>: { source: {...}, fields: { workday_id: 'path', status: 'path', ... },
//                                        request: { position: 'path', ... }, status_map: { 'In Progress': 'in_progress' } } } }
//
// kinds: requisition, expense_report, supplier_invoice, job_change, delegation. Fields: workday_id, status, decided_on,
// awaiting, requester, subject, initiated_on (approvals); delegator, delegate, from, to, scope (delegations; scope is
// the processes a Workday delegation is limited to, empty for all: a scoped one is re-raised, never widened). request (job
// changes only) maps the proposed change: position, job_profile, supervisory_org, location, effective_date, fte,
// time_type, reason. A status the map does not name stops the run: a decided item must never be read as open.
import { writeFileSync } from 'node:fs';
import { extract } from './workday.js';
import { storeDir } from './run.js';

export const INFLIGHT_KINDS = ['requisition', 'expense_report', 'supplier_invoice', 'job_change', 'delegation'];
const STATUSES = new Set(['in_progress', 'approved', 'completed', 'denied', 'cancelled', 'rescinded']);
const FIELDS = ['workday_id', 'status', 'decided_on', 'awaiting', 'requester', 'subject', 'initiated_on', 'delegator', 'delegate', 'from', 'to', 'scope'];
const REQUEST = ['position', 'job_profile', 'supervisory_org', 'location', 'effective_date', 'fte', 'time_type', 'reason'];

const at = (row, path) => String(path).split('.').reduce((v, k) => (v == null ? v : v[k]), row);
const text = v => (v == null || v === '' ? null : typeof v === 'object' ? (v.id ?? v.descriptor ?? null) : String(v).trim() || null);
const day = v => { const t = text(v); return t ? t.slice(0, 10) : null; };
const fail = (message, code) => Object.assign(new Error(message), { code });

export function shapeItem(kind, row, def) {
  const f = def.fields || {}, item = { kind };
  for (const k of FIELDS) if (f[k]) item[k] = ['decided_on', 'initiated_on', 'from', 'to'].includes(k) ? day(at(row, f[k])) : text(at(row, f[k]));
  const raw = item.status;
  item.status = (def.status_map || {})[raw] ?? raw;
  if (kind === 'job_change' && def.request) {
    item.request = {};
    for (const k of REQUEST) if (def.request[k]) {
      const v = at(row, def.request[k]);
      if (v != null && v !== '') item.request[k] = k === 'fte' ? Number(v) : k === 'effective_date' ? day(v) : text(v);
    }
  }
  return { item, raw };
}

// Returns counts only (the report goes to public logs); the items are written to <store>/staging/<run id>/open_items.json.
export async function inflightExtract({ wd }, cfg, { runId, keep = storeDir, write = writeFileSync } = {}) {
  if (!runId || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$/.test(runId)) throw fail('cutover-extract needs a run id of letters, digits and . _ -', 'bad_run_id');
  const sources = cfg.cutover?.sources || {};
  const unknown = Object.keys(sources).filter(k => !INFLIGHT_KINDS.includes(k));
  if (unknown.length) throw fail(`unknown open-item kinds: ${unknown.join(', ')}`, 'unknown_kind');
  if (!Object.keys(sources).length) throw fail('the pipeline config has no cutover.sources', 'no_source');
  const items = [], counts = {}, badStatus = new Set();
  for (const kind of INFLIGHT_KINDS) {
    const def = sources[kind];
    if (!def) continue;
    if (!def.source || !def.fields?.workday_id || !def.fields?.status) throw fail(`cutover.sources.${kind} needs a source and the workday_id and status fields`, 'bad_source');
    const rows = await extract(wd, def.source, cfg.params || {});
    for (const row of rows) {
      const { item, raw } = shapeItem(kind, row, def);
      if (!STATUSES.has(item.status)) badStatus.add(`${kind}: ${String(raw).slice(0, 40)}`);
      items.push(item);
    }
    counts[kind] = rows.length;
  }
  const report = { command: 'cutover-extract', run_id: runId, extracted: items.length, by_kind: counts };
  // Status values are Workday's own labels, not personal data: safe to name so a person can extend status_map.
  // At most ten, 40 characters each: if fields.status points at the wrong column, little of it reaches the report.
  if (badStatus.size) return { ...report, status: 'rejected', unmapped_status_count: badStatus.size, unmapped_statuses: [...badStatus].sort().slice(0, 10) };
  const dir = keep(runId);
  write(`${dir}/open_items.json`, JSON.stringify({ source: 'workday:open_items', items }, null, 1) + '\n', { mode: 0o600 });
  return { ...report, status: 'ok', next: `python3 -m cutover.inflight <store>/staging/${runId}/open_items.json --cutover YYYY-MM-DD --target blueprint --run-id ${runId}` };
}
