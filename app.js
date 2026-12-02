// SEC-013: DuckDB-WASM's module and worker are self-hosted (vendor/duckdb, built by vendor/duckdb-build). The .wasm is too
// big for Workers static assets, so it comes from jsDelivr at a pinned version and is checked against its sha256 first.
import * as duckdb from './vendor/duckdb/duckdb-browser.mjs';
import { insight, barList, statTile } from './design/dist/charts.mjs';
import { guardSql, checkTables } from './nl2sql/guard.mjs';

const AREA_COLOR = {HR:'var(--hr)',Finance:'var(--fin)',PSA:'var(--psa)',Student:'var(--stu)',Platform:'var(--plat)',Shared:'var(--shared)'};
const AREA_BLURB = {
  HR:'People, positions, jobs, organizations, pay, time off, recruiting, talent.',
  Finance:'Ledger, companies, cost centers, suppliers, customers, banking, assets.',
  PSA:'Projects, tasks, resource plans, project time and billing.',
  Student:'Higher-education student records (not in scope for the blueprint).',
  Platform:'Security, business process framework, integrations, reporting.',
  Shared:'Lookups and reference values used across areas.'
};
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const status = t => $('#status').textContent = t;

let conn;
async function q(sql, params) {
  let res;
  if (params) { const st = await conn.prepare(sql); res = await st.query(...params); await st.close(); }
  else res = await conn.query(sql);
  return res.toArray().map(r => {
    const o = r.toJSON();
    for (const k in o) {
      const v = o[k];
      if (typeof v === 'bigint') o[k] = Number(v);
      else if (v && typeof v === 'object' && typeof v.toArray === 'function') o[k] = Array.from(v.toArray());
    }
    return o;
  });
}

async function init() {
  const t0 = performance.now();
  const man = await (await fetch('vendor/duckdb/manifest.json')).json();
  const wasm = await (await fetch(man.wasm.url)).arrayBuffer();
  const got = [...new Uint8Array(await crypto.subtle.digest('SHA-256', wasm))].map(b => b.toString(16).padStart(2, '0')).join('');
  if (got !== man.wasm.sha256) throw new Error(`DuckDB wasm failed its integrity check (sha256 ${got}, expected ${man.wasm.sha256})`);
  const wasmUrl = URL.createObjectURL(new Blob([wasm], {type: 'application/wasm'}));
  const db = new duckdb.AsyncDuckDB(new duckdb.ConsoleLogger(duckdb.LogLevel.WARNING),
                                    new Worker(new URL('vendor/duckdb/duckdb-browser-eh.worker.js', location.href)));
  await db.instantiate(wasmUrl);
  URL.revokeObjectURL(wasmUrl);
  conn = await db.connect();
  const files = {tbl:'tables', col:'columns', rel:'relationships', dom:'domains', api:'apis', proc:'processes', proc_tbl:'process_tables', proc_api:'process_apis', proc_step:'process_steps', sgroup:'security_groups', hc:'health_checks', chain:'chain'};
  // SEC-013: load Arrow IPC, which DuckDB reads natively. Parquet needs an extension downloaded at run time from
  // extensions.duckdb.org, which the Content-Security-Policy no longer allows.
  const mode = 'Arrow';
  await conn.query(`set autoinstall_known_extensions = false`).catch(() => {});
  for (const [t, f] of Object.entries(files)) {
    const buf = new Uint8Array(await (await fetch(`data/${f}.arrow`)).arrayBuffer());
    await conn.insertArrowFromIPCStream(buf, {name: t});
  }
  window.HAS_API = true;
  // Demo-tenant example rows live in kb/samples/ (private repo only). The public site never serves kb/,
  // so this fetch 404s there and the Examples tab stays hidden; `npm run local` serves it.
  try { const r = await fetch('kb/samples/index.json'); window.SAMPLES = r.ok ? await r.json() : null; } catch { window.SAMPLES = null; }
  const [{n}] = await q(`select count(*) n from col`);
  status(`${n.toLocaleString()} columns loaded in ${Math.round(performance.now()-t0)} ms · DuckDB in your browser (${mode})`);
  // MAP-003 coverage scorecard and MAP-018 assessment checks (chk): loaded on their own so an older data/ without it still renders everything else
  try {
    for (const [t, f] of [['cov', 'coverage'], ['cov_area', 'coverage_areas'], ['chk', 'assessment_checks']]) {
      const r = await fetch(`data/${f}.arrow`); if (!r.ok) throw new Error(f);
      await conn.insertArrowFromIPCStream(new Uint8Array(await r.arrayBuffer()), {name: t});
    }
    window.HAS_COV = true;
  } catch { window.HAS_COV = false; }
  // ASM-006 setup layer: optional too
  try {
    const r = await fetch('data/setup_objects.arrow'); if (!r.ok) throw new Error('setup_objects');
    await conn.insertArrowFromIPCStream(new Uint8Array(await r.arrayBuffer()), {name: 'setup'});
    window.HAS_SETUP = true;
  } catch { window.HAS_SETUP = false; }
  // MAP-019 API field layer: optional too
  try {
    const r = await fetch('data/api_fields.arrow'); if (!r.ok) throw new Error('api_fields');
    await conn.insertArrowFromIPCStream(new Uint8Array(await r.arrayBuffer()), {name: 'fld'});
    window.HAS_FIELDS = true;
  } catch { window.HAS_FIELDS = false; }
  // MAP-009 migration field coverage: optional too
  try {
    const r = await fetch('data/migration_coverage.arrow'); if (!r.ok) throw new Error('migration_coverage');
    await conn.insertArrowFromIPCStream(new Uint8Array(await r.arrayBuffer()), {name: 'mig'});
    window.HAS_MIG = true;
  } catch { window.HAS_MIG = false; }
  await Promise.all([renderOverview(), initTables(), initSecurity(), initProcesses(), initHealth(), initSql(), renderBlueprint(), initCoverage()]);
  route();
}

/* ---------- navigation ---------- */
function show(v) {
  document.querySelectorAll('.view').forEach(e => e.classList.toggle('on', e.id === 'v-'+v));
  document.querySelectorAll('#nav button').forEach(b => b.classList.toggle('on', b.dataset.v === v));
}
$('#nav').addEventListener('click', e => { if (e.target.dataset.v) location.hash = e.target.dataset.v; });
window.addEventListener('hashchange', route);
function route() {
  const [v, arg] = decodeURIComponent(location.hash.slice(1)).split('/');
  const view = v || 'overview';
  show(view);
  if (view === 'map' && conn) import('./map.js').then(m => m.openMap(q, arg));
  if (view === 'tables' && arg) openTable(arg);
  if (view === 'security' && arg) openDomain(arg);
  if (view === 'health' && arg) openCheck(arg);
  if (view === 'coverage' && arg) { const [a, k] = arg.split(':'); $('#covq').value = ''; $('#covarea').value = a || ''; $('#covkind').value = k || ''; loadCoverage(); }
  if (view === 'processes' && arg) { if (['HR','Finance','PSA'].includes(arg)) { $('#parea').value = arg; loadProcList(); } else openProcess(arg); }
}
const tableLink = t => `<a class="tl" href="#tables/${encodeURIComponent(t)}">${esc(t)}</a>`;

/* ---------- overview ---------- */
async function renderOverview() {
  const rows = await q(`select area, subarea, count(*)::int n, sum(n_columns)::int c from tbl group by all order by area, n desc`);
  const by = {};
  rows.forEach(r => (by[r.area] ??= []).push(r));
  const order = ['HR','Finance','PSA','Platform','Shared','Student'];
  $('#areas').innerHTML = order.filter(a => by[a]).map(a => {
    const subs = by[a], tot = subs.reduce((s,r)=>s+r.n,0), cols = subs.reduce((s,r)=>s+r.c,0);
    return `<div class="card"><h3><span class="area-dot" style="background:${AREA_COLOR[a]}"></span>${a}</h3>
      <div class="big">${tot}</div><div class="desc">tables · ${cols.toLocaleString()} columns<br>${AREA_BLURB[a]}</div>
      <ul class="sublist">${subs.map(s=>`<li data-a="${esc(a)}" data-s="${esc(s.subarea)}"><span>${esc(s.subarea)}</span><span>${s.n}</span></li>`).join('')}</ul></div>`;
  }).join('');
  $('#areas').addEventListener('click', e => {
    const li = e.target.closest('li'); if (!li) return;
    $('#tarea').value = li.dataset.a + '|' + li.dataset.s; location.hash = 'tables'; loadTableList();
  });
  const hubs = await q(`select table_name, business_object, area, subarea, inbound, outbound, n_columns from tbl order by inbound desc limit 25`);
  await renderOverviewInsights(hubs);
  $('#hubs').innerHTML = dataTable(hubs, {table_name: tableLink});
}

// Overview insights and charts (shared design system): what the map shows, why it matters, what to do next.
async function renderOverviewInsights(hubs) {
  const [cov] = await q(`with api_t as (select distinct unnest(tables) t from api), proc_t as (select distinct table_name t from proc_tbl)
    select count(*)::int n,
      count(*) filter (where area <> 'Student')::int core,
      count(*) filter (where area <> 'Student' and table_name not in (select t from api_t) and table_name not in (select t from proc_t))::int blind
    from tbl`);
  const byArea = await q(`select area, count(*)::int n, sum(n_columns)::int c from tbl group by 1 order by 2 desc`);
  const top = hubs[0];
  // MAP-027: headline numbers, each with one sentence on what it means
  const [k] = await q(`select (select count(*) from col)::int cols, (select count(distinct bp_id) from proc)::int bps,
    (select count(*) from api)::int ops, (select count(distinct table_name) from proc_tbl)::int touched`);
  const mapped = cov.core - cov.blind;
  $('#ovstats').innerHTML =
    statTile({ label: 'Tables', value: cov.n, note: 'Every table in the Core Workday Catalog, grouped into HR, Finance, PSA, Student, Platform and Shared.' }) +
    statTile({ label: 'Columns', value: k.cols, note: 'The fields a replacement system has to hold, with their types and descriptions.' }) +
    statTile({ label: 'Business processes', value: k.bps, note: `Researched HR, Finance and PSA processes; together they touch ${k.touched.toLocaleString()} tables.` }) +
    statTile({ label: 'Tables with a way in or out', value: Math.round(100 * mapped / cov.core), unit: '%',
      note: `${mapped.toLocaleString()} of ${cov.core.toLocaleString()} non-Student tables are named by one of ${k.ops.toLocaleString()} API operations or touched by a mapped process.` });
  $('#ovinsights').innerHTML =
    insight({ status: 'warning', title: `${cov.blind} tables outside Student have no API and no process`,
      found: `${cov.blind} of ${cov.core} HR, Finance, PSA, Platform and Shared tables (${Math.round(100 * cov.blind / cov.core)}%) are not named by any API operation and not touched by any mapped business process.`,
      why: 'For these tables we cannot say how data gets in, who changes it or how to move it out, so a replacement system would have to guess.',
      todo: 'Open the Map tab, colour it by Coverage gaps, and take the red blocks in HR, Finance and PSA as the next knowledge base work.',
      evidence: { href: '#map', label: 'Open the map' } }) +
    insight({ status: 'info', title: `${top.business_object || top.table_name} is the busiest junction`,
      found: `${top.table_name} has ${top.inbound} relationships pointing at it, more than any other table. The 25 busiest are listed below.`,
      why: 'Every module depends on these tables, so they have to be built first in a replacement and changed with the most care.',
      todo: 'Use the list below as the build order for the shared core, starting at the top.',
      evidence: { href: '#map/' + encodeURIComponent(top.table_name), label: 'Show it on the map' } });
  $('#ovcharts').innerHTML =
    barList({ title: 'Tables by area', takeaway: `${byArea[0].area} and ${byArea[1].area} hold ${Math.round(100 * (byArea[0].n + byArea[1].n) / cov.n)}% of the ${cov.n.toLocaleString()} tables.`,
      rows: byArea.map(r => ({ label: r.area, value: r.n })) }) +
    barList({ title: 'Columns by area', takeaway: `The biggest area by columns is ${[...byArea].sort((a, b) => b.c - a.c)[0].area}, so most fields to map live there.`,
      rows: byArea.map(r => ({ label: r.area, value: r.c })), color: 's2' });
}

function dataTable(rows, fmt = {}) {
  if (!rows.length) return '<p class="desc" style="padding:10px">No rows.</p>';
  const cols = Object.keys(rows[0]);
  return `<table class="data"><thead><tr>${cols.map(c=>`<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${
    rows.map(r => `<tr>${cols.map(c => `<td>${fmt[c] ? fmt[c](r[c], r) : esc(Array.isArray(r[c]) ? r[c].join(', ') : r[c])}</td>`).join('')}</tr>`).join('')
  }</tbody></table>`;
}

/* ---------- tables ---------- */
async function initTables() {
  const subs = await q(`select area, subarea from tbl group by all order by area, subarea`);
  const areas = [...new Set(subs.map(s=>s.area))];
  $('#tarea').innerHTML += areas.map(a => `<option value="${a}">${a}</option>` + subs.filter(s=>s.area===a).map(s=>`<option value="${a}|${esc(s.subarea)}">&nbsp;&nbsp;${esc(s.subarea)}</option>`).join('')).join('');
  let tm; $('#tq').addEventListener('input', () => { clearTimeout(tm); tm = setTimeout(loadTableList, 150); });
  $('#tarea').addEventListener('change', loadTableList);
  $('#tlist').addEventListener('click', e => { const r = e.target.closest('.row'); if (r) location.hash = 'tables/' + r.dataset.t; });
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
  $('#tlist').innerHTML = rows.map(r => `<div class="row ${r.table_name===sel?'sel':''}" data-t="${esc(r.table_name)}"><span><span class="area-dot" style="background:${AREA_COLOR[r.area]}"></span>${esc(r.business_object)}<br><small class="mono">${esc(r.table_name)}</small></span><small>${r.n_columns} cols</small></div>`).join('');
}

let tabState = 'columns';
async function openTable(t) {
  document.querySelectorAll('#tlist .row').forEach(r => r.classList.toggle('sel', r.dataset.t === t));
  const [m] = await q(`select * from tbl where table_name = ?`, [t]);
  if (!m) { $('#tdetail').innerHTML = `<p>Unknown table ${esc(t)}</p>`; return; }
  if (tabState === 'sample' && !window.SAMPLES?.tables?.[t]) tabState = 'columns';
  const procCount = (await q(`select count(distinct bp_id)::int n from proc_tbl where table_name = ?`, [t]))[0].n;
  const apiCount = window.HAS_API ? (await q(`select count(*) n from api where list_contains(tables, ?)`, [t]))[0].n : 0;
  $('#tdetail').innerHTML = `<h2>${esc(m.business_object)}</h2>
    <div class="meta"><span class="mono">${esc(t)}</span> · <span class="area-dot" style="background:${AREA_COLOR[m.area]}"></span>${esc(m.area)} / ${esc(m.subarea)} · ${m.n_columns} columns · referenced by ${m.inbound} tables · points to ${m.outbound}</div>
    <div>${m.domains.map(d=>`<a class="pill" href="#security/${encodeURIComponent(d)}">${esc(d)}</a>`).join('')}</div>
    <div class="tabs2" id="ttabs">
      <button data-k="columns">Columns</button><button data-k="graph">Relationship map</button>
      <button data-k="out">Points to</button><button data-k="in">Referenced by</button>
      <button data-k="proc">Processes (${procCount})</button>
      ${window.SAMPLES?.tables?.[t] ? `<button data-k="sample">Examples (${window.SAMPLES.tables[t].rows})</button>` : ''}
      ${window.HAS_API ? `<button data-k="api">APIs (${apiCount})</button>` : ''}
    </div><div id="tbody"></div>`;
  $('#ttabs').addEventListener('click', e => { if (e.target.dataset.k) { tabState = e.target.dataset.k; renderTab(t); } });
  renderTab(t);
}
async function renderTab(t) {
  document.querySelectorAll('#ttabs button').forEach(b => b.classList.toggle('on', b.dataset.k === tabState));
  const el = $('#tbody');
  if (tabState === 'columns') {
    const rows = await q(`select column_name, field, data_type, key, ref_tables, description from col where table_name = ? order by key='PK' desc, ordinal`, [t]);
    el.innerHTML = `<div class="tablewrap">${dataTable(rows, {
      column_name: v => `<span class="mono">${esc(v)}</span>`,
      key: v => v ? `<span class="pill k">${esc(v)}</span>` : '',
      ref_tables: v => (v||[]).map(tableLink).join('<br>'),
      description: v => `<span class="desc">${esc(v)}</span>`})}</div>`;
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
  } else if (tabState === 'api') {
    const rows = await q(`select name, segment, read_only, source, confidence from api where list_contains(tables, ?) order by read_only desc, name`, [t]);
    el.innerHTML = `<p class="desc">API operations whose name matches this business object (name matching, so treat as a guide).</p><div class="tablewrap">${dataTable(withProv(rows), {...RAW_SOURCE, name: v=>`<span class="mono">${esc(v)}</span>`})}</div>`;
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

/* ---------- security ---------- */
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

/* ---------- processes ---------- */
// MAP-004: where a row came from and how sure the map is (kb/kb-contract.md section 5).
const prov = (source, confidence) => source ? `<span class="prov c-${esc(confidence)}" data-source="${esc(source)}" title="source: ${esc(source)} · confidence: ${esc(confidence)}">${esc(source)} · ${esc(confidence)}</span>` : '';
const GRADE_TEXT = { A: 'every link documented', B: 'operation link documented, another link inferred', C: 'operation link inferred', D: 'no operation link' };
// rows with source + confidence -> one 'source' column holding the badge (render it with RAW_SOURCE)
const withProv = rows => rows.map(({ source, confidence, ...r }) => ({ ...r, source: prov(source, confidence) }));
const RAW_SOURCE = { source: v => v };
const gradeBadge = g => g ? `<span class="grade g-${esc(g)}" title="Evidence grade ${esc(g)}: ${esc(GRADE_TEXT[g] || '')}">${esc(g)}</span>` : '';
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
  const apis = await q(window.HAS_FIELDS
    ? `select pa.op_id, any_value(pa.source) source, any_value(pa.confidence) confidence, count(f.field_path)::int n_fields from proc_api pa left join fld f on f.op_id = pa.op_id where pa.bp_id = ? group by pa.op_id order by pa.op_id`
    : `select op_id, source, confidence, 0 n_fields from proc_api where bp_id = ? order by op_id`, [bp]);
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
    <h3>API operations (${apis.length})</h3><div>${apis.map(a => a.n_fields
      ? `<button class="pill k mono opf" data-op="${esc(a.op_id)}" title="Show its request and response fields">${esc(a.op_id)} · ${a.n_fields} fields${prov(a.source, a.confidence)}</button>`
      : `<span class="pill k mono">${esc(a.op_id)}${prov(a.source, a.confidence)}</span>`).join('') || '<span class="desc">Not mapped</span>'}</div>
    <div id="opfields"></div>`;
  $('#pdetail').querySelectorAll('.opf').forEach(b => b.addEventListener('click', () => showOpFields(b.dataset.op)));
}
// MAP-019: the fields an operation sends and returns, from Workday's published schema (not a tenant's configuration).
async function showOpFields(op) {
  const rows = await q(`select direction, field_path, kind, xsd_type, required, version from fld where op_id = ? and kind in ('value', 'reference') and depth <= 5 order by direction desc, field_path limit 400`, [op]);
  const [{n}] = await q(`select count(*)::int n from fld where op_id = ?`, [op]);
  $('#opfields').innerHTML = `<h3 class="mono">${esc(op)}</h3><p class="desc">${n} fields in Workday's published ${esc(rows[0]?.version || '')} schema; values and references up to five levels deep shown, responses first. They describe the published interface, not what a given tenant has configured. Query <span class="mono">fld</span> in the SQL tab for all of them.</p><div class="tablewrap">${dataTable(rows, {field_path: v => `<span class="mono">${esc(v)}</span>`, required: v => v ? 'yes' : ''})}</div>`;
}

/* ---------- health checks ---------- */
// The public catalogue of check definitions (data/health_checks.parquet). Definitions only: no tenant result is ever
// loaded or shown here (SEC-003). The "why" columns (why_it_matters, business_risk, affected, next_step, source,
// impact_area) are used when the published file has them; without them the view falls back to risk and fix_hint.
const PILLAR_LABEL = {config:'Configuration', data:'Data', integration:'Integration'};
const PILLAR_BLURB = {config:'Who can do what: security, approvals, set-up', data:'The records: workers, pay, ledgers, suppliers', integration:'Feeds in and out of Workday'};
const SEV_LABEL = {5:'Critical', 4:'High', 3:'Medium', 2:'Low', 1:'Minor'};
const sevPill = n => `<span class="sev s${n}" title="Severity ${n} of 5: ${SEV_LABEL[n] || ''}">${n}</span>`;
const human = s => String(s ?? '').replace(/_/g, ' ');
let HC_COLS = new Set();
const hcHas = c => HC_COLS.has(c);

async function initHealth() {
  HC_COLS = new Set((await q(`describe hc`)).map(r => r.column_name));
  const opts = async col => (await q(`select ${col} v, count(*)::int n from hc group by 1 order by 1`))
    .map(r => `<option value="${esc(r.v)}">${esc(PILLAR_LABEL[r.v] || human(r.v))} (${r.n})</option>`).join('');
  $('#hpillar').innerHTML += await opts('pillar');
  $('#hdomain').innerHTML += await opts('domain');
  $('#hsev').innerHTML += (await q(`select severity v, count(*)::int n from hc group by 1 order by 1 desc`))
    .map(r => `<option value="${r.v}">Severity ${r.v} · ${SEV_LABEL[r.v] || ''} (${r.n})</option>`).join('');
  if (hcHas('impact_area')) { $('#himpact').innerHTML += await opts('impact_area'); $('#himpact').hidden = false; }
  let tm; $('#hq').addEventListener('input', () => { clearTimeout(tm); tm = setTimeout(loadChecks, 150); });
  for (const s of ['#hpillar', '#hdomain', '#hsev', '#himpact']) $(s).addEventListener('change', loadChecks);
  $('#hctable').addEventListener('click', e => { const r = e.target.closest('tr[data-id]'); if (r) location.hash = 'health/' + encodeURIComponent(r.dataset.id); });
  // a tile row filters the list: click again to clear
  $('#hctiles').addEventListener('click', e => {
    const b = e.target.closest('button[data-f]'); if (!b) return;
    const sel = $('#' + b.dataset.f); sel.value = sel.value === b.dataset.v ? '' : b.dataset.v;
    loadChecks();
  });
  $('#hclear').addEventListener('click', () => { $('#hq').value = ''; for (const s of ['#hpillar', '#hdomain', '#hsev', '#himpact']) $(s).value = ''; loadChecks(); });
  await renderHealthTiles();
  await loadChecks();
}

// Summary tiles: how the catalogue splits by pillar, severity and impact area (or domain when impact_area is not published).
async function renderHealthTiles() {
  const [{n: total, s5, n_tables: tables}] = await q(`select count(*)::int n, count(*) filter (where severity = 5)::int s5, (select count(distinct t)::int from (select unnest(tables) t from hc)) n_tables from hc`);
  const group = col => q(`select ${col}::varchar v, count(*)::int n, count(*) filter (where severity >= 4)::int hi from hc group by 1`);
  const bars = (rows, f, label, sub) => {
    const max = Math.max(...rows.map(r => r.n), 1);
    return rows.map(r => `<button type="button" class="hbar" data-f="${f}" data-v="${esc(r.v)}" aria-pressed="false" title="Show these ${r.n} checks">
      <span class="hbar-l">${label(r)}${sub ? `<small>${esc(sub(r))}</small>` : ''}</span>
      <span class="hbar-t"><i style="width:${(r.n / max * 100).toFixed(1)}%"></i></span><span class="hbar-n">${r.n}</span></button>`).join('');
  };
  const pillars = (await group('pillar')).sort((a, b) => Object.keys(PILLAR_LABEL).indexOf(a.v) - Object.keys(PILLAR_LABEL).indexOf(b.v));
  const sevs = (await group('severity')).sort((a, b) => b.v - a.v);
  const thirdCol = hcHas('impact_area') ? 'impact_area' : 'domain';
  const third = (await group(thirdCol)).sort((a, b) => b.n - a.n || (a.v < b.v ? -1 : 1));
  $('#hctiles').innerHTML = `
    <div class="card tile"><div class="eyebrow">Catalogue</div><div class="big">${total}</div><div class="desc">checks, each with a threshold for green, amber and red</div>
      <ul class="tile-facts"><li><b>${s5}</b> severity 5: any one red caps the score</li><li><b>${tables}</b> tables read</li><li><b>${third.length}</b> ${thirdCol === 'impact_area' ? 'impact areas' : 'domains'}</li></ul></div>
    <div class="card tile"><div class="eyebrow">By pillar</div>${bars(pillars, 'hpillar', r => esc(PILLAR_LABEL[r.v] || r.v), r => PILLAR_BLURB[r.v] || '')}</div>
    <div class="card tile"><div class="eyebrow">By severity</div>${bars(sevs, 'hsev', r => `${sevPill(Number(r.v))} ${esc(SEV_LABEL[r.v] || '')}`)}</div>
    <div class="card tile"><div class="eyebrow">${thirdCol === 'impact_area' ? 'By impact area' : 'By domain'}</div>${bars(third, thirdCol === 'impact_area' ? 'himpact' : 'hdomain', r => esc(human(r.v)), r => r.hi ? `${r.hi} high or critical` : '')}</div>`;
}

async function loadChecks() {
  const t = `%${$('#hq').value.trim().toLowerCase()}%`, p = $('#hpillar').value, d = $('#hdomain').value, s = $('#hsev').value, ia = hcHas('impact_area') ? $('#himpact').value : '';
  const textCols = ['id', 'title', 'risk', 'metric', 'why_it_matters', 'business_risk', 'affected', 'next_step', 'impact_area'].filter(hcHas);
  const rows = await q(`select id, title, pillar, domain, severity${hcHas('impact_area') ? ', impact_area' : ''} from hc
     where (${textCols.map(c => `lower(${c}) like ?`).join(' or ')} or lower(array_to_string(tables, ' ')) like ?)
       and (? = '' or pillar = ?) and (? = '' or domain = ?) and (? = '' or severity::varchar = ?)${hcHas('impact_area') ? ` and (? = '' or impact_area = ?)` : ''}
     order by severity desc, id`, [...textCols.map(() => t), t, p, p, d, d, s, s, ...(hcHas('impact_area') ? [ia, ia] : [])]);
  $('#hcount').textContent = `${rows.length} checks`;
  const active = !!(p || d || s || ia || $('#hq').value.trim());
  $('#hclear').hidden = !active;
  document.querySelectorAll('#hctiles button[data-f]').forEach(b => { const on = $('#' + b.dataset.f).value === b.dataset.v; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); });
  const sel = decodeURIComponent(location.hash).split('/')[1];
  $('#hctable').innerHTML = rows.length ? `<table class="data"><thead><tr><th>Check</th><th>Pillar</th><th>Sev</th></tr></thead><tbody>${rows.map(r =>
    `<tr data-id="${esc(r.id)}" class="${r.id === sel ? 'sel' : ''}"><td>${esc(r.title)}<br><small class="mono desc">${esc(r.id)} · ${esc(human(r.impact_area || r.domain))}</small></td><td>${esc(PILLAR_LABEL[r.pillar] || r.pillar)}</td><td>${sevPill(r.severity)}</td></tr>`).join('')}</tbody></table>`
    : '<p class="desc" style="padding:10px">No checks match.</p>';
}

async function openCheck(id) {
  document.querySelectorAll('#hctable tr[data-id]').forEach(r => r.classList.toggle('sel', r.dataset.id === id));
  const [c] = await q(`select * from hc where id = ?`, [id]);
  if (!c) { $('#hdetail').innerHTML = `<p>Unknown check ${esc(id)}</p>`; return; }
  const known = new Set((await q(`select t as table_name from (select unnest(tables) t from hc where id = ?) where t in (select table_name from tbl)`, [id])).map(r => r.table_name));
  const tables = c.tables.map(t => known.has(t) ? `<a class="pill" href="#tables/${encodeURIComponent(t)}">${esc(t)}</a>` : `<span class="pill k mono" title="Not in the catalog export">${esc(t)}</span>`).join('') || '<span class="desc">None listed</span>';
  const pills = (xs, k = '') => xs.map(x => `<span class="pill ${k}">${esc(x)}</span>`).join('') || '<span class="desc">None listed</span>';
  const why = c.why_it_matters || c.risk;
  const block = (label, text, cls = '') => text ? `<div class="hblock ${cls}"><div class="eyebrow">${label}</div><p>${esc(text)}</p></div>` : '';
  const who = c.affected ? esc(c.affected) : '';
  $('#hdetail').innerHTML = `<h2>${esc(c.title)}</h2>
    <div class="meta"><span class="mono">${esc(c.id)}</span> · ${esc(PILLAR_LABEL[c.pillar] || c.pillar)} · ${esc(human(c.domain))} · severity ${sevPill(c.severity)} ${esc(SEV_LABEL[c.severity] || '')}${c.impact_area ? ` · <span class="pill">${esc(c.impact_area)}</span>` : ''}</div>
    ${why ? `<div class="hwhy"><div class="eyebrow">Why it matters</div><p>${esc(why)}</p></div>` : ''}
    <div class="hblocks">
      ${block('Business risk', c.business_risk || (c.why_it_matters ? c.risk : ''))}
      ${who ? `<div class="hblock"><div class="eyebrow">Who is affected</div><p>${who}</p></div>` : ''}
      ${block('Next step', c.next_step || c.fix_hint, 'next')}
      ${c.next_step ? block('How to fix', c.fix_hint) : ''}
      ${block('Source', c.source, 'wide')}
    </div>
    <h3 class="hsub">What the check measures</h3>
    <p>${esc(c.metric)}</p>
    <div class="hthr">
      <div class="g"><span class="band g">Green</span><span>${esc(c.threshold_green)}</span></div>
      <div class="a"><span class="band a">Amber</span><span>${esc(c.threshold_amber)}</span></div>
      <div class="r"><span class="band r">Red</span><span>${esc(c.threshold_red)}</span></div>
    </div>
    <div class="kv">
      ${c.why_it_matters && c.business_risk && c.risk ? `<div>Risk, in audit terms</div><div>${esc(c.risk)}</div>` : ''}
      <div>Query</div><div><span class="pill k">${esc(c.query_type)}</span> <span class="mono">${esc(c.query_source)}</span></div>
      <div>Tables</div><div>${tables}</div>
      <div>Frameworks</div><div>${pills(c.frameworks)}</div>
      <div>Who asks</div><div>${pills(c.personas, 'k')}</div>
      ${c.existing_ref ? `<div>Related</div><div class="desc">${esc(c.existing_ref)}</div>` : ''}
    </div>`;
}

/* ---------- blueprint ---------- */
async function renderBlueprint() {
  let bp;
  try { bp = await (await fetch('data/blueprint.json')).json(); } catch { bp = null; }
  if (!bp) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  $('#bp').innerHTML = bp.html;
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

/* ---------- sql ---------- */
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
const SQL_VIEWS = () => ['tbl','col','rel','dom','api','proc','proc_tbl','proc_api','proc_step','sgroup','hc','chain', ...(window.HAS_COV ? ['cov','cov_area','chk'] : []), ...(window.HAS_SETUP ? ['setup'] : []), ...(window.HAS_FIELDS ? ['fld'] : []), ...(window.HAS_MIG ? ['mig'] : [])];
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
    const c = checkTables(await conn.getTableNames(g.sql), SQL_VIEWS());
    if (!c.ok) return c;
    const st = await conn.prepare(g.sql); // one statement that parses and binds; nothing runs here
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

init().catch(e => { status('Failed to load: ' + e.message); console.error(e); });

/* ---------- coverage (MAP-003) ---------- */
const REPO_FILE = p => `https://github.com/ppearson83-hash/workday-data-map/blob/main/${p}`;
const COV_KIND = {stub: 'is_stub', api: 'has_api', kb: 'in_own_kb', anykb: 'in_kb is not null', nokb: 'in_kb is null'};
let covSeq = 0;
async function initCoverage() {
  if (!window.HAS_COV) { $('#covareas').innerHTML = '<p class="desc">Coverage data is not in this build.</p>'; return; }
  const areas = await q(`select * from cov_area order by case area when 'HR' then 1 when 'Finance' then 2 else 3 end`);
  const all = await q(`select distinct area from cov order by 1`);
  $('#covarea').innerHTML += all.map(a => `<option value="${esc(a.area)}">${esc(a.area)}</option>`).join('');
  const stat = (a, kind, n, label) => `<div class="stat"><span>${label}</span><button class="n" data-a="${esc(a)}" data-k="${kind}" title="List these tables">${n.toLocaleString()}</button></div>`;
  $('#covareas').innerHTML = areas.map(a => `<div class="card" style="border-top:3px solid ${AREA_COLOR[a.area] || 'var(--muted)'}">
    <h3>${esc(a.area)}</h3>
    ${stat(a.area, '', a.tables, 'Tables in the catalog')}
    ${stat(a.area, 'stub', a.stub_tables, 'Stub tables (3 columns or fewer)')}
    ${stat(a.area, 'api', a.api_tables, 'With a mapped API operation')}
    ${stat(a.area, 'kb', a.kb_tables, `In the ${esc(a.area)} knowledge base`)}
    <div class="stat"><span>KB conformance</span><span>${a.kb_loaded ? `${a.kb_errors} errors, ${a.kb_warnings} warnings` : 'KB: not loaded'}</span></div>
    ${a.live_read_rows ? `<div class="stat"><span>Business process rows read from a demo system (kept separate)</span><span>${a.live_read_rows}</span></div>` : ''}
    <p class="live desc"><strong>Read from a live system:</strong> ${esc(a.live_read)} <a href="${REPO_FILE(a.evidence_file)}" target="_blank" rel="noopener">Source: ${esc(a.evidence_file)}</a></p>
  </div>`).join('');
  $('#covareas').addEventListener('click', e => {
    const b = e.target.closest('button.n'); if (!b) return;
    $('#covq').value = ''; $('#covarea').value = b.dataset.a; $('#covkind').value = b.dataset.k; loadCoverage();
    $('#covlist').scrollIntoView({behavior: 'smooth', block: 'start'});
  });
  try { await renderSetupLayer(); } catch (e) { console.error(e); $('#covsetup').innerHTML = ''; }
  try { await renderMigration(); } catch (e) { console.error(e); $('#covmig').innerHTML = ''; }
  let tm; $('#covq').addEventListener('input', () => { clearTimeout(tm); tm = setTimeout(loadCoverage, 150); });
  for (const s of ['#covarea', '#covkind']) $(s).addEventListener('change', loadCoverage);
  await loadCoverage();
}
// ASM-006: how many assessment checks the map supports before and after the setup layer is read.
async function renderSetupLayer() {
  if (!window.HAS_SETUP) { $('#covsetup').innerHTML = ''; return; }
  const [n] = await q(`select count(*)::int checks,
      count(*) filter (where map_support = 'supported')::int n_before,
      count(*) filter (where map_support_with_setup = 'supported')::int n_after,
      count(*) filter (where map_support_with_setup = 'supported' and map_support <> 'supported' and setup_basis = 'evidenced')::int gained_evidenced,
      count(*) filter (where map_support_with_setup = 'partial')::int n_partial,
      count(*) filter (where map_support_with_setup = 'not_in_map')::int n_not_in_map from chk`);
  const ev = await q(`select evidence, count(*)::int n from setup group by 1 order by case evidence when 'evidenced' then 1 when 'documented' then 2 else 3 end`);
  const gaps = await q(`select setup_id, name, len(used_by)::int checks from setup where evidence = 'none' order by checks desc, setup_id`);
  const objs = await q(`select setup_id, name, area, evidence, read_path, coalesce(limits, '') limits, array_to_string(used_by, ', ') used_by, source from setup
    order by case evidence when 'evidenced' then 1 when 'documented' then 2 else 3 end, area, setup_id`);
  const pct = x => Math.round(100 * x / n.checks);
  $('#covsetup').innerHTML =
    insight({ status: n.n_after > n.n_before ? 'good' : 'info',
      title: `Assessment checks supported: ${n.n_before} → ${n.n_after} of ${n.checks} with the setup layer`,
      found: `The catalog alone supports ${n.n_before} checks (${pct(n.n_before)}%). Reading the setup layer (grade ranges, business process definitions and steps, business process and domain security policies and ${objs.length - 4} more objects) takes that to ${n.n_after} (${pct(n.n_after)}%). ${n.n_partial} stay partial and ${n.n_not_in_map} are not in the map. Only ${n.gained_evidenced} of the gained checks rest entirely on read paths already tried in a live system; the others rely on Workday documentation until someone reads them.`,
      why: 'Most consultant findings on reward, security and process design are about configuration, not worker records. Without the setup layer the assessment cannot see grade ranges, who may approve what or how a process routes, so those checks would be guesses.',
      todo: gaps.length ? `Build read paths for the ${gaps.length} objects with none yet, starting with ${gaps.slice(0, 3).map(g => g.name.toLowerCase()).join(', ')}. Then prove the documented paths in a live system, the way the Finance security policy reads were.` : 'Prove the documented read paths in a live system.',
      evidence: { href: REPO_FILE('kb/reports/assessment.md'), label: 'Setup layer report' } }) +
    `<div class="covgrid">` + barList({ title: 'Assessment checks supported by the map', takeaway: `The setup layer adds ${n.n_after - n.n_before} supported checks.`,
      rows: [{ label: 'Catalog only', value: n.n_before }, { label: 'With the setup layer', value: n.n_after }] }) +
    barList({ title: 'Setup objects by read path evidence', takeaway: `${ev.find(e => e.evidence === 'evidenced')?.n || 0} read paths are evidenced in a live system; the rest come from Workday documentation or have none yet.`,
      rows: ev.map(e => ({ label: e.evidence, value: e.n })), color: 's2' }) + `</div>` +
    `<details class="card"><summary>The ${objs.length} setup objects, their read paths and limits</summary><div class="tablewrap">${dataTable(objs)}</div></details>`;
}
// MAP-009: what would feed each target column of the new HR, Finance and PSA schemas in a migration from Workday.
const MIG_FEED = {web_service: 'Web service field', data_lake: 'Data Lake column', raas_report: 'Custom report (RaaS)', none: 'Nothing found'};
async function renderMigration() {
  if (!window.HAS_MIG) { $('#covmig').innerHTML = ''; return; }
  const feeds = await q(`select feed_type, count(*)::int n from mig where not generated group by 1 order by case feed_type when 'web_service' then 1 when 'data_lake' then 2 when 'raas_report' then 3 else 4 end`);
  const areas = await q(`select area, count(*)::int cols, count(*) filter (where feed_type <> 'none')::int fed,
      count(*) filter (where match_basis = 'api_field')::int api_field, count(*) filter (where match_basis = 'catalog_column')::int catalog_column,
      count(*) filter (where feed_type = 'none')::int unmatched from mig where not generated group by 1 order by 1`);
  const tables = await q(`select area, target_table, count(*)::int columns, count(*) filter (where feed_type <> 'none')::int fed,
      round(100.0 * count(*) filter (where feed_type <> 'none') / count(*))::int pct_covered,
      count(*) filter (where feed_type = 'none')::int worklist from mig where not generated group by 1, 2 order by pct_covered, worklist desc, area, target_table`);
  const work = await q(`select area, target_table, target_column, coalesce(workday_object, '') workday_object, coalesce(note, '') note from mig
      where feed_type = 'none' and not generated order by area, target_table, target_column`);
  const total = feeds.reduce((s, f) => s + f.n, 0), none = feeds.find(f => f.feed_type === 'none')?.n || 0;
  const worst = tables.filter(t => t.columns >= 3).slice(0, 3).map(t => `${t.area} ${t.target_table}`).join(', ');
  $('#covmig').innerHTML =
    insight({ status: none > total / 2 ? 'warning' : 'info',
      title: `Migration feeds: ${total - none} of ${total} target columns have a Workday source`,
      found: `Of the ${total} columns the new HR, Finance and PSA schemas need (ids and timestamps the new system makes are left out), ${feeds.map(f => `${f.n} come from a ${MIG_FEED[f.feed_type].toLowerCase()}`).join(', ').replace(/come from a nothing found/, 'have nothing found')}. HR is mapped table by table, not column by column. Every match is a guess from names and the knowledge base hand maps, so its confidence is medium or low.`,
      why: 'A migration that cannot say where each column comes from fails late, at load time. Knowing the gaps now shows which columns need a custom report, a default value or a person to fill them in.',
      todo: `Work the ${work.length} columns with no source, starting with the worst covered tables (${worst}). For each, find an operation field or catalog column, or record that the new system will default it.`,
      evidence: { href: REPO_FILE('pipeline/migration_coverage.py'), label: 'How the feeds are matched' } }) +
    `<div class="covgrid">` + barList({ title: 'Target columns by feed type', takeaway: `${Math.round(100 * (total - none) / total)}% of target columns have a Workday source.`,
      rows: feeds.map(f => ({ label: MIG_FEED[f.feed_type], value: f.n })), sort: false }) +
    barList({ title: 'Columns matched per area', takeaway: 'Matched to an operation field, to a catalog column, or to nothing.', color: 's2',
      rows: areas.flatMap(a => [{ label: `${a.area}: operation field`, value: a.api_field }, { label: `${a.area}: catalog column`, value: a.catalog_column }, { label: `${a.area}: nothing`, value: a.unmatched }]), sort: false }) + `</div>` +
    `<details class="card" open><summary>Percent covered per target table, worst first (${tables.length})</summary><div class="tablewrap">${dataTable(tables)}</div></details>` +
    `<details class="card"><summary>Worklist: the ${work.length} columns with no source</summary><div class="tablewrap">${dataTable(work)}</div></details>`;
}
async function loadCoverage() {
  if (!window.HAS_COV) return;
  const seq = ++covSeq;
  const where = [], params = [];
  const area = $('#covarea').value, kind = $('#covkind').value, text = $('#covq').value.trim().toLowerCase();
  if (area) { where.push('area = ?'); params.push(area); }
  if (COV_KIND[kind]) where.push(COV_KIND[kind]);
  if (text) { where.push('contains(lower(table_name), ?)'); params.push(text); }
  const w = where.length ? `where ${where.join(' and ')}` : '';
  const sub = await q(`select subarea, count(*)::int n_tables, sum(is_stub::int)::int stubs, sum(has_api::int)::int with_api, count(in_kb)::int in_kb from cov ${w} group by 1 order by 2 desc`, params.length ? params : undefined);
  const rows = await q(`select table_name, area, subarea, n_columns, is_stub stub, has_api, coalesce(in_kb, '') in_kb, coalesce(kb_confidence, '') kb_confidence from cov ${w} order by area, table_name limit 2000`, params.length ? params : undefined);
  const inCatalog = !rows.length && text ? (await q(`select count(*)::int n from cov where contains(lower(table_name), ?)`, [text]))[0].n : 0;
  if (seq !== covSeq) return;  // a newer filter change has already started
  $('#covcount').textContent = `${rows.length.toLocaleString()} tables`;
  $('#covsub').innerHTML = sub.length > 1 ? `<details class="card"><summary>By sub-area (${sub.length})</summary>${dataTable(sub)}</details>` : '';
  $('#covlist').innerHTML = rows.length ? dataTable(rows, {table_name: tableLink, stub: v => v ? 'stub' : '', has_api: v => v ? 'yes' : ''})
    : `<p class="desc" style="padding:10px">No tables match${text ? ` "${esc(text)}"` : ''}. ${text && !inCatalog ? 'This name is not in the catalog.' : 'No tables match these filters.'}</p>`;
}
