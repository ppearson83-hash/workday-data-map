// NAV-001/NAV-002: finding things. Every way in is built from the one list in design/src/charts.mjs (SECTIONS, PAGES,
// FOLDED, EXTRAS), so a new page shows up in every one of them:
//   1. Side rail and breadcrumb: the current section's pages beside the page (a "pages" bar on phones), folded pages
//      under their parent, the section's extra links after them; a breadcrumb above the page says where you are.
//   2. "Find a page" (press / or Ctrl+K): search pages, map layers, modules and table names.
//   3. All pages (#sitemap): every section and page on one screen, linked from the footer and the find box.
// Public page (SEC-003): page names and descriptions only. Table names come from the public catalogue in DuckDB.
import { $, esc, q, getConn, registerView, onNav } from './core.js';
import { SECTIONS, PAGES, FOLDED, siteIndex, sectionOf } from '../design/dist/charts.mjs';

// Explorer pages are hash links on this document; other pages keep their path.
const localHref = (p) => (p.view ? '#' + p.view : p.href.replace(/^\/#/, '#'));
const INDEX = siteIndex().map((p) => ({ ...p, href: localHref(p) }));
const secOf = (id) => SECTIONS.find((s) => s.id === id);

/* ---------- 1. side rail and breadcrumb (NAV-002) ---------- */
// The current section's pages sit in a rail beside the page (a "pages" bar on narrow screens), in SECTIONS order.
// A folded page (FOLDED) is listed under its parent, and the section's EXTRAS (deep links, sign-in pages) follow.
// Everything comes from SECTIONS, PAGES, FOLDED and EXTRAS, so a page added there shows up here with no other edit.
const orderOf = (v) => { for (const s of SECTIONS) { const i = s.views.indexOf(v); if (i >= 0) return SECTIONS.indexOf(s) * 100 + i; } return 9999; };
const childrenOf = (parent) => Object.keys(FOLDED).filter((c) => FOLDED[c] === parent).sort((a, b) => orderOf(a) - orderOf(b));
const pageLabel = (v) => PAGES[v]?.label || v;

function buildRail(v) {
  const nav = $('#nav');
  if (!nav) return;
  const sec = secOf(sectionOf(v)) || secOf(sectionOf(FOLDED[v])) || SECTIONS.find((s) => $('#sections button.on')?.dataset.s === s.id) || SECTIONS[0];
  const rail = $('#rail');
  rail?.classList.remove(...SECTIONS.map((s) => 'ds-sec--' + s.id));
  rail?.classList.add('ds-sec--' + sec.id);
  const head = $('#railhead');
  if (head && head.dataset.s !== sec.id) {
    head.dataset.s = sec.id;
    head.innerHTML = `<b>${esc(sec.label)}</b>${esc(sec.job)}`;
  }
  // Folded pages: a short indented list under their parent's button
  const subs = new Map();
  for (const parent of new Set(Object.values(FOLDED))) {
    const pb = nav.querySelector(`button[data-v="${parent}"]`);
    if (!pb) continue;
    let box = nav.querySelector(`.rail-subs[data-parent="${parent}"]`);
    if (!box) {
      box = document.createElement('div');
      box.className = 'rail-subs'; box.dataset.parent = parent;
      box.innerHTML = childrenOf(parent).map((c) => `<a class="rail-sub" href="#${esc(c)}" data-v="${esc(c)}">${esc(pageLabel(c))}</a>`).join('');
    }
    box.hidden = pb.hidden;
    subs.set(parent, box);
    for (const a of box.querySelectorAll('a')) a.dataset.v === v ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current');
  }
  // Rail order follows SECTIONS, in the DOM itself (so Tab and screen readers meet the pages in the order shown):
  // buttons added later by arch.js or registerView move into place, and each folded list sits right after its parent.
  // Nodes move only when out of order, so the #nav MutationObserver in core.js settles after one more pass.
  const want = [];
  const buttons = [...nav.querySelectorAll('button[data-v]')];
  buttons.map((b, i) => [orderOf(b.dataset.v), i, b]).sort((x, y) => x[0] - y[0] || x[1] - y[1])
    .forEach(([, , b]) => { want.push(b); if (subs.has(b.dataset.v)) want.push(subs.get(b.dataset.v)); });
  if (want.some((n, i) => nav.children[i] !== n) || nav.children.length !== want.length) {
    const focused = document.activeElement;
    nav.append(...want);
    if (focused && nav.contains(focused)) focused.focus();
  }
  // Buttons: aria-current on the lit one, the page's blurb as a tooltip
  for (const b of nav.querySelectorAll('button[data-v]')) b.classList.contains('on') ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current');
  // More in this section: EXTRAS (map layers, sign-in pages, the design system), then All pages
  const extras = INDEX.filter((p) => p.section === sec.id && !p.view);
  let more = $('#railmore');
  if (!more) { more = document.createElement('div'); more.className = 'rail-more'; more.id = 'railmore'; nav.after(more); }
  if (more.dataset.s !== sec.id) {
    more.dataset.s = sec.id;
    more.innerHTML = `<p>More in ${esc(sec.label)}</p><ul>${extras.map((p) => `<li><a href="${esc(p.href)}" title="${esc(p.blurb || '')}">${esc(p.label)}${p.private ? ' <span class="ds-menu__lock">Sign-in</span>' : ''}</a></li>`).join('')}<li><a href="#sitemap">All pages</a></li></ul>`;
  }
  // The narrow-screen bar says where you are
  const parent = FOLDED[v];
  $('#railsec') && ($('#railsec').textContent = sec.label);
  $('#railpage') && ($('#railpage').textContent = v === 'sitemap' ? 'All pages' : (parent ? pageLabel(parent) + ' › ' : '') + pageLabel(v));
  if ($('#railbtn')) $('#railbtn').setAttribute('aria-label', `Pages in ${sec.label}. You are on ${parent ? pageLabel(parent) + ', ' : ''}${v === 'sitemap' ? 'All pages' : pageLabel(v)}`);
}

/** Breadcrumb: Section › parent page › page. A section's own overview is just the section. */
function crumbs(v) {
  const el = $('#pagecrumbs');
  if (!el) return;
  const sec = secOf(sectionOf(v));
  if (!sec || v === 'sitemap') { el.innerHTML = v === 'sitemap' ? '<span aria-current="page">All pages</span>' : ''; return; }
  const parts = [];
  const last = (label) => `<span aria-current="page">${esc(label)}</span>`;
  if (v === sec.views[0]) parts.push(last(sec.label));
  else {
    parts.push(`<a href="#${esc(sec.views[0])}">${esc(sec.label)}</a>`);
    if (FOLDED[v]) parts.push(`<a href="#${esc(FOLDED[v])}">${esc(pageLabel(FOLDED[v]))}</a>`);
    parts.push(last(pageLabel(v)));
  }
  el.innerHTML = parts.join('<span aria-hidden="true">›</span>');
}

function initRail() {
  const btn = $('#railbtn'), rail = $('#rail');
  if (!btn || !rail) return;
  const set = (open) => { rail.classList.toggle('open', open); btn.setAttribute('aria-expanded', String(open)); };
  btn.addEventListener('click', () => set(!rail.classList.contains('open')));
  rail.addEventListener('keydown', (e) => { if (e.key === 'Escape' && rail.classList.contains('open')) { set(false); btn.focus(); } });
  // Picking a page closes the bar; focus goes to the page rather than to a button that has just been hidden
  window.addEventListener('hashchange', () => { if (!rail.classList.contains('open')) return; const had = rail.contains(document.activeElement); set(false); if (had) $('#main')?.focus(); });
  // The skip link moves focus to the page without touching the hash (the hash is the page's address here)
  document.querySelector('a.skip')?.addEventListener('click', (e) => { e.preventDefault(); $('#main')?.focus(); });
}

/** Mark the open page in the find list. */
export function markCurrent(view) {
  for (const a of document.querySelectorAll('#findlist a')) {
    a.dataset.v === view ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current');
  }
}

/* ---------- 2. find a page ---------- */
let modules = null;
const loadModules = () => modules ||= fetch(new URL('../architecture/modules.json', import.meta.url))
  .then((r) => (r.ok ? r.json() : { modules: [] })).then((A) => (A.modules || []).filter((m) => m.section).map((m) => ({
    section: m.section, label: m.name, blurb: m.summary, keys: (m.does || []).join(' '), kind: 'Module',
    href: (m.open || []).map((o) => o.href).find((h) => /^(#|\/(?!\/))/.test(h)) || '#' + m.section,
  }))).catch(() => []);

const norm = (s) => String(s || '').toLowerCase();
function score(item, words) {
  const label = norm(item.label), rest = norm(`${item.blurb} ${item.keys} ${secOf(item.section)?.label || ''}`);
  let total = 0;
  for (const w of words) {
    if (label.startsWith(w)) total += 6;
    else if (label.includes(w)) total += 4;
    else if (rest.includes(w)) total += 1;
    else return 0; // every word has to match somewhere
  }
  return total + (item.kind ? 0 : 0.5); // pages first on a tie
}

const row = (p, i) => `<li><a href="${esc(p.href)}"${p.view ? ` data-v="${esc(p.view)}"` : ''} class="ds-sec--${esc(p.section)}" data-i="${i}">
  <span class="find-label">${esc(p.label)}${p.private ? ' <span class="ds-menu__lock">Sign-in</span>' : ''}</span>
  <span class="find-where">${esc(p.kind || 'Page')} · ${esc(secOf(p.section)?.label || 'Map')}${p.parent ? ` › ${esc(PAGES[p.parent]?.label || p.parent)}` : ''}</span>
  <span class="find-blurb">${esc(p.blurb || '')}</span></a></li>`;

function grouped() {
  return SECTIONS.map((s) => `<li class="find-sec ds-sec--${s.id}"><span class="find-sec__name">${esc(s.label)}</span> <span class="find-sec__job">${esc(s.job)}</span></li>`
    + INDEX.filter((p) => p.section === s.id).map((p) => row(p, 0)).join('')).join('');
}

let seq = 0;
async function search(text) {
  const list = $('#findlist');
  const words = norm(text).split(/\s+/).filter(Boolean);
  const my = ++seq; // a slower earlier search must not overwrite this one
  if (!words.length) { list.innerHTML = grouped(); list.dataset.mode = 'all'; return pick(-1); }
  const pool = [...INDEX, ...(await loadModules())];
  let hits = pool.map((p) => [score(p, words), p]).filter(([n]) => n > 0).sort((a, b) => b[0] - a[0]).map(([, p]) => p);
  // A module whose link is a page already listed adds nothing: keep the page.
  const seen = new Set();
  hits = hits.filter((p) => { const k = p.href.split('/')[0] + '|' + norm(p.label); if (seen.has(k)) return false; seen.add(k); return true; });
  // Table names, once the data has loaded: "worker" goes straight to that table.
  if (getConn() && words.join('').length >= 3) {
    try {
      const t = await q(`select table_name, area from tbl where table_name ilike ? order by length(table_name) limit 6`, ['%' + words.join('_') + '%']);
      hits = hits.concat(t.map((r) => ({ section: 'map', label: r.table_name, blurb: `${r.area} table`, kind: 'Table', href: '#tables/' + encodeURIComponent(r.table_name) })));
    } catch { /* tables not loaded yet */ }
  }
  if (my !== seq) return;
  list.dataset.mode = 'search';
  list.innerHTML = hits.length ? hits.slice(0, 14).map(row).join('')
    : `<li class="find-none">Nothing matches "${esc(text)}". <a href="#sitemap">See all pages</a></li>`;
  pick(hits.length ? 0 : -1);
}
let sel = -1;
function pick(i) {
  const links = [...document.querySelectorAll('#findlist a[data-i]')];
  sel = links.length ? Math.max(-1, Math.min(i, links.length - 1)) : -1;
  links.forEach((a, k) => a.classList.toggle('sel', k === sel));
  links[sel]?.scrollIntoView({ block: 'nearest' });
}

function openFind() {
  const d = $('#find');
  if (!d || d.open) return;
  $('#findq').value = '';
  search('');
  markCurrent(location.hash.slice(1).split('/')[0] || 'overview');
  d.showModal();
  // On touch screens the menu opens to browse, without throwing up the keyboard; typing is one tap away.
  if (matchMedia('(pointer: coarse)').matches) d.querySelector('#findlist').focus(); else $('#findq').focus();
}
export function initFind() {
  const d = $('#find');
  if (!d) return;
  $('#findbtn')?.addEventListener('click', openFind);
  $('#findq').addEventListener('input', (e) => search(e.target.value));
  $('#findq').addEventListener('keydown', (e) => {
    const links = [...document.querySelectorAll('#findlist a[data-i]')];
    if (e.key === 'ArrowDown') { e.preventDefault(); pick(sel + 1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); pick(sel - 1); }
    else if (e.key === 'Enter' && links[sel]) { e.preventDefault(); links[sel].click(); }
    else if (e.key === 'Escape') { e.preventDefault(); d.close(); } // a search box would only clear itself
  });
  window.addEventListener('hashchange', () => { if (d.open) d.close(); });
  $('#findlist').addEventListener('click', (e) => { if (e.target.closest('a')) d.close(); });
  d.addEventListener('click', (e) => { if (e.target === d || e.target.closest('.find-close, .find-foot a')) d.close(); }); // backdrop, Esc button, All pages
  document.addEventListener('keydown', (e) => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName) || document.activeElement?.isContentEditable;
    if (typing) return; // leave / and Ctrl+K to the text box
    if ((e.key === 'k' && (e.metaKey || e.ctrlKey)) || (e.key === '/' && !e.metaKey && !e.ctrlKey)) { e.preventDefault(); openFind(); }
  });
}

/* ---------- 3. all pages ---------- */
function renderSitemap() {
  const el = $('#v-sitemap');
  if (el.dataset.done) return;
  el.innerHTML = `<section class="ds-hero hub-hero"><span class="ds-eyebrow">Tenant Atlas</span><h1 class="ds-title">All pages</h1>
    <p class="ds-lede">Five sections, one for each job. Every page is listed here with what it is for. Press <kbd>/</kbd> on any page to search them.</p></section>
    <div class="sitemap">${SECTIONS.map((s) => `<section class="ds-module ds-sec--${s.id}">
      <h2><a href="#${esc(s.views[0])}">${esc(s.label)}</a></h2><p>${esc(s.job)}</p>
      <ul>${INDEX.filter((p) => p.section === s.id).map((p) => `<li><a href="${esc(p.href)}">${esc(p.view === s.views[0] ? s.label + ' overview' : p.label)}</a>${p.parent ? ` <span class="desc">in ${esc(PAGES[p.parent]?.label || p.parent)}</span>` : ''}${p.private ? ' <span class="ds-menu__lock">Sign-in</span>' : ''}<span>${esc(p.blurb || '')}</span></li>`).join('')}</ul>
    </section>`).join('')}</div>`;
  el.dataset.done = '1';
}
registerView({ id: 'sitemap', route: renderSitemap });
const now = () => { if (location.hash.slice(1).split('/')[0] === 'sitemap') renderSitemap(); };
window.addEventListener('hashchange', now);
now();

// Page buttons take their names from PAGES too, so the row, the menus and the search all say the same thing.
function labelButtons() {
  for (const b of document.querySelectorAll('#nav button[data-v]')) {
    const l = PAGES[b.dataset.v]?.label;
    if (l && b.textContent !== l) b.textContent = l;
    if (PAGES[b.dataset.v]?.blurb) b.title = PAGES[b.dataset.v].blurb;
  }
}
// The footer's All pages link stays on this page (a full /#sitemap path would reload it when opened as /index.html).
const localFooter = () => { for (const a of document.querySelectorAll('.ds-site-footer a[href="/#sitemap"]')) a.setAttribute('href', '#sitemap'); };
onNav((v) => { labelButtons(); buildRail(v); crumbs(v); markCurrent(v); localFooter(); });
initRail();
initFind();
