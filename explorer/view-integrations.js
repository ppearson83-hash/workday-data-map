// INT-036: the Integration types page (#integrations). Every kind of Workday integration (EIB, Core Connector,
// Cloud Connect, Studio, Document Transformation, bank and statutory connectors), how to recognise it on an integration
// system, and what it maps to. Data: integrations/families.json (our own catalogue). Public page (SEC-003): types
// only. A customer's own integrations are listed by integrations/build.py in the private store, never here.
// #integrations/<family id> opens one type.
import { $, esc, dataTable, registerView } from './core.js';
import { insight } from '../design/dist/charts.mjs';

let F = null, loading = null;
const load = () => loading ||= fetch(new URL('../integrations/families.json', import.meta.url))
  .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
  .catch(e => { loading = null; throw e; });

const rule = r => [
  r.template && r.template !== '.' ? `template matches <code>${esc(r.template)}</code>` : '',
  r.category ? `template category <b>${esc(r.category)}</b>` : '',
  r.direction ? `${esc(r.direction)}` : '',
  r.has_operations ? 'lists web service operations' : '',
  r.transformation ? `transformation type <b>${esc(r.transformation)}</b>` : '',
].filter(Boolean).join(', ') || 'any other delivered template';

function card(f, open) {
  return `<article class="ds-card int-card${open ? ' on' : ''}" id="int-${esc(f.id)}">
    <span class="ds-eyebrow">${esc(f.group)}</span>
    <h3><a href="#integrations/${esc(f.id)}">${esc(f.name)}</a></h3>
    <p><b>Maps to.</b> ${esc(f.maps_to)}</p>
    <dl class="int-dl">
      <dt>Data comes from</dt><dd>${esc(f.source_kind)}</dd>
      <dt>Runs as</dt><dd>${esc(f.runs_as)}</dd>
      <dt>How to recognise it</dt><dd>${rule(f.recognise)}</dd>
      ${f.pattern ? `<dt>Engine pattern</dt><dd><code>${esc(f.pattern)}</code></dd>` : ''}
    </dl></article>`;
}

// MAP-025: apps built on Workday (#integrations/apps). The public site shows invented sample apps
// (appmap/sample_apps.json); the local viewer shows the owner's own apps from the private store (APPS_LINKS).
let appsP = null;
const LOCAL = /^(localhost|127\.0\.0\.1)$/.test(location.hostname);
export function loadApps() {
  return appsP ||= (async () => {
    if (LOCAL) {
      try { const r = await fetch('private/apps.json'); if (r.ok) return { ...(await r.json()), private: true }; } catch {}
    }
    const r = await fetch(new URL('../appmap/sample_apps.json', import.meta.url));
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return { ...(await r.json()), private: false };
  })().catch(e => { appsP = null; throw e; });
}

async function openApps(el) {
  el.innerHTML = '<p class="desc">Loading apps…</p>';
  let A;
  try { A = await loadApps(); } catch (e) { el.innerHTML = `<p class="desc">Could not load the apps (${esc(e.message)}).</p>`; return; }
  const byApp = a => A.links.filter(l => l.app_id === a.app_id);
  const tbl = t => `<a class="pill" href="#tables/${encodeURIComponent(t)}">${esc(t)}</a>`;
  const rows = A.apps.map(a => {
    const ls = byApp(a), tables = [...new Set(ls.flatMap(l => l.tables))].sort();
    const un = A.unresolved.filter(u => u.app_id === a.app_id);
    return `<article class="ds-card int-card" id="app-${esc(a.app_id)}">
      <span class="ds-eyebrow">${esc(a.kind)} · version ${esc(a.version || '?')} · built ${esc(a.build_date || '?')}</span>
      <h3>${esc(a.name)}</h3>
      <div class="tablewrap">${dataTable([
        ...ls.map(l => ({ call: l.call, operation: l.op, confidence: l.confidence, where: `${l.file}:${l.line}` })),
        ...un.map(u => ({ call: u.call, operation: 'not in the catalog', confidence: '', where: `${u.file}:${u.line}` }))],
        { call: v => `<span class="mono">${esc(v)}</span>`, operation: v => `<span class="mono">${esc(v)}</span>`, where: v => `<span class="mono">${esc(v)}</span>` })}</div>
      <p><b>Tables it reads or writes.</b> ${tables.map(tbl).join(' ') || 'none mapped'}</p></article>`;
  }).join('');
  el.innerHTML = `<section class="ds-hero hub-hero ds-sec--map"><span class="ds-eyebrow">Map · Integration types · Apps</span><h1 class="ds-title">Apps built on Workday</h1></section>
    ${insight({ status: A.private ? 'warn' : 'info', title: A.private ? 'Your own apps (private, this computer only)' : 'Invented sample apps',
      found: `${A.apps.length} apps call ${new Set(A.links.map(l => l.op)).size} operations that reach ${A.tables.length} tables; ${A.unresolved.length} calls name no operation in the catalog.`,
      why: 'When a table or operation changes, these are the apps to retest.',
      todo: A.private ? 'This list comes from the private store and never reaches the public site.'
        : 'A customer\'s own Extend and integration apps are its own configuration, so they stay private. Run appmap/apps.py capture and scan against a signed-in Workday Developer CLI, then npm run local with APPS_LINKS set to see yours here.' })}
    <p><a href="#integrations">All integration types</a></p><div class="int-grid">${rows}</div>`;
}

async function open(arg) {
  const el = $('#v-integrations');
  if (arg === 'apps') return openApps(el);
  if (!F) {
    el.innerHTML = '<p class="desc">Loading integration types…</p>';
    try { F = (await load()).families; } catch (e) { el.innerHTML = `<p class="desc">Could not load the integration types (${esc(e.message)}).</p>`; return; }
  }
  const groups = [...new Set(F.map(f => f.group))];
  el.innerHTML = `<section class="ds-hero hub-hero ds-sec--map"><span class="ds-eyebrow">Map · Integration types</span><h1 class="ds-title">Integration types</h1></section>
    ${insight({ status: 'info', title: 'What each kind of Workday integration maps to',
      found: `${F.length} integration types in ${groups.length} groups: the tools you build with (EIB, Studio, Document Transformation), delivered connectors and Cloud Connect packages.`,
      why: 'The type tells you where the data comes from (a custom report, web service operations or a delivered connector) and so which tables, business processes and security domains an integration touches.',
      todo: 'Open a type to see how to recognise it on an integration system. A customer\'s own integrations are listed privately from a tenant capture, with each one\'s operations, tables, account and version.' })}
    ${groups.map(g => `<h2>${esc(g)}</h2><div class="int-grid">${F.filter(f => f.group === g).map(f => card(f, f.id === arg)).join('')}</div>`).join('')}`;
  if (arg) document.getElementById('int-' + arg)?.scrollIntoView({ block: 'start' });
}

registerView({ id: 'integrations', label: 'Integrations', route: (arg) => { routed = true; return open(arg); } });
// Needs only its JSON, not DuckDB (like the operating model page): renders as soon as it is opened.
let routed = false;
const now = () => { if (routed) return; let h; try { h = decodeURIComponent(location.hash.slice(1)); } catch { return; } const [v, arg] = h.split('/'); if (v === 'integrations') open(arg); };
window.addEventListener('hashchange', now);
now();
