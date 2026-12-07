// IND-001: the Industry models page (#industry). Industry Financial Data Model frameworks: the eight decisions every
// finance team answers, and per industry the answers, signature accounts, worktag spine, books, recipe cards and
// accelerators, with sub-sector models (insurance has five). Data: industry/frameworks.json, built by industry/build.py.
// Public page (SEC-003): framework content only. Scoring a tenant runs privately with industry/score.py.
// #industry/<industry id>[/<sub-sector id>] opens one model.
// IND-003: #industry/<industry id>[/<sub-sector id>]/solution opens a full Workday solution (industry/published/<key>.json,
// key = industry or industry-subsector, built by industry/solutions.py): every component in build order with the
// tables, business processes and security domains it touches, how it goes in, its buildability report, and its load
// files (invented companies and IDs) to download. One file per solution, so the page asks for each one (HEAD).
import { $, esc, registerView, tableLink } from './core.js';

let F = null, loading = null, HAVE = null, probing = null;
const SOL = {};
const getJson = rel => fetch(new URL(rel, import.meta.url)).then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); });
const load = () => loading ||= getJson('../industry/frameworks.json').catch(e => { loading = null; throw e; });
const solKey = (id, sub) => sub ? `${id}-${sub}` : id;
const solRel = k => `../industry/published/${k}.json`;
const allKeys = () => F.industries.flatMap(i => [i.id, ...i.sub_sectors.map(s => solKey(i.id, s.id))]);
const probeAll = () => probing ||= Promise.all(allKeys().map(k => fetch(new URL(solRel(k), import.meta.url), { method: 'HEAD' })
  .then(r => [k, r.ok], () => [k, false]))).then(e => { HAVE = Object.fromEntries(e); });
const has = k => !!HAVE?.[k];
const anyFor = ind => has(ind.id) || ind.sub_sectors.some(s => has(solKey(ind.id, s.id)));
const getSolution = k => SOL[k] && !SOL[k].error ? Promise.resolve(SOL[k])
  : getJson(solRel(k)).then(j => (SOL[k] = j), e => (SOL[k] = { error: e.message }));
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
    ${anyFor(i) ? '<p class="ind-subs"><span class="pill ind-m ind-m--api">Full Workday solution</span></p>' : ''}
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

function detail(id, subId, third) {
  const ind = F.industries.find(i => i.id === id);
  if (!ind) return `<p class="desc">No industry model called ${esc(id)}. <a href="#industry">See all models</a>.</p>`;
  if (subId === 'solution') return solutionView(ind, null);
  const sub = ind.sub_sectors.find(s => s.id === subId);
  if (sub && third === 'solution') return solutionView(ind, sub);
  const subNav = ind.sub_sectors.length ? `<h2 id="ind-subnav">${esc(ind.name)} sub-sector models</h2><div class="ds-segmented ind-seg" role="group" aria-label="Sub-sector">
    <a class="${sub ? '' : 'on'}" href="#industry/${esc(ind.id)}"${sub ? '' : ' aria-current="true"'}>Common to all</a>${ind.sub_sectors.map(s => `<a class="${s === sub ? 'on' : ''}" href="#industry/${esc(ind.id)}/${esc(s.id)}"${s === sub ? ' aria-current="true"' : ''}>${esc(s.name)}</a>`).join('')}</div>` : '';
  const head = `<article class="ds-card ind-head" id="ind-detail"><span class="ds-eyebrow">${esc(ind.group)}${sub ? ' · ' + esc(ind.name) : ''}</span>
    <h2>${esc(sub ? sub.name : ind.name)}</h2><p>${esc(sub ? sub.summary : ind.summary)}</p><p class="desc"><b>Fits.</b> ${esc(ind.fits)}</p>
    <p class="ds-row">${has(solKey(ind.id, sub?.id)) ? `<a class="ds-btn ds-btn--primary" href="#industry/${esc(ind.id)}${sub ? '/' + esc(sub.id) : ''}/solution">Open the full Workday solution</a>` : '<span class="desc">Full Workday solution: being built, one industry at a time.</span>'} <a class="ds-btn ds-btn--ghost" href="#industry">All models</a></p></article>`;
  if (sub) {
    return `${subNav}${head}
      <h2>What ${esc(sub.name)} adds</h2><p class="desc">On top of the ${esc(ind.name.toLowerCase())} accounts, worktags, books and recipes, which still apply.</p>
      ${sub.accounts.length ? table(['Signature account', 'Decision'], sub.accounts.map(a => `<tr><td>${esc(a.name)}</td><td>${dpill(a.d)} ${esc(dname(a.d))}</td></tr>`)) : ''}
      <h3>Signature worktags</h3>${spine(sub.worktags)}
      <h3>Recipe cards</h3>${recipes(sub.recipes)}`;
  }
  return `${subNav}${head}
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

function component(c, methods) {
  return `<article class="ds-card ind-comp" id="sol-${esc(c.id)}"><span class="ind-num">${String(c.n).padStart(2, '0')}</span><div>
    <h3>${esc(c.title)} <span class="pill ind-m ind-m--${esc(c.method)}" title="${esc(methods[c.method] || '')}">${esc(METHOD_LABEL[c.method] || c.method)}</span>${c.kind === 'proof' ? ' <span class="pill">Proof data</span>' : ''} ${c.decisions.map(dpill).join(' ')}</h3>
    <p>${esc(c.what)}</p>
    <dl class="ind-dl-grid">
      ${c.tables.length ? `<dt>Workday tables</dt><dd>${c.tables.map(tableLink).join(' ')}</dd>` : ''}
      ${c.bps.length ? `<dt>Business processes</dt><dd>${bpLinks(c.bps)}</dd>` : ''}
      ${c.domains.length ? `<dt>Security domains</dt><dd>${domLinks(c.domains)}</dd>` : ''}
      ${c.operation ? `<dt>Load operation</dt><dd>${[].concat(c.operation).map(o => `<span class="mono">${esc(o)}</span>`).join(' ')}</dd>` : ''}
      ${c.tb ? `<dt>Tenant Build step</dt><dd><span class="mono">${esc(c.tb)}</span></dd>` : ''}
    </dl>${c.files.map(fileBlock).join('')}</div></article>`;
}

// IND-004: the buildability check industry/validate.py ran when the solution was built. The build fails on any gap,
// so a published solution always shows none; notes are things a builder should know.
function checkView(s) {
  const v = s.validation;
  if (!v) return '';
  const n = v.checked, pre = Object.entries(s.prerequisites || {});
  const stat = (k, label) => `<div class="ind-stat"><b>${Number(n[k]) || 0}</b><span>${esc(label)}</span></div>`;
  return `<h2>Can it be built?</h2><article class="ds-card ind-check" id="sol-check">
    <p>${v.gaps.length ? `<span class="pill ind-bad">${v.gaps.length} gaps</span>` : '<span class="pill ind-ok">Buildable</span>'} Every component was checked against the Atlas catalog when this page was built: its tables and fields exist, every value that points at another object points at something built earlier or listed below as a prerequisite, it has a real write operation or is a step a person does, its security domains are granted, and the files Tenant Build loads pass its own template reader row by row.</p>
    <div class="ind-stats">${stat('components', 'components')}${stat('tables', 'tables')}${stat('fields', 'fields mapped')}${stat('relationships', 'relationships followed')}${stat('operations', 'write operations')}${stat('domains', 'domains granted')}${stat('business_processes', 'business processes')}${stat('dry_run_rows', 'rows dry-run in Tenant Build')}</div>
    ${v.gaps.length ? `<h3>Gaps</h3><ul>${v.gaps.map(g => `<li>${esc(g)}</li>`).join('')}</ul>` : ''}
    ${pre.length ? `<h3>Before you start</h3><p class="desc">What the tenant must already have: Workday delivers most of it; the rest is created first.</p>${table(['Object', 'Who provides it'], pre.map(([t, w]) => `<tr><td>${tableLink(t)}</td><td>${esc(w)}</td></tr>`))}` : ''}
    ${(v.coverage || []).length ? `<h3>What it covers</h3><p class="desc">Every solution covers the same finance and HR areas, or says why one does not apply.</p>${table(['Area', 'Built by'], v.coverage.map(c => `<tr><td><span class="mono">${esc(c.id)}</span> ${esc(c.name)}</td><td>${c.by.length ? c.by.map(id => `<span class="mono">${esc(id)}</span>`).join(' ') : `<em>Not applicable:</em> ${esc(c.not_applicable || '')}`}</td></tr>`))}` : ''}
    ${v.notes.length ? `<details><summary>${v.notes.length} notes for the builder</summary><ul>${v.notes.map(g => `<li>${esc(g)}</li>`).join('')}</ul></details>` : ''}
  </article>`;
}

function solutionView(ind, sub) {
  const k = solKey(ind.id, sub?.id), s = has(k) ? SOL[k] : null;
  const label = sub ? `${ind.name} · ${sub.name}` : ind.name;
  const back = `<p><a class="ds-btn ds-btn--ghost" href="#industry/${esc(ind.id)}${sub ? '/' + esc(sub.id) : ''}">${esc(label)} model</a> <a class="ds-btn ds-btn--ghost" href="#industry">All models</a></p>`;
  if (s?.error) return `<article class="ds-card ind-head" id="ind-detail"><p class="desc">Couldn't load this solution (${esc(s.error)}). Reload the page to try again.</p>${back}</article>`;
  if (!s) return `<article class="ds-card ind-head" id="ind-detail"><span class="ds-eyebrow">${esc(ind.group)} · Workday solution</span><h2>${esc(ind.name)}</h2>
    <p class="desc">The full Workday solution for this industry is being built, one industry at a time.</p>${back}</article>`;
  const rc = Object.fromEntries([...ind.recipes, ...(sub?.recipes || [])].map(r => [r.id, r]));
  const setup = s.components.filter(c => c.kind === 'setup'), proof = s.components.filter(c => c.kind === 'proof');
  return `<article class="ds-card ind-head" id="ind-detail"><span class="ds-eyebrow">${esc(ind.group)} · ${esc(label)} · Workday solution</span>
    <h2>${esc(s.name)}</h2><p>${esc(s.summary)}</p>
    <p class="desc">${s.counts.components} components, ${s.counts.files} load files, ${s.counts.lines} rows. Company names, addresses and IDs are invented. Build it in the order below: each step names the Workday tables it fills, the business processes and security domains it touches, and how it goes in.</p>
    <ul class="ind-scn">${s.scenario.map(x => `<li>${esc(x)}</li>`).join('')}</ul>${back}</article>
    <h2>How each piece goes in</h2><div class="ind-methods">${Object.entries(s.methods).map(([k, v]) => `<p><span class="pill ind-m ind-m--${esc(k)}">${esc(METHOD_LABEL[k] || k)}</span> ${esc(v)}</p>`).join('')}</div>
    ${checkView(s)}
    <h2>Build plan</h2><div class="ind-comps">${setup.map(c => component(c, s.methods)).join('')}</div>
    <h2>Proof data</h2><p class="desc">A few invented customers, contracts, projects, positions and workers so every proof report has something to show. In production the integrations and hiring create these.</p>
    <div class="ind-comps">${proof.map(c => component(c, s.methods)).join('')}</div>
    <h2>Recipe cards, built</h2><p class="desc">How each recipe card in the ${esc(ind.name.toLowerCase())} model runs in this build.</p>
    <div class="ind-comps">${Object.entries(s.recipes).map(([id, r]) => `<article class="ds-card ind-comp"><span class="ind-rc">${esc(id)}</span><div>
      <h3>${esc(rc[id]?.title || id)} ${rc[id] ? dpill(rc[id].d) : ''}</h3><p>${esc(r.how)}</p>
      <dl class="ind-dl-grid"><dt>Business processes</dt><dd>${bpLinks(r.bps)}</dd><dt>Workday tables</dt><dd>${r.tables.map(tableLink).join(' ')}</dd></dl></div></article>`).join('')}</div>`;
}

function render(arg = '') {
  const [id, sub, third] = arg.split('/');
  const el = $('#v-industry');
  el.innerHTML = `<section class="ds-hero hub-hero ds-sec--build"><span class="ds-eyebrow">Build · Industry models</span>
      <h1 class="ds-title">Which finance data model fits which industry</h1>
      <p class="ds-lede">${F.industries.length - 1} industry models and a generic baseline. Each answers the same eight finance decisions and names the signature accounts, worktags, books, recipe cards and accelerators a Financial Data Model built for that industry carries.</p></section>
    ${id ? detail(id, sub, third) : ''}
    <div class="ds-callout"><p><b>How to use it.</b> Pick the model closest to the business, start from its chart and worktag spine, then add what its sub-sector needs. To see which model a tenant is already shaped for, summarise its FDM into a profile and run <span class="mono">industry/score.py</span> on it. That runs privately, because the profile is tenant data, and it reports the fit and what is missing for every model. Industries marked <b>Full Workday solution</b> also carry a complete, buildable Workday setup for an invented company, with every load file.</p></div>
    <h2>Eight decisions every finance team answers</h2><p class="desc">The questions are the same in every industry; the answers differ. Numbers on accounts, worktags and recipe cards show which decision they serve.</p>
    ${decisionsGrid(null)}
    <h2>Industry models</h2>${cards()}`;
  // Scroll to the sub-sector choices when there are some, so switching sub-sector keeps them in view.
  if (id) (el.querySelector('#ind-subnav') || el.querySelector('#ind-detail'))?.scrollIntoView({ block: 'start' });
  else if (el.getBoundingClientRect().top < 0) el.scrollIntoView({ block: 'start' });
}

async function open(arg) {
  const el = $('#v-industry');
  try { F = F || await load(); await probeAll(); } catch (e) { el.innerHTML = `<p class="desc">Couldn't load the industry models (${esc(e.message)}). Reload the page to try again.</p>`; return; }
  const [id, a, b] = (arg || '').split('/');
  const k = a === 'solution' ? id : b === 'solution' ? solKey(id, a) : null;
  if (k && has(k)) await getSolution(k);
  render(arg || '');
}

registerView({ id: 'industry', label: 'Industry models', route: (arg, hash) => { routed = true; return open(hash.split('/').slice(1).join('/')); } });
// Needs only its JSON, not DuckDB, so it renders as soon as it is opened (as the Operating model page does).
let routed = false;
const now = () => { if (routed) return; const h = decodeURIComponent(location.hash.slice(1)); const i = h.indexOf('/'); const v = i < 0 ? h : h.slice(0, i); if (v === 'industry') open(i < 0 ? '' : h.slice(i + 1)); };
window.addEventListener('hashchange', now);
now();
