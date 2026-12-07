// MAP-013: the explorer's shared core. Views live in explorer/view-*.js and register through registerView();
// explorer/views.js lists them (one line each). The core owns the DuckDB connection, the query helper, the table
// renderer, the provenance badges and URL hash routing (#<view>/<arg>), so a new view never edits this file.

import { SECTIONS, FOLDED, sectionOf, brandMark, siteFooter } from '../design/dist/charts.mjs';

// The laptop viewer serves files; the hosted Worker handles Workday sign-in and private runs.
export const hostedHealth = ['localhost', '127.0.0.1'].includes(location.hostname) && location.port === '4000';
export const tenantHealthHref = hostedHealth ? 'https://workday-data-map.wdmap.workers.dev/health' : '/health';
export const AREA_COLOR = {HR:'var(--hr)',Finance:'var(--fin)',PSA:'var(--psa)',Student:'var(--stu)',Platform:'var(--plat)',Shared:'var(--shared)'};
export const AREA_BLURB = {
  HR:'People, positions, jobs, organizations, pay, time off, recruiting, talent.',
  Finance:'Ledger, companies, cost centers, suppliers, customers, banking, assets.',
  PSA:'Projects, tasks, resource plans, project time and billing.',
  Student:'Higher-education student records (not in scope for the blueprint).',
  Platform:'Security, business process framework, integrations, reporting.',
  Shared:'Lookups and reference values used across areas.'
};
export const $ = s => document.querySelector(s);
export const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
export const status = t => { const el = $('#status'); el.textContent = t; el.classList.toggle('is-error', /^Failed/.test(t)); };

let conn;
export const setConn = c => { conn = c; };
export const getConn = () => conn;
export async function q(sql, params) {
  let res;
  if (params) { const st = await conn.prepare(sql); res = await st.query(...params); await st.close(); }
  else res = await conn.query(sql);
  return res.toArray().map(r => {
    const o = r.toJSON();
    for (const k in o) {
      const v = o[k];
      if (typeof v === 'bigint') o[k] = Number(v);
      else if (v && typeof v === 'object' && typeof v.toArray === 'function') o[k] = Array.from(v.toArray());
    }
    return o;
  });
}

export function dataTable(rows, fmt = {}) {
  if (!rows.length) return '<p class="desc" style="padding:10px">No rows.</p>';
  const cols = Object.keys(rows[0]);
  return `<table class="data"><thead><tr>${cols.map(c=>`<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${
    rows.map(r => `<tr>${cols.map(c => `<td>${fmt[c] ? fmt[c](r[c], r) : esc(Array.isArray(r[c]) ? r[c].join(', ') : r[c])}</td>`).join('')}</tr>`).join('')
  }</tbody></table>`;
}
// The two catalogue panes stack on a phone. Bring the answer into view when it is ready.
export function revealRecord(panel) {
  const heading = panel.querySelector('h2');
  if (!heading || !panel.closest('.view.on') || !matchMedia('(max-width: 860px)').matches) return;
  heading.tabIndex = -1;
  heading.focus({ preventScroll: true });
  heading.scrollIntoView({ block: 'start' });
}
export const tableLink = t => `<a class="tl" href="#tables/${encodeURIComponent(t)}">${esc(t)}</a>`;

// MAP-004: where a row came from and how sure the map is (kb/kb-contract.md section 5).
export const prov = (source, confidence) => source ? `<span class="prov c-${esc(confidence)}" data-source="${esc(source)}" title="source: ${esc(source)} · confidence: ${esc(confidence)}">${esc(source)} · ${esc(confidence)}</span>` : '';
export const GRADE_TEXT = { A: 'every link documented', B: 'operation link documented, another link inferred', C: 'operation link inferred', D: 'no operation link' };
// rows with source + confidence -> one 'source' column holding the badge (render it with RAW_SOURCE)
export const withProv = rows => rows.map(({ source, confidence, ...r }) => ({ ...r, source: prov(source, confidence) }));
export const RAW_SOURCE = { source: v => v };
export const gradeBadge = g => g ? `<span class="grade g-${esc(g)}" title="Evidence grade ${esc(g)}: ${esc(GRADE_TEXT[g] || '')}">${esc(g)}</span>` : '';

/* ---------- view registry and routing ---------- */
const VIEWS = new Map();

/**
 * Register a view. The only call a view makes into the core.
 *   id     the URL hash and the section id (#<id>, <section id="v-<id>">)
 *   label  nav button text; the button and section are created when index.html has none
 *   init   async () => {}: runs once after the data has loaded
 *   route  (arg, hash) => {}: runs when the hash is #<id> or #<id>/<arg>, after init has run
 */
export function registerView(view) {
  if (!view?.id || VIEWS.has(view.id)) throw new Error(`view ${view?.id} is missing an id or registered twice`);
  VIEWS.set(view.id, view);
  // MAP-036: a folded page (FOLDED in charts.mjs) has no button of its own; its parent view links to it.
  if (view.label && !FOLDED[view.id] && !document.querySelector(`#nav button[data-v="${view.id}"]`)) {
    const b = document.createElement('button');
    b.dataset.v = view.id; b.textContent = view.label;
    $('#nav').insertBefore(b, $('#nav [data-theme-toggle]'));
  }
  if (!document.getElementById('v-' + view.id)) {
    const s = document.createElement('section');
    s.className = 'view'; s.id = 'v-' + view.id;
    document.querySelector('main').append(s);
  }
}
export const views = () => [...VIEWS.keys()];

let ready = false;
export async function initViews() {
  // One view failing to load must not stop the others' deep links, so routing starts either way.
  const res = await Promise.allSettled([...VIEWS.values()].map(v => v.init?.()));
  ready = true;
  for (const r of res) if (r.status === 'rejected') console.error(r.reason);
}

export function show(v) {
  document.querySelectorAll('.view').forEach(e => e.classList.toggle('on', e.id === 'v-'+v));
  const tab = FOLDED[v] || v;  // MAP-036: a folded page lights its parent's tab
  document.querySelectorAll('#nav button').forEach(b => b.classList.toggle('on', b.dataset.v === tab));
  syncSections(v);
}

// BRAND-001: two rows of navigation. The top row is the five sections (design/src/charts.mjs SECTIONS), the second
// row the pages of the current section. A view no section claims (a new one, before it is added to SECTIONS)
// shows in every section, so it is never unreachable.
let section = 'map';
// NAV-001: explorer/nav.js adds the section drop-downs and marks the open page; it hooks in here so this file
// never imports it (views import the core, not the other way round).
const navHooks = [];
export const onNav = (f) => { navHooks.push(f); const top = document.getElementById('sections'); if (top?.childElementCount) f(currentView(), top); };
export function syncSections(v) {
  section = sectionOf(v) || section;
  const top = document.getElementById('sections');
  if (top && !top.childElementCount) {
    for (const s of SECTIONS) {
      const b = document.createElement('button');
      b.type = 'button'; b.dataset.s = s.id; b.className = `ds-sec--${s.id}`; b.textContent = s.label; b.title = s.job;
      top.append(b);
    }
    top.addEventListener('click', e => {
      const s = SECTIONS.find(x => x.id === e.target.closest('button')?.dataset.s);
      if (s) location.hash = s.views[0];
    });
  }
  top?.querySelectorAll('button').forEach(b => {
    const on = b.dataset.s === section;
    b.classList.toggle('on', on);
    on ? b.setAttribute('aria-current', 'true') : b.removeAttribute('aria-current');
  });
  document.querySelectorAll('#nav button[data-v]').forEach(b => {
    const s = sectionOf(b.dataset.v);
    b.hidden = !!s && s !== section;
  });
  for (const f of navHooks) f(v, top);
}
// Views that other modules own (procmap.js 'flows', architecture/arch.js 'arch') still get shown here and route themselves.
export function route() {
  const raw = location.hash.slice(1);
  const hash = decodeURIComponent(raw);
  const [v, encodedArg] = raw.split('/');
  const arg = encodedArg === undefined ? undefined : decodeURIComponent(encodedArg);
  const view = v || 'overview';
  show(view);
  const r = VIEWS.get(view)?.route;
  if (r && ready) r(arg, hash);
}
export function startRouting() {
  $('#nav').addEventListener('click', e => { if (e.target.dataset.v) location.hash = e.target.dataset.v; });
  window.addEventListener('hashchange', route);
  const mark = document.querySelector('#brand .ds-brand__mark');
  if (mark) mark.outerHTML = brandMark();
  if (!document.querySelector('.ds-site-footer')) (document.querySelector('.shell') || document.querySelector('main'))?.insertAdjacentHTML('afterend', siteFooter());
  // procmap.js and arch.js add their own tab buttons later; place each new button in its section as it arrives
  new MutationObserver(() => syncSections(currentView())).observe($('#nav'), { childList: true });
  route(); // show the linked view and section now; its data fills in once loaded
}
const currentView = () => decodeURIComponent(location.hash.slice(1)).split('/')[0] || 'overview';

// MAP-025: apps built on Workday (#integrations/apps). The public site shows invented sample apps
// (appmap/sample_apps.json); the local viewer shows the owner's own apps from the private store (APPS_LINKS).
let appsP = null;
const APPS_LOCAL = /^(localhost|127\.0\.0\.1)$/.test(location.hostname);
export function loadApps() {
  return appsP ||= (async () => {
    if (APPS_LOCAL) {
      try { const r = await fetch('private/apps.json'); if (r.ok) return { ...(await r.json()), private: true }; } catch {}
    }
    const r = await fetch(new URL('../appmap/sample_apps.json', import.meta.url));
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return { ...(await r.json()), private: false };
  })().catch(e => { appsP = null; throw e; });
}

