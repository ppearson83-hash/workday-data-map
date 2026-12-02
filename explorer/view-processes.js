// MAP-008: Processes tab. #processes/<bp_id> opens a process; #processes/HR filters by area.
// Lists every process in processes.parquet, grouped by lifecycle stage (the L1 value chain and L2 group from
// data/process_model.json) or sorted flat. A process shows its steps, tables, launching operation, security domains,
// the blueprint table it lands in (data/target_map.parquet) and, for every value, where it came from.
import { $, esc, q, dataTable, tableLink, AREA_COLOR, prov, withProv, RAW_SOURCE, gradeBadge, registerView } from './core.js';
import { insight } from '../design/dist/charts.mjs';

let model = null;   // { l1: {id: {name, order}}, l2: {id: {name, order, l1}}, bp: {bp_id: {l1, l2}} }

async function loadModel() {
  try {
    const r = await fetch('data/process_model.json'); if (!r.ok) throw new Error(r.status);
    const m = await r.json();
    const l1 = Object.fromEntries(m.l1.map((x, i) => [x.id, { name: x.name, order: i }]));
    const l2 = Object.fromEntries(m.l2.map(x => [x.id, { name: x.name, order: x.order, l1: x.l1 }]));
    const bp = Object.fromEntries(m.bps.map(x => [x.id, { l1: x.l1, l2: x.l2 }]));
    model = { l1, l2, bp };
  } catch { model = null; }
}

// Where a value came from, in words a reviewer can act on. Groups are never read from a tenant on the public site.
const KIND = {
  tenant: ['tenant', 'Read from a Workday tenant (process type only)'],
  workday_docs: ['documented', 'Workday documentation'],
  public_api_directory: ['documented', 'Workday public API directory'],
  catalog: ['documented', 'Core Workday Catalog'],
  inferred: ['inferred', 'Inferred by the map'],
};
const kind = s => KIND[s] || ['inferred', s ? `Inferred (${s})` : 'Inferred'];
const kindTag = (k, text) => `<span class="src-kind k-${esc(k)}" data-kind="${esc(k)}">${esc(text)}</span>`;

async function initProcesses() {
  await loadModel();
  let tm; $('#pq').addEventListener('input', () => { clearTimeout(tm); tm = setTimeout(loadProcList, 150); });
  $('#parea').addEventListener('change', loadProcList);
  $('#psort').addEventListener('change', loadProcList);
  $('#plist').addEventListener('click', e => { const r = e.target.closest('.row'); if (r) location.hash = 'processes/' + encodeURIComponent(r.dataset.p); });
  await loadProcList();
  await renderProcIntro();
}

function rowHtml(r) {
  return `<div class="row" data-p="${esc(r.bp_id)}" data-grade="${esc(r.evidence_grade)}" data-area="${esc(r.area)}"><span><span class="area-dot" style="background:${AREA_COLOR[r.area]}"></span>${esc(r.name)}<br><small>${esc(r.subarea)}</small></span><small>${r.n_tables} tables · ${r.n_apis} APIs ${gradeBadge(r.evidence_grade)}</small></div>`;
}

async function loadProcList() {
  const t = `%${$('#pq').value.trim().toLowerCase()}%`, a = $('#parea').value, mode = $('#psort').value;
  const order = mode === 'grade' ? 'evidence_grade, area, subarea, name' : 'area, subarea, name';
  const rows = await q(`select bp_id, name, area, subarea, n_tables, n_apis, evidence_grade from proc where (lower(name) like ? or lower(initiators) like ? or lower(approvers) like ? or lower(purpose) like ?) and (? = '' or area = ?) order by ${order}`, [t,t,t,t,a,a]);
  $('#pcount').textContent = `${rows.length} processes`;
  const byArea = {}; for (const r of rows) byArea[r.area] = (byArea[r.area] || 0) + 1;
  $('#pareacount').innerHTML = Object.keys(byArea).sort().map(k => `<span data-area="${esc(k)}"><span class="area-dot" style="background:${AREA_COLOR[k]}"></span>${esc(k)} <b>${byArea[k]}</b></span>`).join(' · ');
  if (mode !== 'lifecycle' || !model) { $('#plist').innerHTML = rows.map(rowHtml).join(''); return; }
  // Lifecycle: L1 value chain > L2 group, in the process model's order. A process the model has no stage for is
  // listed last under "No lifecycle stage" so the list still shows every process.
  const groups = new Map();
  for (const r of rows) {
    const s = model.bp[r.bp_id], l2 = s && model.l2[s.l2], l1 = s && model.l1[s.l1];
    const key = l1 && l2 ? s.l2 : '~none';
    if (!groups.has(key)) groups.set(key, { key, l1: l1?.name || 'No lifecycle stage', l2: l2?.name || '', o1: l1 ? l1.order : 99, o2: l2 ? l2.order : 99, rows: [] });
    groups.get(key).rows.push(r);
  }
  const sorted = [...groups.values()].sort((x, y) => x.o1 - y.o1 || x.o2 - y.o2 || x.l2.localeCompare(y.l2));
  let lastL1 = '';
  $('#plist').innerHTML = sorted.map(g => {
    const h1 = g.l1 !== lastL1 ? `<div class="lc-l1">${esc(g.l1)}</div>` : ''; lastL1 = g.l1;
    return `${h1}<div class="lc-l2" data-stage="${esc(g.key)}">${esc(g.l2 || 'Not placed in a value chain yet')} <small>${g.rows.length}</small></div>${g.rows.map(rowHtml).join('')}`;
  }).join('');
}

// The empty detail pane says what the list can and cannot be trusted for, before anyone picks a process.
async function renderProcIntro() {
  const [s] = await q(`select count(*)::int n,
      count(*) filter (where area in ('HR','PSA') and initiators_status = 'known')::int hr_groups,
      count(*) filter (where source = 'tenant')::int tenant,
      count(*) filter (where approvers_status <> 'known')::int no_appr
    from proc`);
  $('#pdetail').innerHTML = `<p class="desc">Pick a process on the left.</p>` +
    insight({ status: 'warning', title: `Who starts and approves a process is inferred, not read from a tenant`,
      found: `${s.hr_groups} HR and PSA processes name initiator and approver groups taken from Workday documentation, and ${s.no_appr} of ${s.n} processes have no documented approver. ${s.tenant} Finance process types were read from a Workday tenant, but their groups are not published.`,
      why: 'Every company configures its own routing. A group shown here is what Workday documents as typical, so a reviewer who treats it as their own configuration will sign off the wrong control.',
      todo: 'Open a process and check its "Where each value comes from" table. Confirm anything marked inferred against your tenant\'s business process definitions before you rely on it.',
      evidence: { href: '#security', label: 'Security groups' } });
}

async function openProcess(bp) {
  document.querySelectorAll('#plist .row').forEach(r => r.classList.toggle('sel', r.dataset.p === bp));
  const [p] = await q(`select * from proc where bp_id = ?`, [bp]);
  if (!p) { $('#pdetail').innerHTML = `<p>Unknown process ${esc(bp)}</p>`; return; }
  const steps = await q(`select step_name, step_type, "group", source, confidence from proc_step where bp_id = ? order by try_cast(step_order as int), step_order`, [bp]);
  const tabs = await q(`select pt.table_name, t.business_object, string_agg(distinct pt.access, ', ') as access_type, t.area, any_value(pt.source) source, any_value(pt.confidence) confidence, max(t.inbound) inbound from proc_tbl pt left join tbl t using(table_name) where bp_id = ? group by pt.table_name, t.business_object, t.area order by max(t.inbound) desc nulls last, pt.table_name`, [bp]);
  const apis = await q(`select op_id, source, confidence from proc_api where bp_id = ? order by op_id`, [bp]);
  const doms = await q(`select d, string_agg(distinct coalesce(src_domains, ''), ', ') src from (select unnest(domain_ids) d, src_domains from chain where bp_id = ?) group by d order by d`, [bp]);
  const targets = window.HAS_TARGETS ? await q(`select tm.table_name, tm.target_table, tm.target_detail, tm.relation, tm.source_file
      from target_map tm join (select table_name, max(inbound) inbound, bool_or(access in ('create','update')) writes from proc_tbl left join tbl using(table_name) where bp_id = ? group by 1) pt using(table_name)
      where tm.area = ? and tm.target_table <> '' order by pt.writes desc, pt.inbound desc nulls last, tm.relation, tm.target_table`, [bp, p.area]) : [];

  // MAP-023: no group published -> say why (same reasons as the map MCP's not_known rows), never a blank cell.
  const WHY = { no_documentation_source: 'no Workday documentation source names one', tenant_only_not_published: 'only a tenant\'s own configuration has one, and that is not published' };
  const notDoc = reason => reason ? `<span class="desc not-known" data-reason="${esc(reason)}">Not documented: ${esc(WHY[reason] || reason)} <span class="mono">(${esc(reason)})</span></span>` : '<span class="desc">Not mapped</span>';
  const groupMark = p.source === 'tenant' ? '' : `<span class="inferred-mark" data-kind="inferred">inferred, not read from tenant</span>`;
  const groups = (s, reason) => {
    const g = (s || '').split(';').map(x => x.trim()).filter(Boolean);
    return g.length ? `${g.map(x => `<span class="pill">${esc(x)}</span>`).join('')} ${groupMark} ${prov(p.source, p.confidence)}` : notDoc(reason);
  };
  const stepHtml = steps.length
    ? `<ol class="steps">${steps.map(s => `<li class="${esc(s.step_type)}" title="${esc(s.group)}">${esc(s.step_name)}</li>`).join('')}</ol>`
    : (p.steps ? `<ol class="steps">${p.steps.split('>').map(s => `<li>${esc(s.trim())}</li>`).join('')}</ol>` : '<span class="desc">Not mapped</span>');

  // The launching operation is the write operation named after the process, else the first write; Get_ and Find_ read.
  const norm = s => s.toLowerCase().replace(/[^a-z0-9]/g, '');
  const writes = apis.filter(a => !/\.(Get|Find|Search)_/.test(a.op_id));
  const launch = writes.find(a => norm(a.op_id.split('.').pop()) === norm(p.name)) || writes.find(a => norm(a.op_id).includes(norm(p.name))) || writes[0];

  const stage = model?.bp[bp], l1 = stage && model.l1[stage.l1], l2 = stage && model.l2[stage.l2];
  const primary = targets[0];
  const targetHtml = primary
    ? `<b class="mono" data-target="${esc(primary.target_table)}">${esc(primary.target_table)}</b> <span class="desc">from ${tableLink(primary.table_name)}: ${esc(primary.target_detail)}</span>
       ${targets.length > 1 ? `<div class="desc">Also lands in: ${[...new Set(targets.slice(1).map(t => t.target_table))].filter(t => t !== primary.target_table).map(t => `<span class="mono">${esc(t)}</span>`).join(', ') || 'nothing else'}</div>` : ''}
       ${kindTag('inferred', 'Inferred: through the tables it touches')} <span class="desc mono">${esc(primary.source_file)}</span>`
    : `<span class="desc no-target" data-reason="no_target_mapping">No blueprint table yet: none of the tables it touches is in the ${esc(p.area)} crosswalk</span>`;

  // Where each value comes from: one line per part of the process, so a reviewer sees what is tenant, documented or inferred.
  const srcs = (rows, f = r => r.source) => [...new Set(rows.map(f).filter(Boolean))];
  const prow = (label, ks, detail) => `<tr><td>${esc(label)}</td><td>${ks.map(([k, t]) => kindTag(k, t)).join(' ')}</td><td class="desc">${esc(detail)}</td></tr>`;
  const ofSources = list => list.length ? list.map(kind) : [['inferred', 'Not mapped']];
  const groupKinds = (status) => status === 'known' ? (p.source === 'tenant' ? [kind('tenant')] : [['inferred', 'Inferred, not read from tenant']]) : [['inferred', 'Not published']];
  const provTable = `<table class="data prov-table"><thead><tr><th>Value</th><th>Where it comes from</th><th>Detail</th></tr></thead><tbody>
    ${prow('Process', [kind(p.source)], `${p.source_note || p.source} (${p.confidence} confidence)`)}
    ${prow('Steps', steps.length ? srcs(steps).map(kind) : p.steps ? [kind(p.source)] : [['inferred', 'Not mapped']], steps.length ? `${steps.length} ordered steps` : p.steps ? 'step summary from the process record' : 'no steps published')}
    ${prow('Initiated by', groupKinds(p.initiators_status), p.initiators_status === 'known' ? 'typical groups from Workday documentation' : (WHY[p.initiators_reason] || 'not documented'))}
    ${prow('Approved by', groupKinds(p.approvers_status), p.approvers_status === 'known' ? 'typical groups from Workday documentation' : (WHY[p.approvers_reason] || 'not documented'))}
    ${prow('Tables touched', ofSources(srcs(tabs)), `${tabs.length} tables`)}
    ${prow('API operations', ofSources(srcs(apis)), `${apis.length} operations`)}
    ${prow('Security domains', doms.length ? [['inferred', 'Inferred: catalog domains of the tables it touches']] : [['inferred', 'Not mapped']], `${doms.length} domains`)}
    ${prow('Target table', primary ? [['inferred', 'Inferred: crosswalk of the tables it touches']] : [['inferred', 'Not mapped']], primary ? primary.source_file : 'no crosswalk row')}
  </tbody></table>`;

  $('#pdetail').innerHTML = `<h2>${esc(p.name)}</h2>
    <div class="meta"><span class="area-dot" style="background:${AREA_COLOR[p.area]}"></span>${esc(p.area)} / ${esc(p.subarea)} · <span class="mono">${esc(p.bp_id)}</span> · evidence ${gradeBadge(p.evidence_grade)} · source ${prov(p.source, p.confidence)} <span class="desc">${esc(p.source_note)}</span> · <a href="#flows/bp:${encodeURIComponent(p.bp_id)}">Open swimlane (L4) ›</a></div>
    ${l1 ? `<div class="meta lifecycle" data-stage="${esc(stage.l2)}">Lifecycle: <b>${esc(l1.name)}</b> › ${esc(l2?.name || '')}</div>` : ''}
    <p>${esc(p.purpose)}</p>
    <div class="kv">
      <div>Steps</div><div>${stepHtml}</div>
      <div>Initiated by</div><div class="p-init">${groups(p.initiators, p.initiators_reason)}</div>
      <div>Approved by</div><div class="p-appr">${groups(p.approvers, p.approvers_reason)}</div>
      <div>Launched by</div><div class="p-launch">${launch ? `<span class="pill k mono">${esc(launch.op_id)}${prov(launch.source, launch.confidence)}</span>` : '<span class="desc">No write operation found: only a person in the Workday UI can start it</span>'}</div>
      <div>Target table</div><div class="p-target">${targetHtml}</div>
    </div>
    <h3>Where each value comes from</h3>${provTable}
    <h3>Security domains (${doms.length})</h3><div class="p-doms">${doms.map(d => `<a class="pill" href="#security/${encodeURIComponent(d.d)}">${esc(d.d)}</a>`).join('') || '<span class="desc">Not mapped</span>'}</div>
    <p class="desc">Domains are the catalog's domains for the tables this process touches, so they show what data it reads or changes, not which domain secures the process itself.</p>
    <h3>Tables touched (${tabs.length})</h3><div class="tablewrap">${dataTable(withProv(tabs.map(({ inbound, ...r }) => r)), {...RAW_SOURCE, table_name: tableLink})}</div>
    <h3>API operations (${apis.length})</h3><div>${apis.map(a => `<span class="pill k mono">${esc(a.op_id)}${prov(a.source, a.confidence)}</span>`).join('') || '<span class="desc">Not mapped</span>'}</div>`;
}

registerView({ id: 'processes', init: initProcesses,
  route: arg => { if (!arg) return; if (['HR','Finance','PSA'].includes(arg)) { $('#parea').value = arg; loadProcList(); } else openProcess(arg); } });
