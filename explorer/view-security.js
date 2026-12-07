// MAP-013: Security tab. #security/<domain> opens a domain.
import { $, revealRecord, esc, q, dataTable, tableLink, AREA_COLOR, AREA_BLURB, prov, withProv, RAW_SOURCE, gradeBadge, registerView, getConn } from './core.js';

async function initSecurity() {
  const kinds = await q(`select kind, count(distinct domain) n from dom group by 1 order by n desc`);
  $('#dkind').innerHTML += kinds.map(k => `<option value="${esc(k.kind)}">${esc(k.kind)} (${k.n})</option>`).join('');
  let tm; $('#dq').addEventListener('input', () => { clearTimeout(tm); tm = setTimeout(loadDomList, 150); });
  $('#dkind').addEventListener('change', loadDomList);
  $('#dlist').addEventListener('click', e => { const row = e.target.closest('button[data-g]'); if (row) openGroup(...row.dataset.g.split('|')); });
  await loadDomList();
}
async function loadDomList() {
  if ($('#dkind').value === '__groups') {
    const t = `%${$('#dq').value.trim().toLowerCase()}%`;
    const rows = await q(`select group_name, area, group_type from sgroup where lower(group_name) like ? order by area, group_name`, [t]);
    $('#dcount').textContent = `${rows.length} security groups`;
    $('#dlist').innerHTML = rows.map(r => `<button type="button" class="row" data-g="${esc(r.group_name)}|${esc(r.area)}"><span>${esc(r.group_name)}</span><small>${esc(r.area)}</small></button>`).join('');
    return;
  }
  if ($('#dkind').value === '__unmapped') {
    // MAP-012: catalog domains with no row in the crosswalk (the same anti join a reviewer can run in the SQL tab)
    if (!window.HAS_XWALK) { $('#dcount').textContent = 'The security crosswalk is not in this build'; $('#dlist').innerHTML = ''; return; }
    const t = `%${$('#dq').value.trim().toLowerCase()}%`;
    const rows = await q(`select domain, count(distinct table_name)::int t from dom anti join xwalk using (domain) where lower(domain) like ? group by 1 order by t desc, domain`, [t]);
    const [{n}] = await q(`select count(distinct domain)::int n from dom anti join xwalk using (domain)`);
    $('#dcount').textContent = `${rows.length} of ${n} domains with no target mapping · SQL: select distinct domain from dom anti join xwalk using (domain)`;
    $('#dlist').innerHTML = rows.map(r => `<a href="#security/${encodeURIComponent(r.domain)}" class="row" data-d="${esc(r.domain)}"><span>${esc(r.domain)}</span><small>${r.t} tables</small></a>`).join('');
    return;
  }
  const text = `%${$('#dq').value.trim().toLowerCase()}%`, kind = $('#dkind').value;
  const rows = await q(`select domain, count(distinct table_name) t, count(column_name) c from dom where lower(domain) like ? and (? = '' or kind = ?) group by 1 order by t desc, domain limit 500`, [text, kind, kind]);
  $('#dcount').textContent = `${rows.length} domains`;
  $('#dlist').innerHTML = rows.map(r => `<a href="#security/${encodeURIComponent(r.domain)}" class="row" data-d="${esc(r.domain)}"><span>${esc(r.domain)}</span><small>${r.t} tables</small></a>`).join('');
}
async function openDomain(d) {
  const tabs = await q(`select d.table_name, t.business_object, t.area, t.subarea, string_agg(d.column_name, ', ') filter (where d.level='column') secured_columns, bool_or(d.level='table') whole_table
     from dom d join tbl t using(table_name) where d.domain = ? group by all order by whole_table desc, max(t.inbound) desc`, [d]);
  const areas = {}; tabs.forEach(r => areas[r.area] = (areas[r.area]||0)+1);
  $('#ddetail').innerHTML = `<h2>${esc(d)}</h2><div class="meta">${tabs.length} tables · ${Object.entries(areas).map(([a,n])=>`<span class="area-dot" style="background:${AREA_COLOR[a]}"></span>${a} ${n}`).join(' &nbsp; ')}</div>
    ${await targetMapping(d)}
    <h3>Tables it secures</h3><div class="tablewrap">${dataTable(tabs, {table_name: tableLink, secured_columns: v => `<span class="mono">${esc(v||'')}</span>`})}</div>`;
  revealRecord($('#ddetail'));
}

// MAP-012: the domain's sensitivity class in the target schema and the roles that may read or change it (SEC-004, SEC-005).
async function targetMapping(d) {
  if (!window.HAS_XWALK) return '';
  const rows = await q(`select kb, sensitivity_class, array_to_string(target_readers, ', ') readers, array_to_string(target_writers, ', ') writers, policy, source, confidence
    from xwalk where domain = ? order by kb`, [d]);
  if (!rows.length) return `<h3>Target mapping</h3><p class="desc not-mapped"><strong>No target mapping.</strong> No knowledge base gives this domain a sensitivity class, so the blueprint has no role for it yet. It is on the "Domains with no target mapping" list.</p>`;
  const flag = r => r.source === 'catalog' ? prov(r.source, r.confidence) : `${prov(r.source, r.confidence)} <span class="desc">inferred, not read from a tenant</span>`;
  return `<h3>Target mapping</h3>` + rows.map(r => `<div class="kv xwalk" data-kb="${esc(r.kb)}">
      <div>Knowledge base</div><div>${esc(r.kb.toUpperCase())}</div>
      <div>Sensitivity class</div><div><span class="pill k">${esc(r.sensitivity_class)}</span> ${flag(r)}</div>
      <div>Target roles that read it</div><div>${esc(r.readers)} ${flag(r)}</div>
      <div>Target roles that change it</div><div>${esc(r.writers || 'none')}</div>
      <div>Proposed policy</div><div>${esc(r.policy)}</div></div>`).join('');
}

async function openGroup(g, area) {
  const [r] = await q(`select * from sgroup where group_name = ? and area = ?`, [g, area]);
  const procs = await q(`select bp_id, name, area, case when initiators ilike ? then 'initiates' else '' end || case when approvers ilike ? then ' approves' else '' end as role
     from proc where initiators ilike ? or approvers ilike ? order by area, name`, [`%${g}%`,`%${g}%`,`%${g}%`,`%${g}%`]);
  const doms = (r.typical_domains || '').split(';').map(x => x.trim()).filter(Boolean);
  $('#ddetail').innerHTML = `<h2>${esc(g)}</h2><div class="meta">${esc(area)} · ${esc(r.group_type)} · source ${prov(r.source, r.confidence)}</div>
    <h3>Typical domains</h3><div>${doms.map(d => `<a class="pill" href="#security/${encodeURIComponent(d)}">${esc(d)}</a>`).join('') || '<span class="desc">None listed</span>'}</div>
    <p class="desc">${esc(r.typical_processes)}</p>
    <h3>Processes this group initiates or approves (${procs.length})</h3>
    <div class="tablewrap">${dataTable(procs, {bp_id: v => `<a class="tl" href="#processes/${encodeURIComponent(v)}">${esc(v)}</a>`})}</div>`;
  revealRecord($('#ddetail'));
}

registerView({ id: 'security', init: initSecurity, route: arg => { if (arg) openDomain(arg); } });
