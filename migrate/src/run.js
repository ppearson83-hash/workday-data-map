// Commands shared by the CLI, the GitHub Actions runner and the Vercel function.
// Every command returns a plain report object: counts, statuses and totals, never source records.
import { readFileSync } from 'node:fs';
import { BcClient, bcConfig } from './bc.js';
import { WorkdayClient, workdayConfig, extract } from './workday.js';
import { loadPeriod, periodsBetween, periodStart, periodEnd } from './journals.js';
import { reconcilePeriod } from './reconcile.js';
import { loadSignoffs, judge } from './tbsignoff.js';
import { transformAll, getPath, code } from './transforms.js';
import { setup } from './setup.js';
import { loadLedgerMap, mapAccount, mapDimension } from './ledgermap.js';
import { loadScope, loadRegister, scopeProblems, isPersonEntity, signedOff, scopeTarget } from './peoplescope.js';
import { STAGERS, READERS, STAGED_TABLES, STAGER_READS, stageSql, stageJournals, readJournals, JOURNAL_TABLES, stageOpenItems, readOpenItems, OPEN_ITEM_TABLES } from './stage.js';
import { businessCentral, checkAdapter } from './adapter.js';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync, cpSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';

export function loadConfig(path = new URL('../config/pipeline.json', import.meta.url), { ledgerMapFile } = {}) {
  const cfg = JSON.parse(readFileSync(path, 'utf8'));
  const ids = new Set();
  for (const e of cfg.entities) {
    if (ids.has(e.id)) throw new Error(`duplicate entity ${e.id}`); ids.add(e.id);
    if (!e.source?.kind || !e.target?.resource || !e.target?.key || !Array.isArray(e.fields)) throw new Error(`entity ${e.id} needs source.kind, target.resource, target.key and fields`);
    for (const d of e.depends_on || []) if (!ids.has(d)) throw new Error(`entity ${e.id} depends on ${d}, which must come earlier in the load order`);
  }
  // INT-024: the account and dimension mapping lives in its own file, shared in shape with the Finance export.
  // INT-032: a company may name its own map of the same shape (migrate/src/company.js checks the file name).
  cfg.ledger_map = loadLedgerMap(new URL(ledgerMapFile || cfg.ledger_map_file || './ledger_map.json', path));
  // INT-025: worker data moves only inside the published people scope.
  cfg.people_scope = loadScope(new URL(cfg.people_scope_file || './people_scope.json', path));
  // INT-024: signed-off trial balance differences (none is the normal case).
  cfg.tb_signoffs = loadSignoffs(new URL(cfg.tb_signoffs_file || './tb_signoffs.json', path));
  const outside = scopeProblems(cfg, cfg.people_scope, loadRegister(), STAGER_READS);
  if (outside.length) throw new Error(`people scope: ${outside.join('; ')}`);
  return cfg;
}

export function clients(env = process.env, { write = false, fetch } = {}) {
  const opt = fetch ? { fetch } : {};
  return { bc: new BcClient(bcConfig(env), { ...opt, readOnly: !write }), wd: new WorkdayClient(workdayConfig(env), opt) };
}

const params = (cfg, extra = {}) => ({ ...(cfg.params || {}), ...extra });
const slim = plan => ({ entity: plan.entity, counts: plan.counts, plan_hash: plan.hash, rejects: summarise(plan.rejects) });
function summarise(rejects) { const m = {}; for (const r of rejects) m[r.code] = (m[r.code] || 0) + 1; return m; }

export async function check({ bc, wd }) {
  const out = {};
  try { const cos = await bc.companies(); out.business_central = { ok: true, companies: cos.length, target_company_found: cos.some(c => c.name === bc.cfg.company || c.displayName === bc.cfg.company) }; }
  catch (e) { out.business_central = { ok: false, http_status: e.status || null, code: e.code || null, token: bc.token ? 'issued' : 'none' }; }  // no names, ids or error text: job logs are public
  try { await wd.auth(); const ds = await wd.wqlDataSources('journal'); out.workday = { ok: true, journal_data_sources: ds.length }; }
  catch (e) { out.workday = { ok: false, http_status: e.status || null, code: e.code || null }; }
  out.status = out.business_central.ok && out.workday.ok ? 'ok' : 'failed';
  return out;
}

// Read-only look at what the target company already has, so setup gaps are known before a load.
export async function inspect({ bc }, { samples = false } = {}) {
  const co = await bc.useCompany();
  const out = { company: co?.name || bc.cfg.company };
  const look = async (name, resource, pick, opts) => {
    try { const rows = await bc.list(resource, opts); out[name] = { count: rows.length, ...(samples ? { sample: rows.slice(0, 400).map(pick) } : {}) }; }
    catch (e) { out[name] = { error: String(e.message).slice(0, 200) }; }
  };
  await look('accounts', 'accounts', a => `${a.number} ${a.displayName} [${a.category}/${a.accountType}${a.directPosting ? '' : '/no direct posting'}${a.blocked ? '/blocked' : ''}]`);
  await look('dimensions', 'dimensions', d => d.code);
  await look('dimension_values', 'dimensionValues', v => `${v.code} ${v.displayName}`);
  await look('accounting_periods', 'accountingPeriods', p => `${p.startingDate}${p.newFiscalYear ? ' FY' : ''}${p.closed ? ' closed' : ''}`);
  await look('currencies', 'currencies', c => c.code);
  await look('journals', 'journals', j => `${j.code} (${j.templateDisplayName || ''})`);
  await look('gl_entries', 'generalLedgerEntries', e => `${e.postingDate} ${e.documentNumber}`, { top: 5 });
  out.status = 'ok';
  return out;
}

// Metadata only: WQL data source names and field names matching a search term.
export async function discover({ wd }, { search, fields }) {
  const out = { status: 'ok', searches: {} };
  for (const term of String(search || '').split(',').map(t => t.trim()).filter(Boolean)) {
    const ds = await wd.wqlDataSources(term);
    out.searches[term] = ds.map(d => ({ id: d.id, alias: d.alias || d.descriptor, name: d.descriptor, prompts: (d.requiredParameters || []).map(p => p.alias || p.descriptor) }));
  }
  // Field lists and data source filters for named sources (ids from a search), still metadata only.
  for (let id of String(fields || '').split(',').map(t => t.trim()).filter(Boolean)) {
    out.fields ||= {}; out.filters ||= {};
    // A source can be named by its alias: it is looked up by exact alias, so no tenant id needs to sit in a request file.
    let realId = id;
    if (!/^[0-9a-f]{32}$/.test(id)) {
      let hit; try { hit = (await wd.wqlDataSources(id)).find(d => d.alias === id); } catch (e) { out.fields[id] = { error: String(e.message).slice(0, 200) }; continue; }
      if (!hit) { out.fields[id] = { error: 'no data source with this alias' }; continue; }
      realId = hit.id;
    }
    try { out.fields[id] = (await wd.wqlFields(realId)).map(f => `${f.alias} (${f.type?.descriptor || f.type || ''})`); } catch (e) { out.fields[id] = { error: String(e.message).slice(0, 200) }; }
    try { out.filters[id] = (await wd.wqlFilters(realId)).map(f => f.alias || f.descriptor); } catch (e) { out.filters[id] = { error: String(e.message).slice(0, 200) }; }
  }
  return out;
}

// INT-029: source rows -> blueprint tables -> a staging run -> the rows a target maps from. The target side sees
// only what the staging run holds. Needs psql (PG* variables) and Python with pyarrow; the work folder holds
// records and is removed afterwards.
// keep: a folder (the private staging store, INT-023) the finished run is copied into before the work folder goes.
export function buildRun(staged, { runId, source, tables, schemas = 'core', keep, build = fileURLToPath(new URL('../stage/build.sh', import.meta.url)) }) {
  const work = mkdtempSync(`${tmpdir()}/mg-stage-`);
  try {
    writeFileSync(`${work}/load.sql`, stageSql(staged.tables));
    try { execFileSync(build, [work, runId, source, ...tables], { stdio: ['ignore', 'ignore', 'pipe'], env: { ...process.env, STAGE_SCHEMAS: schemas } }); }
    catch (err) { throw Object.assign(new Error(`staging build failed: ${String(err.stderr || err.message).slice(0, 2000)}`), { code: 'staging_build_failed' }); }
    if (keep) cpSync(`${work}/run`, keep, { recursive: true });
    return JSON.parse(readFileSync(`${work}/rows.json`, 'utf8'));
  } finally { rmSync(work, { recursive: true, force: true }); }
}

const REPO = fileURLToPath(new URL('../..', import.meta.url));
const py = (args, opts = {}) => execFileSync('python3', args, { cwd: REPO, stdio: ['ignore', 'pipe', 'pipe'], ...opts }).toString().trim();

// INT-023: <WDMAP_SNAPSHOT_DIR>/staging/<run id>, the one place a tenant staging run is kept. Refused (by
// staging/location.py) when the store is unset or inside the repository, a git work tree or public/.
export function storeDir(runId) {
  try { return py(['-m', 'staging.location', 'store-dir', runId]); }
  catch (err) { throw Object.assign(new Error(String(err.stderr || err.message).trim().slice(0, 500)), { code: 'staging_store_refused' }); }
}

// Read tables of an existing staging run; export.py checks the run's place, each file's rows and sha256 first.
export function readRun(dir, tables) {
  const work = mkdtempSync(`${tmpdir()}/mg-read-`);
  try {
    try { py([fileURLToPath(new URL('../stage/export.py', import.meta.url)), dir, `${work}/rows.json`, ...tables]); }
    catch (err) { throw Object.assign(new Error(String(err.stderr || err.message).trim().slice(0, 500)), { code: 'staging_read_refused' }); }
    return JSON.parse(readFileSync(`${work}/rows.json`, 'utf8'));
  } finally { rmSync(work, { recursive: true, force: true }); }
}

// INT-023: what each shared staged entity is extracted from (the pipeline config) and its staged table.
export const SHARED_ENTITIES = { account: { source: cfg => cfg.setup?.accounts?.source, table: 'finance.ledger_account', schemas: 'core finance' },
  // INT-045: supervisory organisations, staged once for any target that holds departments.
  organization: { source: cfg => cfg.staged_sources?.organization?.source, table: 'core.org_unit', schemas: 'core' },
  // INT-043: finance documents still in approval, staged as drafts for the cutover loader.
  draft_document: { source: cfg => cfg.staged_sources?.draft_document?.source, table: 'finance.document', schemas: 'core finance' } };

// Extract one entity from Workday once, stage it and keep the run in the private store for every loader to read.
// source: the label the run carries; only a synthetic: label may replace workday:<entity> (fixtures and tests).
export async function stageEntity({ wd }, cfg, { entity, runId, keep = storeDir, build, source } = {}) {
  const def = SHARED_ENTITIES[entity];
  if (!def) throw Object.assign(new Error(`no shared staged entity "${entity}"`), { code: 'unknown_entity' });
  if (!runId || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$/.test(runId)) throw Object.assign(new Error('stage needs a run id of letters, digits and . _ -'), { code: 'bad_run_id' });
  if (source != null && !String(source).startsWith('synthetic:')) throw Object.assign(new Error('only a synthetic: source label may be set'), { code: 'bad_source' });
  const src = def.source(cfg);
  if (!src) throw Object.assign(new Error(`the pipeline config has no source for ${entity}`), { code: 'no_source' });
  // A run is labelled synthetic only when its rows are written into the config, never when they come from Workday.
  if (source != null && src.kind !== 'inline') throw Object.assign(new Error('a synthetic: label needs an inline source'), { code: 'bad_source' });
  const rows = await extract(wd, src, cfg.params || {});
  const staged = STAGERS[entity](rows);
  const report = { command: 'stage', entity, run_id: runId, source_rows: rows.length, stage_rejects: staged.rejects };
  if (Object.keys(staged.rejects).length) return { ...report, status: 'rejected' };
  const dir = keep(runId);
  const run = buildRun(staged, { runId, source: source || `workday:${entity}`, tables: STAGED_TABLES[entity], schemas: def.schemas, keep: dir, build });
  return { ...report, status: 'ok', as_of: run.as_of, staged: run.manifest };
}

// One period of ledger history through the blueprint's ledger tables (core + finance). Returns the lines the
// target maps from, read back from the run, in the history mapping's payload shape.
export function journalsThroughStaging(lines, { period, chart, currency, yearStartMonth, runId, build } = {}) {
  const staged = stageJournals(lines, { chart, period, currency, yearStartMonth });
  const info = { stage_rejects: staged.rejects, cannot_map: staged.cannot_map, left_out: staged.left_out };
  // A period with refused journals is not built: the caller stops on the rejects, and the ledger would refuse it anyway.
  if (Object.keys(staged.rejects).length || !staged.tables.journal_line.length) return { lines: [], info: { ...info, run_id: runId, contract_version: 1, tables: {} } };
  const run = buildRun(staged, { runId, source: 'workday:journal_lines', tables: JOURNAL_TABLES, schemas: 'core finance', build });
  const back = readJournals(run.tables);
  const total = ls => ls.reduce((t, l) => t + Math.abs(Math.round(Number(l.amount ?? (Number(l.debit) - Number(l.credit))) * 100)), 0);
  if (back.length !== staged.tables.journal_line.length || total(back) !== total(staged.tables.journal_line)) throw Object.assign(new Error('staged ledger lines read back do not match the lines staged'), { code: 'staging_readback_mismatch' });
  return { lines: back, info: { ...info, run_id: run.run_id, contract_version: 1, tables: run.manifest } };
}

// Open invoices of one kind through the blueprint's document table. Returns the lines read back from the run.
export function openItemsThroughStaging(kind, lines, { currency, control, runId, build } = {}) {
  const staged = stageOpenItems(kind, lines, { currency });
  const info = { stage_rejects: staged.rejects, cannot_map: staged.cannot_map };
  if (Object.keys(staged.rejects).length || !staged.tables.document.length) return { lines: [], info: { ...info, run_id: runId, contract_version: 1, tables: {} } };
  const run = buildRun(staged, { runId, source: `workday:open_items.${kind.id}`, tables: OPEN_ITEM_TABLES, schemas: 'core finance', build });
  const back = readOpenItems(run.tables, kind, control);
  // Document by document: the same number, party, date and cents must come back, nothing more and nothing less.
  const sig = ls => ls.map(l => JSON.stringify([String(l.documentNumber), String(l.accountNumber), String(l.postingDate).slice(0, 10), l.amountCents])).sort().join('\n');
  if (back.length !== lines.length || sig(back) !== sig(lines)) throw Object.assign(new Error('staged open items read back do not match the items staged'), { code: 'staging_readback_mismatch' });
  return { lines: back, info: { ...info, run_id: run.run_id, contract_version: 1, tables: run.manifest } };
}

export function throughStaging(e, rows, { runId, asOf, build } = {}) {
  const staged = STAGERS[e.id](rows);
  {
    const run = buildRun(staged, { runId, source: `workday:${e.id}`, tables: STAGED_TABLES[e.id], build });
    // What comes back from the run must be exactly what was staged: no row lost or added on the way through.
    const back = READERS[e.id](run.tables), accepted = Math.max(...Object.values(staged.tables).map(t => t.length));
    if (back.length !== accepted) throw Object.assign(new Error('staged rows read back do not match the rows staged'), { code: 'staging_readback_mismatch' });
    return { rows: back, source_rows: rows.length, info: { run_id: run.run_id, contract_version: 1, tables: run.manifest, stage_rejects: staged.rejects, cannot_map: staged.cannot_map } };
  }
}

export async function masters({ bc, wd }, cfg, { entities, apply = false, extra = {}, via, runId, asOf, stage = throughStaging, target } = {}) {
  // An unknown route never falls back to the direct one: the run record must say which route really ran.
  if (via != null && via !== 'staging' && via !== 'direct') { const err = new Error('unknown route'); err.code = 'unknown_route'; throw err; }
  // The target is an adapter of five calls; Business Central is the default. Another target reads the same staged rows.
  const custom = !!target; target = custom ? checkAdapter(target) : businessCentral(bc, cfg);
  // Another target reads staged rows only: it never sees source-shaped rows, and never skips the staging rules.
  // MIGRATION RULE MIG-21 (migrate/PLAYBOOK.md)
  if (custom && via !== 'staging') { const err = new Error('a target other than Business Central runs through staging only'); err.code = 'target_needs_staging'; throw err; }
  const targetName = custom ? String(target.capabilities()?.target || '') : 'business_central';
  await target.open?.();
  const report = { mode: apply ? 'apply' : 'dry_run', steps: [] };
  for (const e of cfg.entities) {
    if (entities && !entities.includes(e.id)) continue;
    // INT-025: a real load of worker data needs the scope signed off; a dry run is always allowed.
    // MIGRATION RULE MIG-09 (migrate/PLAYBOOK.md)
    if (apply && isPersonEntity(e, cfg.people_scope || {}) && !(cfg.people_scope && signedOff(cfg.people_scope))) { report.steps.push({ entity: e.id, counts: {}, rejects: {} }); report.status = 'stopped'; report.stopped_at = e.id; report.reason = cfg.people_scope ? 'people_scope_not_signed_off' : 'people_scope_not_loaded'; return report; }
    // The sign-off names who receives the worker data: it does not carry over to another target. Another target
    // is not shown worker rows even on a dry run unless the scope names it.
    if ((apply || custom) && isPersonEntity(e, cfg.people_scope || {}) && scopeTarget(cfg.people_scope) !== targetName) { report.steps.push({ entity: e.id, counts: {}, rejects: {} }); report.status = 'stopped'; report.stopped_at = e.id; report.reason = 'people_scope_names_another_target'; return report; }
    let rows = await extract(wd, e.source, params(cfg, extra));
    // Grouped sources return one row for 'no value' (e.g. journal lines with no customer); that row is not a record.
    // A row is dropped only when every listed field is blank; a half-filled row stays and is rejected by 'required'.
    const before = rows.length;
    const blank = [].concat(e.source.skip_blank || []);
    if (blank.length) rows = rows.filter(r => blank.some(p => { const v = getPath(r, p); return v != null && v !== ''; }));
    const afterBlank = rows.length;
    // via=staging: the rows go through the blueprint tables first and the target maps from the staged columns.
    let entity = e, staging = null;
    if (via === 'staging') {
      if (!STAGERS[e.id] || (!custom && !e.staging_fields)) { report.steps.push({ entity: e.id, counts: {}, rejects: {} }); report.status = 'stopped'; report.stopped_at = e.id; report.reason = 'entity_has_no_staging_path'; return report; }
      let sourceRows; ({ rows, info: staging, source_rows: sourceRows } = stage(e, rows, { runId: runId || `run-${new Date().toISOString().slice(0, 10)}`, asOf: asOf || new Date().toISOString().slice(0, 10) }));
      staging.source_rows = sourceRows ?? null;
    }
    const plan = await target.plan(entity, rows, { staged: !!staging });
    const step = slim(plan);
    if (staging) { step.staging = staging; if (Object.keys(staging.stage_rejects).length) step.rejects = { ...step.rejects, ...Object.fromEntries(Object.entries(staging.stage_rejects).map(([k, v]) => [`staging_${k}`, v])) }; }
    if (blank.length) step.skipped_blank = before - (staging ? afterBlank : rows.length);
    // Field names of the source rows (never values), so a new source can be mapped without printing records.
    if (!apply) step.source_fields = [...new Set(rows.slice(0, 5).flatMap(r => Object.keys(r)))].sort();
    // Rejected rows would be silently left out of the load, so nothing is applied until they are fixed.
    // MIGRATION RULE MIG-05 (migrate/PLAYBOOK.md)
    if (apply && (plan.rejects.length || Object.keys(staging?.stage_rejects || {}).length)) { report.steps.push(step); report.status = 'stopped'; report.stopped_at = e.id; return report; }
    if (apply) {
      const done = await target.apply(entity, plan, { staged: !!staging });
      step.applied = { create: done.create, update: done.update, failed: done.failed.length, first_errors: done.failed.slice(0, 5).map(f => `${f.status || ''} ${f.code || ''}`.trim()) };
      const keys = plan.actions.map(a => a.key);
      step.reconcile = await target.reconcile(entity, keys); delete step.reconcile.missing_keys;
      if (done.failed.length || step.reconcile.status !== 'pass') { report.steps.push(step); report.status = 'stopped'; report.stopped_at = e.id; return report; }
    }
    report.steps.push(step);
  }
  // A dry run with rejected rows is not a green light: --apply would stop at that entity.
  report.status = report.steps.some(s => Object.keys(s.rejects).length) ? 'has_rejects' : 'ok';
  return report;
}

// Journal lines for one period, mapped to { account, postingDate, documentNumber, description, amount, dimensions }.
export async function periodLines(wd, cfg, period, extra = {}, staging = null) {
  const h = cfg.history;
  const rows = await extract(wd, h.source, params(cfg, { ...extra, period, period_start: periodStart(period), period_end: periodEnd(period) }));
  const { records, rejects } = transformAll({ id: 'journal_line', target: { key: '_line' }, fields: h.fields }, rows, { crosswalks: cfg.crosswalks || {} });
  let payloads = records.map(r => r.payload), staged = null;
  // via staging: the period goes through the blueprint ledger first, and the target maps what comes back.
  if (staging && !rejects.length) {
    ({ lines: payloads, info: staged } = staging.stage(payloads, { period, chart: staging.chart, currency: staging.currency, yearStartMonth: staging.yearStartMonth, runId: staging.runId }));
    for (const [k, v] of Object.entries(staged.stage_rejects || {})) rejects.push(...Array.from({ length: v }, () => ({ code: `staging_${k}` })));
  }
  const lines = payloads.map(p => {
    const dimensions = {};
    for (const [k, v] of Object.entries(p)) if (k.startsWith('dim:') && v) dimensions[mapDimension(cfg.ledger_map, k.slice(4))] = code(v, 20);
    return { account: mapAccount(cfg.ledger_map, p.account), postingDate: p.postingDate, documentNumber: p.documentNumber, externalDocumentNumber: p.journalKey, description: p.description, amount: p.amount, dimensions };
  });
  // Sources with no usable journal number: number the period's journals 1..n in (date, source key) order.
  // The same extract always gives the same numbers, and the source key is kept as the external document number.
  if (h.doc_sequence) {
    // Numbered from the source journals, before staging: a journal the staged route leaves out (every line zero)
    // still takes its number, so both routes give every journal the same document number.
    const first = new Map();
    for (const r of records) { const k = r.payload.journalKey, d = r.payload.postingDate; if (!first.has(k) || d < first.get(k)) first.set(k, d); }
    const order = [...first].sort((a, b) => (a[1] + a[0] < b[1] + b[0] ? -1 : 1)).map(([k]) => k);
    const seq = new Map(order.map((k, i) => [k, `${h.doc_prefix || 'WD'}-${period.replace('-', '')}-${String(i + 1).padStart(5, '0')}`]));
    for (const l of lines) l.documentNumber = seq.get(l.externalDocumentNumber);
  }
  return { lines, rejects, staged };
}

// INT-024: the period before a YYYY-MM period.
const previousPeriod = p => { const [y, m] = p.split('-').map(Number); return m === 1 ? `${y - 1}-12` : `${y}-${String(m - 1).padStart(2, '0')}`; };
export const RECONCILIATION_SHAPE = 'ledger-reconciliation/1';
// The sealed record says how the runner is known, never the login itself: Actions' own log already shows who ran it.
const runByRecord = runBy => { const r = runBy && typeof runBy === 'object' ? runBy : { account: runBy || null, verified: false }; return { source: r.verified ? 'actions' : r.account ? 'unverified_label' : 'unknown', verified: !!r.verified }; };
// INT-024: open payables and receivables counts and totals, read without writing. A failure is reported as such,
// never as "nothing open".
export async function openItemsSummary(c, cfg, { fn } = {}) {
  if (!cfg.open_items?.kinds?.length) return { status: 'not_configured', kinds: [] };
  try {
    const r = await (fn || (await import('./openitems.js')).openItems)(c, cfg, { apply: false });
    return { status: r.status, kinds: (r.kinds || []).map(k => ({ kind: k.kind, items: k.lines ?? 0, open_total: k.open_total ?? 0, net_total: k.net_total ?? 0, ...(k.status ? { status: k.status } : {}) })) };
  } catch (e) { return { status: 'failed', http_status: e.status || null, code: e.bcCode || e.code || null, kinds: [] }; } // never the message
}

// History, oldest period first. Stops at the first period that does not load and reconcile.
// INT-024: a real load needs the verified independent control. Every period it posts (or finds posted) is compared
// with Workday's trial balance by account; a difference that is not zero and not signed off (tbsignoff.js) stops
// the run there, and stops the next run before it loads the following period. runBy is the account running the
// load: it is recorded, and its own sign-offs do not count.
export async function history({ bc, wd }, cfg, { from, to, apply = false, detail = false, via, runId, stage = journalsThroughStaging, runBy, openItemsFn } = {}) {
  if (via != null && via !== 'staging' && via !== 'direct') { const err = new Error('unknown route'); err.code = 'unknown_route'; throw err; }
  await bc.useCompany();
  const h = cfg.history, report = { mode: apply ? 'apply' : 'dry_run', independent_control: !!h.control?.verified, periods: [] };
  const company = cfg.company || 'default';
  const recon = report.reconciliation = { shape: RECONCILIATION_SHAPE, company, run_by: runByRecord(runBy), rows: [], signed_off: [] };
  const gate = async period => {
    const rec = await control(bc, wd, cfg, period);
    recon.rows.push(...rec.rows.map(r => ({ company, ...r })));
    const j = judge(rec.differences, { company, period, signoffs: cfg.tb_signoffs || [], runBy });
    recon.signed_off.push(...j.accepted);
    return { rec, open: j.open };
  };
  const unreconciled = (period, open, reason) => { report.status = 'stopped'; report.stopped_at = period; report.reason = reason; report.unreconciled = open; return report; };
  // MIGRATION RULE MIG-22 (migrate/PLAYBOOK.md)
  if (apply && !h.control?.verified) { report.status = 'stopped'; report.reason = 'no_verified_control'; return report; }
  const first = from || h.from;
  // Every period before this run's first one must already reconcile (or be signed off) before anything new posts.
  if (apply && first > h.from) {
    for (const prev of periodsBetween(h.from, previousPeriod(first))) {
      const g = await gate(prev);
      if (g.open.length) return unreconciled(prev, g.open, 'previous_period_unreconciled');
    }
  }
  // via staging: the chart of accounts is read once; every period is staged against it.
  let staging = null;
  if (via === 'staging') {
    report.via = 'staging';
    const a = cfg.setup.accounts;
    const chart = transformAll({ id: 'account', target: { key: 'number' }, fields: a.fields }, await extract(wd, a.source, params(cfg)), { crosswalks: cfg.crosswalks || {} });
    if (chart.rejects.length) { report.status = 'stopped'; report.stopped_at = 'chart_of_accounts'; report.rejects = summarise(chart.rejects); return report; }
    staging = { stage, chart: chart.records.map(r => r.payload), currency: params(cfg).base_currency || h.base_currency, yearStartMonth: cfg.setup.periods?.fiscal_year_start_month || 1, runId: runId || `run-${new Date().toISOString().slice(0, 10)}` };
  }
  const knownAccounts = new Set((await bc.list('accounts', { select: 'number' })).map(a => a.number));
  const dimensionIds = Object.fromEntries((await bc.list('dimensions', { select: 'id,code' })).map(d => [d.code, d.id]));
  for (const period of periodsBetween(from || h.from, to || h.to)) {
    const { lines, rejects, staged } = await periodLines(wd, cfg, period, {}, staging);
    if (rejects.length) { report.periods.push({ period, status: 'rejected', rejects: summarise(rejects), ...(staged ? { staging: staged } : {}) }); report.status = 'stopped'; report.stopped_at = period; return report; }
    const r = await loadPeriod(bc, period, lines, h, { dimensionIds, knownAccounts, dryRun: !apply });
    const row = { period, status: r.status, source_lines: r.source_lines, journal_lines: r.journal_lines, debit: r.debit, problems: summarise(r.problems || []), differences: (r.differences || []).length };
    if (staged) row.staging = staged;
    if (detail) { row.problem_detail = (r.problems || []).slice(0, 20); row.difference_detail = (r.differences || []).slice(0, 20); }
    // An empty period is checked too: Workday's trial balance must show no movement there either.
    if (apply && ['posted', 'already_posted', 'empty'].includes(r.status)) {
      const { rec, open } = await gate(period);
      row.trial_balance = { status: open.length ? 'fail' : rec.status === 'pass' ? 'pass' : 'signed_off', accounts: rec.accounts, workday_debits: rec.workday_debits, bc_debits: rec.bc_debits, differences: rec.differences.length, unsigned: open.length };
      if (detail) row.trial_balance.difference_detail = rec.differences.slice(0, 20);
      if (open.length) { report.periods.push(row); return unreconciled(period, open, 'trial_balance_differs'); }
    }
    report.periods.push(row);
    // Progress on stderr, one line per period, so a long run can be followed while the report is still being built.
    // In Actions (MIGRATE_SEAL_DIR set) the log is public, so the line count stays in the sealed result (SEC-048).
    console.error(process.env.MIGRATE_SEAL_DIR ? `${period} ${r.status}` : `${period} ${r.status} lines=${r.source_lines}`);
    if (!['posted', 'already_posted', 'would_post', 'empty'].includes(r.status)) { report.status = 'stopped'; report.stopped_at = period; return report; }
  }
  report.status = 'ok';
  if (apply) { const o = await openItemsSummary({ bc, wd }, cfg, { fn: openItemsFn }); recon.open_items_status = o.status; recon.open_items = o.kinds; }
  return report;
}

async function control(bc, wd, cfg, period) {
  const c = cfg.history.control;
  if (!c) throw new Error('no control source is configured (history.control); the trial balance check cannot run');
  const rows = await extract(wd, c.source, params(cfg, { period, period_start: periodStart(period), period_end: periodEnd(period) }));
  const { records } = transformAll({ id: 'control', target: { key: 'account' }, fields: c.fields }, rows, { crosswalks: cfg.crosswalks || {} });
  return reconcilePeriod(bc, period, records.map(r => ({ ...r.payload, account: mapAccount(cfg.ledger_map, r.payload.account) })), { docPrefix: cfg.history.doc_prefix });
}

export async function reconcile({ bc, wd }, cfg, { from, to, detail = false, runBy, openItemsFn } = {}) {
  await bc.useCompany();
  const company = cfg.company || 'default';
  const out = { periods: [], reconciliation: { shape: RECONCILIATION_SHAPE, company, run_by: runByRecord(runBy), rows: [], signed_off: [], unreconciled: [] } };
  for (const period of periodsBetween(from || cfg.history.from, to || cfg.history.to)) {
    const rec = await control(bc, wd, cfg, period);
    const j = judge(rec.differences, { company, period, signoffs: cfg.tb_signoffs || [], runBy });
    out.reconciliation.rows.push(...rec.rows.map(r => ({ company, ...r })));
    out.reconciliation.signed_off.push(...j.accepted); out.reconciliation.unreconciled.push(...j.open);
    out.periods.push({ period, status: j.open.length ? 'fail' : rec.status === 'pass' ? 'pass' : 'signed_off', accounts: rec.accounts, workday_debits: rec.workday_debits, bc_debits: rec.bc_debits, differences: rec.differences.length, unsigned: j.open.length, ...(detail ? { difference_detail: rec.differences.slice(0, 20) } : {}) });
  }
  out.status = out.periods.every(p => p.status !== 'fail') ? 'pass' : 'fail';
  const o = await openItemsSummary({ bc, wd }, cfg, { fn: openItemsFn });
  out.reconciliation.open_items_status = o.status; out.reconciliation.open_items = o.kinds;
  return out;
}

// The repeatable run: every step is safe to repeat, and the run stops at the first step that is not clean.
// History is loaded a whole month at a time, so only months that have ended are touched.
export function syncWindow(cfg, now = new Date()) {
  // A month is loaded once and never amended, so it must have settled: late journals keep arriving for a few days.
  const settled = new Date(now.getTime() - (cfg.sync?.settle_days ?? 10) * 86400000);
  const end = new Date(Date.UTC(settled.getUTCFullYear(), settled.getUTCMonth() - 1, 1));
  const start = new Date(Date.UTC(end.getUTCFullYear(), end.getUTCMonth() - (Math.max(1, cfg.sync?.months_back ?? 3) - 1), 1));
  const ym = d => d.toISOString().slice(0, 7);
  return { from: ym(start) < cfg.history.from ? cfg.history.from : ym(start), to: ym(end) };
}
// MIGRATION RULE MIG-01 (migrate/PLAYBOOK.md)
// fns: the step commands, replaceable in tests (default: the real setup, masters, history and open items).
export async function sync(c, cfg, { apply = false, now = new Date(), steps: custom, runBy, fns = {} } = {}) {
  const run = { setup, masters, history, openItems: async (...a) => (await import('./openitems.js')).openItems(...a), ...fns };
  const s = cfg.sync || {};
  const { from, to } = syncWindow(cfg, now);
  const clean = ['ok', 'pass', 'posted', 'already_posted', 'would_post', 'empty'];
  // INT-024: the run's reconciliation: trial balance rows by company, account and period, and the open payables and
  // receivables item counts and totals.
  const report = { mode: apply ? 'apply' : 'dry_run', steps: [], reconciliation: { shape: RECONCILIATION_SHAPE, company: cfg.company || 'default', run_by: runByRecord(runBy), rows: [], signed_off: [], open_items_status: 'not_run', open_items: [] } };
  const steps = custom || [
    ['setup', async () => { const r = await run.setup(c, cfg, { apply }); return { status: r.status, still_missing: r.still_missing }; }],
    ['masters', async () => { const r = await run.masters(c, cfg, { entities: s.entities, apply }); return { status: r.status, entities: r.steps.map(x => ({ entity: x.entity, counts: x.counts, rejects: x.rejects })) }; }],
    ['history', async () => {
      if (to < from) return { status: 'empty' };
      const r = await run.history(c, cfg, { from, to, apply, runBy });
      report.reconciliation.rows.push(...r.reconciliation.rows); report.reconciliation.signed_off.push(...r.reconciliation.signed_off);
      return { status: r.status, from, to, periods: r.periods.map(x => ({ period: x.period, status: x.status, trial_balance: x.trial_balance?.status })), ...(r.unreconciled ? { reason: r.reason, unreconciled: r.unreconciled } : {}) };
    }],
    ['open_items', async () => {
      report.reconciliation.open_items_status = 'failed';
      const r = await run.openItems(c, cfg, { apply });
      report.reconciliation.open_items_status = r.status;
      report.reconciliation.open_items = (r.kinds || []).map(k => ({ kind: k.kind, items: k.lines ?? 0, open_total: k.open_total ?? 0, net_total: k.net_total ?? 0, ...(k.status ? { status: k.status } : {}) }));
      return { status: r.status, lines: r.lines, already_posted: r.already_posted, posted: r.posted || 0 };
    }],
  ];
  for (const [name, fn] of steps) {
    let r; try { r = await fn(); } catch (e) { r = { status: 'failed', http_status: e.status || null, code: e.bcCode || e.code || null }; } // never the message: it can quote records
    report.steps.push({ step: name, ...r });
    const fine = clean.includes(r.status);
    if (!fine) { report.status = 'stopped'; report.stopped_at = name; return report; }
  }
  report.status = 'ok';
  return report;
}
export { getPath };
