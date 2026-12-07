// INT-029: source -> staging. Turns extracted Workday rows into rows of the blueprint tables, as SQL for a
// throwaway Postgres that staging/writer.py then writes out as a staging run. Targets read that run only.
// Every id is derived from the source key, so the same extract always gives the same staging run.
import { createHash } from 'node:crypto';
import { getPath, cents, code } from './transforms.js';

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
      const person = stableId('person', number);
      tables.person.push({ id: person, public_id: `P-${number}`, preferred_name: text(`${given} ${family}`), legal_name: JSON.stringify({ given, family }), work_email: email || null, created_at: '1970-01-01T00:00:00Z' });
      tables.employment.push({ id: stableId('employment', number), person_id: person, worker_number: number, worker_type: 'employee',
        status: !truthy(active) ? 'terminated' : truthy(getPath(r, 'onLeave')) ? 'on_leave' : 'active', hire_date: hired, termination_date: left,
        // INT-042 (core 0060): the profile title, cut to the column's 255 characters.
        business_title: [...text(getPath(r, 'businessTitle'))].slice(0, 255).join('') || null });
      tables.external_ref.push({ system: 'workday', object: 'worker', external_id: number, internal_id: person });
    }
    return { tables, rejects, cannot_map: [] };
  },
  // Finance masters. Each entity is staged on its own run.
  currency(rows) {
    const tables = { currency: [] }, rejects = {}, seen = new Set();
    const reject = code => { rejects[code] = (rejects[code] || 0) + 1; };
    for (const r of rows) {
      const code = text(getPath(r, 'id')).toUpperCase();
      if (!code) { reject('no_currency_code'); continue; }
      // The blueprint holds ISO 4217 codes only; anything else is refused, never cut to three letters.
      if (!/^[A-Z]{3}$/.test(code)) { reject('not_an_iso_currency_code'); continue; }
      if (seen.has(code)) { reject('duplicate_currency_code'); continue; }
      const name = text(getPath(r, 'descriptor'));
      if (!name) { reject('no_currency_name'); continue; }
      seen.add(code);
      tables.currency.push({ code, name });
    }
    return { tables, rejects, cannot_map: [] };
  },
  // INT-023: the chart of accounts, staged once and read by both the Business Central setup and the blueprint
  // finance loader. Source rows are the setup.accounts WQL rows (identifier, accountName, ledgerAccountType).
  account(rows) {
    const tables = { ledger_account: [], external_ref: [] }, rejects = {}, seen = new Map();
    const reject = code => { rejects[code] = (rejects[code] || 0) + 1; };
    for (const r of rows) {
      const number = text(getPath(r, 'identifier'));
      if (!number) { reject('no_account_id'); continue; }
      const name = text(getPath(r, 'accountName')) || number;
      const type = ACCOUNT_TYPES[text(getPath(r, 'ledgerAccountType.descriptor') ?? getPath(r, 'ledgerAccountType')).toLowerCase()];
      const sig = `${name}|${type}`;
      // The same account twice with the same name and type is one account; anything else is a conflict.
      if (seen.has(number)) { if (seen.get(number) !== sig) reject('duplicate_account_id'); continue; }
      if (!type) { reject('unknown_account_type'); continue; }
      seen.set(number, sig);
      const id = stableId('ledger_account', number);
      tables.ledger_account.push({ id, code: number, name, account_type: type, valid_from: '1900-01-01' });
      tables.external_ref.push({ system: 'workday', object: 'ledger_account', external_id: number, internal_id: id });
    }
    return { tables, rejects, cannot_map: [] };
  },
  // INT-045: supervisory organisations, for targets that hold departments (ServiceNow cmn_department and others).
  // Source rows carry code, name and parent_code (the superior organisation's code, blank at the top). The org tree is
  // staged parents first, so every reader and loader sees a parent before its children. Managers and members are not
  // staged: an org row holds no person data. The id and external_ref follow the HR and cutover loaders: one
  // 'organization' namespace keyed by the Workday id alone, with org_type a column.
  organization(rows) {
    const tables = { org_unit: [], external_ref: [] }, rejects = {}, byCode = new Map();
    const reject = (code, n = 1) => { rejects[code] = (rejects[code] || 0) + n; };
    for (const r of rows) {
      const code = text(getPath(r, 'code'));
      if (!code) { reject('no_org_code'); continue; }
      const name = text(getPath(r, 'name')), parent = text(getPath(r, 'parent_code'));
      const sig = `${name}|${parent}`;
      // The same org twice with the same name and parent is one org; anything else is a conflict.
      if (byCode.has(code)) { if (byCode.get(code).sig !== sig) reject('duplicate_org_code'); continue; }
      if (!name) { reject('no_org_name'); continue; }
      if (parent === code) { reject('org_is_its_own_parent'); continue; }
      byCode.set(code, { code, name, parent, sig });
    }
    // Parents first. An org whose parent is not in the rows, or that sits in a loop, is refused with its subtree.
    const placed = new Set(), order = [];
    let progress = true;
    while (progress) {
      progress = false;
      for (const o of byCode.values()) {
        if (placed.has(o.code) || (o.parent && !placed.has(o.parent))) continue;
        placed.add(o.code); order.push(o); progress = true;
      }
    }
    const left = [...byCode.values()].filter(o => !placed.has(o.code));
    const loops = new Set();
    for (const o of left) { const seen = new Set(); let c = o; while (c && !seen.has(c.code)) { seen.add(c.code); c = byCode.get(c.parent); } if (c) loops.add(o.code); }
    if (left.length) {
      const orphans = left.filter(o => !loops.has(o.code)).length;
      if (orphans) reject('org_parent_not_in_rows', orphans);
      if (left.length - orphans) reject('org_parent_loop', left.length - orphans);
    }
    for (const o of order) {
      const id = stableId('org_unit', o.code);
      tables.org_unit.push({ id, org_type: 'supervisory', code: o.code, name: o.name, parent_id: o.parent ? stableId('org_unit', o.parent) : null, valid_during: '[1970-01-01,)', created_at: '1970-01-01T00:00:00Z' });
      tables.external_ref.push({ system: 'workday', object: 'organization', external_id: o.code, internal_id: id });
    }
    return { tables, rejects, cannot_map: [] };
  },
  // INT-043: finance documents still in approval in Workday, as blueprint drafts, so cutover can submit them through the
  // blueprint's own routing (finance fin_load_inflight). Source rows are one per document line: document_id,
  // document_type, document_number, company_id, supplier_id (supplier invoices), worker_id (expense reports: who it is for), document_date, due_date, currency, line_number,
  // line_amount, line_memo, ledger_account and dim_<dimension type> (or dim:<type>) worktag codes.
  // Who raised it and who it waits on come from the cutover extract, not from staging. The rows the document names
  // (company, supplier, accounts, worktag values) are kept as their Workday codes in external_ids, because the
  // cutover loader finds them by the Workday ids the migration loaded them under; staging holds no ids for them.
  draft_document(rows) {
    const tables = { currency: [], company: [], document: [], document_line: [] }, rejects = {}, docs = new Map(), bad = new Set();
    const reject = (code, n = 1) => { rejects[code] = (rejects[code] || 0) + n; };
    for (const r of rows) {
      const wid = text(getPath(r, 'document_id'));
      if (!wid) { reject('no_document_id'); continue; }
      const type = DRAFT_TYPES[text(getPath(r, 'document_type.descriptor') ?? getPath(r, 'document_type')).toLowerCase()];
      const head = { type, number: text(getPath(r, 'document_number')), company: text(getPath(r, 'company_id')), supplier: text(getPath(r, 'supplier_id')), worker: text(getPath(r, 'worker_id')),
                     date: day(getPath(r, 'document_date')), due: day(getPath(r, 'due_date')), currency: text(getPath(r, 'currency')).toUpperCase() };
      const sig = JSON.stringify(head);
      if (!docs.has(wid)) docs.set(wid, { head, sig, lines: new Map() });
      const d = docs.get(wid);
      // Every line repeats the header; a line that disagrees with it, or a header that cannot be read, refuses the document.
      if (d.sig !== sig) { bad.add(wid); continue; }
      const no = Number(text(getPath(r, 'line_number'))), amount = text(getPath(r, 'line_amount'));
      if (!Number.isInteger(no) || no < 1 || d.lines.has(no) || !/^-?\d+(\.\d+)?$/.test(amount)) { bad.add(wid); continue; }
      const dims = Object.keys(r).filter(k => /^dim[:_]/.test(k) && text(r[k])).map(k => ({ dimension_type: k.slice(4), value_code: text(r[k]), share: 1 }))
        .sort((a, b) => (a.dimension_type < b.dimension_type ? -1 : a.dimension_type > b.dimension_type ? 1 : 0));
      d.lines.set(no, { line_no: no, amount, description: text(getPath(r, 'line_memo')).slice(0, 500) || null, account_code: text(getPath(r, 'ledger_account')) || null, dimensions: dims });
    }
    const companies = new Set(), currencies = new Set();
    for (const [wid, d] of [...docs].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))) {
      const h = d.head;
      if (bad.has(wid)) { reject('document_lines_disagree'); continue; }
      if (!h.type) { reject('not_a_carried_document_type'); continue; }
      if (!h.company) { reject('no_company'); continue; }
      if (!h.date || h.due === undefined) { reject('bad_date'); continue; }
      if (!/^[A-Z]{3}$/.test(h.currency)) { reject('not_an_iso_currency_code'); continue; }
      if (h.type === 'supplier_invoice' && !h.supplier) { reject('no_supplier'); continue; }
      if (h.type === 'expense_report' && !h.worker) { reject('no_worker'); continue; }
      const company = stableId('company', h.company), id = stableId('document', wid);
      if (!currencies.has(h.currency)) { currencies.add(h.currency); tables.currency.push({ code: h.currency, name: h.currency }); }
      if (!companies.has(h.company)) {
        companies.add(h.company);
        tables.company.push({ id: company, code: h.company, name: h.company, base_currency: h.currency, valid_during: '[1970-01-01,)', created_at: PINNED });
      }
      const lines = [...d.lines.values()].sort((a, b) => a.line_no - b.line_no);
      const total = fixed2(lines.reduce((t, l) => t + cents(l.amount), 0));
      tables.document.push({ id, doc_type: h.type, company_id: company, number: h.number || null, doc_date: h.date, due_date: h.due, currency: h.currency,
        total, state: 'draft', created_by_type: 'integration', created_at: PINNED,
        external_ids: JSON.stringify({ workday: wid, company: h.company, party: (h.type === 'supplier_invoice' ? h.supplier : h.type === 'expense_report' ? h.worker : '') || null,
          lines: lines.map(l => ({ line_no: l.line_no, account_code: l.account_code, dimensions: l.dimensions })) }) });
      for (const l of lines) tables.document_line.push({ id: stableId('document_line', `${wid}:${l.line_no}`), document_id: id, line_no: l.line_no, description: l.description, amount: l.amount });
    }
    // Dimension values, accounts and parties are named by code only: the blueprint resolves them at cutover.
    return { tables, rejects, cannot_map: [] };
  },
  customer: rows => party(rows, { role: 'customer', object: 'customer', id: 'id', name: 'customer.descriptor' }),
  vendor: rows => party(rows, { role: 'supplier', object: 'supplier', id: 'supplierID', name: 'supplierName' }),
  vendor_ledger: rows => party(rows, { role: 'supplier', object: 'supplier', id: 'id', name: 'supplier.descriptor' }),
};

// A customer or supplier becomes one party row with that role, plus its Workday key in external_ref.
// The dates a party is usable from are pinned, so the same source rows always stage to the same bytes.
function party(rows, { role, object, id, name }) {
  const tables = { party: [], external_ref: [] }, rejects = {}, seen = new Map();
  const reject = code => { rejects[code] = (rejects[code] || 0) + 1; };
  for (const r of rows) {
    const number = text(getPath(r, id));
    if (!number) { reject('no_party_id'); continue; }
    const label = text(getPath(r, name));
    // As on the direct route: the same party twice with the same name is one party; two names is a conflict.
    if (seen.has(number)) { if (seen.get(number) !== label) reject('duplicate_party_id'); continue; }
    if (!label) { reject('no_party_name'); continue; }
    seen.set(number, label);
    // One supplier is one party whichever supplier source it was seen in.
    const pid = stableId(`party:${role}`, number);
    tables.party.push({ id: pid, party_number: number, name: label, roles: `{${role}}`, valid_during: '[1970-01-01,)', created_at: '1970-01-01T00:00:00Z' });
    tables.external_ref.push({ system: 'workday', object, external_id: number, internal_id: pid });
  }
  return { tables, rejects, cannot_map: [] };
}

const ORDER = ['currency', 'company', 'org_unit', 'person', 'employment', 'party', 'fiscal_year', 'fiscal_period', 'ledger_account', 'journal', 'journal_line', 'document', 'document_line', 'external_ref', 'bp_definition'];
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
      return { worker_number: e.worker_number, status: e.status, hire_date: e.hire_date || '', termination_date: e.termination_date || '', business_title: e.business_title || '', given: name.given || '', family: name.family || '', work_email: p.work_email || '' };
    });
  },
  currency: run => (run['core.currency'] || []).map(c => ({ code: c.code, name: c.name })),
  // Supervisory organisations, parents first (a run's tables come back in key order, not load order), each level
  // by code, with the parent's code rather than its id.
  organization(run) {
    const units = (run['core.org_unit'] || []).filter(o => o.org_type === 'supervisory');
    const byId = new Map(units.map(o => [o.id, o]));
    const depth = o => { let d = 0, c = o; const seen = new Set(); while (c?.parent_id && byId.has(c.parent_id) && !seen.has(c.id)) { seen.add(c.id); c = byId.get(c.parent_id); d++; } return d; };
    return units.map(o => ({ o, d: depth(o) })).sort((a, b) => a.d - b.d || (a.o.code < b.o.code ? -1 : a.o.code > b.o.code ? 1 : 0))
      .map(({ o }) => ({ org_code: o.code, name: o.name, parent_code: o.parent_id ? byId.get(o.parent_id)?.code || '' : '' }));
  },
  customer: run => parties(run, 'customer'),
  vendor: run => parties(run, 'supplier'),
  vendor_ledger: run => parties(run, 'supplier'),
  // INT-043: each staged draft as finance fin_load_inflight takes it, with the Workday codes the cutover loader resolves.
  draft_document: run => draftDocuments(run),
  // Back into the source row shape, so the Business Central setup applies its own field mapping unchanged.
  account: run => (run['finance.ledger_account'] || []).map(a => ({ identifier: a.code, accountName: a.name, ledgerAccountType: { descriptor: TYPE_NAMES[a.account_type] || a.account_type } })),
};
const TYPE_NAMES = { asset: 'Asset', liability: 'Liability', equity: 'Equity', revenue: 'Income', expense: 'Expense' };
// The staging writer hands an array column back as JSON text; a list is accepted too.
const roleList = v => { if (Array.isArray(v)) return v; try { const a = JSON.parse(v || '[]'); return Array.isArray(a) ? a : []; } catch { return []; } };
const parties = (run, role) => (run['core.party'] || []).filter(p => roleList(p.roles).includes(role)).map(p => ({ party_number: p.party_number, name: p.name }));
const PARTY_TABLES = ['core.party', 'core.external_ref'];
const DRAFT_TYPES = { 'supplier invoice': 'supplier_invoice', supplier_invoice: 'supplier_invoice', 'expense report': 'expense_report', expense_report: 'expense_report', requisition: 'requisition' };
export function draftDocuments(run) {
  const companies = new Map((run['core.company'] || []).map(c => [c.id, c.code]));
  const lines = new Map();
  for (const l of run['finance.document_line'] || []) { if (!lines.has(l.document_id)) lines.set(l.document_id, []); lines.get(l.document_id).push(l); }
  return (run['finance.document'] || []).filter(d => d.state === 'draft').map(d => {
    const x = typeof d.external_ids === 'string' ? JSON.parse(d.external_ids) : d.external_ids || {};
    const keyed = new Map((x.lines || []).map(l => [l.line_no, l]));
    const own = (lines.get(d.id) || []).sort((a, b) => a.line_no - b.line_no);
    if (companies.get(d.company_id) !== x.company || own.length !== keyed.size || own.some(l => !keyed.has(l.line_no)))
      throw Object.assign(new Error('a staged draft does not match its lines or company'), { code: 'staging_readback_mismatch' });
    return { workday_id: x.workday, document: { doc_type: d.doc_type, company_workday_id: x.company, party_workday_id: x.party ?? null, number: d.number || null,
      doc_date: String(d.doc_date).slice(0, 10), due_date: d.due_date ? String(d.due_date).slice(0, 10) : null, currency: d.currency,
      lines: own.map(l => ({ line_no: l.line_no, amount: String(l.amount), description: l.description || null, account_code: keyed.get(l.line_no).account_code, dimensions: keyed.get(l.line_no).dimensions })) } };
  }).sort((a, b) => (a.workday_id < b.workday_id ? -1 : a.workday_id > b.workday_id ? 1 : 0));
}
export const STAGED_TABLES = { employee: ['core.person', 'core.employment', 'core.external_ref'], currency: ['core.currency'], organization: ['core.org_unit', 'core.external_ref'], customer: PARTY_TABLES, vendor: PARTY_TABLES, vendor_ledger: PARTY_TABLES, account: ['finance.ledger_account', 'core.external_ref'], draft_document: ['core.company', 'finance.document', 'finance.document_line'] };

// ---------- ledger history (INT-029): one period of posted journals into the blueprint's own ledger tables ----------
// The blueprint ledger refuses what a ledger must refuse (a journal that does not balance, a summary or unknown
// account, a date outside its period), so a period that stages is a period the hub itself would have accepted.
const ACCOUNT_TYPES = { asset: 'asset', liability: 'liability', equity: 'equity', income: 'revenue', revenue: 'revenue', expense: 'expense' };
const PINNED = '1970-01-01T00:00:00Z';
const fixed2 = c => `${c < 0 ? '-' : ''}${Math.floor(Math.abs(c) / 100)}.${String(Math.abs(c) % 100).padStart(2, '0')}`;
const lastDay = (y, m) => new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);

// lines: the history mapping's payloads, source codes still in place ({ _line, account, postingDate, journalKey, amount, 'dim:<type>' }).
// chart: [{ number, displayName, type }] from the chart of accounts source. period: 'YYYY-MM'.
export function stageJournals(lines, { chart, period, currency, yearStartMonth = 1 }) {
  const tables = { currency: [], company: [], fiscal_year: [], fiscal_period: [], ledger_account: [], journal: [], journal_line: [], external_ref: [] };
  const rejects = {}; const reject = (code, n = 1) => { rejects[code] = (rejects[code] || 0) + n; };
  const [py, pm] = period.split('-').map(Number);
  const ccy = text(currency).toUpperCase();
  if (!/^[A-Z]{3}$/.test(ccy)) { reject('no_base_currency'); return { tables, rejects, cannot_map: [], left_out: {} }; }
  const company = stableId('company', 'source');
  tables.currency.push({ code: ccy, name: ccy });
  tables.company.push({ id: company, code: 'SOURCE', name: 'Source company', base_currency: ccy, valid_during: '[1970-01-01,)', created_at: PINNED });
  // The fiscal year that holds the period, and the period itself, open so the history can post.
  const fyYear = pm >= yearStartMonth ? py : py - 1, endMonth = yearStartMonth === 1 ? 12 : yearStartMonth - 1, endYear = yearStartMonth === 1 ? fyYear : fyYear + 1;
  const fy = stableId('fiscal_year', String(fyYear));
  tables.fiscal_year.push({ id: fy, company_id: company, code: `FY${endYear}`, starts_on: `${fyYear}-${String(yearStartMonth).padStart(2, '0')}-01`, ends_on: lastDay(endYear, endMonth) });
  const fp = stableId('fiscal_period', period);
  tables.fiscal_period.push({ id: fp, company_id: company, fiscal_year_id: fy, year: endYear, period: ((pm - yearStartMonth + 12) % 12) + 1, starts_on: `${period}-01`, ends_on: lastDay(py, pm), status: 'open' });
  const accounts = new Map();
  for (const a of chart || []) {
    const number = text(a.number); if (!number || accounts.has(number)) continue;
    const type = ACCOUNT_TYPES[text(a.type).toLowerCase()];
    accounts.set(number, { id: stableId('ledger_account', number), type });
    if (type) tables.ledger_account.push({ id: stableId('ledger_account', number), code: number, name: text(a.displayName) || number, account_type: type, valid_from: '1900-01-01' });
  }
  // Group the lines by source journal; a line with no amount is not a ledger line.
  const journals = new Map(); let zero = 0, memos = 0;
  for (const l of lines) {
    // The source key and dimension values are kept exactly as extracted: the target's own mapping cleans them, as on the direct route.
    const key = String(l.journalKey ?? ''), c = cents(l.amount);
    if (text(l.description)) memos++;
    if (c === 0) { zero++; continue; }
    if (!journals.has(key)) journals.set(key, []);
    journals.get(key).push({ ...l, c });
  }
  const seenLines = new Set();
  for (const [key, ls] of [...journals].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))) {
    const dates = new Set(ls.map(l => day(l.postingDate)));
    const bad = dates.has(undefined) || dates.has(null) ? 'bad_date'
      : dates.size > 1 ? 'journal_with_two_dates'
      : [...dates][0].slice(0, 7) !== period ? 'date_outside_period'
      : ls.some(l => !accounts.has(text(l.account))) ? 'account_not_in_chart'
      : ls.some(l => !accounts.get(text(l.account)).type) ? 'unknown_account_type'
      : ls.reduce((t, l) => t + l.c, 0) !== 0 ? 'journal_not_balanced'
      : ls.length < 2 ? 'journal_with_one_line'
      : ls.some(l => !text(l._line) || seenLines.has(text(l._line))) || new Set(ls.map(l => text(l._line))).size !== ls.length ? 'duplicate_line_id' : null;
    if (bad) { reject(bad); continue; }
    const jid = stableId('journal', key);
    tables.journal.push({ id: jid, company_id: company, fiscal_period_id: fp, journal_source: 'manual', accounting_date: [...dates][0], posted_at: PINNED, posted_by_type: 'integration', idempotency_key: `workday_journal:${jid}:v1` });
    tables.external_ref.push({ system: 'workday', object: 'journal', external_id: key, internal_id: jid });
    for (const l of ls) {
      seenLines.add(text(l._line));
      const dims = Object.fromEntries(Object.entries(l).filter(([k, v]) => k.startsWith('dim:') && v).map(([k, v]) => [k.slice(4), String(v)]).sort(([a], [b]) => (a < b ? -1 : 1)));
      tables.journal_line.push({ id: stableId('journal_line', text(l._line)), journal_id: jid, ledger_account_id: accounts.get(text(l.account)).id,
        debit: fixed2(l.c > 0 ? l.c : 0), credit: fixed2(l.c < 0 ? -l.c : 0), currency: ccy, base_amount: fixed2(l.c), dimensions: JSON.stringify(dims) });
    }
  }
  const cannot_map = memos ? [{ entity: 'journal_line', source_field: 'lineMemo', rows: memos, reason: 'the blueprint ledger line has no description column' }] : [];
  return { tables, rejects, cannot_map, left_out: zero ? { zero_amount_lines: zero } : {} };
}
export const JOURNAL_TABLES = ['finance.journal', 'finance.journal_line', 'finance.ledger_account', 'core.external_ref'];

// Staged ledger rows back into the history mapping's payload shape, source codes still in place.
export function readJournals(run) {
  const account = new Map((run['finance.ledger_account'] || []).map(a => [a.id, a.code]));
  const key = new Map((run['core.external_ref'] || []).filter(x => x.system === 'workday' && x.object === 'journal').map(x => [x.internal_id, x.external_id]));
  const journal = new Map((run['finance.journal'] || []).map(j => [j.id, j]));
  const obj = v => { if (v && typeof v === 'object') return v; try { return JSON.parse(v || '{}') || {}; } catch { return {}; } };
  return (run['finance.journal_line'] || []).map(l => {
    const j = journal.get(l.journal_id) || {}, k = key.get(l.journal_id);
    if (!k || !account.has(l.ledger_account_id) || !j.accounting_date) throw Object.assign(new Error('a staged ledger line does not join to its journal, account or source key'), { code: 'staging_readback_mismatch' });
    const out = { account: account.get(l.ledger_account_id), postingDate: String(j.accounting_date).slice(0, 10), journalKey: k, documentNumber: code(k, 20), description: '', amount: (cents(l.debit) - cents(l.credit)) / 100 };
    for (const [t, v] of Object.entries(obj(l.dimensions))) out[`dim:${t}`] = v;
    return out;
  }).sort((a, b) => (a.postingDate + a.journalKey < b.postingDate + b.journalKey ? -1 : a.postingDate + a.journalKey > b.postingDate + b.journalKey ? 1 : 0));
}

// ---------- open items (INT-029): unpaid supplier and customer invoices as blueprint documents ----------
// lines: what planOpenItems made ({ accountType, accountNumber, postingDate, documentNumber, amountCents }).
// The blueprint has no open-amount column, so the amount still open is staged as the document total; the
// original invoice total and the payments already made are not migrated. A party is staged by number only
// (its number stands in for the name, which arrives with the master data step), so no payee name is staged here.
// Dates are held to the calendar: a day that does not exist is refused here, where the direct route would send it on.
const OPEN_KINDS = { Vendor: { role: 'supplier', doc_type: 'supplier_invoice' }, Customer: { role: 'customer', doc_type: 'customer_invoice' } };
export function stageOpenItems(kind, lines, { currency } = {}) {
  const tables = { currency: [], company: [], party: [], document: [] }, rejects = {}, parties = new Set(), docs = new Set();
  const reject = code => { rejects[code] = (rejects[code] || 0) + 1; };
  const k = OPEN_KINDS[kind.account_type], ccy = text(currency).toUpperCase();
  if (!k) { reject('unknown_open_item_kind'); return { tables, rejects, cannot_map: [] }; }
  if (!/^[A-Z]{3}$/.test(ccy)) { reject('no_base_currency'); return { tables, rejects, cannot_map: [] }; }
  const company = stableId('company', 'source');
  tables.currency.push({ code: ccy, name: ccy });
  tables.company.push({ id: company, code: 'SOURCE', name: 'Source company', base_currency: ccy, valid_during: '[1970-01-01,)', created_at: PINNED });
  for (const l of lines) {
    const number = String(l.accountNumber ?? ''), doc = String(l.documentNumber ?? ''), date = day(l.postingDate);
    if (!number) { reject('no_party_id'); continue; }
    if (!doc) { reject('no_document_number'); continue; }
    if (!date) { reject('bad_date'); continue; }
    if (!Number.isInteger(l.amountCents) || l.amountCents === 0) { reject('zero_open_amount'); continue; }
    if (docs.has(doc)) { reject('duplicate_document'); continue; }
    docs.add(doc);
    const pid = stableId(`party:${k.role}`, number);
    if (!parties.has(number)) { parties.add(number); tables.party.push({ id: pid, party_number: number, name: number, roles: `{${k.role}}`, valid_during: '[1970-01-01,)', created_at: PINNED }); }
    tables.document.push({ id: stableId(`document:${k.doc_type}`, doc), doc_type: k.doc_type, company_id: company, party_id: pid, number: doc, doc_date: date, currency: ccy, total: fixed2(l.amountCents), state: 'posted', created_by_type: 'integration', created_at: PINNED });
  }
  const cannot_map = tables.document.length ? [{ entity: `open_items.${kind.id}`, source_field: 'invoice total and payments', rows: tables.document.length, reason: 'only the amount still open is staged, as the document total' }] : [];
  return { tables, rejects, cannot_map };
}
export const OPEN_ITEM_TABLES = ['finance.document', 'core.party'];
export function readOpenItems(run, kind, control) {
  const k = OPEN_KINDS[kind.account_type], party = new Map((run['core.party'] || []).map(p => [p.id, p.party_number]));
  return (run['finance.document'] || []).filter(d => d.doc_type === k.doc_type).map(d => {
    if (!party.has(d.party_id)) throw Object.assign(new Error('a staged document does not join to its party'), { code: 'staging_readback_mismatch' });
    return { accountType: kind.account_type, accountNumber: party.get(d.party_id), postingDate: String(d.doc_date).slice(0, 10), documentNumber: d.number, amountCents: cents(d.total), control };
  }).sort((a, b) => (a.documentNumber < b.documentNumber ? -1 : a.documentNumber > b.documentNumber ? 1 : 0));
}
