// BRAND-001: the Overview page of the Check, Build, Move and Platform sections. Each lists the modules in that
// section from architecture/modules.json ("section" and "open" on each module), so a new module appears here by
// adding one entry there. Public page (SEC-003): module names, roles and links only, never tenant data.
import { $, esc, registerView } from './core.js';
import { SECTIONS } from '../design/dist/charts.mjs';

const LEDE = {
  check: 'Read a Workday tenant and say what is healthy, what is risky and what it costs. Each check runs as the signed-in person, read-only, and keeps its results private to them.',
  build: 'Blueprints for free-to-run HR, Finance and PSA systems built from the map: one shared core schema, working apps, an integration engine and a tool that configures a sandbox from code.',
  move: 'Leave Workday with your data and your processes. Data goes through one staging contract, then an adapter for each target, with a report of what could not be mapped.',
  platform: 'How the pieces fit, how AI agents connect, and how this site signs in to a tenant. Start with the architecture map.',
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
  const links = opens.map((o, i) => `<a class="ds-btn${i ? '' : ' ds-btn--primary'}" href="${esc(o.href)}">${esc(o.label)}</a>`);
  const doc = m.docs || m.paths?.[0];
  if (doc) links.push(`<a class="ds-btn ds-btn--ghost" href="${esc(repoLink(repo, doc))}" rel="noopener">Code and docs</a>`);
  const where = opens.length ? '' : '<span class="ds-module__where">Runs privately against a tenant; nothing from it is published here.</span>';
  const wip = m.status === 'in_review' ? ' <span class="ds-badge ds-badge--warning">In review</span>' : '';
  return `<article class="ds-module ds-sec--${esc(sec)}" data-id="${esc(m.id)}">
    <h3>${esc(m.name)}${wip}</h3><p>${esc(m.summary)}</p>
    ${m.does?.length ? `<ul>${m.does.slice(0, 3).map(d => `<li>${esc(d)}</li>`).join('')}</ul>` : ''}
    ${where}<div class="ds-module__links">${links.join('')}</div></article>`;
}

async function render(id) {
  const el = $('#v-' + id);
  if (el.dataset.done) return;
  const sec = SECTIONS.find(s => s.id === id);
  let A;
  try { A = await load(); } catch (e) { el.innerHTML = `<p class="desc">Couldn't load the module list (${esc(e.message)}). Reload the page to try again.</p>`; return; }
  const mods = A.modules.filter(m => m.section === id);
  el.innerHTML = `<section class="ds-hero hub-hero ds-sec--${esc(id)}">
      <span class="ds-eyebrow">${esc(sec.label)}</span><h1 class="ds-title">${esc(sec.job)}</h1><p class="ds-lede">${esc(LEDE[id])}</p></section>
    <div class="hub-grid">${mods.map(m => card(m, A.repo, id)).join('')}</div>`;
  el.dataset.done = '1';
}

const HUBS = ['check', 'build', 'move', 'platform'];
for (const id of HUBS) registerView({ id, route: () => render(id) });
// These pages need only modules.json, not DuckDB, so they render as soon as they are opened (like arch.js),
// without waiting for the data to load, and still work if it fails.
const now = () => { const v = location.hash.slice(1).split('/')[0]; if (HUBS.includes(v)) render(v); };
window.addEventListener('hashchange', now);
now();
