// MAP-013: SQL tab, with the plain-English box (AI-032).
import { guardSql, checkTables } from '../nl2sql/guard.mjs';
import { $, esc, q, dataTable, tableLink, AREA_COLOR, AREA_BLURB, prov, withProv, RAW_SOURCE, gradeBadge, registerView, getConn } from './core.js';

const EXAMPLES = {
  'Core HR backbone: what points at worker': `select from_table, from_area, string_agg(from_column, ', ') via\nfrom rel where to_table = 'worker' group by all order by from_area, from_table;`,
  'Cross-area links (HR ↔ Finance ↔ PSA)': `select from_area, to_area, count(*) links\nfrom rel where from_area in ('HR','Finance','PSA') and to_area in ('HR','Finance','PSA') and from_area <> to_area\ngroup by all order by links desc;`,
  'Tables with the most security domains': `select table_name, area, n_domains from tbl order by n_domains desc limit 30;`,
  'Find fields by keyword (e.g. salary)': `select table_name, column_name, field, data_type, description\nfrom col where lower(field) like '%salary%' limit 100;`,
  'Process to API to security chain': `select p.area, p.name process, pa.op_id api, p.initiators, p.approvers\nfrom proc p left join proc_api pa using(bp_id)\norder by p.area, p.name limit 500;`,
  'Trace one process: tables, operations, domains (chain)': `select kb, table_id, bp_access, op_id, domain_ids, evidence_grade, src_table_to_bp, src_bp_to_op\nfrom chain where bp_id = 'expense_report_event'\norder by evidence_grade, table_id nulls last, op_id;`,
  'Response fields of Get_Journals (debit, credit, account, period)': `select field_path, xsd_type, required\nfrom fld where op_id = 'Financial_Management.Get_Journals' and direction = 'response' and kind in ('value', 'reference')\n  and regexp_matches(field_name, 'Debit|Credit|Ledger_Account_Reference|Period')\norder by field_path;`,
  'Chain rows by knowledge base and evidence grade': `select kb, origin, evidence_grade, count(*) n\nfrom chain group by all order by all;`,
  'Tables touched by the most processes': `select table_name, count(distinct bp_id) processes, string_agg(distinct p.area, ', ') areas\nfrom proc_tbl join proc p using(bp_id) group by 1 order by 2 desc limit 30;`,
  'Health checks by pillar and severity': `select pillar, severity, count(*) checks, string_agg(id, ', ' order by id) ids\nfrom hc group by all order by pillar, severity desc;`,
  'Tables most health checks read': `select table_name, count(*) checks, any_value(tb.area) area\nfrom (select unnest(tables) table_name from hc) left join tbl tb using(table_name)\ngroup by 1 order by 2 desc limit 30;`,
  'Assessment check to its tables and security domains (ORG-01)': `select c.check_id, c.check, c.map_support, t.table_name, d.domain\nfrom chk c cross join unnest(c.tables) as t(table_name)\njoin dom d on d.table_name = t.table_name\nwhere c.check_id = 'ORG-01' group by all order by t.table_name, d.domain;`,
  'Follow a fix plan step (reorganisation for an org design finding)': `select bp_name, op_id, table_ids, domain_ids, initiators, approvers, evidence_grade, src_table_to_bp\nfrom chain where id = 'hr/->reorganization>Human_Resources.Add_Update_Organization';`,
  'Setup layer: what each partial or unsupported check needs (ASM-006)': `select c.check_id, c.check, c.map_support, c.map_support_with_setup, s.setup_id, s.evidence, s.read_path\nfrom chk c cross join unnest(c.setup_needed) as u(setup_id)\njoin setup s using (setup_id)\nwhere c.map_support <> 'supported' order by c.check_id, s.setup_id;`,
  'Assessment checks where computed and stated map support differ': `select check_id, pack, check, map_support computed, map_support_stated stated, not_in_catalog\nfrom chk where map_support <> map_support_stated order by pack, check_id;`,
  'Data types used in PSA': `select c.data_type, count(*) n from col c join tbl t using(table_name)\nwhere t.area = 'PSA' group by 1 order by n desc;`,
};
async function initSql() {
  $('#sqlex').innerHTML += Object.keys(EXAMPLES).map(k => `<option>${esc(k)}</option>`).join('');
  $('#sqlex').addEventListener('change', e => { if (EXAMPLES[e.target.value]) { $('#sqlq').value = EXAMPLES[e.target.value]; runSql(); } });
  $('#sqlrun').addEventListener('click', runSql);
  $('#sqlq').addEventListener('keydown', e => { if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') runSql(); });
  initAsk();
}
/* ---------- ask in plain English (AI-032) ---------- */
// The Worker's /api/nl2sql writes the SQL (nl2sql/server.mjs). Its answer is untrusted: guardSql, then DuckDB's own
// parser (getTableNames, prepare) must pass before it runs (nl2sql/guard.mjs). It runs here, on public data.
const NL_EXAMPLES = [
  'Which business processes write to the worker table?',
  'Which tables have the most security domains?',
  'List the web service operations for hiring',
  'How many tables does each area have?',
  'Which security groups approve expense reports?',
  'Health checks with severity 5',
];
const SQL_VIEWS = () => ['tbl','col','rel','dom','api','proc','proc_tbl','proc_api','proc_step','sgroup','hc','chain', ...(window.HAS_COV ? ['cov','cov_area','chk'] : []), ...(window.HAS_SETUP ? ['setup'] : []), ...(window.HAS_FIELDS ? ['fld'] : []), ...(window.HAS_MIG ? ['mig'] : []), ...(window.HAS_XWALK ? ['xwalk'] : [])];
async function initAsk() {
  let on = false;
  try { const r = await fetch('api/nl2sql', {headers: {Accept: 'application/json'}}); on = r.ok && (await r.json()).enabled === true; } catch { on = false; }
  if (!on) return; // not switched on here (local without a key, or the old Vercel site): the box stays hidden
  $('#nlbox').hidden = false;
  $('#nlex').innerHTML = NL_EXAMPLES.map(q => `<button type="button">${esc(q)}</button>`).join('');
  $('#nlex').addEventListener('click', e => { if (e.target.tagName === 'BUTTON' && !asking) { $('#nlq').value = e.target.textContent; askSql(); } });
  $('#nlgo').addEventListener('click', askSql);
  $('#nlq').addEventListener('keydown', e => { if (e.key === 'Enter') askSql(); });
}
async function vetSql(sql) {
  const g = guardSql(sql);
  if (!g.ok) return g;
  try {
    const c = checkTables(await getConn().getTableNames(g.sql), SQL_VIEWS());
    if (!c.ok) return c;
    const st = await getConn().prepare(g.sql); // one statement that parses and binds; nothing runs here
    await st.close();
  } catch (e) { return { ok: false, reason: 'DuckDB refused it: ' + e.message }; }
  return g;
}
let asking = false;
async function askSql() {
  const question = $('#nlq').value.trim();
  if (!question || asking) return;
  asking = true; $('#nlgo').disabled = true; $('#nlstat').textContent = 'Writing SQL…';
  const before = $('#sqlq').value;
  try {
    const r = await fetch('api/nl2sql', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({question})});
    const a = await r.json().catch(() => ({}));
    if (!r.ok) { $('#nlstat').textContent = a.message || `Could not write SQL (${r.status}).`; return; }
    if ($('#sqlq').value !== before) { $('#nlstat').textContent = 'You edited the SQL while it was being written, so it was left as you have it. Ask again to replace it.'; return; }
    if (a.sql) $('#sqlq').value = a.sql;
    if (!a.ok) { $('#nlstat').textContent = `Not run: ${a.reason || 'the SQL failed the safety check'}. Edit it or ask again.`; return; }
    const v = await vetSql(a.sql);
    if (!v.ok) { $('#nlstat').textContent = `Not run: ${v.reason}. Edit it or ask again.`; return; }
    $('#nlstat').textContent = `Written by ${a.model}. Check it, edit it and run again if needed.`;
    await runSql();
  } catch (e) { $('#nlstat').textContent = 'Could not reach the SQL writer: ' + e.message; }
  finally { asking = false; $('#nlgo').disabled = false; }
}

async function runSql() {
  const t0 = performance.now();
  try {
    const rows = await q($('#sqlq').value);
    $('#sqlstat').textContent = `${rows.length} rows · ${Math.round(performance.now()-t0)} ms`;
    $('#sqlout').innerHTML = dataTable(rows.slice(0, 2000));
  } catch (e) { $('#sqlstat').textContent = ''; $('#sqlout').innerHTML = `<pre class="mono" style="padding:10px;color:var(--critical-ink)">${esc(e.message)}</pre>`; }
}

registerView({ id: 'sql', init: initSql });
