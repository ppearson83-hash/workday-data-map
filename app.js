import * as duckdb from 'https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@1.29.0/+esm';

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
  const bundle = await duckdb.selectBundle(duckdb.getJsDelivrBundles());
  const workerUrl = URL.createObjectURL(new Blob([`importScripts("${bundle.mainWorker}");`], {type:'text/javascript'}));
  const db = new duckdb.AsyncDuckDB(new duckdb.ConsoleLogger(duckdb.LogLevel.WARNING), new Worker(workerUrl));
  await db.instantiate(bundle.mainModule, bundle.pthreadWorker);
  URL.revokeObjectURL(workerUrl);
  conn = await db.connect();
  const files = {tbl:'tables', col:'columns', rel:'relationships', dom:'domains', api:'apis'};
  let mode = 'Parquet';
  try {
    for (const f of Object.values(files)) await db.registerFileURL(`${f}.parquet`, new URL(`data/${f}.parquet`, location.href).href, duckdb.DuckDBDataProtocol.HTTP, false);
    for (const [t, f] of Object.entries(files)) await conn.query(`create table ${t} as select * from read_parquet('${f}.parquet')`);
  } catch (e) {
    // Parquet support is a DuckDB extension fetched from extensions.duckdb.org; if that host is blocked, fall back to Arrow IPC.
    console.warn('Parquet load failed, using Arrow fallback:', e.message);
    mode = 'Arrow';
    for (const t of Object.keys(files)) await conn.query(`drop table if exists ${t}`).catch(() => {});
    for (const [t, f] of Object.entries(files)) {
      const buf = new Uint8Array(await (await fetch(`data/${f}.arrow`)).arrayBuffer());
      await conn.insertArrowFromIPCStream(buf, {name: t});
    }
  }
  window.HAS_API = true;
  const [{n}] = await q(`select count(*) n from col`);
  status(`${n.toLocaleString()} columns loaded in ${Math.round(performance.now()-t0)} ms · DuckDB in your browser (${mode})`);
  await Promise.all([renderOverview(), initTables(), initSecurity(), initSql(), renderBlueprint()]);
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
  if (view === 'tables' && arg) openTable(arg);
  if (view === 'security' && arg) openDomain(arg);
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
  $('#hubs').innerHTML = dataTable(hubs, {table_name: tableLink});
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
  const apiCount = window.HAS_API ? (await q(`select count(*) n from api where list_contains(tables, ?)`, [t]))[0].n : 0;
  $('#tdetail').innerHTML = `<h2>${esc(m.business_object)}</h2>
    <div class="meta"><span class="mono">${esc(t)}</span> · <span class="area-dot" style="background:${AREA_COLOR[m.area]}"></span>${esc(m.area)} / ${esc(m.subarea)} · ${m.n_columns} columns · referenced by ${m.inbound} tables · points to ${m.outbound}</div>
    <div>${m.domains.map(d=>`<a class="pill" href="#security/${encodeURIComponent(d)}">${esc(d)}</a>`).join('')}</div>
    <div class="tabs2" id="ttabs">
      <button data-k="columns">Columns</button><button data-k="graph">Relationship map</button>
      <button data-k="out">Points to</button><button data-k="in">Referenced by</button>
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
  } else if (tabState === 'api') {
    const rows = await q(`select name, segment, read_only from api where list_contains(tables, ?) order by read_only desc, name`, [t]);
    el.innerHTML = `<p class="desc">API operations whose name matches this business object (name matching, so treat as a guide).</p><div class="tablewrap">${dataTable(rows, {name: v=>`<span class="mono">${esc(v)}</span>`})}</div>`;
  } else {
    el.innerHTML = `<div class="graphwrap">${await egoGraph(t)}</div><p class="desc">Left: tables that point to this one. Right: tables this one points to. Top 24 each side by connectivity. Click a node to move.</p>`;
  }
}
async function egoGraph(t) {
  const out = await q(`select r.to_table n, any_value(r.to_area) a, max(coalesce(tb.inbound,0)) w from rel r left join tbl tb on tb.table_name=r.to_table where r.from_table=? and r.to_table<>? group by 1 order by w desc limit 24`, [t,t]);
  const inn = await q(`select r.from_table n, any_value(r.from_area) a, max(coalesce(tb.inbound,0)) w from rel r left join tbl tb on tb.table_name=r.from_table where r.to_table=? and r.from_table<>? group by 1 order by w desc limit 24`, [t,t]);
  const [me] = await q(`select area from tbl where table_name=?`, [t]);
  const W = 900, rowH = 22, H = Math.max(160, Math.max(out.length, inn.length) * rowH + 40), cx = W/2, cy = H/2;
  const node = (x, y, n, a, anchor) => `<g style="cursor:pointer" onclick="location.hash='tables/${encodeURIComponent(n)}'"><circle cx="${x}" cy="${y}" r="5" fill="${AREA_COLOR[a]||'var(--muted)'}"/><text x="${x + (anchor==='end'?-9:9)}" y="${y+4}" text-anchor="${anchor}">${esc(n)}</text></g>`;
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
  $('#dlist').addEventListener('click', e => { const r = e.target.closest('.row'); if (r) location.hash = 'security/' + encodeURIComponent(r.dataset.d); });
  await loadDomList();
}
async function loadDomList() {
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

/* ---------- blueprint ---------- */
async function renderBlueprint() {
  let bp;
  try { bp = await (await fetch('data/blueprint.json')).json(); } catch { bp = null; }
  if (!bp) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  $('#bp').innerHTML = bp.html;
  $('#bp').querySelectorAll('[data-table]').forEach(el => el.outerHTML = tableLink(el.dataset.table));
}

/* ---------- sql ---------- */
const EXAMPLES = {
  'Core HR backbone: what points at worker': `select from_table, from_area, string_agg(from_column, ', ') via\nfrom rel where to_table = 'worker' group by all order by from_area, from_table;`,
  'Cross-area links (HR ↔ Finance ↔ PSA)': `select from_area, to_area, count(*) links\nfrom rel where from_area in ('HR','Finance','PSA') and to_area in ('HR','Finance','PSA') and from_area <> to_area\ngroup by all order by links desc;`,
  'Tables with the most security domains': `select table_name, area, n_domains from tbl order by n_domains desc limit 30;`,
  'Find fields by keyword (e.g. salary)': `select table_name, column_name, field, data_type, description\nfrom col where lower(field) like '%salary%' limit 100;`,
  'Data types used in PSA': `select c.data_type, count(*) n from col c join tbl t using(table_name)\nwhere t.area = 'PSA' group by 1 order by n desc;`,
};
async function initSql() {
  $('#sqlex').innerHTML += Object.keys(EXAMPLES).map(k => `<option>${esc(k)}</option>`).join('');
  $('#sqlex').addEventListener('change', e => { if (EXAMPLES[e.target.value]) { $('#sqlq').value = EXAMPLES[e.target.value]; runSql(); } });
  $('#sqlrun').addEventListener('click', runSql);
  $('#sqlq').addEventListener('keydown', e => { if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') runSql(); });
}
async function runSql() {
  const t0 = performance.now();
  try {
    const rows = await q($('#sqlq').value);
    $('#sqlstat').textContent = `${rows.length} rows · ${Math.round(performance.now()-t0)} ms`;
    $('#sqlout').innerHTML = dataTable(rows.slice(0, 2000));
  } catch (e) { $('#sqlstat').textContent = ''; $('#sqlout').innerHTML = `<pre class="mono" style="padding:10px;color:#c33">${esc(e.message)}</pre>`; }
}

init().catch(e => { status('Failed to load: ' + e.message); console.error(e); });
