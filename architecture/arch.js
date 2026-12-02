// Architecture tab: one diagram of every module, how they connect, and which AI models run where.
// Reads architecture/modules.json, which tests/test_architecture.py checks against the code (paths, workflows,
// model ids), so this page cannot drift from the repo silently. Self-registers its nav button and view, like procmap.js.
// Runs without DuckDB. Tokens only, no hex (design/README.md).
import { esc, badge, statTile, dataTable } from '../design/dist/charts.mjs';

const $ = (s, el = document) => el.querySelector(s);
let A = null, byId = {}, sel = '';
const LAYER_SLOT = { people: 1, surfaces: 2, products: 3, foundation: 4, external: 5, crosscutting: 6 };

const CSS = `
${Object.entries(LAYER_SLOT).map(([l, n]) => `#v-arch .ar-l-${l}{--ar-c:var(--series-${n})}`).join('\n')}
#v-arch .ar-hero{margin:4px 0 16px;max-width:var(--measure, 72ch)}
#v-arch .ar-hero h2{font-size:var(--fs-2xl);margin:0 0 6px;letter-spacing:var(--tracking-tight)}
#v-arch .ar-hero p{color:var(--ink-2);margin:0}
#v-arch .ar-stats{margin:0 0 16px}
#v-arch .ar-diagram{position:relative;border:1px solid var(--line);border-radius:var(--radius-lg);background:var(--surface);padding:12px}
#v-arch .ar-layer{display:grid;grid-template-columns:150px minmax(0,1fr);gap:12px;align-items:center;padding:14px 0;border-bottom:1px dashed var(--line)}
#v-arch .ar-layer:nth-last-child(2){border-bottom:0}
#v-arch .ar-lname{font-size:var(--fs-sm);font-weight:var(--fw-semibold);color:var(--ink)}
#v-arch .ar-lname span{display:block;font-weight:var(--fw-regular);color:var(--ink-3);font-size:var(--fs-xs);margin-top:2px}
#v-arch .ar-nodes{display:flex;flex-wrap:wrap;gap:22px 14px;position:relative;z-index:1}
#v-arch .ar-node{font:var(--fw-medium) var(--fs-sm)/1.25 var(--font-sans);color:var(--ink);background:var(--surface-2);border:1px solid var(--line-strong);
  border-left:4px solid var(--ar-c);border-radius:var(--radius-md);padding:8px 10px;min-width:118px;max-width:190px;text-align:left;cursor:pointer;position:relative}
#v-arch .ar-node:hover{border-color:var(--accent);border-left-color:var(--ar-c)}
#v-arch .ar-node:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
#v-arch .ar-node.on{background:var(--accent-soft);border-color:var(--accent);border-left-color:var(--ar-c)}
#v-arch .ar-node.dim{opacity:.4}
#v-arch .ar-node.actor{border-radius:var(--radius-pill);border-left-width:1px;padding-left:14px}
#v-arch .ar-node.ext{border-style:dashed;border-left-style:solid;background:var(--surface)}
#v-arch .ar-node .ar-tags{display:flex;gap:4px;margin-top:4px;flex-wrap:wrap}
#v-arch .ar-pill{font:var(--fw-semibold) var(--fs-xs)/1 var(--font-sans);border-radius:var(--radius-pill);padding:3px 6px;background:var(--neutral-soft);color:var(--neutral-ink)}
#v-arch .ar-pill.ai{background:var(--info-soft);color:var(--info-ink)}
#v-arch .ar-pill.wip{background:var(--warning-soft);color:var(--warning-ink)}
#v-arch .ar-cross{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-top:12px;position:relative;z-index:1}
#v-arch .ar-cross .ar-node{max-width:none;width:100%;border-style:dashed;border-left-style:solid}
#v-arch .ar-cross .ar-node small{display:block;color:var(--ink-3);font-weight:var(--fw-regular);margin-top:2px}
#v-arch svg.ar-edges{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:0;overflow:visible}
#v-arch svg.ar-edges path{fill:none;stroke:var(--line-strong);stroke-width:1.4}
#v-arch svg.ar-edges path.hot{stroke:var(--accent);stroke-width:2.2}
#v-arch svg.ar-edges path.cold{opacity:.18}
#v-arch svg.ar-edges marker path{fill:var(--line-strong);stroke:none}
#v-arch svg.ar-edges marker#ar-arrow-hot path{fill:var(--accent)}
#v-arch .ar-hint{font-size:var(--fs-xs);color:var(--ink-3);margin:8px 2px 0}
#v-arch .ar-detail{margin-top:16px}
#v-arch .ar-detail h3{margin:0 0 4px;font-size:var(--fs-lg)}
#v-arch .ar-detail .ar-sum{color:var(--ink-2);margin:0 0 10px;max-width:var(--measure, 72ch)}
#v-arch .ar-kv{display:grid;grid-template-columns:140px minmax(0,1fr);gap:6px 12px;font-size:var(--fs-sm)}
#v-arch .ar-kv dt{color:var(--ink-3)}
#v-arch .ar-kv dd{margin:0}
#v-arch .ar-kv ul{margin:0;padding-left:18px}
#v-arch .ar-kv a{color:var(--accent-ink, var(--accent))}
#v-arch .ar-links a{margin-right:10px;white-space:nowrap}
#v-arch h3.ar-h{margin:28px 0 6px;font-size:var(--fs-lg)}
#v-arch p.ar-sub{color:var(--ink-2);margin:0 0 10px;font-size:var(--fs-sm);max-width:var(--measure, 72ch)}
#v-arch .ar-cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px}
#v-arch .ar-card{border:1px solid var(--line);border-top:3px solid var(--ar-c);border-radius:var(--radius-md);background:var(--surface);padding:10px 12px;cursor:pointer;text-align:left;font:inherit;color:inherit}
#v-arch .ar-card:hover{border-color:var(--accent);border-top-color:var(--ar-c)}
#v-arch .ar-card h4{margin:0 0 4px;font-size:var(--fs-sm)}
#v-arch .ar-card p{margin:0;color:var(--ink-2);font-size:var(--fs-xs);line-height:var(--lh-body)}
#v-arch .ar-ai td:first-child{font-family:var(--font-mono);font-size:var(--fs-xs)}
@media (max-width:760px){
  #v-arch .ar-layer{grid-template-columns:minmax(0,1fr);gap:6px}
  #v-arch .ar-node{max-width:none;flex:1 1 140px}
  #v-arch .ar-cross{grid-template-columns:minmax(0,1fr)}
  #v-arch svg.ar-edges{display:none}
  #v-arch .ar-kv{grid-template-columns:minmax(0,1fr)}
  #v-arch .ar-kv dt{margin-top:6px}
}`;

function setup() {
  const st = document.createElement('style'); st.textContent = CSS; document.head.appendChild(st);
  const nav = $('#nav'); const btn = document.createElement('button');
  btn.dataset.v = 'arch'; btn.textContent = 'Architecture';
  const after = nav.querySelector('[data-v="overview"]');
  after ? after.after(btn) : nav.prepend(btn);
  const sec = document.createElement('section'); sec.className = 'view'; sec.id = 'v-arch';
  sec.innerHTML = '<p class="desc">Loading the architecture…</p>';
  $('main').appendChild(sec);
  window.addEventListener('hashchange', route);
  // Redraw when anything changes box sizes: window resize, the web font swapping in, a theme change.
  const ro = new ResizeObserver(() => { if (A && sec.classList.contains('on')) drawEdges(); });
  ro.observe(sec);
  document.fonts?.ready.then(() => { if (A && sec.classList.contains('on')) drawEdges(); });
  route();
}

let loading = null;
const load = () => loading ||= fetch(new URL('modules.json', import.meta.url)).then(r => {
  if (!r.ok) throw new Error(`architecture/modules.json: HTTP ${r.status}`);
  return r.json();
}).then(j => { A = j; for (const m of A.modules) byId[m.id] = m; render(); }).catch(e => { loading = null; throw e; });

async function route() {
  const h = decodeURIComponent(location.hash.slice(1));
  if (!(h === 'arch' || h.startsWith('arch/'))) return;
  document.querySelectorAll('.view').forEach(e => e.classList.toggle('on', e.id === 'v-arch'));
  document.querySelectorAll('#nav button').forEach(b => b.classList.toggle('on', b.dataset.v === 'arch'));
  try { await load(); } catch (e) { $('#v-arch').innerHTML = `<p class="desc">Couldn't load the architecture (${esc(e.message)}). Reload the page to try again.</p>`; return; }
  select(h.split('/')[1] || '');
}

const gh = (p) => `${A.repo}/${/\.[a-z]+$/i.test(p) ? 'blob' : 'tree'}/main/${p.split('/').map(encodeURIComponent).join('/')}`;
const wf = (file) => `${A.repo}/blob/main/.github/workflows/${encodeURIComponent(file)}.yml`;
const aiOf = (m) => (m.ai || []).map(id => A.ai.find(a => a.id === id)).filter(Boolean);
const runtimeAi = (m) => aiOf(m).some(a => /run time/.test(a.phase));
const usesAi = (m) => aiOf(m).some(a => a.phase !== 'observed');
const link = (m, p) => m.status === 'in_review' ? `${A.repo}/pull/${m.pr}` : gh(p);

function nodeHtml(m) {
  const cls = ['ar-node', `ar-l-${esc(m.layer)}`, m.kind === 'actor' ? 'actor' : '', m.kind === 'external' ? 'ext' : ''].filter(Boolean).join(' ');
  const tags = [];
  if (m.status === 'in_review') tags.push(`<span class="ar-pill wip">In review</span>`);
  if (m.layer !== 'external' && aiOf(m).length && !usesAi(m)) tags.push(`<span class="ar-pill">Observes AI</span>`);
  if (m.layer !== 'external' && usesAi(m)) tags.push(`<span class="ar-pill ai" title="${esc(aiOf(m).map(a => a.model).join('; '))}">AI${runtimeAi(m) ? '' : ' (not at run time)'}</span>`);
  const sub = m.layer === 'crosscutting' ? `<small>${esc(A.crosscutting.find(c => c.id === m.id)?.about || '')}</small>` : '';
  return `<button type="button" class="${cls}" data-id="${esc(m.id)}" aria-pressed="false">${esc(m.name)}${sub}${tags.length ? `<span class="ar-tags">${tags.join('')}</span>` : ''}</button>`;
}

function render() {
  const sec = $('#v-arch');
  const mods = A.modules.filter(m => !['actor', 'external'].includes(m.kind));
  const live = mods.filter(m => m.status !== 'in_review').length;
  const rt = A.ai.filter(a => /run time/.test(a.phase) && a.phase !== 'run time, client side');
  const wfs = new Set(A.modules.flatMap(m => m.workflows || []));
  sec.innerHTML = `
    <div class="ar-hero"><h2>${esc(A.title)}</h2><p>${esc(A.lede)}</p></div>
    <div class="ds-grid ds-grid--stats ar-stats">
      ${statTile({ label: 'Modules', value: mods.length, note: `${live} on main, ${mods.length - live} in review` })}
      ${statTile({ label: 'Connections drawn', value: A.edges.length, note: 'Arrows point from the caller to what it reads or writes' })}
      ${statTile({ label: 'AI models that can run live', value: new Set(rt.map(a => a.model)).size, note: `One at a time, from: ${[...new Set(rt.map(a => a.where))].join('; ')}. Claude only when a key is set` })}
      ${statTile({ label: 'Workflows in this view', value: wfs.size, note: 'GitHub Actions jobs named on the modules' })}
    </div>
    <div class="ar-diagram" id="ar-diagram">
      <svg class="ar-edges" id="ar-edges" aria-hidden="true"></svg>
      ${A.layers.map(l => `<div class="ar-layer"><div class="ar-lname">${esc(l.name)}<span>${esc(l.about)}</span></div>
        <div class="ar-nodes">${A.modules.filter(m => m.layer === l.id).map(nodeHtml).join('')}</div></div>`).join('')}
      <div class="ar-cross">${A.modules.filter(m => m.layer === 'crosscutting').map(nodeHtml).join('')}</div>
    </div>
    <p class="ar-hint">Click a box to light up its connections and read about it. On a phone the arrows are hidden; each module lists its connections instead.</p>
    <div class="ar-detail" id="ar-detail"></div>
    <h3 class="ar-h">AI models and where they run</h3>
    <p class="ar-sub">Checked against the code by the page's test: each model id below must appear in the file named as evidence. ${esc(A.no_ai_note)}</p>
    <div class="ar-ai">${dataTable({
      caption: 'AI models used by the solution',
      columns: [{ label: 'Model' }, { label: 'Provider' }, { label: 'Where' }, { label: 'When' }, { label: 'Phase' }, { label: 'How it is set' }],
      rows: A.ai.map(a => [a.model, a.provider, a.where, a.when, a.phase, a.config]),
    })}</div>
    <h3 class="ar-h">Every module</h3>
    <p class="ar-sub">One card per box in the diagram, grouped by layer.</p>
    ${[...A.layers, { id: 'crosscutting', name: 'Across every layer' }].map(l => `
      <h4 class="ds-eyebrow">${esc(l.name)}</h4>
      <div class="ar-cards">${A.modules.filter(m => m.layer === l.id).map(m => `
        <button type="button" class="ar-card ar-l-${esc(m.layer)}" data-id="${esc(m.id)}">
          <h4>${esc(m.name)}${m.status === 'in_review' ? ' · in review' : ''}</h4><p>${esc(m.summary)}</p></button>`).join('')}</div>`).join('')}`;
  sec.addEventListener('click', (e) => {
    const b = e.target.closest('[data-id]'); if (!b) return;
    location.hash = 'arch/' + (b.dataset.id === sel && b.classList.contains('ar-node') ? '' : b.dataset.id);
    if (b.classList.contains('ar-card')) $('#ar-diagram').scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
}

function select(id) {
  sel = byId[id] ? id : '';
  const linked = new Set([sel]);
  for (const e of A.edges) if (e.from === sel || e.to === sel) { linked.add(e.from); linked.add(e.to); }
  document.querySelectorAll('#v-arch .ar-node').forEach(b => {
    b.classList.toggle('on', b.dataset.id === sel);
    b.classList.toggle('dim', !!sel && !linked.has(b.dataset.id) && !['crosscutting'].includes(byId[b.dataset.id]?.layer));
    b.setAttribute('aria-pressed', b.dataset.id === sel);
  });
  $('#ar-detail').innerHTML = sel ? detail(byId[sel]) : `<div class="ds-card ds-card--sunken"><p class="ar-sum">Pick a box in the diagram to see what it does, its code, its checks and the models it uses.</p></div>`;
  requestAnimationFrame(drawEdges);
}

function detail(m) {
  const out = A.edges.filter(e => e.from === m.id), inn = A.edges.filter(e => e.to === m.id);
  const conn = [...out.map(e => `→ <a href="#arch/${esc(e.to)}">${esc(byId[e.to].name)}</a>: ${esc(e.label)}`),
    ...inn.map(e => `← <a href="#arch/${esc(e.from)}">${esc(byId[e.from].name)}</a>: ${esc(e.label)}`)];
  const ai = aiOf(m);
  const rows = [
    m.does?.length && ['What it does', `<ul>${m.does.map(d => `<li>${esc(d)}</li>`).join('')}</ul>`],
    conn.length && ['Connections', `<ul>${conn.map(c => `<li>${c}</li>`).join('')}</ul>`],
    ['AI', ai.length ? `<ul>${ai.map(a => `<li><span class="ds-mono">${esc(a.model)}</span> (${esc(a.provider)}): ${esc(a.when)}</li>`).join('')}</ul>`
      : m.kind ? '' : 'No model at run time'],
    m.paths?.length && ['Code', `<span class="ar-links">${m.paths.map(p => `<a href="${esc(link(m, p))}" target="_blank" rel="noopener"><span class="ds-mono">${esc(p)}</span></a>`).join(' ')}</span>`],
    m.workflows?.length && ['Checks and runs', `<span class="ar-links">${m.workflows.map(w => `<a href="${esc(wf(w))}" target="_blank" rel="noopener">${esc(w)}</a>`).join(' ')}</span>`],
    m.docs && ['Read more', `<a href="${esc(link(m, m.docs))}" target="_blank" rel="noopener"><span class="ds-mono">${esc(m.docs)}</span></a>`],
    m.backlog && ['Backlog area', `<span class="ds-mono">${esc(m.backlog)}</span>`],
  ].filter(r => r && r[1]);
  const status = m.status === 'in_review' ? badge('warning', `In review, pull request #${m.pr}`) : m.kind ? '' : badge('good', 'On main');
  const layer = A.layers.find(l => l.id === m.layer)?.name || A.crosscutting.find(c => c.id === m.id)?.about || '';
  return `<div class="ds-card"><div class="ds-row ds-row--between"><span class="ds-eyebrow">${esc(layer)}</span>${status}</div>
    <h3>${esc(m.name)}</h3><p class="ar-sum">${esc(m.summary)}</p>
    <dl class="ar-kv">${rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v}</dd>`).join('')}</dl></div>`;
}

function drawEdges() {
  const svg = $('#ar-edges'), box = $('#ar-diagram');
  if (!svg || !box || !box.offsetParent) return;
  const o = box.getBoundingClientRect();
  const r = {};
  box.querySelectorAll('.ar-node').forEach(n => { const b = n.getBoundingClientRect(); r[n.dataset.id] = { l: b.left - o.left, t: b.top - o.top, w: b.width, h: b.height }; });
  svg.setAttribute('viewBox', `0 0 ${o.width} ${o.height}`);
  const paths = A.edges.filter(e => r[e.from] && r[e.to]).map(e => {
    const s = r[e.from], t = r[e.to];
    const sx = s.l + s.w / 2, tx = t.l + t.w / 2;
    let d;
    if (Math.abs(s.t - t.t) < 8) { // same row: arc underneath
      const y = s.t + s.h, dip = 26;
      d = `M${sx},${y} C${sx},${y + dip} ${tx},${y + dip} ${tx},${t.t + t.h + 3}`;
    } else if (t.t > s.t) {
      const y1 = s.t + s.h, y2 = t.t - 3, m = (y1 + y2) / 2;
      d = `M${sx},${y1} C${sx},${m} ${tx},${m} ${tx},${y2}`;
    } else {
      const y1 = s.t, y2 = t.t + t.h + 3, m = (y1 + y2) / 2;
      d = `M${sx},${y1} C${sx},${m} ${tx},${m} ${tx},${y2}`;
    }
    const hot = sel && (e.from === sel || e.to === sel);
    return `<path d="${d}" class="${hot ? 'hot' : sel ? 'cold' : ''}" marker-end="url(#ar-arrow${hot ? '-hot' : ''})"><title>${esc(byId[e.from].name)} → ${esc(byId[e.to].name)}: ${esc(e.label)}</title></path>`;
  });
  svg.innerHTML = `<defs>${['ar-arrow', 'ar-arrow-hot'].map(id => `<marker id="${id}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z"/></marker>`).join('')}</defs>${paths.join('')}`;
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', setup); else setup();
