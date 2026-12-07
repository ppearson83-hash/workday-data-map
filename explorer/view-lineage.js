// MAP-015: the money trail. Two chains drawn hop by hop from the published map, so a CFO can pick an invoice line and
// see the path back to its source and forward to payment and the ledger:
//   quote to cash    time_block > billing_line > customer_invoice_line > customer_invoice_document > payment > ledger
//   procure to pay   requisition > purchase_order > ... > supplier_invoice_document > supplier_payment > ledger
// Every hop names the foreign key column that joins it (relationships.parquet, the `rel` view). A hop with no key is
// drawn broken and listed under "gaps in the audit trail". Each table shows its business processes, operations and
// security domains from the chain (chain.parquet) with source and confidence. The ledger has no catalog table: it is
// shown with the operation that posts to it. Catalog data only, no tenant values. #lineage/<chain>/<table> selects one.
import { $, esc, q, prov, tableLink, registerView } from './core.js';
import { insight } from '../design/dist/charts.mjs';

export const LEDGER_OP = 'Financial_Management.Submit_Accounting_Journal';
export const CHAINS = {
  o2c: {
    kb: 'psa', title: 'Quote to cash', short: 'PSA: from hours worked to the customer invoice, its payment and the ledger',
    steps: [
      { table: 'time_block', label: 'Project hours', what: 'Hours a consultant records against a project' },
      { table: 'billing_line', label: 'Billable work', what: 'The billable transaction made from those hours' },
      { table: 'customer_invoice_line', label: 'Customer invoice line', what: 'The line on the customer invoice' },
      { table: 'customer_invoice_document', label: 'Customer invoice', what: 'The customer invoice' },
      { table: 'customer_payment_application', label: 'Customer payment', what: 'The customer payment applied to the invoice' },
      { ledger: true },
    ],
  },
  p2p: {
    kb: 'finance', title: 'Procure to pay', short: 'Finance: from a requisition to the supplier invoice, its payment and the ledger',
    steps: [
      { table: 'requisition', label: 'Purchase request', what: 'The request to buy something' },
      { table: 'purchase_order', label: 'Purchase order', what: 'The order sent to the supplier' },
      { table: 'purchase_order_line', label: 'Order line', what: 'One line on the order' },
      { table: 'receipt_line', label: 'Receipt line', what: 'What was received against that line' },
      { table: 'supplier_invoice_line', label: 'Supplier invoice line', what: 'The line on the supplier invoice' },
      { table: 'supplier_invoice_document', label: 'Supplier invoice', what: 'The supplier invoice' },
      { table: 'supplier_payment_application', label: 'Payment application', what: 'The payment applied to the invoice' },
      { table: 'supplier_payment', label: 'Supplier payment', what: 'The payment to the supplier' },
      { table: 'settlement_run', label: 'Settlement', what: 'The payment run that settles it' },
      { ledger: true },
    ],
  },
};
const LEDGER = { label: 'Ledger (accounting journal)', what: 'The journal that posts the amounts to the general ledger' };
const MAX_ROWS = 5;

const cache = {};
// Each step reads only its own chain's knowledge base (PSA for quote to cash, Finance for procure to pay). Domains come
// from the chain rows, whose src_domains says where they came from (the catalog); if the chain has none for a table, the
// catalog's own domains for it are shown, labelled catalog.
async function node(kb, t) {
  const procs = await q(`select * from (select bp_name, op_id, source, confidence, count(*)::int n from chain
      where kb = ? and (table_id = ? or list_contains(table_ids, ?)) group by all) x
      order by (op_id is null), (bp_name is null), bp_name, op_id, source, confidence`, [kb, t, t]);
  const doms = await q(`select d, string_agg(distinct coalesce(src_domains, source), ', ') s from
      (select unnest(domain_ids) d, src_domains, source from chain where kb = ? and (table_id = ? or list_contains(table_ids, ?))) x
      group by d order by d`, [kb, t, t]);
  if (doms.length) return { procs, doms: doms.map(r => r.d), domSource: [...new Set(doms.flatMap(r => r.s.split(', ')))].join(', ') };
  const cat = await q(`select distinct domain d from dom where table_name = ? order by d`, [t]);
  return { procs, doms: cat.map(r => r.d), domSource: 'catalog' };
}
// The ledger: only the chain rows for the journal itself (no table, an object such as journal_entry or ledger), not
// the rows for tables the journal reads (ledger_account, company), whose domains are theirs, not the journal's.
async function ledgerNode() {
  const procs = await q(`select * from (select bp_name, op_id, source, confidence, count(*)::int n from chain
      where op_id = ? and table_id is null group by all) x order by bp_name, source, confidence`, [LEDGER_OP]);
  const doms = await q(`select distinct unnest(domain_ids) d from chain where op_id = ? and table_id is null order by d`, [LEDGER_OP]);
  return { procs, doms: doms.map(r => r.d), domSource: 'catalog' };
}
// Keys that only secure a row to its domains (…_secured_to_process_and_report_domains) are not lineage, so they are left out.
async function hop(a, b) {
  return q(`select from_table, from_column, to_table, source, confidence from rel
      where ((from_table = ? and to_table = ?) or (from_table = ? and to_table = ?)) and from_column not like '%secured_to%'
      order by from_table = ? desc, from_column`, [a, b, b, a, a]);
}

/** Load one chain: its nodes (with processes and domains) and the hop between each pair. */
export async function loadChain(id) {
  if (cache[id]) return cache[id];
  const steps = CHAINS[id].steps;
  const nodes = await Promise.all(steps.map(s => s.ledger ? ledgerNode() : node(CHAINS[id].kb, s.table)));
  const hops = [];
  for (let i = 1; i < steps.length; i++) {
    const a = steps[i - 1], b = steps[i];
    if (b.ledger) { hops.push({ ledger: true, keys: [] }); continue; }
    const keys = await hop(a.table, b.table);
    hops.push({ keys, broken: !keys.length });
  }
  return (cache[id] = { steps, nodes, hops });
}

const procLine = (p) => `<li>${p.bp_name ? esc(p.bp_name) : '<span class="desc">no business process</span>'}${p.op_id ? ` · <span class="mono">${esc(p.op_id)}</span>` : ''} ${prov(p.source, p.confidence)}</li>`;
function nodeHtml(chainId, s, n, selected) {
  const name = s.ledger ? `<b>${esc(LEDGER.label)}</b> <span class="ds-tag ds-tag--warning lin-api">API-only, no catalog table</span>` : `<b>${tableLink(s.table)}</b>`;
  const procs = n.procs.length
    ? `<ul class="lin-procs">${n.procs.slice(0, MAX_ROWS).map(procLine).join('')}${n.procs.length > MAX_ROWS ? `<li class="desc">and ${n.procs.length - MAX_ROWS} more</li>` : ''}</ul>`
    : '<p class="desc lin-none" data-none="process">Business process and operation: none known</p>';
  const doms = n.doms.length
    ? `<p class="desc lin-doms">Security domains: ${n.doms.slice(0, 6).map(esc).join('; ')}${n.doms.length > 6 ? `; and ${n.doms.length - 6} more` : ''} ${prov(n.domSource, 'high')}</p>`
    : '<p class="desc lin-none" data-none="domains">Security domains: none known</p>';
  const key = s.ledger ? 'ledger' : s.table;
  return `<li class="lin-node${selected ? ' on' : ''}" data-table="${esc(key)}">
    <a class="lin-pick" href="#lineage/${chainId}/${encodeURIComponent(key)}" aria-current="${selected ? 'true' : 'false'}" aria-label="Inspect raw links for ${esc(s.label || LEDGER.label)}">Select</a>
    ${name}<div class="desc">${esc(s.ledger ? LEDGER.what : s.what)}</div>
    ${s.ledger ? `<p class="desc">Posted by <span class="mono">${esc(LEDGER_OP)}</span>.</p>` : ''}${procs}${doms}</li>`;
}
const keyText = (k) => `${esc(k.from_table)}.<b>${esc(k.from_column)}</b> → ${esc(k.to_table)}`;
function hopHtml(h) {
  if (h.ledger) return `<li class="lin-hop lin-hop--api" data-kind="api">Posted to the ledger through <span class="mono">${esc(LEDGER_OP)}</span>: no catalog table holds the journal, so no foreign key can show this hop</li>`;
  if (h.broken) return '<li class="lin-hop lin-hop--broken" data-kind="broken">Broken link: no foreign key in the catalog joins these two tables</li>';
  return `<li class="lin-hop" data-kind="fk">Joined by ${h.keys.map(k => `${keyText(k)} ${prov(k.source, k.confidence)}`).join('; ')}</li>`;
}

function selectedHtml(c, i, href) {
  const s = c.steps[i];
  const side = (j, h, dir) => {
    if (j < 0 || j >= c.steps.length) return '';
    const t = c.steps[j];
    const what = t.ledger ? esc(LEDGER.label) : tableLink(t.table);
    const how = h.ledger ? 'by an API call only (no catalog table)' : h.broken ? '<b>with no foreign key</b> (a gap in the audit trail)' : `by ${h.keys.map(k => keyText(k) + ' ' + prov(k.source, k.confidence)).join('; ')}`;
    return `<p data-dir="${dir.toLowerCase()}">${dir}: ${what}, joined ${how}</p>`;
  };
  return `<div class="lin-sel" data-table="${esc(s.ledger ? 'ledger' : s.table)}"><h3 tabindex="-1">${esc(s.label || LEDGER.label)}</h3>
    <p>${esc(s.ledger ? LEDGER.what : s.what)}.</p>
    ${side(i - 1, c.hops[i - 1] || {}, 'Upstream')}${side(i + 1, c.hops[i] || {}, 'Downstream')}
    ${s.table === 'customer_invoice_line' ? '<p><a class="ds-btn" href="#tables/customer_invoice_line">Open the Customer Invoice Line table</a></p>' : ''}
    <p><b>Verify in your tenant.</b> ${s.ledger
      ? 'Match the posting reference and journal lines to the source transaction.'
      : 'Check the join against a known transaction and confirm access to both objects.'}</p>
    <a class="trail-share" href="${href}">Link to this step</a></div>`;
}

let token = 0;
async function render(chainId = 'o2c', pick = '') {
  const el = $('#v-lineage');
  if (!CHAINS[chainId]) chainId = 'o2c';
  const ch = CHAINS[chainId];
  const focusDetails = el.contains(document.activeElement) && document.activeElement.matches('.lin-pick, .trail-steps a');
  const mine = ++token;  // a later route wins: an older render that finishes after it does not overwrite it
  el.innerHTML = '<p class="desc">Loading the money trail…</p>';
  let c;
  try { c = await loadChain(chainId); } catch (e) { if (mine === token) el.innerHTML = `<p class="desc">Couldn't load the map data (${esc(e.message)}).</p>`; return; }
  if (mine !== token) return;
  const picked = c.steps.findIndex(s => (s.ledger ? 'ledger' : s.table) === pick);
  const sel = picked >= 0 ? picked : c.steps.findIndex(s => s.table === 'customer_invoice_line' || s.table === 'supplier_invoice_line');
  const unknown = pick && picked < 0 ? `<p class="note lin-unknown">${esc(pick)} is not a step on the ${esc(ch.title.toLowerCase())} trail, so the invoice line is selected instead.</p>` : '';
  const fk = c.hops.filter(h => h.keys.length).length, broken = c.hops.filter(h => h.broken), api = c.hops.filter(h => h.ledger).length;
  const gaps = c.hops.map((h, i) => ({ h, a: c.steps[i], b: c.steps[i + 1] })).filter(x => x.h.broken || x.h.ledger);
  const stepHref = step => '#lineage/' + chainId + '/' + encodeURIComponent(step.table || 'ledger');
  el.innerHTML = `<header class="trail-hero ds-sec--map"><span class="ds-eyebrow">Map · Money trail</span>
      <h1>Follow an invoice from its source to the ledger</h1>
      <p>${chainId === 'o2c' ? 'Follow project time through billing, invoicing, payment and the ledger.' : 'Follow a purchase from requisition to payment and the ledger.'} Select a step to see how it connects.</p></header>
    <div class="lin-tabs" role="tablist">${Object.entries(CHAINS).map(([id, x]) => `<a role="tab" class="ds-tag${id === chainId ? ' on' : ''}" aria-selected="${id === chainId}" href="#lineage/${id}">${esc(x.title)}</a>`).join(' ')}</div>
    ${unknown}
    <ol class="trail-steps" aria-label="Steps in the money trail">${c.steps.map((step, i) => `<li><a href="${stepHref(step)}" aria-label="Select ${esc(step.label || LEDGER.label)}"${i === sel ? ' aria-current="step"' : ''}>${esc(step.label || 'General ledger')}</a></li>`).join('')}</ol>
    <div class="trail-selected">${selectedHtml(c, sel, stepHref(c.steps[sel]))}</div>
    ${insight({ status: gaps.length ? 'warning' : 'info', title: `${ch.title}: ${gaps.length ? `${gaps.length} ${gaps.length === 1 ? 'gap' : 'gaps'} in the audit trail` : 'no gaps in the audit trail'}`,
      found: `${c.hops.length} hops. ${fk} ${fk === 1 ? 'is' : 'are'} joined by a foreign key in Workday's catalog, ${broken.length} ${broken.length === 1 ? 'has' : 'have'} none, and ${api} ${api === 1 ? 'reaches' : 'reach'} the ledger only through an API call.`,
      why: 'An auditor follows each amount from the invoice back to its source and forward to the ledger. Every hop without a key is a place where the trail can break, so a reconciliation report, an audit sample or a migration has to fill it another way.',
      todo: broken.length || api ? 'For each gap below, decide how you will prove the link: a report that matches on another field, a reference kept on the document, or the journal lines read through the API.' : 'Use these keys to build the reconciliation report.' })}
    <div class="trail-evidence">
      <h3>Gaps in the audit trail <span class="ds-tag" data-count="${gaps.length}">${gaps.length}</span></h3>
      <ul class="lin-gaps">${gaps.length ? gaps.map(g => `<li data-kind="${g.h.ledger ? 'api' : 'broken'}">${esc(g.a.label || LEDGER.label)} → ${esc(g.b.label || LEDGER.label)}: ${g.h.ledger ? 'API-only, no catalog table' : 'no foreign key'}</li>`).join('') : '<li class="desc">None</li>'}</ul>
      <details class="home-technical" id="trail-catalogue">
        <summary>Catalogue links, operations and security domains</summary>
        <p class="note">${esc(ch.short)}. The trail uses Workday catalogue and process references.</p>
        <ol class="lin">${c.steps.map((step, i) => nodeHtml(chainId, step, c.nodes[i], i === sel) + (i < c.hops.length ? hopHtml(c.hops[i]) : '')).join('')}</ol>
      </details>
    </div>`;
  if (focusDetails) el.querySelector('.lin-sel h3').focus();
}

registerView({ id: 'lineage', init: () => {},
  route: (arg, hash) => { const [, chainId, pick] = (hash || '').split('/'); render(chainId || 'o2c', pick || ''); } });
