// MAP-013: Health checks tab. #health/<check id> opens a check.
import { $, esc, q, hostedHealth, tenantHealthHref, registerView } from './core.js';
import { badge, segmentedBar, scoreGauge, statTile } from '../design/dist/charts.mjs';

// The public catalogue of check definitions (data/health_checks.parquet). Definitions only: no tenant result is ever
// loaded or shown here (SEC-003). The "why" columns (why_it_matters, business_risk, affected, next_step, source,
// impact_area) are used when the published file has them; without them the view falls back to risk and fix_hint.
const PILLAR_LABEL = {config:'Configuration', data:'Data', integration:'Integration'};
const PILLAR_BLURB = {config:'Who can do what: security, approvals, set-up', data:'The records: workers, pay, ledgers, suppliers', integration:'Feeds in and out of Workday'};
const SEV_LABEL = {5:'Critical', 4:'High', 3:'Medium', 2:'Low', 1:'Minor'};
// HC-UX: severity shown as the design system's status badges (icon and word, never colour alone)
const SEV_STATUS = {5:'critical', 4:'serious', 3:'warning', 2:'info', 1:'neutral'};
const sevBadge = n => badge(SEV_STATUS[n] || 'neutral', SEV_LABEL[n] || `Severity ${n}`);
const CHEV = '<svg class="hc-chev" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 3l5 5-5 5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const narrow = () => matchMedia('(max-width: 860px)').matches;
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
  const pick = r => { location.hash = 'health/' + encodeURIComponent(r.dataset.id); };
  $('#hctable').addEventListener('click', e => { const r = e.target.closest('tr[data-id]'); if (r) pick(r); if (e.target.closest('[data-clear]')) $('#hclear').click(); });
  $('#hctable').addEventListener('keydown', e => { const r = e.target.closest('tr[data-id]'); if (r && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); pick(r); } });
  // a tile row filters the list: click again to clear
  $('#hctiles').addEventListener('click', e => {
    const b = e.target.closest('button[data-f]'); if (!b) return;
    const sel = $('#' + b.dataset.f); sel.value = sel.value === b.dataset.v ? '' : b.dataset.v;
    loadChecks();
  });
  $('#hclear').addEventListener('click', () => { $('#hq').value = ''; for (const s of ['#hpillar', '#hdomain', '#hsev', '#himpact']) $(s).value = ''; loadChecks(); });
  $('#hcfirst').addEventListener('click', e => {
    const b = e.target.closest('button[data-show-sev]'); if (!b) return;
    $('#hsev').value = b.dataset.showSev; loadChecks();
    document.getElementById('hc-h-all')?.scrollIntoView({ block: 'start' });
  });
  await renderHero();
  await renderHealthTiles();
  await renderFirst();
  $('#hcgauge').innerHTML = `${scoreGauge({ score: 669, label: 'Example score' })}
    <p><b>An example, not a tenant.</b> A tenant otherwise in the Good band, with one open severity-5 red: the cap holds it at 669, the top of Fair, until that check is fixed.</p>`;
  await loadChecks();
}

async function renderHero() {
  const [{ n }] = await q(`select count(*)::int n from hc`);
  $('#hchero').innerHTML = `<section class="ds-hero hub-hero ds-sec--check"><span class="ds-eyebrow">Check · Health checks</span>
    <h1 class="ds-title">What a tenant health check looks for</h1>
    <p class="ds-lede">${n} checks across configuration, data and integration. Each says why it matters, who it affects and what to do, and sets the line between green, amber and red. These are the definitions: no tenant's results are published here.</p>
    <div class="ds-row"><a class="ds-btn ds-btn--primary" href="${tenantHealthHref}">${hostedHealth ? 'Sign in on the hosted site' : 'Run checks on your tenant'}</a><a class="ds-btn" href="#check">See an example health report</a></div></section>`;
}

// The severity-5 checks lead, as insight cards: what the check looks at, why it matters, what to do.
async function renderFirst() {
  const cols = ['id', 'title', 'metric', 'risk', 'fix_hint', 'domain', 'pillar', ...['why_it_matters', 'next_step', 'impact_area', 'affected'].filter(hcHas)];
  const rows = await q(`select ${cols.join(', ')} from hc where severity = 5 order by id`);
  const card = c => `<article class="ds-insight ds-insight--critical"><div class="ds-insight__head">${sevBadge(5)}<span class="ds-tag">${esc(PILLAR_LABEL[c.pillar] || c.pillar)}</span><span class="ds-insight__id">${esc(c.id)}</span>
    <h3 class="ds-insight__title">${esc(c.title)}</h3></div>
    <div class="ds-insight__body">
      <div class="ds-insight__part ds-insight__part--found"><span class="ds-insight__label">What it checks</span><p>${esc(c.metric)}</p></div>
      <div class="ds-insight__part ds-insight__part--why"><span class="ds-insight__label">Why it matters</span><p>${esc(c.why_it_matters || c.risk)}</p></div>
      <div class="ds-insight__part ds-insight__part--do"><span class="ds-insight__label">What to do</span><p>${esc(c.next_step || c.fix_hint)}</p></div>
    </div><div class="ds-insight__foot">${c.affected ? `<span>Affects <b>${esc(c.affected)}</b></span>` : ''}<span>${esc(human(c.impact_area || c.domain))}</span><a href="#health/${encodeURIComponent(c.id)}">Thresholds and tables</a></div></article>`;
  $('#hcfirst').innerHTML = rows.slice(0, 3).map(card).join('')
    + (rows.length > 3 ? `<button type="button" class="ds-btn hc-more" data-show-sev="5">See all ${rows.length} severity 5 checks</button>` : '');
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
  const sevParts = sevs.map(r => ({ label: SEV_LABEL[r.v] || `Severity ${r.v}`, value: r.n, color: SEV_STATUS[r.v] || 'neutral' }));
  const hi = sevs.filter(r => Number(r.v) >= 4).reduce((a, r) => a + r.n, 0);
  $('#hctiles').innerHTML = `
    <div class="hc-stats">
      ${statTile({ label: 'Checks', value: total, note: 'each with a line for green, amber and red' })}
      ${statTile({ label: 'Severity 5', value: s5, note: 'any one red caps the score at 669' })}
      ${statTile({ label: 'Tables the checks read', value: tables, note: 'from the public catalogue' })}
      ${statTile({ label: thirdCol === 'impact_area' ? 'Impact areas' : 'Domains', value: third.length, note: thirdCol === 'impact_area' ? 'who feels it when a check goes red' : 'the parts of Workday the checks cover' })}
    </div>
    <div class="ds-card tile">${segmentedBar({ title: 'Checks by severity', takeaway: `${hi} of ${total} checks are high or critical.`, parts: sevParts, table: false })}${bars(sevs, 'hsev', r => esc(SEV_LABEL[r.v] || ''))}</div>
    <div class="ds-card tile"><h3>By pillar</h3><span class="ds-chart__sub">Where in Workday the check looks</span>${bars(pillars, 'hpillar', r => esc(PILLAR_LABEL[r.v] || r.v), r => PILLAR_BLURB[r.v] || '')}</div>
    <div class="ds-card tile hc-wide"><h3>${thirdCol === 'impact_area' ? 'By impact area' : 'By domain'}</h3><span class="ds-chart__sub">Who feels it when a check goes red</span>${bars(third, thirdCol === 'impact_area' ? 'himpact' : 'hdomain', r => esc(human(r.v)), r => r.hi ? `${r.hi} high or critical` : '')}</div>`;
}

async function loadChecks() {
  const t = `%${$('#hq').value.trim().toLowerCase()}%`, p = $('#hpillar').value, d = $('#hdomain').value, s = $('#hsev').value, ia = hcHas('impact_area') ? $('#himpact').value : '';
  const textCols = ['id', 'title', 'risk', 'metric', 'why_it_matters', 'business_risk', 'affected', 'next_step', 'impact_area'].filter(hcHas);
  const rows = await q(`select id, title, pillar, domain, severity, ${hcHas('why_it_matters') ? 'why_it_matters' : 'risk'} as why${hcHas('impact_area') ? ', impact_area' : ''} from hc
     where (${textCols.map(c => `lower(${c}) like ?`).join(' or ')} or lower(array_to_string(tables, ' ')) like ?)
       and (? = '' or pillar = ?) and (? = '' or domain = ?) and (? = '' or severity::varchar = ?)${hcHas('impact_area') ? ` and (? = '' or impact_area = ?)` : ''}
     order by severity desc, id`, [...textCols.map(() => t), t, p, p, d, d, s, s, ...(hcHas('impact_area') ? [ia, ia] : [])]);
  $('#hcount').textContent = `${rows.length} checks`;
  const active = !!(p || d || s || ia || $('#hq').value.trim());
  $('#hclear').hidden = !active;
  document.querySelectorAll('#hctiles button[data-f]').forEach(b => { const on = $('#' + b.dataset.f).value === b.dataset.v; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); });
  const sel = decodeURIComponent(location.hash).split('/')[1];
  $('#hctable').innerHTML = rows.length ? `<table class="hc-rows"><caption class="ds-sr">Health checks</caption><tbody>${rows.map(r =>
    `<tr data-id="${esc(r.id)}" class="${r.id === sel ? 'sel' : ''}" tabindex="0" aria-label="${esc(r.title)}, ${esc(SEV_LABEL[r.severity] || '')}"><td><span class="hc-t">${esc(r.title)}</span>${r.why ? `<span class="hc-why">${esc(r.why)}</span>` : ''}<span class="hc-id">${esc(r.id)} · ${esc(PILLAR_LABEL[r.pillar] || r.pillar)} · ${esc(human(r.impact_area || r.domain))}</span></td><td>${sevBadge(r.severity)}${CHEV}</td></tr>`).join('')}</tbody></table>`
    : '<p class="desc hc-none">No checks match. <button type="button" class="ds-btn ds-btn--ghost" data-clear>Clear filters</button></p>';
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
  $('#hdetail').innerHTML = `<div class="meta">${sevBadge(c.severity)}<span class="ds-tag">${esc(PILLAR_LABEL[c.pillar] || c.pillar)}</span><span class="mono">${esc(c.id)}</span> · ${esc(human(c.domain))}${c.impact_area ? ` · ${esc(c.impact_area)}` : ''}</div>
    <h3 class="hc-title">${esc(c.title)}</h3>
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
      <div class="g">${badge('good', 'Green')}<span>${esc(c.threshold_green)}</span></div>
      <div class="a">${badge('warning', 'Amber')}<span>${esc(c.threshold_amber)}</span></div>
      <div class="r">${badge('critical', 'Red')}<span>${esc(c.threshold_red)}</span></div>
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

// On a phone the detail sits under the list, so opening a check brings it into view
// A deep link (#health/<id>) opens at the check at any width; a pick in the list scrolls only on a phone, where the
// detail sits under the list. Focus follows on a phone so the next Tab is in the detail, not the rest of the list.
let firstRoute = true;
registerView({ id: 'health', init: initHealth, route: async arg => {
  const first = firstRoute; firstRoute = false;
  if (!arg) return;
  await openCheck(arg);
  $('#hctable tr.sel')?.scrollIntoView({ block: 'nearest' });
  if (first || narrow()) $('#hdetail').scrollIntoView({ block: 'start' });
  if (narrow()) $('#hdetail').focus({ preventScroll: true });
} });
