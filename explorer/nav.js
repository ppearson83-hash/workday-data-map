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

/* ---------- 4. on this page, previous and next (NAV-003) ---------- */
// "On this page" lists the open page's h2 headings, so a long page (Operating model, Industry models, a section
// overview) can be read in parts. It is built from whatever the view renders, so a new view gets it with no edit.
// Previous and next walk every page in SECTIONS order, across sections, so a first-time reader can go page by page.
const SKIP_HEADINGS = '.ds-module, .ds-insight, figure, .task-card, dialog, .ds-chart, .toc, [hidden]';
const slug = (t) => norm(t).replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 48) || 'part';
let tocSig = '', spy = null, markNow = null;
function buildToc() {
  const toc = $('#toc'), list = $('#toclist'), shell = document.querySelector('.shell');
  if (!toc || !list) return;
  const view = document.querySelector('main .view.on');
  const hs = view ? [...view.querySelectorAll('h2')].filter((h) => h.textContent.trim() && !h.closest(SKIP_HEADINGS) && h.getClientRects().length) : [];
  // headings re-rendered by their view come back without ids, which changes the signature and rebuilds the list
  const sig = (view?.id || '') + '|' + hs.map((h) => (h.id || '?') + ':' + h.textContent.trim()).join('|');
  if (sig === tocSig) { markNow?.(); return; } // same parts, but the page may have grown above them: re-mark
  tocSig = sig;
  spy?.disconnect(); markNow = null;
  if (hs.length < 3) { toc.hidden = true; shell?.classList.remove('has-toc'); list.innerHTML = ''; return; }
  const used = new Set();
  for (const h of hs) {
    if (!h.id) { let id = `${view.id.slice(2)}-${slug(h.textContent)}`, n = 2; while (used.has(id) || document.getElementById(id)) id = `${view.id.slice(2)}-${slug(h.textContent)}-${n++}`; h.id = id; }
    used.add(h.id);
  }
  tocSig = view.id + '|' + hs.map((h) => h.id + ':' + h.textContent.trim()).join('|');
  list.innerHTML = hs.map((h) => `<li><a href="${esc(location.hash || '#')}" data-to="${esc(h.id)}">${esc(h.textContent.trim())}</a></li>`).join('');
  toc.querySelector('summary').textContent = `On this page (${hs.length})`;
  toc.hidden = false;
  shell?.classList.add('has-toc');
  // Mark the part being read: the last heading that has passed the upper third of the screen
  const links = [...list.querySelectorAll('a')];
  let raf = 0;
  const mark = () => { raf = 0; let cur = 0; hs.forEach((h, k) => { if (h.getBoundingClientRect().top < innerHeight * 0.33) cur = k; });
    links.forEach((a, k) => (k === cur ? a.setAttribute('aria-current', 'true') : a.removeAttribute('aria-current'))); };
  const onScroll = () => { raf ||= requestAnimationFrame(mark); };
  addEventListener('scroll', onScroll, { passive: true });
  spy = { disconnect: () => removeEventListener('scroll', onScroll) };
  markNow = mark;
  mark();
}
const WIDE = matchMedia('(min-width: 1280px)');
// The list is open on wide screens (a column that cannot be folded) and folded otherwise. Set on load and when the
// width crosses 1280px only, so a rebuild never shuts a list someone has just opened.
function syncTocOpen() {
  const t = $('#toc'); if (!t) return;
  t.open = WIDE.matches;
  const sum = t.querySelector('summary');
  WIDE.matches ? sum.setAttribute('tabindex', '-1') : sum.removeAttribute('tabindex');
}
let tocTimer = 0;
const queueToc = () => { clearTimeout(tocTimer); tocTimer = setTimeout(buildToc, 120); };

// Views sized to fill the screen (the data map) end at the screen's edge, with no pager under them
const FULL_HEIGHT = new Set(['map']);
function buildPager(v) {
  const el = $('#pager');
  if (!el) return;
  const order = SECTIONS.flatMap((s) => s.views);
  const i = order.indexOf(v);
  if (i < 0 || FULL_HEIGHT.has(v)) { el.hidden = true; el.innerHTML = ''; return; }
  const link = (w, cls, dir) => {
    const s = secOf(sectionOf(w));
    const name = w === s.views[0] ? `${s.label} overview` : pageLabel(w);
    return `<a class="${cls}" href="#${esc(w)}" rel="${cls}"><small>${dir} · ${esc(s.label)}</small><b>${esc(name)}</b><span>${esc(PAGES[w]?.blurb || '')}</span></a>`;
  };
  el.innerHTML = (i > 0 ? link(order[i - 1], 'prev', 'Previous') : '') + (i < order.length - 1 ? link(order[i + 1], 'next', 'Next') : '');
  el.hidden = false;
}

function initToc() {
  const list = $('#toclist');
  if (!list) return;
  list.addEventListener('click', (e) => {
    const a = e.target.closest('a[data-to]');
    if (!a) return;
    e.preventDefault(); // the hash is the page's address here, so jump without changing it
    const h = document.getElementById(a.dataset.to);
    if (!h) return;
    h.scrollIntoView({ block: 'start' });
    if (!h.hasAttribute('tabindex')) h.setAttribute('tabindex', '-1');
    h.focus({ preventScroll: true });
    if (!WIDE.matches) $('#toc').open = false;
  });
  WIDE.addEventListener('change', syncTocOpen);
  syncTocOpen();
  $('#toc')?.querySelector('summary')?.addEventListener('click', (e) => { if (WIDE.matches) e.preventDefault(); });
  const main = $('#main');
  if (main) new MutationObserver(queueToc).observe(main, { childList: true, subtree: true, attributes: true, attributeFilter: ['hidden', 'open'] });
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
onNav((v) => { labelButtons(); buildRail(v); crumbs(v); markCurrent(v); localFooter(); buildPager(v); queueToc(); });
initRail();
initToc();
initFind();
