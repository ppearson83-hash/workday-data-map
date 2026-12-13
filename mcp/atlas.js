// Tenant Atlas (AI-040): one Claude connector over the data map and the live tenant, map first.
//
// The live endpoint (/live/mcp, also served as /atlas/mcp) already carries the map tools and the tenant_* tools.
// This module adds what makes it one connector rather than two servers side by side:
//   atlas_route    plans an answer before any Workday call: what the map answers with no call at all, which history
//                  series already holds it, and otherwise the cheapest live route with its call estimate and the
//                  security domains that decide what the person will see.
//   atlas_history  trend and change questions from stored tenant history (counts per source per day), no Workday call
//                  for the owner role; anyone else gets a series only after a one-row probe shows they can see all of it.
//   provenance     every tool result says where it came from (map, history, tenant), which APIs were called, how many
//                  Workday calls it cost, whose sign-in it used and what limits what the person sees.
//
// History lives in a Durable Object (AtlasHistory, worker/index.js), one per tenant, never on the public site (SEC-003).
// It is filled by POST /atlas/ingest from the daily timeline job (timeline/tl.py atlas-points), signed with
// ATLAS_INGEST_KEY (HMAC-SHA256). It holds counts per source and day, never a record.
// No fs and no environment here: the Worker imports this.
import { createHmac, timingSafeEqual } from 'node:crypto';
import { verifyGithubOidc, EVAL_REPOSITORY } from '../evals/proxy/eval_model.mjs';
import SOURCES from './atlas_sources.js';

export const HISTORY_FRESH_HOURS = 36;          // a daily point younger than this answers "how many now"
export const INGEST_MAX_BYTES = 64_000;
export const INGEST_MAX_POINTS = 600;
export const INGEST_SKEW_S = 300;               // signature timestamp window, seconds
export const POINTS_MAX = 400;                  // points returned for one series
const METRIC_RE = /^[a-z][a-z0-9_]{0,20}:[a-z0-9_.-]{1,80}$/;
const ISO_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$/;
const RUN_RE = /^[A-Za-z0-9_.-]{1,80}$/;
const DOMAINS = ['security', 'business_process', 'integration', 'agents', 'finance_setup', 'people', 'health', 'activity', 'usage', 'other'];
const ALIAS_RE = /^[A-Za-z][A-Za-z0-9_]{0,99}$/;
const FILTER_RE = /^[A-Za-z0-9_ =]{1,120}$/;   // fixed filters only; templated ones ({since} ...) are never probed

// Access levels of the map's underground (MAP-040, underground/levels.json): how open each way in is. Each live step
// names the level of the API it uses, so Claude can say who could run it. A test keeps ids and names in step with
// underground/levels.json once that file is on main.
export const ACCESS_LEVELS = Object.freeze({
  rest: { depth: 1, name: 'Public REST APIs', who: 'Anyone with an API client registered in the tenant and an OAuth scope for the functional area.' },
  soap: { depth: 2, name: 'Public SOAP web services', who: 'An integration system user (or person) whose security group has Get or Put access to the operation\'s domains.' },
  connectors: { depth: 3, name: 'Reports and delivered connectors', who: 'Someone with integration or report admin rights builds the report or integration system in the tenant.' },
});
const LEVEL_OF = { tenant_wql_data_sources: 'rest', tenant_wql_fields: 'rest', tenant_wql_query: 'rest', tenant_rest_get: 'rest', tenant_soap_get: 'soap', tenant_run_report: 'connectors' };
const levelOf = (tool) => (LEVEL_OF[tool] ? { id: LEVEL_OF[tool], ...ACCESS_LEVELS[LEVEL_OF[tool]] } : null);

const ann = { readOnlyHint: true, destructiveHint: false, idempotentHint: true };
export const NEEDS = ['structure', 'security', 'count', 'records', 'trend'];

export const ATLAS_TOOLS = [
  { name: 'atlas_route', title: 'Plan the answer: map, history or live',
    description: 'Call this FIRST for any question about the Workday tenant. Give the topic (a table, business process, operation or words such as "security groups") and optionally what you need. It answers from the data map where it can (structure, process chains, which security domains apply: no Workday call), points to stored history for trend and change questions (no Workday call), and otherwise returns the cheapest live route as exact tool calls with an estimate of Workday calls and the security domains that decide what the signed-in person will see. Follow its steps in order and stop when you have the answer.',
    inputSchema: { type: 'object', properties: {
      topic: { type: 'string', minLength: 2, maxLength: 100, description: 'What the question is about, e.g. "security groups", "worker", "Hire", "suppliers".' },
      need: { type: 'string', enum: NEEDS, maxLength: 10, description: 'structure (tables, fields, links, process chains), security (who can see or do it), count (how many now), records (the rows themselves), trend (change over time). Default: read from question, else records.' },
      question: { type: 'string', maxLength: 300, description: 'The user\'s question in their words, used only to pick need when need is not given.' },
    }, required: ['topic'], additionalProperties: false },
    annotations: { title: 'Plan the answer', ...ann, openWorldHint: false } },
  { name: 'atlas_history', title: 'Tenant history over time',
    description: 'Stored history of the live tenant: counts per source per day (security groups, domain policies, business process definitions, integrations, accounts, workers, suppliers, ledger accounts, sign-ons and more), from the daily read-only snapshot. Answers "how has X changed", "since when", "how many last week" with no Workday call. Without metric it lists the series (name, domain, first and last day, points). With metric it returns the points and a summary (first, last, change, largest daily moves). The owner role sees every series; anyone else sees a series once a one-row check shows their own sign-in can see all the rows it counts.',
    inputSchema: { type: 'object', properties: {
      metric: { type: 'string', maxLength: 100, description: 'Series name from the list, e.g. "rows:all_security_groups", or just the source name "all_security_groups".' },
      domain: { type: 'string', enum: DOMAINS, maxLength: 20, description: 'List only series of this domain.' },
      since: { type: 'string', maxLength: 30, description: 'ISO date, e.g. 2026-11-01. Default: all stored points (up to 400).' },
    }, additionalProperties: false },
    annotations: { title: 'Tenant history', ...ann, openWorldHint: false } },
];
export const ATLAS_NAMES = new Set(ATLAS_TOOLS.map(t => t.name));

// ---------------------------------------------------------------- need from the question (no model: keywords only)
export function needOf(a) {
  if (a.need) return a.need;
  const q = String(a.question || '').toLowerCase();
  if (/\b(trend|over time|changed?|changes|since|growth|grew|drop(ped)?|history|last (week|month|year)|per day|daily|weekly|month on month|increase|decrease)\b/.test(q)) return 'trend';
  if (/\b(how many|count|number of|total)\b/.test(q)) return 'count';
  if (/\b(who can|access|permission|security|allowed|can see|domain|policy|policies)\b/.test(q)) return 'security';
  if (/\b(field|fields|column|columns|structure|relat\w*|linked|schema|process chain|which table|what table)\b/.test(q)) return 'structure';
  return 'records';
}

const norm = s => String(s ?? '').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');
const singular = s => s.replace(/ies$/, 'y').replace(/(ss)$/, '$1').replace(/s$/, '');
/** Daily snapshot sources whose name, alias or tables match the topic (best first). */
export function sourcesFor(topic, tables = []) {
  const t = norm(topic), ts = singular(t);
  const scored = [];
  for (const s of SOURCES) {
    const names = [s.name, norm(s.source), s.name.replace(/^all_/, ''), ...s.tables];
    let score = 0;
    if (names.some(n => n === t || singular(n) === ts)) score = 3;
    else if (s.tables.some(x => tables.includes(x))) score = 2;
    else if (t.length >= 4 && names.some(n => n.includes(ts) || ts.includes(singular(n)))) score = 1;
    if (score) scored.push([score, s]);
  }
  return scored.sort((a, b) => b[0] - a[0]).map(x => x[1]);
}
const wqlFrom = (s) => `${s.source}${s.filter ? `(${s.filter})` : ''}`;

// ---------------------------------------------------------------- atlas_route
// deps: { callTool (map), loadMap, history: async () => [series] | null }
export async function route(a, deps) {
  const need = needOf(a);
  const m = deps.loadMap();
  const found = deps.callTool('find_object', { query: a.topic, limit: 8 });
  const hits = found.rows || [];
  const table = hits.find(r => r.kind === 'table');
  const bp = hits.find(r => r.kind === 'business_process');
  const op = hits.find(r => r.kind === 'operation');
  const tables = table ? [table.id] : [];
  const srcs = sourcesFor(a.topic, tables);
  const src = srcs[0] || null;

  // Security: the catalog's securing domains for the table (table level first), the groups typically granted them.
  const access = { securing_domains: [], typical_groups: [], access_level: null, how_enforced: 'Workday applies the signed-in person\'s own security groups at call time: rows they cannot see are left out, or the call is refused. These domains come from the map (catalog); groups are typical grants (inferred), not this tenant\'s policy.' };
  if (table) {
    const doms = m.idx.domByTable.get(table.id) || [];
    const tableLevel = doms.filter(d => d.level === 'table'), colLevel = doms.filter(d => d.level !== 'table');
    access.securing_domains = [...new Set([...tableLevel, ...colLevel].map(d => d.domain))].slice(0, 8);
    access.column_secured_fields = colLevel.length;
    const groups = new Set();
    for (const d of access.securing_domains.slice(0, 3)) for (const g of m.idx.dg.get(d) || []) groups.add(g.group);
    access.typical_groups = [...groups].slice(0, 8);
  }

  // History available for this topic?
  let series = [];
  try { series = (await deps.history?.()) || []; } catch { series = []; }
  const hist = src ? series.filter(s => s.metric === `rows:${src.name}`) : [];
  const fresh = hist.find(s => s.last_at && (Date.now() - Date.parse(s.last_at)) / 3600_000 <= HISTORY_FRESH_HOURS);

  const steps = [], alternatives = [];
  const step = (tool, args, calls, why) => ({ tool, arguments: args, workday_calls: calls, why, ...(levelOf(tool) ? { access_level: levelOf(tool) } : {}) });
  if (need === 'structure') {
    if (table) steps.push(step('describe_table', { table: table.id }, 0, 'Columns, keys and links from the catalog.'), step('describe_table', { table: table.id, section: 'relationships_out' }, 0, 'What this table points to.'));
    if (bp) steps.push(step('trace_chain', { start: bp.label || bp.bp_id || bp.id }, 0, 'Process -> operation -> security chain from the knowledge bases.'));
    if (!steps.length) steps.push(step('find_object', { query: a.topic }, 0, 'Pick the exact table or process id, then describe_table or trace_chain.'));
  } else if (need === 'security') {
    steps.push(step('who_can_see', { target: table?.id || bp?.label || a.topic }, 0, 'Securing domains (catalog) and the groups typically granted them.'));
    const pol = SOURCES.find(s => s.name === 'all_domain_security_policies');
    alternatives.push(step('tenant_wql_query', { query: `SELECT * FROM ${pol.source}`, limit: 50 }, 1, 'This tenant\'s actual domain policies, if the map\'s typical groups are not enough. Needs security admin access.'));
  } else if (need === 'trend') {
    if (hist.length) steps.push(step('atlas_history', { metric: hist[0].metric }, 0, 'Stored daily counts: change over time without calling Workday.'));
    else {
      steps.push(step('atlas_history', {}, 0, src ? `No stored series for ${src.name} yet; list what history exists.` : 'List the stored series and pick the closest one.'));
      if (src) alternatives.push(step('tenant_wql_query', { query: `SELECT workdayID FROM ${wqlFrom(src)}`, limit: 1 }, 1, 'Today\'s count only (read total). One point is not a trend; history builds from the daily snapshot.'));
    }
  } else if (need === 'count') {
    if (fresh) steps.push(step('atlas_history', { metric: fresh.metric }, 0, `Latest stored count from ${fresh.last_at} (no Workday call). Use the live route only if you need the count this minute.`));
    if (src) steps.push(step('tenant_wql_query', { query: `SELECT workdayID FROM ${wqlFrom(src)}`, limit: 1 }, 1, 'Read total from the answer: one call, one row, counted as you (your security applies).'));
    else steps.push(step('tenant_wql_data_sources', { search: table?.label || a.topic }, 1, 'Find the WQL data source.'), step('tenant_wql_query', { query: 'SELECT workdayID FROM <alias>', limit: 1 }, 1, 'Read total from the answer.'));
    const soap = readOps(deps, table).filter(o => o.soap)[0];
    if (soap) alternatives.push(step('tenant_soap_get', { service: soap.service, operation: soap.operation, count: 1 }, 1, 'Total_Results from one SOAP page: heavier response than WQL.'));
  } else { // records
    if (src) steps.push(step('tenant_wql_fields', { data_source: src.source }, 1, 'Pick only the fields you need (smaller answers).'), step('tenant_wql_query', { query: `SELECT <fields> FROM ${wqlFrom(src)} WHERE <condition>`, limit: 50 }, 1, 'Up to 2,000 rows a call; later pages re-read from the first row, so filter with WHERE rather than page far.'));
    else steps.push(step('tenant_wql_data_sources', { search: table?.label || a.topic }, 1, 'Find the WQL data source.'), step('tenant_wql_fields', { data_source: '<alias>' }, 1, 'Choose fields.'), step('tenant_wql_query', { query: 'SELECT <fields> FROM <alias> WHERE <condition>' }, 1, 'One call per page.'));
    for (const o of readOps(deps, table).slice(0, 3)) alternatives.push(o.soap
      ? step('tenant_soap_get', { service: o.service, operation: o.operation }, 1, `${o.op_id}: one call per page of up to 100 records, full business object (heavier).`)
      : step('tenant_rest_get', { service: '<service>', version: '<version>', resource: '<resource>' }, 1, `${o.op_id} is a REST operation; build the path from the Workday REST directory. One call per page.`));
  }
  const calls = steps.reduce((n, s) => n + s.workday_calls, 0);
  const lv = steps.map(s => s.access_level).filter(Boolean).sort((x, y) => y.depth - x.depth)[0];
  if (lv) access.access_level = lv; // the deepest (least open) level the recommended steps need
  return {
    tool: 'atlas_route', map_version: m.version, topic: a.topic, need,
    matched: hits.slice(0, 5).map(r => ({ kind: r.kind, id: r.id, label: r.label, source: r.source })),
    answer_from: calls === 0 ? (need === 'trend' || (need === 'count' && fresh) ? 'history' : 'map') : 'tenant',
    workday_calls_estimate: calls,
    steps, alternatives,
    access,
    history: { series: hist.map(s => ({ metric: s.metric, first_at: s.first_at, last_at: s.last_at, points: s.points })), daily_source: src ? { name: src.name, wql_source: src.source, domain: src.domain } : null },
    note: 'Estimates count Workday HTTP calls (each also costs API quota and, on Workday Extend, Flex Credits). Map and history answers cost none. Live answers show only what the signed-in person may see.',
  };
}
function readOps(deps, table) {
  if (!table) return [];
  const r = deps.callTool('list_operations_for', { target: table.id, read_only: true, limit: 30 });
  return (r.rows || []).filter(o => /^get$/i.test(o.verb || '')).map(o => {
    const [service, operation] = String(o.op_id).split('.');
    return { op_id: o.op_id, service, operation, soap: /^Get_/.test(operation || '') };
  }).sort((x, y) => Number(y.soap) - Number(x.soap));
}

// ---------------------------------------------------------------- atlas_history
// deps: { history: { list(filter), points(metric, since, limit) }, isOwner: async () => bool, probe: async (series) => {total} }
export async function historyCall(a, deps) {
  if (a.since && !/^\d{4}-\d{2}-\d{2}(T[\d:.]+Z)?$/.test(a.since)) throw new AtlasError('since must be an ISO date, e.g. 2026-11-01.');
  if (!deps.history) throw new AtlasError('This server has no history store (ATLAS_HISTORY), so there is no stored history. Use atlas_route for a live count.');
  if (!a.metric) {
    const rows = await deps.history.list({ domain: a.domain });
    return { tool: 'atlas_history', source: 'history', returned: rows.length, series: rows,
      note: rows.length ? 'Pass one metric to get its points. Counts come from the daily read-only snapshot (service account, read only, owner-run; SEC-001 amendment).' : 'No history stored yet. It starts with the first daily snapshot after ATLAS_INGEST_KEY is set (mcp/ATLAS.md).' };
  }
  const metric = a.metric.includes(':') ? a.metric : `rows:${norm(a.metric)}`;
  if (!METRIC_RE.test(metric)) throw new AtlasError('metric must be a series name from the list, e.g. rows:all_security_groups.');
  const meta = (await deps.history.list({})).find(s => s.metric === metric);
  if (!meta) throw new AtlasError(`No stored series "${metric}". Call atlas_history without metric to list them.`);
  const pts = await deps.history.points(metric, a.since ? (a.since.length === 10 ? a.since + 'T00:00:00Z' : a.since) : null, POINTS_MAX);
  // Who may read it: the owner role, or someone whose own sign-in sees every row the series counts.
  let visible_because;
  if (await deps.isOwner()) visible_because = 'owner role (AUDIT_READERS)';
  else {
    const last = pts.at(-1)?.value ?? null;
    if (!meta.wql_source || meta.unit !== 'rows' || !metric.startsWith('rows:')) throw new AtlasError(`${metric} is open to the owner role only: it has no single data source to check your own access against.`);
    let seen;
    try { seen = await deps.probe(meta); } catch { seen = null; }
    if (!seen || seen.total == null) throw new AtlasError(`${metric} is open to the owner role only here: a one-row check of ${meta.wql_source} as you did not succeed, so your sign-in may not see this data.`);
    const tol = Math.max(2, Math.round((last || 0) * 0.02));
    if (last != null && Math.abs(seen.total - last) > tol) throw new AtlasError(`${metric} counts more or fewer rows than your sign-in sees in ${meta.wql_source} now, so the series would show rows your security does not give you. The owner role can read it.`);
    visible_because = `your sign-in sees all ${seen.total} rows of ${meta.wql_source} (checked with one row just now)`;
  }
  return { tool: 'atlas_history', source: 'history', metric, label: meta.label, domain: meta.domain, unit: meta.unit || 'rows', visible_because,
    summary: summarise(pts), returned: pts.length, points: pts.map(p => ({ at: p.at, value: p.value })),
    note: 'One point per daily snapshot (window 26 hours). A missing day means that run did not read the source, never that nothing changed.' };
}
export function summarise(pts) {
  if (!pts.length) return null;
  const first = pts[0], last = pts.at(-1);
  const moves = pts.slice(1).map((p, i) => ({ from: pts[i].at, to: p.at, change: p.value - pts[i].value })).filter(x => x.change !== 0);
  moves.sort((x, y) => Math.abs(y.change) - Math.abs(x.change));
  const vals = pts.map(p => p.value);
  return { first: { at: first.at, value: first.value }, last: { at: last.at, value: last.value }, change: last.value - first.value,
    change_pct: first.value ? Math.round(((last.value - first.value) / first.value) * 1000) / 10 : null,
    min: Math.min(...vals), max: Math.max(...vals), days_with_change: moves.length, largest_moves: moves.slice(0, 5),
    stale: (Date.now() - Date.parse(last.at)) / 3600_000 > HISTORY_FRESH_HOURS };
}
export class AtlasError extends Error {}

// ---------------------------------------------------------------- provenance
/** Which Workday API a URL is, without the tenant: "WQL data", "REST staffing/v6", "SOAP Human_Resources", "RaaS". */
export function apiOf(method, url) {
  const p = new URL(url).pathname;
  let m;
  if ((m = p.match(/^\/ccx\/api\/wql\/v1\/[^/]+\/(dataSources|data)/))) return `${method} WQL ${m[1]}`;
  if ((m = p.match(/^\/ccx\/api\/([^/]+)\/([^/]+)\//))) return `${method} REST ${m[1]}/${m[2]}`;
  if (p.startsWith('/ccx/service/customreport2/')) return `${method} RaaS custom report`;
  if ((m = p.match(/^\/ccx\/service\/[^/]+\/([^/]+)\//))) return `${method} SOAP ${m[1]}`;
  return `${method} other`;
}
const MAP_TOOL = new Set(['find_object', 'describe_table', 'trace_chain', 'list_operations_for', 'who_can_see', 'compare_to_target_schema', 'list_checks', 'explain_check', 'search_map']);
/** The provenance block added to every tool result. trace: { calls, apis:Set }. */
export function provenance(name, result, trace, m) {
  const answered_from = MAP_TOOL.has(name) || name === 'atlas_route' ? (name === 'atlas_route' ? 'map (plan)' : 'map')
    : name === 'atlas_history' ? 'history' : ['tenant_write_records', 'tenant_sessions', 'tenant_end_session'].includes(name) ? 'this server\'s own records' : 'tenant';
  const out = { answered_from, workday_calls: trace.calls, apis: [...trace.apis], map_version: m.version };
  if (answered_from === 'map' || answered_from === 'map (plan)') out.basis = 'Workday catalog, public API directory and the HR, PSA and Finance knowledge bases; each row says its own source (catalog, public_api_directory, workday_docs, inferred).';
  if (trace.calls) out.acting_as = 'the signed-in person (your own Workday sign-in; SEC-001)';
  if (answered_from === 'tenant') {
    const tables = new Set([...(result?.subject?.map_tables || []), ...(result?.rows || []).flatMap(r => r.map_tables || [])]);
    const alias = String(result?.subject?.query || '').match(/\bFROM\s+([A-Za-z][A-Za-z0-9_]*)/i)?.[1];
    if (alias) for (const s of SOURCES) if (s.source === alias) s.tables.forEach(t => tables.add(t));
    const doms = new Set();
    for (const t of tables) for (const d of (m.idx.domByTable.get(t) || []).filter(d => d.level === 'table')) doms.add(d.domain);
    out.visibility = (result?.total === 0 || result?.returned === 0 ? 'No rows came back. That can mean there are none, or that your security groups do not give you these rows. ' : 'Rows are limited to what your Workday security groups allow. ')
      + (doms.size ? `Securing domains for this data (map): ${[...doms].slice(0, 6).join('; ')}.` : 'Ask atlas_route or who_can_see for the securing domains.');
  }
  return out;
}

// ---------------------------------------------------------------- history store (Durable Object core)
export const HISTORY_SCHEMA = [
  'CREATE TABLE IF NOT EXISTS series (metric TEXT PRIMARY KEY, label TEXT, domain TEXT, unit TEXT, wql_source TEXT, wql_filter TEXT, updated_at TEXT)',
  'CREATE TABLE IF NOT EXISTS point (metric TEXT NOT NULL, at TEXT NOT NULL, value REAL NOT NULL, run TEXT NOT NULL, PRIMARY KEY (metric, at))',
  'CREATE TABLE IF NOT EXISTS ingest (run TEXT PRIMARY KEY, at TEXT NOT NULL, received_at TEXT NOT NULL, points INTEGER NOT NULL)',
];
export class HistoryCore {
  constructor(exec) { this.exec = exec; for (const s of HISTORY_SCHEMA) exec(s); }
  ingest(p) {
    const v = checkPayload(p);
    if (this.exec('SELECT run FROM ingest WHERE run = ?', v.run).length) return { stored: 0, duplicate: true };
    const now = new Date().toISOString();
    for (const s of v.series) this.exec('INSERT INTO series (metric, label, domain, unit, wql_source, wql_filter, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(metric) DO UPDATE SET label = excluded.label, domain = excluded.domain, unit = excluded.unit, wql_source = excluded.wql_source, wql_filter = excluded.wql_filter, updated_at = excluded.updated_at',
      s.metric, s.label, s.domain, s.unit, s.wql_source, s.wql_filter, now);
    for (const x of v.points) this.exec('INSERT INTO point (metric, at, value, run) VALUES (?, ?, ?, ?) ON CONFLICT(metric, at) DO UPDATE SET value = excluded.value, run = excluded.run', x.metric, v.at, x.value, v.run);
    this.exec('INSERT INTO ingest (run, at, received_at, points) VALUES (?, ?, ?, ?)', v.run, v.at, now, v.points.length);
    return { stored: v.points.length, duplicate: false };
  }
  list({ domain } = {}) {
    const rows = this.exec('SELECT s.metric, s.label, s.domain, s.unit, s.wql_source, s.wql_filter, MIN(p.at) AS first_at, MAX(p.at) AS last_at, COUNT(p.at) AS points FROM series s LEFT JOIN point p ON p.metric = s.metric GROUP BY s.metric ORDER BY s.domain, s.metric');
    return rows.filter(r => !domain || r.domain === domain).map(r => ({ ...r, points: Number(r.points) }));
  }
  points(metric, since, limit = POINTS_MAX) {
    const rows = since ? this.exec('SELECT at, value FROM point WHERE metric = ? AND at >= ? ORDER BY at DESC LIMIT ?', metric, since, limit)
      : this.exec('SELECT at, value FROM point WHERE metric = ? ORDER BY at DESC LIMIT ?', metric, limit);
    return rows.reverse().map(r => ({ at: r.at, value: Number(r.value) }));
  }
}

/** A payload from timeline/tl.py atlas-points, checked field by field; throws AtlasError on anything else. */
export function checkPayload(p) {
  const bad = (m) => { throw new AtlasError(m); };
  if (!p || typeof p !== 'object' || Array.isArray(p)) bad('payload must be an object');
  if (p.schema !== 'atlas-points/1') bad('schema must be atlas-points/1');
  if (typeof p.run !== 'string' || !RUN_RE.test(p.run)) bad('run must be 1-80 of A-Z a-z 0-9 _ . -');
  if (typeof p.at !== 'string' || !ISO_RE.test(p.at) || Number.isNaN(Date.parse(p.at))) bad('at must be an ISO UTC time');
  if (!Array.isArray(p.series) || !Array.isArray(p.points) || p.points.length > INGEST_MAX_POINTS || p.series.length > INGEST_MAX_POINTS) bad(`series and points must be lists of at most ${INGEST_MAX_POINTS}`);
  const series = p.series.map(s => {
    if (!s || typeof s.metric !== 'string' || !METRIC_RE.test(s.metric)) bad('series metric must look like rows:all_security_groups');
    const str = (v, n) => (v == null ? null : typeof v === 'string' && v.length <= n && !/[<>\n]/.test(v) ? v : bad('series text fields must be short plain strings'));
    const domain = DOMAINS.includes(s.domain) ? s.domain : 'other';
    const wql_source = s.wql_source == null ? null : ALIAS_RE.test(s.wql_source) ? s.wql_source : bad('wql_source must be a WQL alias');
    const wql_filter = s.wql_filter == null ? null : FILTER_RE.test(s.wql_filter) ? s.wql_filter : bad('wql_filter must be a fixed filter');
    return { metric: s.metric, label: str(s.label, 120), domain, unit: str(s.unit, 20) || 'rows', wql_source, wql_filter };
  });
  const known = new Set(series.map(s => s.metric));
  const points = p.points.map(x => {
    if (!x || !known.has(x.metric)) bad('every point needs a metric listed in series');
    if (typeof x.value !== 'number' || !Number.isFinite(x.value) || x.value < 0 || x.value > 1e12) bad('point values must be numbers from 0 to 1e12');
    return { metric: x.metric, value: x.value };
  });
  return { run: p.run, at: p.at, series, points };
}

/** HMAC check of POST /atlas/ingest: header "t=<unix seconds>,v1=<hex of HMAC-SHA256(key, t + '.' + body)>". */
export function verifyIngest(key, header, body, now = Date.now()) {
  if (!key || String(key).length < 32) return 'not_configured';
  const m = String(header || '').match(/^t=(\d{9,11}),v1=([0-9a-f]{64})$/);
  if (!m) return 'bad_signature';
  if (Math.abs(Math.floor(now / 1000) - Number(m[1])) > INGEST_SKEW_S) return 'stale_signature';
  const want = createHmac('sha256', key).update(`${m[1]}.${body}`).digest();
  const got = Buffer.from(m[2], 'hex');
  return got.length === want.length && timingSafeEqual(got, want) ? 'ok' : 'bad_signature';
}
export function signIngest(key, body, now = Date.now()) {
  const t = Math.floor(now / 1000);
  return `t=${t},v1=${createHmac('sha256', key).update(`${t}.${body}`).digest('hex')}`;
}

// CONN-002 step 3: the daily job in environment tenant-read holds no secret, so it proves who it is with a GitHub
// Actions OIDC token instead of the HMAC key: this repository, main, tenant-daily.yml (also as job_workflow_ref),
// environment tenant-read, a schedule or workflow_dispatch event. Nothing else is accepted on this route.
export const INGEST_AUDIENCE = 'workday-data-map-atlas';
const INGEST_WORKFLOW = 'tenant-daily.yml';
let _verifyOidc = (token, opts) => verifyGithubOidc(token, opts);
export function _setIngestOidcVerifier(f) { _verifyOidc = f || ((token, opts) => verifyGithubOidc(token, opts)); }
export async function verifyIngestOidc(token, now = Date.now()) {
  try {
    const c = await _verifyOidc(token, { now, workflow: `.github/workflows/${INGEST_WORKFLOW}`, audience: INGEST_AUDIENCE });
    if (c.job_workflow_ref !== `${EVAL_REPOSITORY}/.github/workflows/${INGEST_WORKFLOW}@refs/heads/main`) return 'bad_token';
    if (c.environment !== 'tenant-read') return 'bad_token';
    if (!['schedule', 'workflow_dispatch'].includes(c.event_name)) return 'bad_token';
    return 'ok';
  } catch { return 'bad_token'; }
}

/** POST /atlas/ingest. req: { method, body (string), headers }. store: the AtlasHistory stub (ingest(payload)). */
export async function handleIngest(req, env) {
  const J = (status, obj) => ({ status, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }, body: JSON.stringify(obj) });
  if (req.method !== 'POST') return J(405, { error: 'method_not_allowed' });
  if (!env.ATLAS_HISTORY) return J(503, { error: 'no_history_store' });
  const body = typeof req.body === 'string' ? req.body : '';
  if (body.length > INGEST_MAX_BYTES) return J(413, { error: 'too_large' });
  const auth = String(req.headers?.authorization || '');
  const v = req.headers?.['x-atlas-signature'] !== undefined || !auth.startsWith('Bearer ')
    ? verifyIngest(env.ATLAS_INGEST_KEY, req.headers?.['x-atlas-signature'], body)
    : (auth.length > 6000 ? 'bad_token' : await verifyIngestOidc(auth.slice(7)));
  if (v === 'not_configured') return J(503, { error: 'ingest_not_configured' });
  if (v !== 'ok') return J(401, { error: v });
  let p; try { p = JSON.parse(body); } catch { return J(400, { error: 'not_json' }); }
  const tenant = tenantOf(env);
  if (!tenant) return J(503, { error: 'no_tenant_configured' });
  try { checkPayload(p); } catch (e) { return J(400, { error: 'bad_payload', detail: e.message }); }
  const out = await historyStub(env.ATLAS_HISTORY, tenant).ingest(p);
  console.log(JSON.stringify({ event: 'atlas_ingest', run: p.run, stored: out.stored, duplicate: out.duplicate })); // counts of points only, never values
  return J(200, out);
}
export const tenantOf = (env) => (String(env.WORKDAY_TENANT_URL || '').replace(/\/+$/, '').match(/\/([A-Za-z0-9_]+)$/) || [])[1] || null;
export const historyStub = (ns, tenant) => ns.get(ns.idFromName('tenant:' + tenant));

// ---------------------------------------------------------------- in-memory store for tests and the Vercel copy
export function memoryHistoryNamespace() {
  const stores = new Map();
  const mk = () => {
    const series = new Map(), points = new Map(), runs = new Set();
    return {
      ingest: async (p) => {
        const v = checkPayload(p);
        if (runs.has(v.run)) return { stored: 0, duplicate: true };
        for (const s of v.series) series.set(s.metric, s);
        for (const x of v.points) { const k = points.get(x.metric) || new Map(); k.set(v.at, x.value); points.set(x.metric, k); }
        runs.add(v.run);
        return { stored: v.points.length, duplicate: false };
      },
      list: async ({ domain } = {}) => [...series.values()].filter(s => !domain || s.domain === domain).sort((a, b) => (a.domain + a.metric).localeCompare(b.domain + b.metric)).map(s => {
        const ats = [...(points.get(s.metric) || new Map()).keys()].sort();
        return { ...s, first_at: ats[0] || null, last_at: ats.at(-1) || null, points: ats.length };
      }),
      points: async (metric, since, limit = POINTS_MAX) => [...(points.get(metric) || new Map()).entries()].filter(([at]) => !since || at >= since).sort(([a], [b]) => a.localeCompare(b)).slice(-limit).map(([at, value]) => ({ at, value })),
    };
  };
  return { idFromName: (n) => n, get: (id) => { if (!stores.has(id)) stores.set(id, mk()); return stores.get(id); } };
}
