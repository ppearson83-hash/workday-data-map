// MAP-013: Tables tab. #tables/<table> opens a table.
import { $, revealRecord, esc, q, dataTable, tableLink, AREA_COLOR, AREA_BLURB, prov, withProv, RAW_SOURCE, gradeBadge, registerView, getConn, loadApps } from './core.js';

async function initTables() {
  const subs = await q(`select area, subarea from tbl group by all order by area, subarea`);
  const areas = [...new Set(subs.map(s=>s.area))];
  $('#tarea').innerHTML += areas.map(a => `<option value="${a}">${a}</option>` + subs.filter(s=>s.area===a).map(s=>`<option value="${a}|${esc(s.subarea)}">&nbsp;&nbsp;${esc(s.subarea)}</option>`).join('')).join('');
  let tm; $('#tq').addEventListener('input', () => { clearTimeout(tm); tm = setTimeout(loadTableList, 150); });
  $('#tarea').addEventListener('change', loadTableList);
  await loadTableList();
}
async function loadTableList() {
  const text = $('#tq').value.trim().toLowerCase();
  const [a, s] = $('#tarea').value.split('|');
  const where = [], params = [];
  if (a) { where.push('t.area = ?'); params.push(a); }
  if (s) { where.push('t.subarea = ?'); params.push(s); }
  if (text) {
    where.push(`(lower(t.table_name) like ? or lower(t.business_object) like ? or t.table_name in (select table_name from col where lower(field) like ? or lower(description) like ?))`);
    const p = `%${text}%`; params.push(p,p,p,p);
  }
  const rows = await q(`select table_name, business_object, area, n_columns, inbound from tbl t ${where.length ? 'where ' + where.join(' and ') : ''}
     order by ${text ? `(lower(table_name) = '${text.replace(/'/g,"''")}') desc, (lower(table_name) like '${text.replace(/'/g,"''")}%') desc,` : ''} inbound desc, table_name limit 400`, params.length ? params : undefined);
  $('#tcount').textContent = `${rows.length}${rows.length===400?'+':''} tables`;
  const sel = decodeURIComponent(location.hash).split('/')[1];
  $('#tlist').innerHTML = rows.map(r => `<a href="#tables/${encodeURIComponent(r.table_name)}" class="row ${r.table_name===sel?'sel':''}" data-t="${esc(r.table_name)}"><span><span class="area-dot" style="background:${AREA_COLOR[r.area]}"></span>${esc(r.business_object)}<br><small class="mono">${esc(r.table_name)}</small></span><small>${r.n_columns} cols</small></a>`).join('');
}

let tabState = 'columns';
const privateApps = () => /^(localhost|127\.0\.0\.1)$/.test(location.hostname) ? loadApps().then(A => A.private ? A : null).catch(() => null) : Promise.resolve(null);
const apiFilter = { impl_tooling: false, loader_only: false };
async function openTable(t) {
  document.querySelectorAll('#tlist .row').forEach(r => r.classList.toggle('sel', r.dataset.t === t));
  const [m] = await q(`select * from tbl where table_name = ?`, [t]);
  if (!m) { $('#tdetail').innerHTML = `<p>Unknown table ${esc(t)}</p>`; return; }
  if (tabState === 'sample' && !window.SAMPLES?.tables?.[t]) tabState = 'columns';
  const procCount = (await q(`select count(distinct bp_id)::int n from proc_tbl where table_name = ?`, [t]))[0].n;
  // MAP-025: the owner's own apps that reach this table (local viewer only, from the private store)
  const apps = await privateApps();
  const appRows = apps ? apps.links.filter(l => l.tables.includes(t)) : [];
  const apiCount = window.HAS_API ? (await q(`select count(*) n from api where list_contains(tables, ?)`, [t]))[0].n : 0;
  $('#tdetail').innerHTML = `<h2>${esc(m.business_object)}</h2>
    <div class="meta"><span class="mono">${esc(t)}</span> · <span class="area-dot" style="background:${AREA_COLOR[m.area]}"></span>${esc(m.area)} / ${esc(m.subarea)} · ${m.n_columns} columns · referenced by ${m.inbound} tables · points to ${m.outbound}</div>
    <div>${m.domains.map(d=>`<a class="pill" href="#security/${encodeURIComponent(d)}">${esc(d)}</a>`).join('')}</div>
    ${t === 'customer_invoice_line' ? '<p><a href="#lineage/o2c/customer_invoice_line">Back to the customer invoice line in Money trail</a></p>' : ''}
    ${t === 'worker' ? '<a class="card-link mydata-entry" href="#mydata"><b>Data about you</b><span class="desc">Who can see a worker\'s pay, bank details, address and other personal data, in plain words.</span></a>' : ''}
    <div class="tabs2" id="ttabs">
      <button data-k="columns">Columns</button><button data-k="graph">Relationship map</button>
      <button data-k="out">Points to</button><button data-k="in">Referenced by</button>
      <button data-k="proc">Processes (${procCount})</button>
      ${window.SAMPLES?.tables?.[t] ? `<button data-k="sample">Examples (${window.SAMPLES.tables[t].rows})</button>` : ''}
      ${window.HAS_API ? `<button data-k="api">APIs (${apiCount})</button>` : ''}
      ${apps ? `<button data-k="apps">Apps (${new Set(appRows.map(l => l.app_id)).size})</button>` : ''}
    </div><div id="tbody"></div>`;
  $('#ttabs').addEventListener('click', e => { if (e.target.dataset.k) { tabState = e.target.dataset.k; renderTab(t); } });
  renderTab(t);
  revealRecord($('#tdetail'));
}
// MAP-032: the public data carries our own column summaries. The local viewer (npm run local with
// PIPELINE_SOURCE_DIR set) also serves Workday's text from the private store, shown under each summary.
let catalogTextP;
function catalogText() {
  if (!/^(localhost|127\.0\.0\.1)$/.test(location.hostname)) return Promise.resolve(null);
  return catalogTextP ??= fetch('private/catalog-text.json').then(r => r.ok ? r.json() : null).catch(() => null);
}
async function renderTab(t) {
  document.querySelectorAll('#ttabs button').forEach(b => b.classList.toggle('on', b.dataset.k === tabState));
  const el = $('#tbody');
  if (tabState === 'columns') {
    const rows = await q(`select column_name, field, data_type, key, ref_tables, description from col where table_name = ? order by key='PK' desc, ordinal`, [t]);
    const orig = await catalogText();
    if (orig) rows.forEach(r => { r.description = [r.description, orig[`${t}.${r.column_name}`]]; });
    el.innerHTML = `<div class="tablewrap" tabindex="0" role="region" aria-label="Table columns">${dataTable(rows, {
      column_name: v => `<span class="mono">${esc(v)}</span>`,
      key: v => v ? `<span class="pill k">${esc(v)}</span>` : '',
      ref_tables: v => (v||[]).map(tableLink).join('<br>'),
      description: v => Array.isArray(v)
        ? `<span class="desc">${esc(v[0])}</span>${v[1] ? `<br><span class="desc" title="Workday's catalog text, from the private store (local only)">Workday: ${esc(v[1])}</span>` : ''}`
        : `<span class="desc">${esc(v)}</span>`})}</div>`;
  } else if (tabState === 'out' || tabState === 'in') {
    const rows = tabState === 'out'
      ? await q(`select to_table as table_name, string_agg(from_column, ', ') via, bool_or(many) many, any_value(to_area) area from rel where from_table = ? group by 1 order by 1`, [t])
      : await q(`select from_table as table_name, string_agg(from_column, ', ') via, bool_or(many) many, any_value(from_area) area from rel where to_table = ? group by 1 order by 1`, [t]);
    el.innerHTML = `<div class="tablewrap">${dataTable(rows, {table_name: tableLink})}</div>`;
  } else if (tabState === 'sample') {
    const meta = window.SAMPLES?.tables?.[t];
    let d = null; try { d = await (await fetch(`kb/samples/${encodeURIComponent(t)}.json`)).json(); } catch {}
    if (!d || !d.rows?.length) { el.innerHTML = '<p class="desc">No example rows.</p>'; return; }
    const rows = d.rows.map(r => Object.fromEntries((d.fields || Object.keys(r)).map(f => [f, typeof r[f] === 'object' && r[f] !== null ? JSON.stringify(r[f]) : r[f]])));
    el.innerHTML = `<p class="desc">${rows.length} example rows (WQL source <span class="mono">${esc(d.data_source || meta?.data_source || '')}</span>). Local only: never published.</p><div class="tablewrap">${dataTable(rows)}</div>`;
  } else if (tabState === 'proc') {
    const rows = await q(`select p.bp_id, p.name, p.area, string_agg(distinct pt.access, ', ') as access_type, p.initiators, any_value(pt.source) source, any_value(pt.confidence) confidence, any_value(p.evidence_grade) grade from proc_tbl pt join proc p using(bp_id) where pt.table_name = ? group by p.bp_id, p.name, p.area, p.initiators order by p.area, p.name`, [t]);
    el.innerHTML = `<div class="tablewrap">${dataTable(withProv(rows), {...RAW_SOURCE, bp_id: v => `<a class="tl" href="#processes/${encodeURIComponent(v)}">${esc(v)}</a>`, grade: gradeBadge})}</div>`;
  } else if (tabState === 'apps') {
    const A = await privateApps();
    const names = Object.fromEntries((A?.apps || []).map(a => [a.app_id, a.name]));
    const rows = (A?.links || []).filter(l => l.tables.includes(t)).map(l => ({ app: names[l.app_id] || l.app_id, call: l.call, operation: l.op, confidence: l.confidence, where: `${l.file}:${l.line}` }));
    el.innerHTML = `<p class="desc">Your own apps that call an operation reaching this table (private store, this computer only). <a href="#integrations/apps">All apps</a></p><div class="tablewrap">${dataTable(rows, { call: v => `<span class="mono">${esc(v)}</span>`, operation: v => `<span class="mono">${esc(v)}</span>` })}</div>`;
  } else if (tabState === 'api') {
    // MAP-035: filter on the two implementation flags (names-only, from api_fields/impl_flags.csv)
    const where = ['list_contains(tables, ?)', ...Object.entries(apiFilter).filter(([, on]) => on).map(([k]) => k)];
    const rows = await q(`select name, segment, read_only, impl_tooling, loader_only, source, confidence from api where ${where.join(' and ')} order by read_only desc, name`, [t]);
    const box = (k, label) => `<label style="margin-right:1em"><input type="checkbox" data-f="${k}" ${apiFilter[k] ? 'checked' : ''}> ${label}</label>`;
    const yes = v => v ? '<span class="pill">yes</span>' : '';
    el.innerHTML = `<p class="desc">API operations whose name matches this business object (name matching, so treat as a guide).</p>
      <p class="desc" id="api-filters">${box('impl_tooling', 'Used by Workday\'s implementation tooling')} ${box('loader_only', 'Loader-only object')}</p>
      <p class="desc"><b>Loader-only</b> means Workday's implementation tooling loads this object only through a service that is not public.
      The operation can read the data out, but there is no public operation to load it, so a migration plans it as a manual or tooling load.</p>
      <div class="tablewrap">${dataTable(withProv(rows), {...RAW_SOURCE, name: v=>`<span class="mono">${esc(v)}</span>`, impl_tooling: yes, loader_only: yes})}</div>`;
    $('#api-filters').addEventListener('change', e => { if (e.target.dataset.f) { apiFilter[e.target.dataset.f] = e.target.checked; renderTab(t); } });
  } else {
    el.innerHTML = `<div class="graphwrap">${await egoGraph(t)}</div><p class="desc">Left: tables that point to this one. Right: tables this one points to. Top 24 each side by connectivity. Click a node to move.</p>`;
  }
}
async function egoGraph(t) {
  const out = await q(`select r.to_table n, any_value(r.to_area) a, max(coalesce(tb.inbound,0)) w from rel r left join tbl tb on tb.table_name=r.to_table where r.from_table=? and r.to_table<>? group by 1 order by w desc limit 24`, [t,t]);
  const inn = await q(`select r.from_table n, any_value(r.from_area) a, max(coalesce(tb.inbound,0)) w from rel r left join tbl tb on tb.table_name=r.from_table where r.to_table=? and r.from_table<>? group by 1 order by w desc limit 24`, [t,t]);
  const [me] = await q(`select area from tbl where table_name=?`, [t]);
  const W = 900, rowH = 22, H = Math.max(160, Math.max(out.length, inn.length) * rowH + 40), cx = W/2, cy = H/2;
  const node = (x, y, n, a, anchor) => `<a href="#tables/${encodeURIComponent(n)}"><g style="cursor:pointer"><circle cx="${x}" cy="${y}" r="5" fill="${AREA_COLOR[a]||'var(--muted)'}"/><text x="${x + (anchor==='end'?-9:9)}" y="${y+4}" text-anchor="${anchor}">${esc(n)}</text></g></a>`;
  const col = (arr, x, anchor) => arr.map((r,i) => { const y = 20 + (i + 0.5) * ((H-40)/arr.length); return `<path d="M${x},${y} C${(x+cx)/2},${y} ${(x+cx)/2},${cy} ${cx},${cy}" stroke="var(--line)" fill="none"/>` + node(x, y, r.n, r.a, anchor); }).join('');
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Relationship map for ${esc(t)}">${col(inn, 230, 'end')}${col(out, W-230, 'start')}
    <circle cx="${cx}" cy="${cy}" r="9" fill="${AREA_COLOR[me?.area]||'var(--accent)'}"/><text x="${cx}" y="${cy-14}" text-anchor="middle" style="font-weight:700">${esc(t)}</text></svg>`;
}

const AREA_ROUTE = 'tables/area/';
let areaFromRoute = false;
registerView({ id: 'tables', init: initTables, route: (arg, hash) => {
  if (hash.startsWith(AREA_ROUTE)) {
    $('#tarea').value = hash.slice(AREA_ROUTE.length);
    $('#tq').value = '';
    $('#tdetail').textContent = 'Pick a table to see its columns, relationships and processes.';
    areaFromRoute = true;
    loadTableList();
  } else if (arg) {
    openTable(arg);
  } else if (areaFromRoute) {
    $('#tarea').value = '';
    areaFromRoute = false;
    loadTableList();
  }
} });
