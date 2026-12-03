// NAV-001: finding things. Three ways in, all built from the one list in design/src/charts.mjs (SECTIONS, PAGES,
// EXTRAS), so a new page shows up in every one of them:
//   1. Section drop-downs: hover or focus a section in the top row to see its pages, each with one line on what it is for.
//   2. "Find a page" (press / or Ctrl+K): search pages, map layers, modules and table names; on phones it is the menu.
//   3. All pages (#sitemap): every section and page on one screen, linked from the footer and the find box.
// Public page (SEC-003): page names and descriptions only. Table names come from the public catalogue in DuckDB.
import { $, esc, q, getConn, registerView, onNav } from './core.js';
import { SECTIONS, PAGES, FOLDED, siteIndex, sectionMenu } from '../design/dist/charts.mjs';

// Explorer pages are hash links on this document; other pages keep their path.
const localHref = (p) => (p.view ? '#' + p.view : p.href.replace(/^\/#/, '#'));
const INDEX = siteIndex().map((p) => ({ ...p, href: localHref(p) }));
const secOf = (id) => SECTIONS.find((s) => s.id === id);

/* ---------- 1. section drop-downs ---------- */
export function decorateSections(top) {
  for (const b of top.querySelectorAll('button[data-s]')) {
    if (b.parentElement.classList.contains('ds-secwrap')) continue;
    const wrap = document.createElement('span');
    wrap.className = `ds-secwrap ds-sec--${b.dataset.s}`;
    b.replaceWith(wrap);
    wrap.append(b);
    wrap.insertAdjacentHTML('beforeend', sectionMenu(b.dataset.s));
    const menu = wrap.querySelector('.ds-menu');
    menu.id = 'menu-' + b.dataset.s;
    b.setAttribute('aria-describedby', menu.id);
    for (const a of menu.querySelectorAll('a')) {
      const v = a.dataset.v;
      a.setAttribute('href', v ? '#' + v : a.getAttribute('href').replace(/^\/#/, '#'));
      a.tabIndex = -1; // Tab moves between sections; ArrowDown goes into a menu
    }
    // After a pick, keep the menu shut until the pointer leaves, so it does not cover the page just opened.
    menu.addEventListener('click', (e) => { if (e.target.closest('a')) { wrap.classList.add('is-closed'); document.activeElement?.blur(); } });
    wrap.addEventListener('mouseleave', () => wrap.classList.remove('is-closed'));
    wrap.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { menu.classList.remove('is-open'); wrap.classList.add('is-closed'); b.focus(); }
      if (e.key === 'ArrowDown') { e.preventDefault(); wrap.classList.remove('is-closed'); menu.classList.add('is-open'); const links = [...menu.querySelectorAll('a')]; const i = links.indexOf(document.activeElement); (links[i + 1] || links[0]).focus(); }
      if (e.key === 'ArrowUp') { e.preventDefault(); const links = [...menu.querySelectorAll('a')]; const i = links.indexOf(document.activeElement); (i > 0 ? links[i - 1] : b).focus(); }
    });
    // Reopen when focus arrives from outside (not when Escape hands it back to the button).
    // Keyboard-opened menus stay open while focus is inside, and close when it leaves the section.
    wrap.addEventListener('focusout', (e) => { if (!wrap.contains(e.relatedTarget)) menu.classList.remove('is-open'); });
    wrap.addEventListener('focusin', (e) => { if (!wrap.contains(e.relatedTarget)) wrap.classList.remove('is-closed'); });
  }
}
/** Mark the open page in the drop-downs and the find list. */
export function markCurrent(view) {
  // MAP-036: a folded page has no drop-down entry, so the drop-down marks its parent; the find list marks the page.
  for (const a of document.querySelectorAll('.ds-menu a')) {
    a.dataset.v === (FOLDED[view] || view) ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current');
  }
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
onNav((v, top) => { decorateSections(top); labelButtons(); markCurrent(v); localFooter(); });
initFind();
