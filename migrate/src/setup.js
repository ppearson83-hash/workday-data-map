// Ledger setup that the standard Business Central API cannot write: chart of accounts, dimensions,
// dimension values and accounting periods. Records go in as a RapidStart configuration package
// through the automation API. Only records missing from the target are sent, so a rerun sends nothing.
import { gzipSync } from 'node:zlib';
import { extract } from './workday.js';
import { mapAccount, mapDimension } from './ledgermap.js';
import { transformAll } from './transforms.js';
import { periodsBetween } from './journals.js';
import { reconciliation } from './reconciliation.js';

const AUTOMATION = 'microsoft/automation/v2.0';
const xmlEsc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

// RapidStart element names: the table or field name with punctuation and spaces removed.
export const elementName = name => { const n = String(name).replace(/[?'`]/g, '').replace(/[<>,./\\+&()%:]/g, ' ').replace(/-/g, '_').replace(/ /g, ''); return /^\d/.test(n) ? `_${n}` : n; };

// tables: [{ id, name, rows: [{ 'Field Name': value }] }] in apply order.
export function packageXml(code, tables) {
  let x = `<?xml version="1.0" encoding="UTF-16" standalone="no"?>\n<DataList Code="${xmlEsc(code)}" PackageName="${xmlEsc(code)}">`;
  for (const t of tables) {
    if (!t.rows.length) continue;
    const el = elementName(t.name);
    x += `<${el}List><TableID>${t.id}</TableID><PackageCode>${xmlEsc(code)}</PackageCode>`;
    for (const row of t.rows) x += `<${el}>${Object.entries(row).map(([k, v]) => `<${elementName(k)}>${xmlEsc(v)}</${elementName(k)}>`).join('')}</${el}>`;
    x += `</${el}List>`;
  }
  return x + '</DataList>';
}
// A .rapidstart file is the package XML as UTF-16 with a byte order mark, gzip-compressed.
export const packageFile = xml => gzipSync(Buffer.concat([Buffer.from([0xff, 0xfe]), Buffer.from(xml, 'utf16le')]));

const params = cfg => cfg.params || {};
const records = (id, key, fields, rows, cfg) => transformAll({ id, target: { key }, fields }, rows, { crosswalks: cfg.crosswalks || {} });

// What Workday has, mapped to Business Central records.
// accountRows: the chart of accounts already extracted (INT-023: read from a staged copy), in the source row shape.
export async function desired(wd, cfg, { accountRows } = {}) {
  const s = cfg.setup, out = { accounts: [], dimensions: [], values: [], periods: [], rejects: [], accountRejects: 0 };
  if (s.accounts) {
    const r = records('account', 'number', s.accounts.fields, accountRows || await extract(wd, s.accounts.source, params(cfg)), cfg);
    out.rejects.push(...r.rejects.map(x => ({ ...x, entity: 'account' })));
    for (const { payload: p } of r.records) {
      const cat = s.accounts.categories[p.type];
      if (!cat) { out.rejects.push({ code: 'unmapped_account_type', detail: `${p.number}:${p.type}`, entity: 'account' }); continue; }
      out.accounts.push({ number: mapAccount(cfg.ledger_map, p.number), displayName: p.displayName, category: cat.category, incomeBalance: cat.income_balance });
    }
  }
  for (const dim of s.dimensions || []) {
    // A dimension names its type; the shared ledger map says which Business Central dimension that is.
    const d = { ...dim, code: dim.type ? mapDimension(cfg.ledger_map, dim.type) : dim.code };
    out.dimensions.push({ code: d.code, displayName: d.name });
    const r = records(`dimension_${d.code}`, 'code', d.fields, await extract(wd, d.source, params(cfg)), cfg);
    out.rejects.push(...r.rejects);
    for (const { payload: p } of r.records) out.values.push({ dimension: d.code, code: p.code, displayName: p.displayName });
  }
  if (s.periods) {
    const fy = String(s.periods.fiscal_year_start_month || 1).padStart(2, '0');
    for (const p of periodsBetween(s.periods.from, s.periods.to)) out.periods.push({ startingDate: `${p}-01`, newFiscalYear: p.endsWith(`-${fy}`) });
  }
  return out;
}

// What the target company already holds.
export async function existing(bc) {
  const dims = await bc.list('dimensions', { select: 'id,code' });
  const byId = new Map(dims.map(d => [d.id, d.code]));
  // Values loaded by package can come back without their dimension id; those are matched by code alone.
  const accounts = await bc.list('accounts', { select: 'number,accountType,blocked,directPosting' });
  const values = (await bc.list('dimensionValues')).map(v => `${byId.get(v.dimensionId) || '*'}|${v.code}`);
  return {
    accounts: new Set(accounts.map(a => a.number)),
    // Accounts that exist but cannot take the history: headings, totals, blocked or closed to direct posting.
    unusable: new Set(accounts.filter(a => a.accountType !== 'Posting' || a.blocked || !a.directPosting).map(a => a.number)),
    dimensions: new Set(dims.map(d => d.code)),
    values: new Set(values),
    periods: new Set((await bc.list('accountingPeriods', { select: 'startingDate' })).map(p => p.startingDate)),
  };
}

export function missing(want, have) {
  return {
    accounts: want.accounts.filter(a => !have.accounts.has(a.number)),
    dimensions: want.dimensions.filter(d => !have.dimensions.has(d.code)),
    values: want.values.filter(v => !have.values.has(`${v.dimension}|${v.code}`) && !have.values.has(`*|${v.code}`)),
    periods: want.periods.filter(p => !have.periods.has(p.startingDate)),
  };
}

export function packageTables(m) {
  return [
    { id: 15, name: 'G/L Account', rows: m.accounts.map(a => ({ 'No.': a.number, Name: a.displayName, 'Account Type': 'Posting', 'Income/Balance': a.incomeBalance, 'Account Category': a.category, 'Direct Posting': '1' })) },
    { id: 50, name: 'Accounting Period', rows: m.periods.map(p => ({ 'Starting Date': p.startingDate, 'New Fiscal Year': p.newFiscalYear ? '1' : '0' })) },
    { id: 348, name: 'Dimension', rows: m.dimensions.map(d => ({ Code: d.code, Name: d.displayName, 'Code Caption': `${d.displayName} Code`, 'Filter Caption': `${d.displayName} Filter` })) },
    { id: 349, name: 'Dimension Value', rows: m.values.map(v => ({ 'Dimension Code': v.dimension, Code: v.code, Name: v.displayName, 'Dimension Value Type': 'Standard' })) },
  ];
}

const count = m => Object.fromEntries(Object.entries(m).map(([k, v]) => [k, v.length]));

export async function runPackage(bc, code, file, { pollMs = 5000, maxPolls = 120 } = {}) {
  if (!/^[A-Z0-9_-]{1,20}$/.test(code)) throw new Error('setup.package_code must be 1-20 of A-Z, 0-9, _ or -');
  for (const old of await bc.list('configurationPackages', { api: AUTOMATION, filter: `code eq '${code}'` })) await bc.remove('configurationPackages', old.id, { api: AUTOMATION });
  const pkg = await bc.create('configurationPackages', { code, packageName: code }, { api: AUTOMATION });
  await bc.request('PATCH', `${bc.co(AUTOMATION)}/configurationPackages(${pkg.id})/file('${code}')/content`, { body: file, raw: true, headers: { 'Content-Type': 'application/octet-stream', 'If-Match': '*' } });
  const state = async () => (await bc.list('configurationPackages', { api: AUTOMATION, filter: `code eq '${code}'` }))[0] || {};
  const wait = async field => {
    for (let i = 0; i < maxPolls; i++) {
      const s = await state();
      if (['Completed', 'Error'].includes(s[field])) return s;
      await bc.sleep(pollMs);
    }
    return state();
  };
  await bc.action('configurationPackages', pkg.id, 'import', { api: AUTOMATION });
  let s = await wait('importStatus');
  if (s.importStatus === 'Completed') { await bc.action('configurationPackages', pkg.id, 'apply', { api: AUTOMATION }); s = await wait('applyStatus'); }
  return { import_status: s.importStatus, import_error: s.importError || '', apply_status: s.applyStatus, apply_error: s.applyError || '', records: s.numberOfRecords, errors: s.numberOfErrors, tables: s.numberOfTables };
}

// staged (INT-023): { rows, runId, table, manifestEntry } when the chart of accounts is read from a staged copy
// instead of Workday; the report then carries the shared reconciliation (staging/reconciliation.py shape).
export async function setup({ bc, wd }, cfg, { apply = false, staged } = {}) {
  if (!cfg.setup) throw new Error('pipeline config has no "setup" section');
  await bc.useCompany();
  const want = await desired(wd, cfg, { accountRows: staged?.rows });
  const report = { mode: apply ? 'apply' : 'dry_run', workday: count({ accounts: want.accounts, dimensions: want.dimensions, values: want.values, periods: want.periods }), rejects: {} };
  for (const r of want.rejects) report.rejects[r.code] = (report.rejects[r.code] || 0) + 1;
  const have = await existing(bc);
  const todo = missing(want, have);
  const clash = want.accounts.filter(a => have.unusable.has(a.number)).length;
  if (clash) report.rejects.account_exists_but_not_postable = clash;
  report.to_create = count(todo);
  if (staged) {
    const rejected = {};
    for (const r of want.rejects) if (r.entity === 'account') rejected[r.code] = (rejected[r.code] || 0) + 1;
    if (clash) rejected.account_exists_but_not_postable = clash;
    report.reconciliation = reconciliation({ entity: 'account', target: 'business_central', mode: apply ? 'apply' : 'dry_run', runId: staged.runId,
      table: staged.table, manifestEntry: staged.manifestEntry, toCreate: todo.accounts.length, toUpdate: 0,
      unchanged: want.accounts.length - todo.accounts.length - clash, rejected });
  }
  const total = Object.values(report.to_create).reduce((a, b) => a + b, 0);
  // A staged copy that does not reconcile (two staged rows that became one Business Central account) is never applied.
  if (want.rejects.length || clash || (report.reconciliation && !report.reconciliation.balanced)) { report.status = 'rejected'; return report; }
  if (!apply || !total) { report.status = 'ok'; return report; }
  const code = cfg.setup.package_code || 'WDSETUP';
  report.package = await runPackage(bc, code, packageFile(packageXml(code, packageTables(todo))));
  report.still_missing = count(missing(want, await existing(bc)));
  const p = report.package;
  report.status = Object.values(report.still_missing).every(n => n === 0) && p.import_status === 'Completed' && p.apply_status === 'Completed' && !p.errors ? 'ok' : 'failed';
  return report;
}
