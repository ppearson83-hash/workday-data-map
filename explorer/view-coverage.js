// MAP-013: Coverage tab (MAP-003, ASM-006). Module level by default: one row per module with its coverage score.
// Picking a module drills down to its tables. #coverage/<area> opens a module, #coverage/<area>:<kind> also filters it.
import { insight, barList, meter, badge, statTile } from '../design/dist/charts.mjs';
import { $, esc, q, dataTable, tableLink, AREA_COLOR, AREA_BLURB, prov, withProv, RAW_SOURCE, gradeBadge, registerView, getConn } from './core.js';

const REPO_FILE = p => `https://github.com/ppearson83-hash/workday-data-map/blob/main/${p}`;
const COV_KIND = {stub: 'is_stub', api: 'has_api', kb: 'in_own_kb', anykb: 'in_kb is not null', nokb: 'in_kb is null'};
const MOD_ORDER = `case area when 'HR' then 1 when 'Finance' then 2 when 'PSA' then 3 when 'Platform' then 4 when 'Shared' then 5 else 6 end`;
let covSeq = 0, mods = [];
const ALL = 'all';
const goModule = (a, k) => {
  const h = `#coverage/${encodeURIComponent(a)}${k ? `:${k}` : ''}`;
  if (location.hash === h) showModule(a, k); else location.hash = h;
};
const pctOf = (n, d) => d ? Math.round(100 * n / d) : null;
const scoreColor = s => s >= 60 ? 'good' : s >= 30 ? 'warning' : 'critical';

// One row per module: coverage shares and a score that averages the shares the module has.
async function moduleScores() {
  const rows = await q(`select area, count(*)::int n_tables, sum(is_stub::int)::int stubs, sum(has_api::int)::int api,
      sum(in_own_kb::int)::int own_kb, count(in_kb)::int any_kb from cov group by 1 order by ${MOD_ORDER}`);
  // The scorecard must still render when one of the side tables fails to load, as the panels below it do.
  const safe = async (sql, key) => { try { return Object.fromEntries((await q(sql)).map(r => [r[key], r])); } catch (e) { console.error(e); return {}; } };
  const kb = await safe(`select * from cov_area`, 'area');
  const mig = window.HAS_MIG ? await safe(`select lower(area) kb, count(*)::int cols, count(*) filter (where feed_type <> 'none')::int fed
      from mig where not generated and feed_type <> 'defaulted' group by 1`, 'kb') : {};
  return rows.map(r => {
    const k = kb[r.area], m = k ? mig[k.kb] : null;
    const api_pct = pctOf(r.api, r.n_tables), kb_pct = k ? pctOf(r.own_kb, r.n_tables) : null, mig_pct = m ? pctOf(m.fed, m.cols) : null;
    const parts = [api_pct, kb_pct, mig_pct].filter(x => x !== null);
    return { ...r, kbInfo: k || null, mig: m || null, api_pct, kb_pct, mig_pct, in_scope: !!k,
      score: Math.round(parts.reduce((s, x) => s + x, 0) / parts.length) };
  });
}

async function initCoverage() {
  if (!window.HAS_COV) { $('#covmods').innerHTML = '<p class="desc">Coverage data is not in this build.</p>'; return; }
  mods = await moduleScores();
  $('#covarea').innerHTML += mods.map(m => `<option value="${esc(m.area)}">${esc(m.area)}</option>`).join('');
  renderModules();
  $('#covmods').addEventListener('click', e => {
    const tr = e.target.closest('tr.mod'); if (!tr) return;
    location.hash = `#coverage/${encodeURIComponent(tr.dataset.a)}`;
  });
  $('#covmods').addEventListener('keydown', e => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const tr = e.target.closest('tr.mod'); if (!tr || e.target.closest('button')) return;
    e.preventDefault(); location.hash = `#coverage/${encodeURIComponent(tr.dataset.a)}`;
  });
  $('#covback').addEventListener('click', () => { location.hash = '#coverage'; });
  $('#covareas').addEventListener('click', e => {
    const b = e.target.closest('button.n'); if (!b) return;
    $('#covq').value = ''; goModule(b.dataset.a, b.dataset.k);
    $('#covlist').scrollIntoView({behavior: 'smooth', block: 'start'});
  });
  try { await renderSetupLayer(); } catch (e) { console.error(e); $('#covsetup').innerHTML = ''; }
  try { await renderMigration(); } catch (e) { console.error(e); $('#covmig').innerHTML = ''; }
  try { await initUnmapped(); } catch (e) { console.error(e); $('#opwork').innerHTML = ''; }
  let tm; $('#covq').addEventListener('input', () => { clearTimeout(tm); tm = setTimeout(loadCoverage, 150); });
  // Module and kind live in the URL (#coverage/<area>:<kind>, area 'all' for every module) so reloads keep them.
  for (const s of ['#covarea', '#covkind']) $(s).addEventListener('change', () => goModule($('#covarea').value || ALL, $('#covkind').value));
}

function renderModules() {
  const inScope = mods.filter(m => m.in_scope);
  const tables = inScope.reduce((s, m) => s + m.n_tables, 0);
  const weighted = Math.round(inScope.reduce((s, m) => s + m.score * m.n_tables, 0) / (tables || 1));
  const best = [...inScope].sort((a, b) => b.score - a.score)[0], worst = [...inScope].sort((a, b) => a.score - b.score)[0];
  $('#covsummary').innerHTML =
    statTile({ label: 'Blueprint modules covered', value: `${weighted}%`, note: `HR, Finance and PSA, weighted by their ${tables.toLocaleString()} tables.` }) +
    statTile({ label: 'Strongest module', value: best ? `${best.area} ${best.score}%` : '–' }) +
    statTile({ label: 'Weakest module', value: worst ? `${worst.area} ${worst.score}%` : '–', note: worst ? weakest(worst) : '' });
  const cell = (pct, n, d, unit) => pct === null ? '<span class="desc">n/a</span>' : `${pct}%<small>${n.toLocaleString()} of ${d.toLocaleString()} ${unit}</small>`;
  const live = m => !m.kbInfo ? badge('neutral', 'No knowledge base') : m.kbInfo.live_read_rows ? badge('info', 'Partly read live') : badge('warning', 'Documented only');
  $('#covmods').innerHTML = `<div style="overflow-x:auto"><table class="covmods"><thead><tr>
      <th>Module</th><th>Coverage score</th><th class="hide-sm">Tables</th><th>Mapped to an API</th><th>In its knowledge base</th><th>Migration columns with a source</th><th>Read from a live system</th></tr></thead><tbody>${
    mods.map(m => `<tr class="mod${m.in_scope ? '' : ' out'}" data-a="${esc(m.area)}" style="box-shadow:inset 3px 0 0 ${AREA_COLOR[m.area] || 'var(--muted)'}">
      <td class="mname"><button type="button" aria-label="Open ${esc(m.area)} tables">${esc(m.area)}</button><span class="desc">${esc(AREA_BLURB[m.area] || '')}</span></td>
      <td class="score"><b>${m.score}%</b>${meter({ value: m.score, color: scoreColor(m.score), label: `${m.area} coverage score` })}</td>
      <td class="pct hide-sm">${m.n_tables.toLocaleString()}<small>${m.stubs.toLocaleString()} stubs</small></td>
      <td class="pct">${cell(m.api_pct, m.api, m.n_tables, 'tables')}</td>
      <td class="pct">${m.kbInfo ? cell(m.kb_pct, m.own_kb, m.n_tables, 'tables') : '<span class="desc">No KB</span>'}</td>
      <td class="pct">${m.mig ? cell(m.mig_pct, m.mig.fed, m.mig.cols, 'columns') : '<span class="desc">n/a</span>'}</td>
      <td>${live(m)}</td></tr>`).join('')}</tbody></table></div>`;
}
const weakest = m => {
  const gaps = [['API mapping', m.api_pct], ['knowledge base', m.kb_pct], ['migration sources', m.mig_pct]].filter(g => g[1] !== null).sort((a, b) => a[1] - b[1]);
  return gaps.length ? `Lowest share: ${gaps[0][0]} at ${gaps[0][1]}%.` : '';
};

// Drill down into one module: its scorecard, sub-areas and table list.
function showModule(area, kind = '') {
  const all = area === ALL || (!area && kind);
  const m = mods.find(x => x.area === area);
  if (!m && !all) { $('#covdrill').hidden = true; $('#covmods').hidden = false; $('#covsummary').hidden = false; return; }
  $('#covmods').hidden = true; $('#covsummary').hidden = true; $('#covdrill').hidden = false;
  if (all) {
    $('#covdrilltitle').textContent = 'All modules: every catalog table';
    $('#covareas').innerHTML = '';
    if ($('#covarea').value) $('#covq').value = '';
    $('#covarea').value = ''; $('#covkind').value = kind || '';
    loadCoverage(); return;
  }
  $('#covdrilltitle').textContent = `${m.area}: ${m.score}% covered`;
  const stat = (a, k, n, label) => `<div class="stat"><span>${label}</span><button class="n" data-a="${esc(a)}" data-k="${k}" title="List these tables">${n.toLocaleString()}</button></div>`;
  const a = m.kbInfo;
  $('#covareas').innerHTML = `<div class="card" style="border-top:3px solid ${AREA_COLOR[m.area] || 'var(--muted)'}">
    <h3>${esc(m.area)}</h3>
    ${stat(m.area, '', m.n_tables, 'Tables in the catalog')}
    ${stat(m.area, 'stub', m.stubs, 'Stub tables (3 columns or fewer)')}
    ${stat(m.area, 'api', m.api, 'With a mapped API operation')}
    ${a ? stat(m.area, 'kb', m.own_kb, `In the ${esc(m.area)} knowledge base`) : stat(m.area, 'anykb', m.any_kb, 'Listed in another module\'s knowledge base')}
    ${a ? `<div class="stat"><span>KB conformance</span><span>${a.kb_loaded ? `${a.kb_errors} errors, ${a.kb_warnings} warnings` : 'KB: not loaded'}</span></div>` : ''}
    ${m.mig ? `<div class="stat"><span>Migration columns with a Workday source</span><span>${m.mig.fed} of ${m.mig.cols}</span></div>` : ''}
    ${a && a.live_read_rows ? `<div class="stat"><span>Business process rows read from a demo system (kept separate)</span><span>${a.live_read_rows}</span></div>` : ''}
    ${a ? `<p class="live desc"><strong>Read from a live system:</strong> ${esc(a.live_read)} <a href="${REPO_FILE(a.evidence_file)}" target="_blank" rel="noopener">Source: ${esc(a.evidence_file)}</a></p>`
        : `<p class="live desc">This module has no knowledge base of its own and is outside the HR, Finance and PSA blueprint.</p>`}
  </div>`;
  if ($('#covarea').value !== m.area) $('#covq').value = '';
  $('#covarea').value = m.area; $('#covkind').value = kind || '';
  loadCoverage();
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
// MAP-009, MAP-031: what would feed each target column of the new HR, Finance and PSA schemas in a migration from Workday.
const MIG_FEED = {web_service: 'Web service field', data_lake: 'Data Lake column', raas_report: 'Custom report (RaaS)', defaulted: 'Set by the new system', none: 'Nothing found'};
// MAP-030: 'defaulted' columns are not read from Workday (configuration, audit streams, loader constants). They are shown
// apart from the unmapped ones and left out of the per-table percentage.
async function renderMigration() {
  if (!window.HAS_MIG) { $('#covmig').innerHTML = ''; return; }
  const feeds = await q(`select feed_type, count(*)::int n from mig where not generated group by 1 order by case feed_type when 'web_service' then 1 when 'data_lake' then 2 when 'raas_report' then 3 when 'defaulted' then 4 else 5 end`);
  const areas = await q(`select area, count(*) filter (where match_basis = 'api_field')::int api_field, count(*) filter (where match_basis = 'catalog_column')::int catalog_column,
      count(*) filter (where match_basis = 'hand_map' and feed_type <> 'defaulted')::int hand_map,
      count(*) filter (where feed_type = 'none')::int unmatched from mig where not generated group by 1 order by 1`);
  const tables = await q(`select area, target_table, count(*)::int n_columns, count(*) filter (where feed_type not in ('none', 'defaulted'))::int fed,
      count(*) filter (where feed_type = 'defaulted')::int defaulted,
      round(100.0 * count(*) filter (where feed_type not in ('none', 'defaulted')) / nullif(count(*) filter (where feed_type <> 'defaulted'), 0))::int pct_covered,
      count(*) filter (where feed_type = 'none')::int worklist from mig where not generated group by 1, 2
      order by pct_covered nulls last, worklist desc, area, target_table`);
  const work = await q(`select area, target_table, target_column, coalesce(workday_object, '') workday_object, coalesce(note, '') note from mig
      where feed_type = 'none' and not generated order by area, target_table, target_column`);
  const dflt = await q(`select area, target_table, target_column, coalesce(note, '') how_it_is_set from mig
      where feed_type = 'defaulted' and not generated order by area, target_table, target_column`);
  const total = feeds.reduce((s, f) => s + f.n, 0), none = feeds.find(f => f.feed_type === 'none')?.n || 0;
  const nd = dflt.length, src = total - none - nd;
  const worst = tables.filter(t => t.n_columns >= 3 && t.worklist).slice(0, 3).map(t => `${t.area} ${t.target_table}`).join(', ');
  const parts = feeds.filter(f => f.feed_type !== 'none').map(f => `${f.n} ${f.feed_type === 'defaulted' ? 'are set by the new system' : `come from a ${MIG_FEED[f.feed_type].toLowerCase()}`}`);
  $('#covmig').innerHTML =
    insight({ status: none > total / 2 ? 'warning' : 'info',
      title: `Migration feeds: ${src} of ${total} target columns have a Workday source, ${nd} are set by the new system`,
      found: `Of the ${total} columns the new HR, Finance and PSA schemas need (ids and timestamps the new system makes are left out), ${parts.join(', ')}, and ${none} have nothing found. Every match is a guess from names and hand maps, so its confidence is medium or low.`,
      why: 'A migration that cannot say where each column comes from fails late, at load time. Knowing the gaps now shows which columns need a custom report, a default value or a person to fill them in.',
      todo: none ? `Work the ${none} columns with no source${worst ? `, starting with the worst covered tables (${worst})` : ''}. For each, find an operation field or catalog column, or record that the new system will default it.` : 'Every column has a source or a default. Check the medium and low confidence rows against a tenant.',
      evidence: { href: REPO_FILE('pipeline/migration_coverage.py'), label: 'How the feeds are matched' } }) +
    `<div class="covgrid">` + barList({ title: 'Target columns by feed type', takeaway: `${Math.round(100 * src / total)}% of target columns have a Workday source; ${Math.round(100 * nd / total)}% are set by the new system.`,
      rows: feeds.map(f => ({ label: MIG_FEED[f.feed_type], value: f.n })), sort: false }) +
    barList({ title: 'Columns matched per area', takeaway: 'Matched by a hand map, to an operation field, to a catalog column, or to nothing.', color: 's2',
      rows: areas.flatMap(a => [{ label: `${a.area}: hand map`, value: a.hand_map }, { label: `${a.area}: operation field`, value: a.api_field }, { label: `${a.area}: catalog column`, value: a.catalog_column }, { label: `${a.area}: nothing`, value: a.unmatched }]).filter(r => r.value), sort: false }) + `</div>` +
    `<details class="card" open><summary>Percent covered per target table, worst first (${tables.length}; set-by-system columns left out)</summary><div class="tablewrap">${dataTable(tables)}</div></details>` +
    `<details class="card"><summary>Worklist: the ${work.length} columns with no source</summary><div class="tablewrap">${dataTable(work)}</div></details>` +
    `<details class="card"><summary>Set by the new system: the ${nd} columns not read from Workday</summary><div class="tablewrap">${dataTable(dflt)}</div></details>`;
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
  $('#covsub').innerHTML = sub.length > 1 ? `<details class="card" open><summary>By sub-area (${sub.length})</summary>${dataTable(sub)}</details>` : '';
  $('#covlist').innerHTML = rows.length ? dataTable(rows, {table_name: tableLink, stub: v => v ? 'stub' : '', has_api: v => v ? 'yes' : ''})
    : `<p class="desc" style="padding:10px">No tables match${text ? ` "${esc(text)}"` : ''}. ${text && !inCatalog ? 'This name is not in the catalog.' : 'No tables match these filters.'}</p>`;
}

registerView({ id: 'coverage', init: initCoverage, route: arg => {
  if (arg === 'migration') {
    showModule('');
    $('#covmore').open = true;
    const target = $('#covmig');
    if (!target.hasChildNodes()) target.textContent = 'Migration field coverage is unavailable in this catalogue.';
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: 'start' });
    return;
  }
  const [a, k] = (arg || '').split(':');
  showModule(a || '', k || '');
} });
