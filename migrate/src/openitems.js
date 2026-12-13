// Open supplier and customer invoices: the unpaid items Workday still expects to settle.
// The ledger history already carries their value on the payables and receivables control accounts, so each
// open item is posted against its supplier or customer with the SAME control account as the balancing
// account. The general ledger nets to zero and stays equal to Workday; the sub-ledgers gain the open items.
import { extract } from './workday.js';
import { getPath, code, cents } from './transforms.js';
import { mapAccount } from './ledgermap.js';
import { packageXml, packageFile, runPackage } from './setup.js';

const blank = v => v == null || v === '';
const chunk = (a, n) => { const out = []; for (let i = 0; i < a.length; i += n) out.push(a.slice(i, i + n)); return out; };
const q = s => `'${String(s).replace(/'/g, "''")}'`;

// Pure: turn source rows into journal lines, or reject them with a reason code. No values leave in rejects.
export function planOpenItems(kind, rows, parties, controlAccount, historyPrefix) {
  const f = kind.fields, lines = [], rejects = {}, seen = new Set(), newParties = new Map();
  const reject = c => { rejects[c] = (rejects[c] || 0) + 1; };
  for (const r of rows) {
    const wid = String(getPath(r, f.party) ?? '');
    let party = parties.get(wid);
    // A payee the master sources do not list (for example a contingent worker paid as a supplier) gets a
    // stable number made from its Workday id, and is created with the name on the invoice.
    if (!party && f.party_name && wid && !blank(getPath(r, f.party_name))) { party = code(`W-${wid}`, 20); newParties.set(party, String(getPath(r, f.party_name)).trim().slice(0, 100)); }
    const doc = code(getPath(r, f.document), 20), date = String(getPath(r, f.date) ?? '').slice(0, 10);
    let open, signed;
    try { open = Math.abs(cents(getPath(r, f.amount))); signed = f.signed_amount ? cents(getPath(r, f.signed_amount)) : 1; } catch { reject('not_a_number'); continue; }
    if (!party) { reject('unknown_party'); continue; }
    if (blank(doc)) { reject('no_document_number'); continue; }
    // The history load recognises its own documents by prefix; an invoice must never look like one.
    if (historyPrefix && doc.startsWith(historyPrefix)) { reject('document_looks_like_history'); continue; }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) { reject('bad_date'); continue; }
    if (!open) { reject('zero_open_amount'); continue; }
    if (seen.has(doc)) { reject('duplicate_document'); continue; }
    seen.add(doc);
    // kind.sign is the side of a normal invoice (-1 payable, +1 receivable); a credit note flips it.
    lines.push({ accountType: kind.account_type, accountNumber: party, postingDate: date, documentNumber: doc, amountCents: kind.sign * (signed < 0 ? -1 : 1) * open, control: controlAccount });
  }
  return { lines, rejects, newParties };
}

async function postedDocs(bc, docs) {
  const found = new Map();
  for (const part of chunk(docs, 15)) {
    const rows = await bc.list('generalLedgerEntries', { filter: part.map(d => `documentNumber eq ${q(d)}`).join(' or '), select: 'documentNumber,accountNumber,debitAmount,creditAmount' });
    for (const e of rows) { const m = found.get(e.documentNumber) || { entries: 0, net: 0, debit: 0, accounts: new Set() }; m.entries++; m.net += cents(e.debitAmount) - cents(e.creditAmount); m.debit += cents(e.debitAmount); m.accounts.add(e.accountNumber); found.set(e.documentNumber, m); }
  }
  return found;
}

export async function openItems({ bc, wd }, cfg, { apply = false, extra = {}, via, runId, stage } = {}) {
  if (via != null && via !== 'staging' && via !== 'direct') { const err = new Error('unknown route'); err.code = 'unknown_route'; throw err; }
  if (via === 'staging' && !stage) stage = (await import('./run.js')).openItemsThroughStaging;
  const o = cfg.open_items;
  if (!o?.kinds?.length) throw new Error('no open items are configured (open_items.kinds)');
  await bc.useCompany();
  const params = { ...(cfg.params || {}), ...extra };
  const accounts = await extract(wd, cfg.setup.accounts.source, params);
  const report = { mode: apply ? 'apply' : 'dry_run', ...(via === 'staging' ? { via } : {}), kinds: [] };
  const all = [], tables = [], creates = [];
  for (const kind of o.kinds) {
    const step = { kind: kind.id };
    report.kinds.push(step);
    const control = accounts.filter(a => String(getPath(a, cfg.setup.accounts.name || 'accountName')).trim() === kind.control_account_name).map(a => mapAccount(cfg.ledger_map, code(getPath(a, cfg.setup.accounts.number || 'identifier'), 20)));
    if (control.length !== 1) { step.status = 'no_single_control_account'; step.matches = control.length; report.status = 'stopped'; return report; }
    const partyRows = await extract(wd, kind.parties.source, params);
    const parties = new Map(partyRows.filter(r => !blank(getPath(r, kind.parties.id)) && !blank(getPath(r, kind.parties.number))).map(r => [String(getPath(r, kind.parties.id)), code(getPath(r, kind.parties.number), 20)]));
    const rows = await extract(wd, kind.source, params);
    const planned = planOpenItems(kind, rows, parties, control[0], cfg.history?.doc_prefix);
    const { rejects, newParties } = planned; let { lines } = planned;
    // via staging: the planned items become blueprint documents, and the target posts what the staging run holds.
    if (via === 'staging' && !Object.keys(rejects).length) {
      const st = stage(kind, lines, { currency: params.base_currency || cfg.history?.base_currency, control: control[0], runId: runId || `run-${new Date().toISOString().slice(0, 10)}` });
      step.staging = st.info; lines = st.lines;
      for (const [k, v] of Object.entries(st.info.stage_rejects || {})) rejects[`staging_${k}`] = v;
    }
    const inBc = new Set((await bc.list(kind.bc_resource, { select: 'number' })).map(p => p.number));
    const create = [...newParties].filter(([n]) => !inBc.has(n));
    creates.push(...create.map(([number, displayName]) => ({ resource: kind.bc_resource, number, displayName })));
    const notLoaded = lines.filter(l => !inBc.has(l.accountNumber) && !newParties.has(l.accountNumber)).length;
    if (notLoaded) rejects.party_not_in_business_central = notLoaded;
    Object.assign(step, { source: rows.length, lines: lines.length, parties_to_create: create.length, open_total: lines.reduce((s, l) => s + Math.abs(l.amountCents), 0) / 100, net_total: lines.reduce((s, l) => s + l.amountCents, 0) / 100, rejects });
    if (Object.keys(rejects).length) { step.status = 'rejected'; report.status = 'stopped'; return report; }
    all.push(...lines);
    const used = [...new Set(lines.map(l => l.accountNumber))];
    tables.push({ id: kind.group_table.id, name: kind.group_table.name, rows: [{ Code: o.posting_group, [kind.group_table.account_field]: control[0] }] },
      { id: kind.party_table.id, name: kind.party_table.name, rows: used.map(n => ({ 'No.': n, [kind.party_table.group_field]: o.posting_group })) });
  }
  // The same number on a supplier and a customer invoice would post as one four-entry document.
  const dupes = all.length - new Set(all.map(l => l.documentNumber)).size;
  if (dupes) { report.status = 'stopped'; report.duplicate_documents_across_kinds = dupes; return report; }
  // A document counts as posted only when it is what this load writes: two entries, both on the control
  // account, for at least today's open amount (a part payment since the load lowers it; payments are not
  // copied across). Anything else under that number is a clash, not a rerun.
  const exact = (m, l) => m.entries === 2 && m.net === 0 && m.debit >= Math.abs(l.amountCents) && m.accounts.size === 1 && m.accounts.has(l.control);
  const state = async () => { const p = await postedDocs(bc, all.map(l => l.documentNumber)); return { posted: all.filter(l => p.has(l.documentNumber) && exact(p.get(l.documentNumber), l)), clash: all.filter(l => p.has(l.documentNumber) && !exact(p.get(l.documentNumber), l)) }; };
  const before = await state();
  report.lines = all.length; report.already_posted = before.posted.length;
  if (before.clash.length) { report.status = 'stopped'; report.document_number_in_use = before.clash.length; return report; }
  const donePosted = new Set(before.posted.map(l => l.documentNumber));
  const todo = all.filter(l => !donePosted.has(l.documentNumber));
  if (!todo.length) { report.status = all.length ? 'already_posted' : 'empty'; return report; }
  if (!apply) { report.status = 'would_post'; return report; }

  for (const p of creates) await bc.create(p.resource, { number: p.number, displayName: p.displayName });
  const pkg = await runPackage(bc, o.package_code, packageFile(packageXml(o.package_code, tables)));
  // Error text from Business Central can quote record values, so only its presence is reported.
  report.package = { import_status: pkg.import_status, apply_status: pkg.apply_status, errors: pkg.errors, tables: pkg.tables, has_error_text: !!(pkg.import_error || pkg.apply_error) };
  if (report.package.import_status !== 'Completed' || report.package.apply_status !== 'Completed' || report.package.errors) { report.status = 'setup_failed'; return report; }
  let journal = await bc.findByKey('journals', 'code', o.journal_code);
  if (!journal) journal = await bc.create('journals', { code: o.journal_code, displayName: 'Workday open items' });
  const stale = await bc.list(`journals(${journal.id})/journalLines`, { select: 'id' });
  await bc.batch(stale.map(old => ({ method: 'DELETE', path: `journalLines(${old.id})` })));
  await bc.batch(todo.map(l => ({ method: 'POST', path: `journals(${journal.id})/journalLines`, body: {
    accountType: l.accountType, accountNumber: l.accountNumber, postingDate: l.postingDate, documentNumber: l.documentNumber, externalDocumentNumber: l.documentNumber,
    amount: l.amountCents / 100, description: 'Workday open item', balanceAccountType: 'G/L Account', balancingAccountNumber: l.control,
  } })));
  // Last gate before posting, which cannot be undone: the batch must hold exactly what was planned.
  const staged = await bc.list(`journals(${journal.id})/journalLines`, { select: 'accountNumber,amount,balancingAccountNumber' });
  const sum = ls => ls.reduce((s, l) => s + l, 0);
  if (staged.length !== todo.length || sum(staged.map(l => cents(l.amount))) !== sum(todo.map(l => l.amountCents)) || staged.some(l => !l.balancingAccountNumber)) { report.status = 'batch_differs'; report.staged = staged.length; return report; }
  await bc.action('journals', journal.id, 'post');
  report.posted = todo.length;
  const after = await state();
  report.check = { documents_posted: after.posted.length, not_as_planned: after.clash.length };
  report.status = after.posted.length === all.length ? 'posted' : 'posted_differs';
  return report;
}
