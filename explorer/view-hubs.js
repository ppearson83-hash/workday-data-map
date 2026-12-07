// BRAND-001: the Overview page of the Check, Build, Move and Platform sections. Each lists the modules in that
// section from architecture/modules.json ("section" and "open" on each module), so a new module appears here by
// adding one entry there. Public page (SEC-003): module names, roles and links only, never tenant data.
import { $, esc, hostedHealth, tenantHealthHref, registerView } from './core.js';
import { filterExample, sampleHealthReport } from './view-health-example.js';
import { journeyMethod } from './view-journeys.js';
import { SECTIONS } from '../design/dist/charts.mjs';

const INTRO = {
  check: {
    title: 'Tenant health',
    lede: 'Find the checks that need attention, see why they matter and decide what to fix first. Explore an example below or sign in for your own report.',
    actions: [[hostedHealth ? 'Sign in on the hosted site' : 'Sign in to run checks', tenantHealthHref], ['Browse check definitions', '#health']],
  },
  build: {
    title: 'Design how the work will run',
    lede: 'Explore who handles each step, how teams hand work over, and where automation can help. Then see the data model behind it.',
    actions: [['Explore the role task calendar', '#opmodel/calendar'], ['Browse the blueprints', '#blueprint']],
  },
  move: {
    title: 'Plan what to take out of Workday',
    lede: 'See where Atlas has identified a source for your target fields and which parts still need investigation before a migration.',
    actions: [['Review migration coverage', '#coverage/migration']],
  },
  platform: {
    title: 'See how Tenant Atlas works',
    lede: 'Explore the architecture, query the public catalogue or find out how tenant connections are managed.',
    actions: [['Business systems architecture', '#flows/systems'], ['How Tenant Atlas works', '#arch']],
  },
};

let modules = null;
const load = () => modules ||= fetch(new URL('../architecture/modules.json', import.meta.url))
  .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
  .catch(e => { modules = null; throw e; });

const repoLink = (repo, p) => `${repo}/${/\.[a-z]+$/i.test(p) ? 'blob' : 'tree'}/main/${p.split('/').map(encodeURIComponent).join('/')}`;
// Only links inside this site (#view or /path) are allowed in "open"; tests/test_architecture.py checks the same.
const safeHref = h => /^(#|\/(?!\/))/.test(h) ? h : '';

function card(m, repo, sec) {
  const opens = (m.open || []).map(o => ({ ...o, href: safeHref(o.href) })).filter(o => o.href);
  for (const o of opens) if (o.href === '/health') o.href = tenantHealthHref;
  const links = opens.map((o, i) => `<a class="ds-btn${i ? '' : ' ds-btn--primary'}" href="${esc(o.href)}">${esc(o.label)}</a>`);
  const doc = m.docs || m.paths?.[0];
  const reference = doc ? `<a href="${esc(repoLink(repo, doc))}" rel="noopener">Read the project documentation</a>` : '';
  const wip = m.status === 'in_review' ? ' <span class="ds-badge ds-badge--warning">In review</span>' : '';
  return `<article class="ds-module ds-sec--${esc(sec)}" data-id="${esc(m.id)}">
    <h3>${esc(m.name)}${wip}</h3><p>${esc(m.summary)}</p>
    ${links.length ? `<div class="ds-module__links">${links.join('')}</div>` : ''}
    <details class="ds-reference"><summary>Implementation details</summary>
      ${m.does?.length ? `<ul>${m.does.slice(0, 3).map(d => `<li>${esc(d)}</li>`).join('')}</ul>` : ''}
      ${reference}</details></article>`;
}

async function render(id) {
  const el = $('#v-' + id);
  if (el.dataset.done) return;
  const sec = SECTIONS.find(s => s.id === id);
  let A;
  try { A = await load(); } catch (e) { el.innerHTML = `<p class="desc">Couldn't load the module list (${esc(e.message)}). Reload the page to try again.</p>`; return; }
  const mods = A.modules.filter(m => m.section === id);
  const intro = INTRO[id];
  el.innerHTML = `<header class="${id === 'check' ? 'ds-hero hub-hero' : 'trail-hero'} ds-sec--${esc(id)}">
      <span class="ds-eyebrow">${esc(sec.label)}</span><h1 class="${id === 'check' ? 'ds-title' : ''}">${esc(intro.title)}</h1><p class="${id === 'check' ? 'ds-lede' : ''}">${esc(intro.lede)}</p>
      <div class="hub-intro-actions">${intro.actions.map(([label, href], i) => `<a class="ds-btn${i ? '' : ' ds-btn--primary'}" href="${esc(href)}">${esc(label)}</a>`).join('')}</div>
    </header>
    ${id === 'build' ? `<section class="journey-picker"><h2>Follow a business journey</h2><div class="ds-grid ds-grid--2">
      <article class="ds-card"><h3><a href="#opmodel/journey:onboarding">Get a new starter ready for day one</a></h3><p>Trace an accepted offer through HR, payroll and IT.</p></article>
      <article class="ds-card"><h3><a href="#opmodel/journey:delivery">From opportunity to an authorised, staffed start</a></h3><p>Follow a soft booking through contract approval, a limited start at risk or a decision to hold.</p></article>
      </div><p><a href="#flows/workshop">Explore role workshops for all seven value chains</a></p>${journeyMethod()}</section>` : ''}
    ${id === 'check' ? sampleHealthReport() : ''}
    <h2 class="hub-section-title">Tools and reference</h2>
    <div class="hub-grid">${mods.map(m => card(m, A.repo, id)).join('')}</div>`;
  if (id === 'check') el.onclick = filterExample;
  el.dataset.done = '1';
}

const HUBS = ['check', 'build', 'move', 'platform'];
for (const id of HUBS) registerView({ id, route: () => render(id) });
// These pages need only modules.json, not DuckDB, so they render as soon as they are opened (like arch.js),
// without waiting for the data to load, and still work if it fails.
const now = () => { const v = location.hash.slice(1).split('/')[0]; if (HUBS.includes(v)) render(v); };
window.addEventListener('hashchange', now);
now();
