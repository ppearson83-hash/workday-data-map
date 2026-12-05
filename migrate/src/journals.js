// G/L history: one Business Central general journal batch per period, loaded oldest first.
// A period is only posted when its lines balance, and the next period only loads when this one reconciles.
import { cents } from './transforms.js';
import { odataString } from './bc.js';

const PERIOD = /^\d{4}-(0[1-9]|1[0-2])$/;
export const periodsBetween = (from, to) => {
  if (!PERIOD.test(String(from)) || !PERIOD.test(String(to))) throw new Error(`periods must be YYYY-MM (got "${from}" to "${to}")`);
  if (from > to) throw new Error(`period range is empty: ${from} is after ${to}`);
  const out = []; let [y, m] = from.split('-').map(Number); const [ty, tm] = to.split('-').map(Number);
  while (y < ty || (y === ty && m <= tm)) { out.push(`${y}-${String(m).padStart(2, '0')}`); m++; if (m > 12) { m = 1; y++; } }
  return out;
};
export const periodEnd = p => { const [y, m] = p.split('-').map(Number); return new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10); };
export const periodStart = p => `${p}-01`;
export const batchCode = (prefix, period) => `${prefix}${period.replace('-', '')}`.slice(0, 10); // BC journal code is Code[10]

// lines: [{ account, postingDate, documentNumber, description, amount, dimensions: {CODE: value} }]
// grain 'line' keeps every line; 'journal' nets by document+account+dimensions; 'period' nets the whole period.
export function shapeLines(lines, { grain = 'journal', period, docPrefix = 'WD' } = {}) {
  if (grain === 'line') return lines.map(l => ({ ...l, amountCents: cents(l.amount) })).filter(l => l.amountCents !== 0);
  const groups = new Map();
  for (const l of lines) {
    const dims = Object.entries(l.dimensions || {}).filter(([, v]) => v).sort(([a], [b]) => (a < b ? -1 : 1));
    const doc = grain === 'period' ? `${docPrefix}-${period}` : l.documentNumber;
    const date = grain === 'period' ? periodEnd(period) : l.postingDate;
    const k = JSON.stringify([doc, date, l.account, dims]);
    const g = groups.get(k) || { account: l.account, postingDate: date, documentNumber: doc, externalDocumentNumber: grain === 'period' ? doc : l.externalDocumentNumber, description: grain === 'period' ? `Workday net change ${period}` : l.description, dimensions: Object.fromEntries(dims), amountCents: 0 };
    g.amountCents += cents(l.amount);
    groups.set(k, g);
  }
  return [...groups.values()].filter(g => g.amountCents !== 0)
    .sort((a, b) => (a.postingDate + a.documentNumber + a.account < b.postingDate + b.documentNumber + b.account ? -1 : 1));
}

export function checkLines(lines, period, knownAccounts, docPrefix) {
  const problems = [];
  const total = lines.reduce((s, l) => s + l.amountCents, 0);
  // MIGRATION RULE MIG-08 (migrate/PLAYBOOK.md)
  if (total !== 0) problems.push({ code: 'period_unbalanced', detail: `${period} is out by ${(total / 100).toFixed(2)}` });
  const byDoc = new Map();
  for (const l of lines) byDoc.set(l.documentNumber, (byDoc.get(l.documentNumber) || 0) + l.amountCents);
  for (const [doc, sum] of byDoc) if (sum !== 0) problems.push({ code: 'document_unbalanced', detail: `${doc} is out by ${(sum / 100).toFixed(2)}` });
  for (const l of lines) {
    if (l.postingDate < periodStart(period) || l.postingDate > periodEnd(period)) problems.push({ code: 'date_outside_period', detail: `${l.documentNumber} ${l.postingDate}` });
    // The rerun guard finds this load's entries by document prefix, so every document must carry it.
    if (docPrefix && !String(l.documentNumber).startsWith(docPrefix)) problems.push({ code: 'document_without_prefix', detail: String(l.documentNumber) });
    if (knownAccounts && !knownAccounts.has(l.account)) problems.push({ code: 'unknown_account', detail: l.account });
  }
  return problems;
}

const sumByAccount = rows => { const m = new Map(); for (const r of rows) m.set(r.account, (m.get(r.account) || 0) + r.cents); return m; };

// BC G/L entries for a period, as { account, cents, documentNumber }.
export async function bcEntries(bc, period, { docPrefix } = {}) {
  const rows = await bc.list('generalLedgerEntries', { filter: `postingDate ge ${periodStart(period)} and postingDate le ${periodEnd(period)}`, select: 'entryNumber,postingDate,documentNumber,accountNumber,debitAmount,creditAmount' });
  return rows.filter(r => !docPrefix || String(r.documentNumber).startsWith(docPrefix))
    .map(r => ({ account: r.accountNumber, documentNumber: r.documentNumber, cents: cents(r.debitAmount) - cents(r.creditAmount) }));
}

// Load one period. Returns a status the caller records; never posts an unbalanced or half-loaded batch.
export async function loadPeriod(bc, period, lines, cfg, { dimensionIds = {}, knownAccounts, dryRun = false } = {}) {
  const shaped = shapeLines(lines, { grain: cfg.grain, period, docPrefix: cfg.doc_prefix });
  const problems = checkLines(shaped, period, knownAccounts, cfg.doc_prefix);
  const expected = sumByAccount(shaped.map(l => ({ account: l.account, cents: l.amountCents })));
  const result = { period, source_lines: lines.length, journal_lines: shaped.length, debit: shaped.filter(l => l.amountCents > 0).reduce((s, l) => s + l.amountCents, 0) / 100, problems };
  if (problems.length) return { ...result, status: 'rejected' };

  const already = sumByAccount(await bcEntries(bc, period, { docPrefix: cfg.doc_prefix }));
  if (already.size) {
    const diff = compareTotals(expected, already);
    return { ...result, status: diff.length ? 'posted_differs' : 'already_posted', differences: diff };
  }
  if (!shaped.length) return { ...result, status: 'empty' };
  if (dryRun) return { ...result, status: 'would_post' };

  const code = batchCode(cfg.batch_prefix || 'WD', period);
  let journal = await bc.findByKey('journals', 'code', code);
  if (!journal) journal = await bc.create('journals', { code, displayName: `Workday history ${period}` });
  // An unposted batch from an interrupted run is rebuilt from scratch; posted entries are never touched.
  const stale = await bc.list(`journals(${journal.id})/journalLines`, { select: 'id' });
  await bc.batch(stale.map(old => ({ method: 'DELETE', path: `journalLines(${old.id})` })));
  const created = await bc.batch(shaped.map(l => ({ method: 'POST', path: `journals(${journal.id})/journalLines`, body: {
    accountType: 'G/L Account', accountNumber: l.account, postingDate: l.postingDate, documentNumber: String(l.documentNumber).slice(0, 20),
    externalDocumentNumber: String(l.externalDocumentNumber || l.documentNumber).slice(0, 35), amount: l.amountCents / 100, description: String(l.description || '').slice(0, 100),
  } })));
  const dims = [];
  shaped.forEach((l, i) => { for (const [dim, value] of Object.entries(l.dimensions || {})) {
    if (!dimensionIds[dim]) throw new Error(`dimension "${dim}" is not set up in Business Central`);
    dims.push({ line: created[i].id, id: dimensionIds[dim], valueCode: value });
  } });
  if (dims.length) {
    // The first one goes alone to learn which body this API version accepts (parentId is read-only on some); the rest follow in batches.
    const path = d => `journalLines(${d.line})/dimensionSetLines`;
    let withParent = true;
    await bc.create(path(dims[0]), { id: dims[0].id, parentId: dims[0].line, valueCode: dims[0].valueCode })
      .catch(e => { if (e.status !== 400 || !/read-only/i.test(e.message)) throw e; withParent = false; return bc.create(path(dims[0]), { id: dims[0].id, valueCode: dims[0].valueCode }); });
    await bc.batch(dims.slice(1).map(d => ({ method: 'POST', path: path(d), body: { id: d.id, ...(withParent ? { parentId: d.line } : {}), valueCode: d.valueCode } })));
  }
  // Last gate before posting, which cannot be undone: the batch must hold exactly what was planned.
  const staged = await bc.list(`journals(${journal.id})/journalLines`, { select: 'accountNumber,amount' });
  const stagedDiff = compareTotals(expected, sumByAccount(staged.map(l => ({ account: l.accountNumber, cents: cents(l.amount) }))));
  // MIGRATION RULE MIG-06 (migrate/PLAYBOOK.md)
  if (staged.length !== shaped.length || stagedDiff.length) return { ...result, status: 'batch_differs', problems: [{ code: 'batch_differs', detail: `${staged.length} lines staged, ${shaped.length} planned, ${stagedDiff.length} accounts differ` }], differences: stagedDiff };
  await bc.action('journals', journal.id, 'post');
  const posted = sumByAccount(await bcEntries(bc, period, { docPrefix: cfg.doc_prefix }));
  const differences = compareTotals(expected, posted);
  return { ...result, status: differences.length ? 'posted_differs' : 'posted', differences };
}

export function compareTotals(expected, actual) {
  const out = [];
  for (const account of new Set([...expected.keys(), ...actual.keys()])) {
    const e = expected.get(account) || 0, a = actual.get(account) || 0;
    if (e !== a) out.push({ account, expected: e / 100, actual: a / 100, difference: (a - e) / 100 });
  }
  return out.sort((x, y) => (x.account < y.account ? -1 : 1));
}
export { sumByAccount, odataString };
