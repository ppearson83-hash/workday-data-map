// IND-001: the Industry models page (#industry). Industry Financial Data Model frameworks: the eight decisions every
// finance team answers, and per industry the answers, signature accounts, worktag spine, books, recipe cards and
// accelerators, with sub-sector models (insurance has five). Data: industry/frameworks.json, built by industry/build.py.
// Public page (SEC-003): framework content only. Scoring a tenant runs privately with industry/score.py.
// #industry/<industry id>[/<sub-sector id>] opens one model.
// IND-003: #industry/<industry id>/solution opens that industry's full Workday solution (industry/solutions/index.json,
// built by industry/solutions.py): every component in build order with the tables, business processes and security
// domains it touches, how it goes in, and its load files (invented companies and IDs) to download.
import { $, esc, registerView, tableLink } from './core.js';

let F = null, loading = null, S = null, sLoading = null;
const getJson = rel => fetch(new URL(rel, import.meta.url)).then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); });
const load = () => loading ||= getJson('../industry/frameworks.json').catch(e => { loading = null; throw e; });
const loadSolutions = () => sLoading ||= getJson('../industry/solutions/index.json').catch(e => { sLoading = null; throw e; });
const solutionFor = id => S?.solutions?.find(s => s.industry === id);
const METHOD_LABEL = { api: 'API load', eib: 'Load file', guided: 'Checklist', delivered: 'Delivered', integration: 'Integration' };

const dname = id => F.decisions.find(d => d.id === id)?.name || id;
const num = id => id.slice(1).padStart(2, '0');
const dpill = id => `<span class="pill ind-d" title="${esc(dname(id))}">${esc(num(id))}</span>`;

function decisionsGrid(answers) {
  return `<div class="ind-decisions">${F.decisions.map(d => `<article class="ds-card ind-dec">
    <span class="ind-num">${num(d.id)}</span><div><h3>${esc(d.name)}</h3><p class="desc">${esc(d.question)}</p>
    ${answers ? `<p class="ind-ans">${esc(answers[d.id])}</p>` : ''}</div></article>`).join('')}</div>`;
}

function cards() {
  const groups = [...new Set(F.industries.map(i => i.group))];
  return groups.map(g => `<h3 class="ind-group">${esc(g)}</h3><div class="ind-cards">${F.industries.filter(i => i.group === g).map(i => `
    <a class="ds-card ind-card" href="#industry/${esc(i.id)}"><h3>${esc(i.name)}</h3><p>${esc(i.summary)}</p>
    ${solutionFor(i.id) ? '<p class="ind-subs"><span class="pill ind-m ind-m--api">Full Workday solution</span></p>' : ''}
    ${i.sub_sectors.length ? `<p class="ind-subs">${i.sub_sectors.map(s => `<span class="pill">${esc(s.name)}</span>`).join(' ')}</p>` : ''}</a>`).join('')}</div>`).join('');
}

const table = (head, rows) => `<div class="ds-table-wrap"><table class="ind-table"><tr>${head.map(h => `<th scope="col">${esc(h)}</th>`).join('')}</tr>${rows.join('')}</table></div>`;

function spine(worktags) {
  return `<div class="ind-spine">${worktags.map(w => `<div class="ind-tag"><b>${esc(w.name)}</b><small>${esc(w.examples)}</small>${dpill(w.d)}</div>`).join('')}</div>`;
}

function recipes(list) {
  return `<div class="ind-recipes">${list.map(r => `<div class="ind-recipe"><span class="ind-rc">${esc(r.id)}</span><span>${esc(r.title)}${r.flow ? `<small>${esc(r.flow)}</small>` : ''}</span>${dpill(r.d)}</div>`).join('')}</div>`;
}

function accelerators(list) {
  return `<div class="ind-accel">${Object.entries(F.accelerator_kinds).map(([k, label]) => `<div><span class="ds-eyebrow">${esc(label)}</span>
    ${list.filter(a => a.kind === k).map(a => `<article class="ds-card ind-acc ind-acc--${k}"><span class="ind-num">${String(a.n).padStart(2, '0')}</span><div><h3>${esc(a.title)}</h3><p>${esc(a.text)}</p></div></article>`).join('')}</div>`).join('')}</div>`;
}

function detail(id, subId) {
  const ind = F.industries.find(i => i.id === id);
  if (!ind) return `<p class="desc">No industry model called ${esc(id)}. <a href="#industry">See all models</a>.</p>`;
  if (subId === 'solution') return solutionView(ind);
  const sub = ind.sub_sectors.find(s => s.id === subId);
  const subNav = ind.sub_sectors.length ? `<h2>${esc(ind.name)} sub-sector models</h2><div class="ds-segmented ind-seg" role="group" aria-label="Sub-sector">
    <a class="${sub ? '' : 'on'}" href="#industry/${esc(ind.id)}"${sub ? '' : ' aria-current="true"'}>Common to all</a>${ind.sub_sectors.map(s => `<a class="${s === sub ? 'on' : ''}" href="#industry/${esc(ind.id)}/${esc(s.id)}"${s === sub ? ' aria-current="true"' : ''}>${esc(s.name)}</a>`).join('')}</div>` : '';
  const head = `<article class="ds-card ind-head" id="ind-detail"><span class="ds-eyebrow">${esc(ind.group)}${sub ? ' · ' + esc(ind.name) : ''}</span>
    <h2>${esc(sub ? sub.name : ind.name)}</h2><p>${esc(sub ? sub.summary : ind.summary)}</p><p class="desc"><b>Fits.</b> ${esc(ind.fits)}</p>
    <p><a class="ds-btn ds-btn--ghost" href="#industry">All models</a> ${solutionFor(ind.id) ? `<a class="ds-btn" href="#industry/${esc(ind.id)}/solution">Full Workday solution</a>` : '<span class="desc">Full Workday solution: being built, one industry at a time.</span>'}</p></article>`;
  if (sub) {
    return `${head}${subNav}
      <h2>What ${esc(sub.name)} adds</h2><p class="desc">On top of the ${esc(ind.name.toLowerCase())} accounts, worktags, books and recipes, which still apply.</p>
      ${sub.accounts.length ? table(['Signature account', 'Decision'], sub.accounts.map(a => `<tr><td>${esc(a.name)}</td><td>${dpill(a.d)} ${esc(dname(a.d))}</td></tr>`)) : ''}
      <h3>Signature worktags</h3>${spine(sub.worktags)}
      <h3>Recipe cards</h3>${recipes(sub.recipes)}`;
  }
  return `${head}${subNav}
    <h2>How ${esc(ind.name.toLowerCase())} answers the eight decisions</h2>${decisionsGrid(ind.decisions)}
    <h2>Foundation data model</h2>
    <div class="ind-fdm"><div><h3>Signature accounts</h3>${table(['Account', 'Decision'], ind.accounts.map(a => `<tr><td>${esc(a.name)}</td><td>${dpill(a.d)} ${esc(dname(a.d))}</td></tr>`))}</div>
    <div><h3>Worktag spine</h3>${spine(ind.worktags)}
    <h3>Books and ledgers</h3><ul class="ind-books">${ind.books.map(b => `<li>${esc(b.name)}</li>`).join('')}</ul></div></div>
    <h2>Recipe card starter library</h2><p class="desc">A recipe card is one repeatable business event taken from its source to journal, control account and reconciliation.</p>${recipes(ind.recipes)}
    <h2>Accelerators</h2>${accelerators(ind.accelerators)}`;
}

const csvCell = v => { const s = /^[=+\-@]/.test(v) ? `'${v}` : v; return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
const csvHref = f => 'data:text/csv;charset=utf-8,' + encodeURIComponent([f.columns, ...f.lines].map(r => r.map(csvCell).join(',')).join('\n') + '\n');
const links = (list, href) => list.map(x => `<a class="pill" href="${href(x)}">${esc(x)}</a>`).join(' ');
const bpLinks = list => links(list, b => `#processes/${encodeURIComponent(b)}`);
const domLinks = list => links(list, d => `#security/${encodeURIComponent(d)}`);

function fileBlock(f) {
  const shown = f.lines.slice(0, 200);
  return `<details class="ind-file"><summary><span class="mono">${esc(f.name)}</span> · ${f.lines.length} row${f.lines.length === 1 ? '' : 's'}
    <a class="ind-dl" download="${esc(f.name)}" href="${csvHref(f)}">Download</a></summary>
    <div class="ds-table-wrap"><table class="ind-table"><tr>${f.columns.map(c => `<th scope="col">${esc(c)}</th>`).join('')}</tr>
    ${shown.map(r => `<tr>${r.map(v => `<td>${esc(v)}</td>`).join('')}</tr>`).join('')}</table></div></details>`;
}

function component(c) {
  return `<article class="ds-card ind-comp" id="sol-${esc(c.id)}"><span class="ind-num">${String(c.n).padStart(2, '0')}</span><div>
    <h3>${esc(c.title)} <span class="pill ind-m ind-m--${esc(c.method)}" title="${esc(S.methods[c.method])}">${esc(METHOD_LABEL[c.method] || c.method)}</span>${c.kind === 'proof' ? ' <span class="pill">Proof data</span>' : ''} ${c.decisions.map(dpill).join(' ')}</h3>
    <p>${esc(c.what)}</p>
    <dl class="ind-dl-grid">
      ${c.tables.length ? `<dt>Workday tables</dt><dd>${c.tables.map(tableLink).join(' ')}</dd>` : ''}
      ${c.bps.length ? `<dt>Business processes</dt><dd>${bpLinks(c.bps)}</dd>` : ''}
      ${c.domains.length ? `<dt>Security domains</dt><dd>${domLinks(c.domains)}</dd>` : ''}
      ${c.tb ? `<dt>Tenant Build step</dt><dd><span class="mono">${esc(c.tb)}</span></dd>` : ''}
    </dl>${c.files.map(fileBlock).join('')}</div></article>`;
}

function solutionView(ind) {
  const s = solutionFor(ind.id);
  if (S?.error) return `<article class="ds-card ind-head" id="ind-detail"><p class="desc">Couldn't load the industry solutions (${esc(S.error)}). Reload the page to try again.</p></article>`;
  const back = `<p><a class="ds-btn ds-btn--ghost" href="#industry/${esc(ind.id)}">${esc(ind.name)} model</a> <a class="ds-btn ds-btn--ghost" href="#industry">All models</a></p>`;
  if (!s) return `<article class="ds-card ind-head" id="ind-detail"><span class="ds-eyebrow">${esc(ind.group)} · Workday solution</span><h2>${esc(ind.name)}</h2>
    <p class="desc">The full Workday solution for this industry is being built, one industry at a time.</p>${back}</article>`;
  const rc = Object.fromEntries(ind.recipes.map(r => [r.id, r]));
  const setup = s.components.filter(c => c.kind === 'setup'), proof = s.components.filter(c => c.kind === 'proof');
  return `<article class="ds-card ind-head" id="ind-detail"><span class="ds-eyebrow">${esc(ind.group)} · ${esc(ind.name)} · Workday solution</span>
    <h2>${esc(s.name)}</h2><p>${esc(s.summary)}</p>
    <p class="desc">${s.counts.components} components, ${s.counts.files} load files, ${s.counts.lines} rows. Company names, addresses and IDs are invented. Build it in the order below: each step names the Workday tables it fills, the business processes and security domains it touches, and how it goes in.</p>
    <ul class="ind-scn">${s.scenario.map(x => `<li>${esc(x)}</li>`).join('')}</ul>${back}</article>
    <h2>How each piece goes in</h2><div class="ind-methods">${Object.entries(S.methods).map(([k, v]) => `<p><span class="pill ind-m ind-m--${esc(k)}">${esc(METHOD_LABEL[k] || k)}</span> ${esc(v)}</p>`).join('')}</div>
    <h2>Build plan</h2><div class="ind-comps">${setup.map(component).join('')}</div>
    <h2>Proof data</h2><p class="desc">A few invented customers, contracts and projects so every proof report has something to show. In production the integrations create these.</p>
    <div class="ind-comps">${proof.map(component).join('')}</div>
    <h2>Recipe cards, built</h2><p class="desc">How each recipe card in the ${esc(ind.name.toLowerCase())} model runs in this build.</p>
    <div class="ind-comps">${Object.entries(s.recipes).map(([id, r]) => `<article class="ds-card ind-comp"><span class="ind-rc">${esc(id)}</span><div>
      <h3>${esc(rc[id]?.title || id)} ${rc[id] ? dpill(rc[id].d) : ''}</h3><p>${esc(r.how)}</p>
      <dl class="ind-dl-grid"><dt>Business processes</dt><dd>${bpLinks(r.bps)}</dd><dt>Workday tables</dt><dd>${r.tables.map(tableLink).join(' ')}</dd></dl></div></article>`).join('')}</div>`;
}

function render(arg = '') {
  const [id, sub] = arg.split('/');
  const el = $('#v-industry');
  el.innerHTML = `<section class="ds-hero hub-hero ds-sec--build"><span class="ds-eyebrow">Build · Industry models</span>
      <h1 class="ds-title">Which finance data model fits which industry</h1>
      <p class="ds-lede">${F.industries.length - 1} industry models and a generic baseline. Each answers the same eight finance decisions and names the signature accounts, worktags, books, recipe cards and accelerators a Financial Data Model built for that industry carries.</p></section>
    ${id ? detail(id, sub) : ''}
    <div class="ds-callout"><p><b>How to use it.</b> Pick the model closest to the business, start from its chart and worktag spine, then add what its sub-sector needs. To see which model a tenant is already shaped for, summarise its FDM into a profile and run <span class="mono">industry/score.py</span> on it. That runs privately, because the profile is tenant data, and it reports the fit and what is missing for every model. Industries marked <b>Full Workday solution</b> also carry a complete, buildable Workday setup for an invented company, with every load file.</p></div>
    <h2>Eight decisions every finance team answers</h2><p class="desc">The questions are the same in every industry; the answers differ. Numbers on accounts, worktags and recipe cards show which decision they serve.</p>
    ${decisionsGrid(null)}
    <h2>Industry models</h2>${cards()}`;
  if (id) el.querySelector('#ind-detail')?.scrollIntoView({ block: 'start' });
  else if (el.getBoundingClientRect().top < 0) el.scrollIntoView({ block: 'start' });
}

async function open(arg) {
  const el = $('#v-industry');
  try { [F, S] = await Promise.all([F || load(), (S && !S.error) ? S : loadSolutions().catch(e => ({ error: e.message }))]); } catch (e) { el.innerHTML = `<p class="desc">Couldn't load the industry models (${esc(e.message)}). Reload the page to try again.</p>`; return; }
  render(arg || '');
}

registerView({ id: 'industry', label: 'Industry models', route: (arg, hash) => { routed = true; return open(hash.split('/').slice(1).join('/')); } });
// Needs only its JSON, not DuckDB, so it renders as soon as it is opened (as the Operating model page does).
let routed = false;
const now = () => { if (routed) return; const h = decodeURIComponent(location.hash.slice(1)); const i = h.indexOf('/'); const v = i < 0 ? h : h.slice(0, i); if (v === 'industry') open(i < 0 ? '' : h.slice(i + 1)); };
window.addEventListener('hashchange', now);
now();
