// MAP-013: Overview tab.
import { insight, barList, statTile } from '../design/dist/charts.mjs';
import { $, esc, q, dataTable, tableLink, AREA_COLOR, AREA_BLURB, prov, withProv, RAW_SOURCE, gradeBadge, registerView, getConn } from './core.js';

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
    $('#tarea').value = li.dataset.a + '|' + li.dataset.s; location.hash = 'tables'; $('#tarea').dispatchEvent(new Event('change'));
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

registerView({ id: 'overview', init: renderOverview });
