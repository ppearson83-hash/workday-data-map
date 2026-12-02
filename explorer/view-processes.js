// MAP-013: Processes tab. #processes/<bp_id> opens a process; #processes/HR filters by area.
import { $, esc, q, dataTable, tableLink, AREA_COLOR, AREA_BLURB, prov, withProv, RAW_SOURCE, gradeBadge, registerView, getConn } from './core.js';

async function initProcesses() {
  let tm; $('#pq').addEventListener('input', () => { clearTimeout(tm); tm = setTimeout(loadProcList, 150); });
  $('#parea').addEventListener('change', loadProcList);
  $('#psort').addEventListener('change', loadProcList);
  $('#plist').addEventListener('click', e => { const r = e.target.closest('.row'); if (r) location.hash = 'processes/' + encodeURIComponent(r.dataset.p); });
  await loadProcList();
}
async function loadProcList() {
  const t = `%${$('#pq').value.trim().toLowerCase()}%`, a = $('#parea').value;
  const order = $('#psort').value === 'grade' ? 'evidence_grade, area, subarea, name' : 'area, subarea, name';
  const rows = await q(`select bp_id, name, area, subarea, n_tables, n_apis, evidence_grade from proc where (lower(name) like ? or lower(initiators) like ? or lower(approvers) like ? or lower(purpose) like ?) and (? = '' or area = ?) order by ${order}`, [t,t,t,t,a,a]);
  $('#pcount').textContent = `${rows.length} processes`;
  $('#plist').innerHTML = rows.map(r => `<div class="row" data-p="${esc(r.bp_id)}" data-grade="${esc(r.evidence_grade)}"><span><span class="area-dot" style="background:${AREA_COLOR[r.area]}"></span>${esc(r.name)}<br><small>${esc(r.subarea)}</small></span><small>${r.n_tables} tables · ${r.n_apis} APIs ${gradeBadge(r.evidence_grade)}</small></div>`).join('');
}
async function openProcess(bp) {
  document.querySelectorAll('#plist .row').forEach(r => r.classList.toggle('sel', r.dataset.p === bp));
  const [p] = await q(`select * from proc where bp_id = ?`, [bp]);
  if (!p) { $('#pdetail').innerHTML = `<p>Unknown process ${esc(bp)}</p>`; return; }
  const steps = await q(`select step_name, step_type, "group" from proc_step where bp_id = ? order by step_order`, [bp]);
  const tabs = await q(`select pt.table_name, t.business_object, string_agg(distinct pt.access, ', ') as access_type, t.area, any_value(pt.source) source, any_value(pt.confidence) confidence from proc_tbl pt left join tbl t using(table_name) where bp_id = ? group by pt.table_name, t.business_object, t.area order by max(t.inbound) desc nulls last`, [bp]);
  const apis = await q(`select op_id, source, confidence from proc_api where bp_id = ? order by op_id`, [bp]);
  // MAP-023: no group published -> say why (same reasons as the map MCP's not_known rows), never a blank cell.
  const WHY = { no_documentation_source: 'no Workday documentation source names one', tenant_only_not_published: 'only a tenant\'s own configuration has one, and that is not published' };
  const notDoc = reason => reason ? `<span class="desc not-known" data-reason="${esc(reason)}">Not documented: ${esc(WHY[reason] || reason)} <span class="mono">(${esc(reason)})</span></span>` : '<span class="desc">Not mapped</span>';
  const groups = (s, reason) => (s || '').split(';').map(x => x.trim()).filter(Boolean).map(g => `<span class="pill">${esc(g)}</span>`).join('') || notDoc(reason);
  const stepHtml = steps.length
    ? `<ul class="steps">${steps.map((s, i) => `${i ? '<span class="desc">›</span>' : ''}<li class="${esc(s.step_type)}" title="${esc(s.group)}">${esc(s.step_name)}</li>`).join('')}</ul>`
    : (p.steps ? `<ul class="steps">${p.steps.split('>').map((s, i) => `${i ? '<span class="desc">›</span>' : ''}<li>${esc(s.trim())}</li>`).join('')}</ul>` : '<span class="desc">Not mapped</span>');
  $('#pdetail').innerHTML = `<h2>${esc(p.name)}</h2>
    <div class="meta"><span class="area-dot" style="background:${AREA_COLOR[p.area]}"></span>${esc(p.area)} / ${esc(p.subarea)} · <span class="mono">${esc(p.bp_id)}</span> · evidence ${gradeBadge(p.evidence_grade)} · source ${prov(p.source, p.confidence)} <span class="desc">${esc(p.source_note)}</span> · <a href="#flows/bp:${encodeURIComponent(p.bp_id)}">Open swimlane (L4) ›</a></div>
    <p>${esc(p.purpose)}</p>
    <div class="kv"><div>Steps</div><div>${stepHtml}</div><div>Initiated by</div><div>${groups(p.initiators, p.initiators_reason)}</div><div>Approved by</div><div>${groups(p.approvers, p.approvers_reason)}</div></div>
    <h3>Tables touched (${tabs.length})</h3><div class="tablewrap">${dataTable(withProv(tabs), {...RAW_SOURCE, table_name: tableLink})}</div>
    <h3>API operations (${apis.length})</h3><div>${apis.map(a => `<span class="pill k mono">${esc(a.op_id)}${prov(a.source, a.confidence)}</span>`).join('') || '<span class="desc">Not mapped</span>'}</div>`;
}

registerView({ id: 'processes', init: initProcesses,
  route: arg => { if (!arg) return; if (['HR','Finance','PSA'].includes(arg)) { $('#parea').value = arg; loadProcList(); } else openProcess(arg); } });
