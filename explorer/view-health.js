// MAP-013: Health checks tab. #health/<check id> opens a check.
import { $, esc, q, dataTable, tableLink, AREA_COLOR, AREA_BLURB, prov, withProv, RAW_SOURCE, gradeBadge, registerView, getConn } from './core.js';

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

registerView({ id: 'health', init: initHealth, route: arg => { if (arg) openCheck(arg); } });
