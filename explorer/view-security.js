// MAP-013: Security tab. #security/<domain> opens a domain.
import { $, esc, q, dataTable, tableLink, AREA_COLOR, AREA_BLURB, prov, withProv, RAW_SOURCE, gradeBadge, registerView, getConn } from './core.js';

async function initSecurity() {
  const kinds = await q(`select kind, count(distinct domain) n from dom group by 1 order by n desc`);
  $('#dkind').innerHTML += kinds.map(k => `<option value="${esc(k.kind)}">${esc(k.kind)} (${k.n})</option>`).join('');
  let tm; $('#dq').addEventListener('input', () => { clearTimeout(tm); tm = setTimeout(loadDomList, 150); });
  $('#dkind').addEventListener('change', loadDomList);
  $('#dlist').addEventListener('click', e => { const r = e.target.closest('.row'); if (!r) return; if (r.dataset.g) openGroup(...r.dataset.g.split('|')); else location.hash = 'security/' + encodeURIComponent(r.dataset.d); });
  await loadDomList();
}
async function loadDomList() {
  if ($('#dkind').value === '__groups') {
    const t = `%${$('#dq').value.trim().toLowerCase()}%`;
    const rows = await q(`select group_name, area, group_type from sgroup where lower(group_name) like ? order by area, group_name`, [t]);
    $('#dcount').textContent = `${rows.length} security groups`;
    $('#dlist').innerHTML = rows.map(r => `<div class="row" data-g="${esc(r.group_name)}|${esc(r.area)}"><span>${esc(r.group_name)}</span><small>${esc(r.area)}</small></div>`).join('');
    return;
  }
  const text = `%${$('#dq').value.trim().toLowerCase()}%`, kind = $('#dkind').value;
  const rows = await q(`select domain, count(distinct table_name) t, count(column_name) c from dom where lower(domain) like ? and (? = '' or kind = ?) group by 1 order by t desc, domain limit 500`, [text, kind, kind]);
  $('#dcount').textContent = `${rows.length} domains`;
  $('#dlist').innerHTML = rows.map(r => `<div class="row" data-d="${esc(r.domain)}"><span>${esc(r.domain)}</span><small>${r.t} tables</small></div>`).join('');
}
async function openDomain(d) {
  const tabs = await q(`select d.table_name, t.business_object, t.area, t.subarea, string_agg(d.column_name, ', ') filter (where d.level='column') secured_columns, bool_or(d.level='table') whole_table
     from dom d join tbl t using(table_name) where d.domain = ? group by all order by whole_table desc, max(t.inbound) desc`, [d]);
  const areas = {}; tabs.forEach(r => areas[r.area] = (areas[r.area]||0)+1);
  $('#ddetail').innerHTML = `<h2>${esc(d)}</h2><div class="meta">${tabs.length} tables · ${Object.entries(areas).map(([a,n])=>`<span class="area-dot" style="background:${AREA_COLOR[a]}"></span>${a} ${n}`).join(' &nbsp; ')}</div>
    <div class="tablewrap">${dataTable(tabs, {table_name: tableLink, secured_columns: v => `<span class="mono">${esc(v||'')}</span>`})}</div>`;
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
}

registerView({ id: 'security', init: initSecurity, route: arg => { if (arg) openDomain(arg); } });
