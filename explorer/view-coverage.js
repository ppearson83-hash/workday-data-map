// MAP-013: Coverage tab (MAP-003, ASM-006). #coverage/<area>:<kind> filters the list.
import { insight, barList } from '../design/dist/charts.mjs';
import { $, esc, q, dataTable, tableLink, AREA_COLOR, AREA_BLURB, prov, withProv, RAW_SOURCE, gradeBadge, registerView, getConn } from './core.js';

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
  try { await initUnmapped(); } catch (e) { console.error(e); $('#opwork').innerHTML = ''; }
  let tm; $('#covq').addEventListener('input', () => { clearTimeout(tm); tm = setTimeout(loadCoverage, 150); });
  for (const s of ['#covarea', '#covkind']) $(s).addEventListener('change', loadCoverage);
  await loadCoverage();
}
// ASM-006: how many assessment checks the map supports before and after the setup layer is read.
/* MAP-005: operations with no table link, by segment */
const UNMAPPED_REASON = {no_table_name: 'No table name in the operation name', weak_name_match: 'Weak name match to confirm'};
let opworkSeq = 0;
async function initUnmapped() {
  if (!window.HAS_UNMAPPED) { $('#opwork').innerHTML = '<p class="desc">The unmapped operations worklist is not in this build.</p>'; return; }
  const [{n}] = await q(`select count(*)::int n from op_unmapped`);
  const segs = await q(`select segment, any_value(area) area, count(*)::int operations, sum((reason = 'weak_name_match')::int)::int weak_candidates
    from op_unmapped group by 1 order by operations desc, segment`);
  $('#opworkcount').textContent = `${n.toLocaleString()} operations in ${segs.length} segments`;
  $('#opwork').innerHTML = `<table class="data" id="opworksegs"><thead><tr><th>Segment</th><th>Area</th><th>Operations</th><th>Weak candidates</th></tr></thead><tbody>${segs.map(s =>
    `<tr data-seg="${esc(s.segment)}"><td><button class="linkish" data-seg="${esc(s.segment)}">${esc(s.segment)}</button></td><td>${esc(s.area)}</td><td>${s.operations}</td><td>${s.weak_candidates}</td></tr>`).join('')}</tbody>
    <tfoot><tr><td>Total</td><td></td><td>${segs.reduce((a, s) => a + s.operations, 0)}</td><td>${segs.reduce((a, s) => a + s.weak_candidates, 0)}</td></tr></tfoot></table><div id="opworkops"></div>`;
  $('#opwork').addEventListener('click', async e => {
    const b = e.target.closest('button[data-seg]'); if (!b) return;
    const seq = ++opworkSeq;
    const rows = await q(`select name operation, reason, coalesce(candidate_table, '') candidate_table, coalesce(candidate_score::varchar, '') score
      from op_unmapped where segment = ? order by reason, name`, [b.dataset.seg]);
    if (seq !== opworkSeq) return;  // a later click has already started
    $('#opworkops').innerHTML = `<h3>${esc(b.dataset.seg)}: ${rows.length} operations</h3>` +
      dataTable(rows, {reason: v => esc(UNMAPPED_REASON[v] || v), candidate_table: v => v ? tableLink(v) : ''});
  });
}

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

registerView({ id: 'coverage', init: initCoverage, route: arg => {
  if (!arg) return;
  const [a, k] = arg.split(':'); $('#covq').value = ''; $('#covarea').value = a || ''; $('#covkind').value = k || ''; loadCoverage();
} });
