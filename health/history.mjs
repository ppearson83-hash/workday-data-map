// History adapter for the Tenant health score: one place that turns "runs over time", wherever they come from, into
// the list the score and the trend chart take: [{run_id, extracted_at, parameter_set, results: {id: {status}},
// catalogue_version?, scoring_version?}], oldest first. Statuses only: nothing here reads or keeps a measurement.
//
// Two sources today, a third expected:
//   1. Local snapshots: what the page keeps in the browser (localStorage) and sends with each /health/score call.
//      parseHistory() takes that list as it is (strict: a malformed entry or too many entries refuses the request).
//   2. An imported snapshot file: importHistory() takes the JSON a person picked on the page. Shapes it accepts
//      (snapshotsOf): one snapshot {run_id, extracted_at, catalogue_version, results: {id: {status}}}; a list of
//      them; {snapshots: [...]} or {history: [...]}; and the page's own "Download snapshot JSON" ({snapshot: {...}}).
//   3. The daily snapshot / change ledger of "Track tenant changes over time" (TH-024..031, not on main yet) should
//      export one of the shapes above, or add its own shape to snapshotsOf(); nothing else needs to change.
// An import is merged with the local snapshots, validated entry by entry (an entry that is not a snapshot is
// dropped and counted, not fatal: a file may hold other things), de-duplicated by run_id (the later one wins),
// sorted by extracted_at and cut to the newest HISTORY_MAX. No fs and no environment: the Worker imports this.
import { checkParameterSet, VALID_STATUS } from './score.mjs';

/** Snapshots kept and scored per request. Scoring the trend is one score() per snapshot: 36 snapshots of the 31
 *  runnable checks take well under a millisecond of the Worker's ~10 ms (measured; see health/README.md). */
export const HISTORY_MAX = 36;
/** Entries looked at in one imported file, before validation and the cut to HISTORY_MAX. */
export const IMPORT_MAX = 400;
const RESULTS_MAX = 500;
const VERSION_RE = /^[\w.-]{1,20}$/;
const ID_RE = /^[A-Z]{1,6}(-[A-Za-z0-9]{1,10}){1,4}$/;
const DETAIL_RE = /^[A-Za-z][A-Za-z0-9]{0,39}$/; // a runner error class name (the reason a check was not tested), nothing else
const isObj = (v) => !!v && typeof v === 'object' && !Array.isArray(v);

/** {check id: {status}} with known statuses only (other fields are dropped, but a result's error class name is kept
 *  as `detail` when keepDetail is set); null when malformed. */
export function parseStatuses(r, allowed = null, keepDetail = false) {
  if (!isObj(r)) return null;
  const e = Object.entries(r);
  if (e.length > RESULTS_MAX) return null;
  const out = {};
  for (const [id, x] of e) {
    if (!ID_RE.test(id) || (allowed && !allowed.has(id)) || !isObj(x) || !VALID_STATUS.has(x.status)) return null;
    out[id] = { status: x.status };
    if (keepDetail && typeof x.detail === 'string' && DETAIL_RE.test(x.detail)) out[id].detail = x.detail;
  }
  return out;
}

/** A run's parameter set, cleaned by score.mjs: null when none was given, undefined when malformed. */
export function parseParameters(p) {
  if (p === undefined || p === null) return null;
  try { return checkParameterSet(p); } catch { return undefined; }
}

/** One snapshot, cleaned: null when it is not one. */
function parseSnapshot(s) {
  if (!isObj(s)) return null;
  const results = parseStatuses(s.results);
  if (!results) return null;
  const str = (v, n) => (typeof v === 'string' && v.length <= n ? v : null);
  const parameter_set = parseParameters(s.parameter_set);
  if (parameter_set === undefined) return null;
  const snap = { run_id: str(s.run_id, 64), extracted_at: str(s.extracted_at, 40), parameter_set, results };
  // versions the snapshot was taken under (optional): only used to mark restated points on the trend
  for (const k of ['catalogue_version', 'scoring_version']) if (typeof s[k] === 'string' && VERSION_RE.test(s[k])) snap[k] = s[k];
  return snap;
}

/** History from the browser: [{run_id, extracted_at, results: {id: {status}}}], oldest first. Statuses only.
 *  null when it is not a list of at most HISTORY_MAX snapshots. */
export function parseHistory(h) {
  if (h === undefined || h === null) return [];
  if (!Array.isArray(h) || h.length > HISTORY_MAX) return null;
  const out = [];
  for (const s of h) {
    const snap = parseSnapshot(s);
    if (!snap) return null;
    out.push(snap);
  }
  return out;
}

/** The snapshot-like entries of an imported file, whatever its shape; null when it has none of the known shapes. */
export function snapshotsOf(input) {
  if (Array.isArray(input)) return input;
  if (!isObj(input)) return null;
  for (const k of ['snapshots', 'history']) if (Array.isArray(input[k])) return input[k];
  if (isObj(input.snapshot) && isObj(input.snapshot.results)) return [input.snapshot];
  if (isObj(input.results)) return [input];
  return null;
}

/** Merge an imported file into the local snapshots. Returns {snapshots (oldest first, at most HISTORY_MAX), imported,
 *  dropped (entries that were not snapshots), trimmed (older snapshots cut by the cap)}; null when the file has no
 *  known shape, holds more than IMPORT_MAX entries, or `local` is not a list of snapshots. */
export function importHistory(file, local = []) {
  const raw = snapshotsOf(file);
  if (!raw || raw.length > IMPORT_MAX || !Array.isArray(local) || local.length > IMPORT_MAX) return null;
  const mine = [];
  for (const s of local) { const snap = parseSnapshot(s); if (!snap) return null; mine.push(snap); }
  const fresh = raw.map(parseSnapshot).filter(Boolean);
  // later entries win a run_id; snapshots without one are all kept
  const byId = new Map(), all = [];
  [...mine, ...fresh].forEach((s, i) => { if (s.run_id !== null) byId.set(s.run_id, i); });
  [...mine, ...fresh].forEach((s, i) => { if (s.run_id === null || byId.get(s.run_id) === i) all.push([s, i]); });
  // by time, then by the order given (a snapshot with no time keeps its place at the front)
  all.sort((a, b) => { const x = a[0].extracted_at || '', y = b[0].extracted_at || ''; return x < y ? -1 : x > y ? 1 : a[1] - b[1]; });
  const snapshots = all.map(([s]) => s).slice(-HISTORY_MAX);
  return { snapshots, imported: fresh.length, dropped: raw.length - fresh.length, trimmed: all.length - snapshots.length };
}
