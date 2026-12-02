// IND-001: the Industry models page (#industry). Industry Financial Data Model frameworks: the eight decisions every
// finance team answers, and per industry the answers, signature accounts, worktag spine, books, recipe cards and
// accelerators, with sub-sector models (insurance has five). Data: industry/frameworks.json, built by industry/build.py.
// Public page (SEC-003): framework content only. Scoring a tenant runs privately with industry/score.py.
// #industry/<industry id>[/<sub-sector id>] opens one model.
import { $, esc, registerView } from './core.js';

let F = null, loading = null;
const load = () => loading ||= fetch(new URL('../industry/frameworks.json', import.meta.url))
  .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
  .catch(e => { loading = null; throw e; });

const dname = id => F.decisions.find(d => d.id === id)?.name || id;
const num = id => id.slice(1).padStart(2, '0');
const dpill = id => `<span class="pill ind-d" title="${esc(dname(id))}">${num(id)}</span>`;

function decisionsGrid(answers) {
  return `<div class="ind-decisions">${F.decisions.map(d => `<article class="ds-card ind-dec">
    <span class="ind-num">${num(d.id)}</span><div><h3>${esc(d.name)}</h3><p class="desc">${esc(d.question)}</p>
    ${answers ? `<p class="ind-ans">${esc(answers[d.id])}</p>` : ''}</div></article>`).join('')}</div>`;
}

function cards() {
  const groups = [...new Set(F.industries.map(i => i.group))];
  return groups.map(g => `<h3 class="ind-group">${esc(g)}</h3><div class="ind-cards">${F.industries.filter(i => i.group === g).map(i => `
    <a class="ds-card ind-card" href="#industry/${esc(i.id)}"><h3>${esc(i.name)}</h3><p>${esc(i.summary)}</p>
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
  const sub = ind.sub_sectors.find(s => s.id === subId);
  const subNav = ind.sub_sectors.length ? `<h2>${esc(ind.name)} sub-sector models</h2><div class="ds-segmented ind-seg" role="group" aria-label="Sub-sector">
    <a class="${sub ? '' : 'on'}" href="#industry/${esc(ind.id)}"${sub ? '' : ' aria-current="true"'}>Common to all</a>${ind.sub_sectors.map(s => `<a class="${s === sub ? 'on' : ''}" href="#industry/${esc(ind.id)}/${esc(s.id)}"${s === sub ? ' aria-current="true"' : ''}>${esc(s.name)}</a>`).join('')}</div>` : '';
  const head = `<article class="ds-card ind-head" id="ind-detail"><span class="ds-eyebrow">${esc(ind.group)}${sub ? ' · ' + esc(ind.name) : ''}</span>
    <h2>${esc(sub ? sub.name : ind.name)}</h2><p>${esc(sub ? sub.summary : ind.summary)}</p><p class="desc"><b>Fits.</b> ${esc(ind.fits)}</p>
    <p><a class="ds-btn ds-btn--ghost" href="#industry">All models</a></p></article>`;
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

function render(arg = '') {
  const [id, sub] = arg.split('/');
  const el = $('#v-industry');
  el.innerHTML = `<section class="ds-hero hub-hero ds-sec--build"><span class="ds-eyebrow">Build · Industry models</span>
      <h1 class="ds-title">Which finance data model fits which industry</h1>
      <p class="ds-lede">${F.industries.length - 1} industry models and a generic baseline. Each answers the same eight finance decisions and names the signature accounts, worktags, books, recipe cards and accelerators a Financial Data Model built for that industry carries.</p></section>
    ${id ? detail(id, sub) : ''}
    <div class="ds-callout"><p><b>How to use it.</b> Pick the model closest to the business, start from its chart and worktag spine, then add what its sub-sector needs. To see which model a tenant is already shaped for, summarise its FDM into a profile and run <span class="mono">industry/score.py</span> on it. That runs privately, because the profile is tenant data, and it reports the fit and what is missing for every model.</p></div>
    <h2>Eight decisions every finance team answers</h2><p class="desc">The questions are the same in every industry; the answers differ. Numbers on accounts, worktags and recipe cards show which decision they serve.</p>
    ${decisionsGrid(null)}
    <h2>Industry models</h2>${cards()}`;
  if (id) el.querySelector('#ind-detail')?.scrollIntoView({ block: 'start' });
  else if (el.getBoundingClientRect().top < 0) el.scrollIntoView({ block: 'start' });
}

async function open(arg) {
  const el = $('#v-industry');
  try { F = F || await load(); } catch (e) { el.innerHTML = `<p class="desc">Couldn't load the industry models (${esc(e.message)}). Reload the page to try again.</p>`; return; }
  render(arg || '');
}

registerView({ id: 'industry', label: 'Industry models', route: (arg, hash) => { routed = true; return open(hash.split('/').slice(1).join('/')); } });
// Needs only its JSON, not DuckDB, so it renders as soon as it is opened (as the Operating model page does).
let routed = false;
const now = () => { if (routed) return; const h = decodeURIComponent(location.hash.slice(1)); const i = h.indexOf('/'); const v = i < 0 ? h : h.slice(0, i); if (v === 'industry') open(i < 0 ? '' : h.slice(i + 1)); };
window.addEventListener('hashchange', now);
now();
