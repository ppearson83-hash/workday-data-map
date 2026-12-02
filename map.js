// "Map" tab: the whole data map as one zoomable picture, from macro to micro.
// City view: areas are districts, sub-areas are neighbourhoods, tables are buildings (sized by column count),
// columns are the rooms inside a building, relationships are the roads, and a business process is a transit line
// through the tables it touches. Galaxy view: the same data as galaxies, star systems and planets.
// Everything is drawn client-side on one canvas from the published data (DuckDB in the browser); no tenant data.

const AREAS = ['HR', 'Finance', 'PSA', 'Platform', 'Shared', 'Student'];
const AREA_VAR = { HR: '--hr', Finance: '--fin', PSA: '--psa', Student: '--stu', Platform: '--plat', Shared: '--shared' };
// Room colours by key type, from the design system's series slots.
const KEY_SLOT = { PK: 'series-4', FK: 'series-1', 'FK[]': 'series-7' };
const keyColor = (k) => (KEY_SLOT[k] ? theme[KEY_SLOT[k]] : null);
const OVERLAYS = {
  area: { label: 'Area', legend: () => AREAS.map((a) => [col(a), a]) },
  api: { label: 'API coverage', legend: () => [[ramp(0), 'no API reads or writes it'], [ramp(0.35), '1 to 3 operations'], [ramp(0.7), '4 to 15'], [ramp(1), 'more than 15']] },
  proc: { label: 'Process coverage', legend: () => [[ramp(0), 'no business process touches it'], [ramp(0.5), '1 to 2 processes'], [ramp(1), '3 or more']] },
  sec: { label: 'Security domains', legend: () => [[ramp(0), 'no domain'], [ramp(0.5), '1 to 3 domains'], [ramp(1), '4 or more']] },
  gaps: { label: 'Coverage gaps', legend: () => [[theme.bad, 'no API and no process'], [theme.warn, 'API or process, not both'], [theme.ok, 'API and process']] },
};

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
// Every colour comes from the shared design system (design/dist): the page's tokens for the street plan, and the
// dark-mode tokens from design/dist/tokens.json for the universe, which is always drawn at night.
const TOKENS = ['bg', 'surface', 'surface-2', 'ink', 'ink-2', 'ink-3', 'ink-on-fill', 'line', 'line-strong', 'accent', 'good', 'warning', 'critical', 'neutral', 'neutral-soft',
  ...[1, 2, 3, 4, 5, 6, 7, 8].map((i) => 'series-' + i), ...[1, 2, 3, 4, 5, 6, 7].map((i) => 'seq-' + i)];
let theme = {}, night = null;
const col = (a) => theme[a] || theme.neutral;
function readTheme() {
  const cs = getComputedStyle(document.documentElement);
  const v = (k) => cs.getPropertyValue('--' + k).trim();
  theme = {};
  for (const k of TOKENS) theme[k] = v(k);
  for (const a of AREAS) theme[a] = v(AREA_VAR[a].slice(2));
  Object.assign(theme, { panel: theme.surface, muted: theme['ink-2'], ok: theme.good, warn: theme.warning, bad: theme.critical });
  theme.dark = cs.colorScheme === 'dark' || (matchMedia('(prefers-color-scheme: dark)').matches && document.documentElement.dataset.theme !== 'light');
}
async function readNight() {
  try {
    const t = await (await fetch(new URL('design/dist/tokens.json', location.href))).json();
    night = t.modes.dark;
  } catch { night = null; }
}
// Night palette for the universe view: dark-mode tokens, or the page's own when tokens.json is unavailable.
const N = (k) => (night && night[k]) || theme[k];
// A token colour with transparency (tokens are hex).
function alpha(c, a) {
  const m = /^#([0-9a-f]{6})$/i.exec(String(c).trim());
  if (!m) return c;
  const n = parseInt(m[1], 16);
  return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`;
}
// Text colour for a label on a filled block: whichever of the design system's ink tokens has the most contrast.
const lum = (c) => {
  const m = /^#([0-9a-f]{6})$/i.exec(String(c).trim()); if (!m) return 0.5;
  const n = parseInt(m[1], 16), f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  return 0.2126 * f(n >> 16) + 0.7152 * f((n >> 8) & 255) + 0.0722 * f(n & 255);
};
const contrast = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
function readableOn(fill) {
  return [theme['ink-on-fill'], theme['ink-on-warm'], theme.ink].filter(Boolean).sort((a, b) => contrast(b, fill) - contrast(a, fill))[0];
}
// Sequential ramp for the coverage overlays: the neutral tint at 0, then the design system's sequential blues.
function ramp(t) {
  if (t <= 0) return theme['neutral-soft'];
  return theme['seq-' + Math.min(7, 2 + Math.round(t * 4))];
}

/* ---------- state ---------- */
const S = {
  q: null, ready: null, canvas: null, ctx: null, W: 0, H: 0, dpr: 1,
  layout: 'city', overlay: 'area', roads: true,
  cam: { x: 0, y: 0, k: 1 }, anim: null,
  tables: [], byName: new Map(), subs: [], districts: [],
  edges: [], highways: [], out: new Map(), inn: new Map(),
  columns: null, procs: [], procTables: new Map(), groups: [], domains: null,
  sel: null, hover: null, hoverCol: null, focus: null, // focus = {label, set:Set<table>, route:[table...], color}
  dirty: true,
};

export const mapState = () => ({ tables: S.tables.length, layout: S.layout, sel: S.sel?.name || null, focus: S.focus?.label || null, columns: !!S.columns, k: S.cam.k });

export const routeOnStops = () => (S.focus?.route || []).every((t) => { const c = center(t); return c.x >= t.r.x && c.x <= t.r.x + t.r.w && c.y >= t.r.y && c.y <= t.r.y + t.r.h; });

export function openMap(q, arg) {
  if (!S.ready) S.ready = init(q);
  S.ready.then(() => { resize(); if (arg) goTo(arg); });
}

async function init(q) {
  S.q = q;
  readTheme(); await readNight();
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => { readTheme(); legend(); S.dirty = true; });
  new MutationObserver(() => { readTheme(); legend(); S.dirty = true; }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  buildDom();
  const [tables, edges, apiCount, procCount, procs, ptab, groups] = await Promise.all([
    q(`select table_name, business_object, area, subarea, n_columns::int n_columns, n_domains::int n_domains, inbound::int inbound, outbound::int outbound from tbl`),
    q(`select from_table, to_table, count(*)::int n from rel where from_table <> to_table group by all`),
    q(`select t, count(*)::int n from (select unnest(tables) t from api) group by t`),
    q(`select table_name, count(distinct bp_id)::int n from proc_tbl group by 1`),
    q(`select bp_id, name, area, subarea, purpose, initiators, approvers, steps, n_tables::int n_tables, n_apis::int n_apis from proc order by area, name`),
    q(`select bp_id, table_name, access from proc_tbl`),
    q(`select group_name, area, group_type, typical_domains, typical_processes from sgroup order by area, group_name`),
  ]);
  const ac = new Map(apiCount.map((r) => [r.t, r.n])), pc = new Map(procCount.map((r) => [r.table_name, r.n]));
  S.tables = tables.map((t) => ({ ...t, name: t.table_name, apis: ac.get(t.table_name) || 0, procs: pc.get(t.table_name) || 0 }));
  for (const t of S.tables) S.byName.set(t.name, t);
  S.edges = edges.filter((e) => S.byName.has(e.from_table) && S.byName.has(e.to_table));
  for (const e of S.edges) {
    (S.out.get(e.from_table) || S.out.set(e.from_table, []).get(e.from_table)).push(e);
    (S.inn.get(e.to_table) || S.inn.set(e.to_table, []).get(e.to_table)).push(e);
  }
  S.procs = procs;
  for (const r of ptab) (S.procTables.get(r.bp_id) || S.procTables.set(r.bp_id, []).get(r.bp_id)).push(r.table_name);
  S.groups = groups;
  layout();
  fit(false);
  requestAnimationFrame(frame);
  legend();
  // Columns and domains are only needed when zooming in or searching, so load them after the first picture.
  setTimeout(async () => {
    const cols = await q(`select table_name, column_name, field, data_type, key, ref_tables from col order by table_name, ordinal`);
    S.columns = new Map();
    for (const c of cols) (S.columns.get(c.table_name) || S.columns.set(c.table_name, []).get(c.table_name)).push(c);
    const doms = await q(`select domain, kind, list(distinct table_name) tbls from dom group by all`);
    S.domains = new Map(doms.map((d) => [d.domain, { ...d, tables: d.tbls }]));
    buildIndex();
    S.dirty = true;
  }, 50);
}

/* ---------- layout ---------- */
function layout() {
  const bySub = new Map();
  for (const t of S.tables) {
    const key = t.area + '|' + t.subarea;
    if (!bySub.has(key)) bySub.set(key, { area: t.area, name: t.subarea, tables: [] });
    bySub.get(key).tables.push(t);
  }
  S.subs = [...bySub.values()];
  S.districts = AREAS.map((a) => ({ name: a, subs: S.subs.filter((s) => s.area === a) })).filter((d) => d.subs.length);
  const weight = (t) => 6 + t.n_columns;
  for (const s of S.subs) { s.tables.sort((a, b) => weight(b) - weight(a)); s.w = s.tables.reduce((n, t) => n + weight(t), 0); }
  for (const d of S.districts) { d.subs.sort((a, b) => b.w - a.w); d.w = d.subs.reduce((n, s) => n + s.w, 0); }
  if (S.layout === 'city') cityLayout(weight); else galaxyLayout();
  // neighbourhood-to-neighbourhood "highways"
  const sub = (t) => S.byName.get(t);
  const hw = new Map();
  for (const e of S.edges) {
    const a = sub(e.from_table), b = sub(e.to_table);
    if (a.subarea === b.subarea && a.area === b.area) continue;
    const ka = a.area + '|' + a.subarea, kb = b.area + '|' + b.subarea, k = ka < kb ? ka + '>' + kb : kb + '>' + ka;
    hw.set(k, (hw.get(k) || 0) + e.n);
  }
  S.highways = [...hw].map(([k, n]) => { const [a, b] = k.split('>'); return { a: bySub.get(a), b: bySub.get(b), n }; }).sort((x, y) => x.n - y.n);
  S.dirty = true;
}

// Squarified treemap (Bruls, Huizing, van Wijk) over items with .w, writing x,y,w,h into each as .r.
function squarify(items, x, y, w, h) {
  const total = items.reduce((n, i) => n + i.w, 0);
  if (!total) return;
  const scale = (w * h) / total;
  let rest = items.slice(), rx = x, ry = y, rw = w, rh = h;
  while (rest.length) {
    const short = Math.min(rw, rh);
    let row = [], best = Infinity;
    for (const it of rest) {
      const cand = row.concat(it), s = cand.reduce((n, i) => n + i.w * scale, 0);
      const mx = Math.max(...cand.map((i) => i.w * scale)), mn = Math.min(...cand.map((i) => i.w * scale));
      const worst = Math.max((short * short * mx) / (s * s), (s * s) / (short * short * mn));
      if (worst > best) break;
      best = worst; row = cand;
    }
    const s = row.reduce((n, i) => n + i.w * scale, 0), thick = s / short;
    let off = 0;
    for (const it of row) {
      const len = (it.w * scale) / thick;
      it.r = rw >= rh ? { x: rx, y: ry + off, w: thick, h: len } : { x: rx + off, y: ry, w: len, h: thick };
      off += len;
    }
    if (rw >= rh) { rx += thick; rw -= thick; } else { ry += thick; rh -= thick; }
    rest = rest.slice(row.length);
  }
}
const inset = (r, p) => ({ x: r.x + p, y: r.y + p, w: Math.max(0.5, r.w - 2 * p), h: Math.max(0.5, r.h - 2 * p) });

function cityLayout(weight) {
  const W = 4000, H = 2500;
  const ds = S.districts.map((d) => ({ d, w: d.w }));
  squarify(ds, 0, 0, W, H);
  for (const { d, r } of ds) {
    d.r = inset(r, 18); d.shape = 'rect'; d.c = undefined;
    const inner = { x: d.r.x + 10, y: d.r.y + 40, w: d.r.w - 20, h: d.r.h - 50 };
    const ss = d.subs.map((s) => ({ s, w: s.w }));
    squarify(ss, inner.x, inner.y, inner.w, inner.h);
    for (const { s, r: sr } of ss) {
      s.r = inset(sr, 5); s.shape = 'rect'; s.c = undefined;
      const si = { x: s.r.x + 3, y: s.r.y + 17, w: s.r.w - 6, h: s.r.h - 20 };
      const ts = s.tables.map((t) => ({ t, w: weight(t) }));
      squarify(ts, si.x, si.y, Math.max(1, si.w), Math.max(1, si.h));
      for (const { t, r: tr } of ts) { t.r = inset(tr, Math.min(1.2, tr.w * 0.08, tr.h * 0.08)); t.shape = 'rect'; t.c = undefined; t.rad = undefined; }
    }
  }
}

// Galaxy: each area is a galaxy, each sub-area a star system, each table a planet. Positions use a sunflower
// (golden-angle) spiral with the biggest bodies in the middle, so nothing overlaps and nothing needs a simulation.
function sunflower(bodies, gap) {
  const GA = Math.PI * (3 - Math.sqrt(5));
  let acc = 0, R = 0;
  bodies.forEach((b, i) => {
    const d = i === 0 ? 0 : Math.sqrt(acc / Math.PI) + b.rad;
    const a = i * GA;
    b.px = Math.cos(a) * d; b.py = Math.sin(a) * d;
    acc += Math.PI * (b.rad + gap) * (b.rad + gap) * 1.25;
    R = Math.max(R, d + b.rad);
  });
  return R;
}
function galaxyLayout() {
  for (const d of S.districts) {
    for (const s of d.subs) {
      const ps = s.tables.map((t) => ({ t, rad: 2 + Math.sqrt(t.n_columns + 2) * 1.6 }));
      s.rad = sunflower(ps, 2.5) + 10;
      s.ps = ps;
    }
    const sys = d.subs.map((s) => ({ s, rad: s.rad }));
    d.rad = sunflower(sys, 25) + 40;
    d.sys = sys;
  }
  const gs = S.districts.map((d) => ({ d, rad: d.rad }));
  sunflower(gs, 120);
  for (const { d, px, py } of gs) {
    d.c = { x: px, y: py }; d.shape = 'circle';
    d.r = { x: px - d.rad, y: py - d.rad, w: 2 * d.rad, h: 2 * d.rad };
    for (const { s, px: sx, py: sy } of d.sys) {
      const cx = px + sx, cy = py + sy;
      s.c = { x: cx, y: cy }; s.shape = 'circle';
      s.r = { x: cx - s.rad, y: cy - s.rad, w: 2 * s.rad, h: 2 * s.rad };
      for (const { t, rad, px: tx, py: ty } of s.ps) {
        const x = cx + tx, y = cy + ty, h = rad * Math.SQRT1_2; // inner square holds the columns at micro zoom
        t.c = { x, y }; t.rad = rad; t.shape = 'circle';
        t.r = { x: x - h, y: y - h, w: 2 * h, h: 2 * h };
      }
    }
  }
}
const lone = (s) => S.districts.find((d) => d.name === s.area).subs.length === 1;
const center = (o) => o.c || { x: o.r.x + o.r.w / 2, y: o.r.y + o.r.h / 2 };

/* ---------- DOM ---------- */
function buildDom() {
  const v = $('#v-map');
  v.innerHTML = `
  <div class="map-bar">
    <div class="seg" id="mlayout"><button data-l="city" class="on">Street plan</button><button data-l="galaxy">Universe</button></div>
    <div class="msearch"><input type="search" id="mq" placeholder="Fly to a table, column, process, security group or domain" autocomplete="off"><div id="mres" class="mres"></div></div>
    <select id="mover">${Object.entries(OVERLAYS).map(([k, o]) => `<option value="${k}">Colour: ${o.label}</option>`).join('')}</select>
    <label class="mchk"><input type="checkbox" id="mroads" checked> Roads</label>
    <button id="mhome" title="Zoom out to everything">Whole map</button>
  </div>
  <div class="map-wrap">
    <canvas id="mcanvas"></canvas>
    <div class="crumbs" id="mcrumbs"></div>
    <div class="mlevel" id="mlevel"></div>
    <div class="mlegend" id="mlegend"></div>
    <div class="minsight" id="minsight"></div>
    <div class="mtip" id="mtip"></div>
    <aside class="mpanel" id="mpanel"></aside>
  </div>`;
  S.canvas = $('#mcanvas'); S.ctx = S.canvas.getContext('2d');
  $('#mlayout').addEventListener('click', (e) => {
    const l = e.target.dataset.l; if (!l || l === S.layout) return;
    S.layout = l; v.querySelectorAll('#mlayout button').forEach((b) => b.classList.toggle('on', b.dataset.l === l));
    layout(); if (S.sel) flyTo(S.sel.r, 0.5); else fit(true);
  });
  $('#minsight').addEventListener('click', () => { S.hideInsight = true; $('#minsight').style.visibility = 'hidden'; });
  $('#mover').addEventListener('change', (e) => { S.overlay = e.target.value; legend(); S.dirty = true; });
  $('#mroads').addEventListener('change', (e) => { S.roads = e.target.checked; S.dirty = true; });
  $('#mhome').addEventListener('click', () => { S.sel = null; S.focus = null; panel(); fit(true); });
  window.addEventListener('resize', resize);
  wireSearch(); wirePointer(); legend();
}

function resize() {
  const c = S.canvas; if (!c || !c.isConnected) return;
  const r = c.parentElement.getBoundingClientRect();
  if (!r.width) return;
  const first = !S.W;
  S.dpr = window.devicePixelRatio || 1; S.W = r.width; S.H = r.height;
  c.width = Math.round(r.width * S.dpr); c.height = Math.round(r.height * S.dpr);
  c.style.width = r.width + 'px'; c.style.height = r.height + 'px';
  if (first) fit(false);
  S.dirty = true;
}

// Insight for each colouring: what the map shows, why it matters, and what to do next.
function insight() {
  const T = S.tables, n = T.length, core = T.filter((t) => t.area !== 'Student');
  const pct = (a, b) => Math.round((100 * a) / Math.max(1, b)) + '%';
  const top = (arr, f) => arr.slice().sort((a, b) => f(b) - f(a))[0];
  switch (S.overlay) {
    case 'api': {
      const none = core.filter((t) => !t.apis), big = top(none, (t) => t.inbound);
      return [`${none.length} of ${core.length} HR, Finance, PSA, Platform and Shared tables (${pct(none.length, core.length)}) have no API operation that names them.`,
        'A replacement system has to load and sync these tables some other way, so they are where a migration stalls.',
        big ? `Start with the most linked one, ${big.business_object || big.name} (${big.inbound} roads in): find its operation or plan a report-based extract.` : ''];
    }
    case 'proc': {
      const none = core.filter((t) => !t.procs);
      return [`${none.length} of ${core.length} tables outside Student (${pct(none.length, core.length)}) are not touched by any of the ${S.procs.length} mapped business processes.`,
        'Data that no process owns has no approval chain, so nobody is accountable for its changes in the blueprint.',
        'Check the biggest grey blocks first: either map the process that maintains them or mark them as setup data.'];
    }
    case 'sec': {
      const none = core.filter((t) => !t.n_domains);
      return [`${none.length} of ${core.length} tables outside Student (${pct(none.length, core.length)}) ${none.length === 1 ? 'is' : 'are'} not secured by any domain in the catalog.`,
        'Without a domain there is no rule for who may read the table, so a rebuild would expose it to everyone or no one.',
        'Look up which domain secures each one in the tenant before copying its data anywhere.'];
    }
    case 'gaps': {
      const red = T.filter((t) => !t.apis && !t.procs), redCore = red.filter((t) => t.area !== 'Student');
      return [`${red.length} of ${n.toLocaleString()} tables (${pct(red.length, n)}) have neither an API nor a process. ${redCore.length} of them are outside Student.`,
        'These are the blind spots of the map: we cannot say how data gets in, who changes it, or how to move it out.',
        'Pick the red blocks in HR, Finance and PSA as the next knowledge base work. Student can wait because it is out of scope.'];
    }
    default: {
      const hub = top(T, (t) => t.inbound), big = top(T, (t) => t.n_columns);
      return [`${n} tables in ${S.subs.length} neighbourhoods. The busiest junction is ${hub.business_object || hub.name} with ${hub.inbound} roads in, and the biggest building is ${big.business_object || big.name} with ${big.n_columns} columns.`,
        'The junction tables are the backbone: every module depends on them, so they have to be built first and changed with care.',
        'Switch the colouring to Coverage gaps to see where the map is still blind.'];
    }
  }
}

function legend() {
  const o = OVERLAYS[S.overlay];
  if (S.tables.length) {
    const [found, why, next] = insight();
    S.hideInsight = false; $('#minsight').style.visibility = S.sel || S.focus ? 'hidden' : '';
    $('#minsight').innerHTML = `<b>What this shows</b> ${esc(found)}<br><b>Why it matters</b> ${esc(why)}${next ? `<br><b>Next</b> ${esc(next)}` : ''}`;
  }
  $('#mlegend').innerHTML = `<b>${o.label}</b>` + o.legend().map(([c, l]) => `<div><i style="background:${c}"></i>${esc(l)}</div>`).join('') +
    `<div class="lk"><i style="background:${keyColor('PK')}"></i>key <i style="background:${keyColor('FK')}"></i>link <i style="background:${keyColor('FK[]')}"></i>multi-link</div>`;
}

/* ---------- camera ---------- */
function worldBounds() {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const d of S.districts) { x0 = Math.min(x0, d.r.x); y0 = Math.min(y0, d.r.y); x1 = Math.max(x1, d.r.x + d.r.w); y1 = Math.max(y1, d.r.y + d.r.h); }
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}
function camFor(r, pad = 0.9) {
  const k = Math.min((S.W || 1000) / r.w, (S.H || 700) / r.h) * pad;
  return { k, x: r.x + r.w / 2 - (S.W || 1000) / 2 / k, y: r.y + r.h / 2 - (S.H || 700) / 2 / k };
}
function fit(animate) { const c = camFor(worldBounds(), 0.96); if (animate) animateTo(c); else S.cam = c; S.dirty = true; }
function flyTo(r, pad = 0.6) { animateTo(camFor(r, pad)); }
function animateTo(to) {
  const from = { ...S.cam }, t0 = performance.now();
  const cf = { x: from.x + S.W / 2 / from.k, y: from.y + S.H / 2 / from.k }, ct = { x: to.x + S.W / 2 / to.k, y: to.y + S.H / 2 / to.k };
  // zoom out a little in the middle of a long flight, like a map app, so you see where you are going
  const dist = Math.hypot(ct.x - cf.x, ct.y - cf.y), view = Math.max(S.W / from.k, S.W / to.k);
  const lift = Math.max(0, Math.log(dist / view + 1) * 0.9);
  const dur = 650 + Math.min(700, lift * 300);
  S.anim = (now) => {
    let t = Math.min(1, (now - t0) / dur); const e = t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
    const lk = Math.log(from.k) * (1 - e) + Math.log(to.k) * e - lift * Math.sin(Math.PI * e);
    const k = Math.exp(lk), cx = cf.x + (ct.x - cf.x) * e, cy = cf.y + (ct.y - cf.y) * e;
    S.cam = { k, x: cx - S.W / 2 / k, y: cy - S.H / 2 / k };
    S.dirty = true;
    if (t >= 1) S.anim = null;
  };
}
const toScreen = (x, y) => [(x - S.cam.x) * S.cam.k, (y - S.cam.y) * S.cam.k];
const toWorld = (sx, sy) => [sx / S.cam.k + S.cam.x, sy / S.cam.k + S.cam.y];

/* ---------- interaction ---------- */
function wirePointer() {
  const c = S.canvas, pts = new Map();
  let drag = null, moved = false, pinch = null;
  c.addEventListener('wheel', (e) => {
    e.preventDefault(); S.anim = null;
    const [wx, wy] = toWorld(e.offsetX, e.offsetY);
    const k = Math.min(400, Math.max(0.05, S.cam.k * Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0018))));
    S.cam = { k, x: wx - e.offsetX / k, y: wy - e.offsetY / k }; S.dirty = true;
  }, { passive: false });
  c.addEventListener('pointerdown', (e) => {
    c.setPointerCapture(e.pointerId); pts.set(e.pointerId, [e.offsetX, e.offsetY]); S.anim = null;
    if (pts.size === 1) { drag = { x: e.offsetX, y: e.offsetY, cam: { ...S.cam } }; moved = false; }
    if (pts.size === 2) { const [a, b] = [...pts.values()]; pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]), cam: { ...S.cam }, m: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2] }; drag = null; }
  });
  c.addEventListener('pointermove', (e) => {
    if (pts.has(e.pointerId)) pts.set(e.pointerId, [e.offsetX, e.offsetY]);
    if (pinch && pts.size === 2) {
      const [a, b] = [...pts.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
      const k = Math.min(400, Math.max(0.05, pinch.cam.k * d / pinch.d));
      const wx = pinch.m[0] / pinch.cam.k + pinch.cam.x, wy = pinch.m[1] / pinch.cam.k + pinch.cam.y;
      S.cam = { k, x: wx - pinch.m[0] / k, y: wy - pinch.m[1] / k }; S.dirty = true; moved = true; return;
    }
    if (drag) {
      const dx = e.offsetX - drag.x, dy = e.offsetY - drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) moved = true;
      if (moved) { S.cam = { k: drag.cam.k, x: drag.cam.x - dx / drag.cam.k, y: drag.cam.y - dy / drag.cam.k }; S.dirty = true; c.style.cursor = 'grabbing'; }
      return;
    }
    hoverAt(e.offsetX, e.offsetY);
  });
  const up = (e) => {
    pts.delete(e.pointerId);
    if (pts.size < 2) pinch = null;
    if (drag && !moved) clickAt(e.offsetX, e.offsetY);
    drag = null; c.style.cursor = '';
  };
  c.addEventListener('pointerup', up); c.addEventListener('pointercancel', up);
  c.addEventListener('pointerleave', () => { S.hover = null; S.hoverCol = null; tip(null); S.dirty = true; });
  c.addEventListener('dblclick', (e) => {
    const t = hit(e.offsetX, e.offsetY);
    if (t) flyTo(t.r, 0.85); else { const [wx, wy] = toWorld(e.offsetX, e.offsetY); const k = S.cam.k * 2.5; animateTo({ k, x: wx - e.offsetX / k, y: wy - e.offsetY / k }); }
  });
  window.addEventListener('keydown', (e) => {
    if (!$('#v-map').classList.contains('on') || e.target.matches('input,textarea,select')) return;
    if (e.key === 'Escape') { S.sel = null; S.focus = null; panel(); S.dirty = true; }
    if (e.key === '0') fit(true);
  });
}

function inside(o, wx, wy) {
  if (o.shape === 'circle') { const r = o.rad ?? o.r.w / 2; return Math.hypot(wx - o.c.x, wy - o.c.y) <= r; }
  return wx >= o.r.x && wx <= o.r.x + o.r.w && wy >= o.r.y && wy <= o.r.y + o.r.h;
}
function hit(sx, sy) {
  const [wx, wy] = toWorld(sx, sy);
  for (const s of S.subs) {
    if (!inside(s, wx, wy)) continue;
    for (const t of s.tables) if (inside(t, wx, wy)) return t;
  }
  return null;
}
function colAt(t, sx, sy) {
  const g = t._grid; if (!g) return null;
  const [wx, wy] = toWorld(sx, sy);
  const cx = Math.floor((wx - g.x) / g.cw), cy = Math.floor((wy - g.y) / g.ch);
  if (cx < 0 || cy < 0 || cx >= g.cols || cy >= g.rows) return null;
  return g.list[cy * g.cols + cx] || null;
}
function hoverAt(sx, sy) {
  const t = hit(sx, sy), c = t ? colAt(t, sx, sy) : null;
  if (t !== S.hover || c !== S.hoverCol) { S.hover = t; S.hoverCol = c; S.dirty = true; }
  if (c) tip(`<b>${esc(c.field || c.column_name)}</b> <span class="mono">${esc(t.name)}.${esc(c.column_name)}</span><br>${esc(c.data_type || '')}${c.key ? ' · ' + c.key : ''}${c.ref_tables?.length ? ' → ' + c.ref_tables.map(esc).join(', ') : ''}`, sx, sy);
  else if (t) tip(`<b>${esc(t.business_object || t.name)}</b> <span class="mono">${esc(t.name)}</span><br>${t.area} › ${esc(t.subarea)} · ${t.n_columns} columns · ${t.inbound} roads in, ${t.outbound} out<br>${t.apis} API operations · ${t.procs} processes · ${t.n_domains} security domains`, sx, sy);
  else tip(null);
  S.canvas.style.cursor = t ? 'pointer' : '';
}
function tip(html, x, y) {
  const el = $('#mtip');
  if (!html) { el.style.display = 'none'; return; }
  el.innerHTML = html; el.style.display = 'block';
  const w = el.offsetWidth, h = el.offsetHeight;
  el.style.left = Math.min(S.W - w - 8, x + 14) + 'px'; el.style.top = (y + h + 20 > S.H ? y - h - 10 : y + 16) + 'px';
}
function clickAt(sx, sy) {
  const t = hit(sx, sy);
  if (!t) { if (S.sel) { S.sel = null; panel(); S.dirty = true; } return; }
  const c = colAt(t, sx, sy);
  if (c && c.ref_tables?.length && S.byName.has(c.ref_tables[0])) { select(S.byName.get(c.ref_tables[0]), true); return; }
  select(t, S.cam.k * t.r.w < 60);
}
function select(t, fly) {
  S.sel = t; panel(); S.dirty = true;
  if (fly) flyTo(t.r, 0.55);
}

/* ---------- search ---------- */
let index = [];
const RANK = { Area: 0, 'Sub-area': 0, Table: 0, Process: 0.5, 'Security group': 0.8, Domain: 1.5, Column: 3 };
function buildIndex() {
  index = [];
  for (const d of S.districts) index.push({ kind: 'Area', label: d.name, key: d.name.toLowerCase(), go: () => { S.focus = null; flyTo(d.r, 0.95); } });
  for (const s of S.subs) index.push({ kind: 'Sub-area', label: s.name, sub: s.area, key: s.name.toLowerCase(), go: () => flyTo(s.r, 0.9) });
  for (const t of S.tables) index.push({ kind: 'Table', label: t.business_object || t.name, sub: t.name, key: (t.name + ' ' + (t.business_object || '')).toLowerCase(), go: () => select(t, true) });
  for (const p of S.procs) index.push({ kind: 'Process', label: p.name, sub: p.area, key: p.name.toLowerCase(), go: () => showProcess(p) });
  for (const g of S.groups) index.push({ kind: 'Security group', label: g.group_name, sub: g.area, key: g.group_name.toLowerCase(), go: () => showGroup(g) });
  for (const d of S.domains?.values() || []) index.push({ kind: 'Domain', label: d.domain, sub: d.kind, key: d.domain.toLowerCase(), go: () => showDomain(d) });
  for (const [tn, cs] of S.columns || []) for (const c of cs) index.push({ kind: 'Column', label: c.field || c.column_name, sub: tn + '.' + c.column_name, key: (c.column_name + ' ' + (c.field || '') + ' ' + tn).toLowerCase(), col: 1, go: () => goColumn(tn, c) });
}
function search(text) {
  const t = text.trim().toLowerCase(); if (!t) return [];
  const words = t.split(/\s+/), out = [];
  for (const it of index) {
    if (!words.every((w) => it.key.includes(w))) continue;
    const score = (it.key.startsWith(t) ? 0 : it.key.includes(t) ? 1 : 2) + (RANK[it.kind] || 0) + it.key.length / 200;
    out.push([score, it]);
  }
  return out.sort((a, b) => a[0] - b[0]).slice(0, 14).map((x) => x[1]);
}
function wireSearch() {
  const inp = $('#mq'), res = $('#mres');
  let items = [], active = 0;
  const render = () => {
    res.innerHTML = items.map((it, i) => `<div class="mr${i === active ? ' on' : ''}" data-i="${i}"><span class="mk">${it.kind}</span> ${esc(it.label)} <small>${esc(it.sub || '')}</small></div>`).join('');
    res.style.display = items.length ? 'block' : 'none';
  };
  const pick = (i) => { const it = items[i]; if (!it) return; inp.value = it.label; items = []; render(); inp.blur(); it.go(); };
  inp.addEventListener('input', () => { items = search(inp.value); active = 0; render(); });
  inp.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown') { active = Math.min(items.length - 1, active + 1); render(); e.preventDefault(); }
    if (e.key === 'ArrowUp') { active = Math.max(0, active - 1); render(); e.preventDefault(); }
    if (e.key === 'Enter') pick(active);
    if (e.key === 'Escape') { items = []; render(); }
  });
  res.addEventListener('mousedown', (e) => { const r = e.target.closest('.mr'); if (r) { e.preventDefault(); pick(+r.dataset.i); } });
  inp.addEventListener('blur', () => setTimeout(() => { items = []; render(); }, 150));
}
function goTo(arg) {
  const t = S.byName.get(arg); if (t) return select(t, true);
  const p = S.procs.find((p) => p.bp_id === arg); if (p) return showProcess(p);
}
function goColumn(tn, c) {
  const t = S.byName.get(tn); S.sel = t; S.pin = c; panel(); S.dirty = true;
  flyTo(t.r, 0.9);
}
function boundsOf(ts) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const t of ts) { x0 = Math.min(x0, t.r.x); y0 = Math.min(y0, t.r.y); x1 = Math.max(x1, t.r.x + t.r.w); y1 = Math.max(y1, t.r.y + t.r.h); }
  return { x: x0, y: y0, w: Math.max(20, x1 - x0), h: Math.max(20, y1 - y0) };
}
function showProcess(p) {
  const ts = (S.procTables.get(p.bp_id) || []).map((n) => S.byName.get(n)).filter(Boolean);
  // order the stops so the line does not zig-zag: greedy nearest neighbour from the left-most stop
  const left = ts.slice(), route = [];
  if (left.length) { left.sort((a, b) => center(a).x - center(b).x); route.push(left.shift()); }
  while (left.length) {
    const c = center(route[route.length - 1]);
    let bi = 0, bd = Infinity;
    left.forEach((t, i) => { const d = Math.hypot(center(t).x - c.x, center(t).y - c.y); if (d < bd) { bd = d; bi = i; } });
    route.push(left.splice(bi, 1)[0]);
  }
  S.focus = { kind: 'process', label: p.name, set: new Set(ts.map((t) => t.name)), route, p };
  S.sel = null; panel();
  if (ts.length) flyTo(boundsOf(ts), 0.8);
  S.dirty = true;
}
function tablesForDomains(names) {
  const set = new Set();
  for (const n of names) for (const t of S.domains?.get(n)?.tables || []) set.add(t);
  return set;
}
function showDomain(d) {
  const set = new Set(d.tables);
  S.focus = { kind: 'domain', label: d.domain, set, d }; S.sel = null; panel();
  const ts = [...set].map((n) => S.byName.get(n)).filter(Boolean);
  if (ts.length) flyTo(boundsOf(ts), 0.85);
  S.dirty = true;
}
function showGroup(g) {
  const doms = String(g.typical_domains || '').split(/;\s*/).map((s) => s.trim()).filter(Boolean);
  const set = tablesForDomains(doms);
  S.focus = { kind: 'group', label: g.group_name, set, g, doms }; S.sel = null; panel();
  const ts = [...set].map((n) => S.byName.get(n)).filter(Boolean);
  if (ts.length) flyTo(boundsOf(ts), 0.85);
  S.dirty = true;
}

/* ---------- side panel ---------- */
function panel() {
  const el = $('#mpanel'), t = S.sel, f = S.focus;
  $('#minsight').style.visibility = t || f || S.hideInsight ? 'hidden' : '';
  if (!t && !f) { el.style.display = 'none'; return; }
  el.style.display = 'block';
  if (t) {
    const outs = (S.out.get(t.name) || []).slice().sort((a, b) => b.n - a.n), ins = (S.inn.get(t.name) || []).slice().sort((a, b) => b.n - a.n);
    const procs = S.procs.filter((p) => (S.procTables.get(p.bp_id) || []).includes(t.name));
    const link = (n) => `<a class="tl" data-t="${esc(n)}">${esc(n)}</a>`;
    el.innerHTML = `<button class="mx" title="Close">×</button>
      <div class="desc">${t.area} › ${esc(t.subarea)}</div><h3>${esc(t.business_object || t.name)}</h3><div class="mono">${esc(t.name)}</div>
      <div class="mstats"><span><b>${t.n_columns}</b> columns</span><span><b>${t.apis}</b> API ops</span><span><b>${t.procs}</b> processes</span><span><b>${t.n_domains}</b> domains</span></div>
      ${outs.length ? `<h4>Roads out (${outs.length})</h4><div>${outs.slice(0, 12).map((e) => link(e.to_table)).join(' · ')}${outs.length > 12 ? ' …' : ''}</div>` : ''}
      ${ins.length ? `<h4>Roads in (${ins.length})</h4><div>${ins.slice(0, 12).map((e) => link(e.from_table)).join(' · ')}${ins.length > 12 ? ' …' : ''}</div>` : ''}
      ${procs.length ? `<h4>Transit lines (processes)</h4><div>${procs.map((p) => `<a class="tl" data-p="${esc(p.bp_id)}">${esc(p.name)}</a>`).join(' · ')}</div>` : ''}
      <p><a class="tl" href="#tables/${encodeURIComponent(t.name)}">Open in Tables →</a></p>
      <p class="desc">Zoom in to see the columns as rooms. Click a blue room to follow that link.</p>`;
  } else if (f.kind === 'process') {
    const p = f.p;
    el.innerHTML = `<button class="mx" title="Close">×</button><div class="desc">Transit line · ${p.area} › ${esc(p.subarea || '')}</div><h3>${esc(p.name)}</h3>
      <p>${esc(p.purpose || '')}</p>
      <div class="kv2"><div>Initiators</div><div>${esc(p.initiators || '—')}</div><div>Approvers</div><div>${esc(p.approvers || '—')}</div></div>
      <h4>Stops (${f.route.length} tables)</h4><div>${f.route.map((t) => `<a class="tl" data-t="${esc(t.name)}">${esc(t.name)}</a>`).join(' → ') || 'No tables mapped yet.'}</div>
      <h4>Steps</h4><div class="desc">${esc(p.steps || '')}</div>
      <p><a class="tl" href="#processes/${encodeURIComponent(p.bp_id)}">Open in Processes →</a></p>`;
  } else if (f.kind === 'group') {
    el.innerHTML = `<button class="mx" title="Close">×</button><div class="desc">Security group · ${esc(f.g.area)}</div><h3>${esc(f.label)}</h3>
      <div class="desc">${esc(f.g.group_type || '')}</div><p>Lit up: <b>${f.set.size}</b> tables it can typically reach through ${f.doms.length} domains.</p>
      <h4>Domains</h4><div>${f.doms.map((d) => `<a class="tl" data-d="${esc(d)}">${esc(d)}</a>`).join(' · ')}</div>
      <h4>Typical processes</h4><div class="desc">${esc(f.g.typical_processes || '')}</div>`;
  } else {
    el.innerHTML = `<button class="mx" title="Close">×</button><div class="desc">Security domain · ${esc(f.d.kind)}</div><h3>${esc(f.label)}</h3>
      <p>Secures <b>${f.set.size}</b> tables (lit up on the map).</p><p><a class="tl" href="#security/${encodeURIComponent(f.label)}">Open in Security →</a></p>`;
  }
  el.querySelector('.mx').onclick = () => { S.sel = null; S.focus = null; panel(); S.dirty = true; };
  el.querySelectorAll('a[data-t]').forEach((a) => (a.onclick = () => select(S.byName.get(a.dataset.t), true)));
  el.querySelectorAll('a[data-p]').forEach((a) => (a.onclick = () => showProcess(S.procs.find((p) => p.bp_id === a.dataset.p))));
  el.querySelectorAll('a[data-d]').forEach((a) => (a.onclick = () => { const d = S.domains?.get(a.dataset.d); if (d) showDomain(d); }));
}

/* ---------- drawing ---------- */
function frame(now) {
  if (S.anim) S.anim(now);
  if (S.dirty && S.W && $('#v-map').classList.contains('on')) { S.dirty = false; draw(); }
  requestAnimationFrame(frame);
}
function fillFor(t) {
  switch (S.overlay) {
    case 'api': return ramp(t.apis === 0 ? 0 : t.apis <= 3 ? 0.35 : t.apis <= 15 ? 0.7 : 1);
    case 'proc': return ramp(t.procs === 0 ? 0 : t.procs <= 2 ? 0.5 : 1);
    case 'sec': return ramp(t.n_domains === 0 ? 0 : t.n_domains <= 3 ? 0.5 : 1);
    case 'gaps': return t.apis && t.procs ? theme.ok : t.apis || t.procs ? theme.warn : theme.bad;
    default: return col(t.area);
  }
}
function shape(ctx, o, r) {
  ctx.beginPath();
  if (o.shape === 'circle') { const [x, y] = toScreen(o.c.x, o.c.y); ctx.arc(x, y, (o.rad ?? o.r.w / 2) * S.cam.k, 0, Math.PI * 2); }
  else { const [x, y] = toScreen(o.r.x, o.r.y); const w = o.r.w * S.cam.k, h = o.r.h * S.cam.k; ctx.roundRect ? ctx.roundRect(x, y, w, h, Math.min(r, w / 4, h / 4)) : ctx.rect(x, y, w, h); }
}
const visible = (r) => { const k = S.cam.k, x = (r.x - S.cam.x) * k, y = (r.y - S.cam.y) * k; return x + r.w * k > 0 && y + r.h * k > 0 && x < S.W && y < S.H; };
function label(ctx, text, x, y, maxW, size, weight = 500, color = theme.ink, align = 'left') {
  ctx.font = `${weight} ${size}px Inter, system-ui, sans-serif`; ctx.fillStyle = color; ctx.textAlign = align;
  let s = String(text);
  if (ctx.measureText(s).width > maxW) { while (s.length > 1 && ctx.measureText(s + '…').width > maxW) s = s.slice(0, -1); s += '…'; }
  if (s.length > 1) ctx.fillText(s, x, y);
}
// A label on a small plate, so it stays readable over the buildings underneath.
function plate(ctx, text, x, y, size, weight, color, align = 'left', maxW = 400) {
  ctx.font = `${weight} ${size}px Inter, system-ui, sans-serif`;
  const w = Math.min(maxW, ctx.measureText(text).width) + size * 0.8, h = size * 1.45;
  const x0 = align === 'center' ? x - w / 2 : x - size * 0.4;
  ctx.fillStyle = S.layout === 'galaxy' ? alpha(N('surface'), 0.85) : alpha(theme.panel, 0.9);
  ctx.beginPath(); ctx.roundRect ? ctx.roundRect(x0, y - size * 1.05, w, h, h / 2) : ctx.rect(x0, y - size * 1.05, w, h); ctx.fill();
  label(ctx, text, x, y, maxW, size, weight, color, align);
}
function curve(ctx, a, b, bend = 0.18) {
  const [x1, y1] = toScreen(a.x, a.y), [x2, y2] = toScreen(b.x, b.y);
  const mx = (x1 + x2) / 2, my = (y1 + y2) / 2, dx = x2 - x1, dy = y2 - y1;
  ctx.moveTo(x1, y1); ctx.quadraticCurveTo(mx - dy * bend, my + dx * bend, x2, y2);
}

function draw() {
  const ctx = S.ctx, k = S.cam.k, galaxy = S.layout === 'galaxy';
  ctx.setTransform(S.dpr, 0, 0, S.dpr, 0, 0);
  ctx.fillStyle = galaxy ? N('bg') : theme.bg; ctx.fillRect(0, 0, S.W, S.H);
  if (galaxy) stars(ctx);
  const dim = S.focus?.set || (S.sel ? neighbourhood(S.sel) : null);
  const ink = galaxy ? N('ink') : theme.ink, muted = galaxy ? N('ink-2') : theme.muted;

  // districts (areas)
  for (const d of S.districts) {
    if (!visible(d.r)) continue;
    const c = col(d.name);
    if (galaxy) {
      const [x, y] = toScreen(d.c.x, d.c.y), R = d.rad * k;
      const g = ctx.createRadialGradient(x, y, 0, x, y, R);
      g.addColorStop(0, alpha(c, 0.33)); g.addColorStop(0.6, alpha(c, 0.09)); g.addColorStop(1, alpha(c, 0));
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, R, 0, Math.PI * 2); ctx.fill();
    } else {
      shape(ctx, d, 14); ctx.fillStyle = alpha(c, 0.08); ctx.fill(); ctx.strokeStyle = alpha(c, 0.4); ctx.lineWidth = 1.5; ctx.stroke();
    }
  }
  // highways between neighbourhoods (zoomed out)
  const hwAlpha = Math.max(0, Math.min(1, (0.9 - k) / 0.6));
  if (S.roads && hwAlpha > 0.02 && !S.sel) {
    const max = S.highways.at(-1)?.n || 1;
    for (const h of S.highways) {
      if (h.n < max * 0.02) continue;
      ctx.beginPath(); curve(ctx, center(h.a), center(h.b));
      ctx.strokeStyle = alpha(galaxy ? N('ink-2') : theme['ink-3'], (galaxy ? 0.3 : 0.22) * hwAlpha);
      ctx.lineWidth = Math.max(0.6, Math.sqrt(h.n / max) * 9 * Math.min(1, k * 2.5)); ctx.stroke();
    }
  }
  // neighbourhoods (sub-areas)
  for (const s of S.subs) {
    if (!visible(s.r)) continue;
    const sw = s.r.w * k;
    if (galaxy) { if (sw > 30) { shape(ctx, s); ctx.strokeStyle = alpha(col(s.area), 0.25); ctx.lineWidth = 1; ctx.stroke(); } }
    else { shape(ctx, s, 6); ctx.fillStyle = alpha(theme.surface, theme.dark ? 0.35 : 0.65); ctx.fill(); ctx.strokeStyle = theme.line; ctx.lineWidth = 1; ctx.stroke(); }
  }
  // buildings (tables)
  for (const s of S.subs) {
    if (!visible(s.r)) continue;
    for (const t of s.tables) {
      if (!visible(t.r)) continue;
      const w = t.r.w * k, faded = dim && !dim.has(t.name);
      ctx.globalAlpha = faded ? 0.13 : 1;
      shape(ctx, t, 2);
      if (galaxy) {
        const [x, y] = toScreen(t.c.x, t.c.y), R = t.rad * k, c = fillFor(t);
        if (R < 1.2) { ctx.fillStyle = c; ctx.fillRect(x - 0.8, y - 0.8, 1.6, 1.6); ctx.globalAlpha = 1; continue; }
        const g = ctx.createRadialGradient(x - R * 0.35, y - R * 0.35, R * 0.1, x, y, R);
        g.addColorStop(0, alpha(N('ink'), 0.8)); g.addColorStop(0.25, c); g.addColorStop(1, alpha(c, 0.6));
        ctx.fillStyle = g; ctx.fill();
      } else {
        ctx.fillStyle = S.overlay === 'area' ? alpha(fillFor(t), 0.85) : fillFor(t); ctx.fill();
        if (w > 6) { ctx.strokeStyle = alpha(theme.bg, 0.6); ctx.lineWidth = 0.8; ctx.stroke(); }
      }
      ctx.globalAlpha = 1;
    }
  }
  // building labels and rooms (columns)
  for (const s of S.subs) {
    if (!visible(s.r)) continue;
    for (const t of s.tables) {
      t._grid = null;
      if (!visible(t.r)) continue;
      const w = t.r.w * k, h = t.r.h * k;
      if (w > 170 && h > 110 && S.columns) { rooms(ctx, t, galaxy); continue; }
      if (w > 46 && h > 16) {
        const [x, y] = toScreen(t.r.x, t.r.y), fs = Math.min(15, Math.max(9, w / 12));
        const faded = dim && !dim.has(t.name);
        ctx.globalAlpha = faded ? 0.3 : 1;
        const tc = galaxy ? N('ink') : readableOn(fillFor(t));
        label(ctx, t.business_object || t.name, galaxy ? x + w / 2 : x + 4, galaxy ? y + h / 2 + fs / 3 : y + fs + 2, w - 8, fs, 600, tc, galaxy ? 'center' : 'left');
        if (h > 40 && !galaxy) label(ctx, `${t.n_columns} cols`, x + 4, y + fs * 2 + 5, w - 8, fs * 0.8, 400, alpha(tc, 0.75));
        ctx.globalAlpha = 1;
      }
    }
  }
  // neighbourhood labels
  for (const s of S.subs) {
    if (!visible(s.r)) continue;
    const sw = s.r.w * k;
    if (sw < 70) continue;
    const fs = Math.min(16, Math.max(10, sw / 16));
    if (galaxy) { if (s.r.w * k > 120 && !lone(s)) { const [x, y] = toScreen(s.c.x, s.r.y); plate(ctx, s.name, x, y - 4, Math.min(13, fs), 600, muted, 'center', sw * 1.4); } }
    else { const [x, y] = toScreen(s.r.x, s.r.y); plate(ctx, s.name, x + 6, y + 12, Math.min(11, fs), 600, theme.muted, 'left', sw - 12); }
  }
  roads(ctx);
  transit(ctx);
  // district labels: big when zoomed out, fade as you go in
  for (const d of S.districts) {
    if (!visible(d.r)) continue;
    const w = d.r.w * k, n = d.subs.reduce((a, s) => a + s.tables.length, 0);
    const fs = Math.min(34, Math.max(12, w / 12));
    const txt = `${d.name} · ${n} tables`;
    if (galaxy) { const [x, y] = toScreen(d.c.x, d.r.y); plate(ctx, txt, x, y + fs * 0.6, Math.min(18, fs), 700, col(d.name), 'center', 400); }
    else { const [x, y] = toScreen(d.r.x, d.r.y); plate(ctx, txt, x + 14, y + 22, Math.min(16, Math.max(12, fs * 0.6)), 700, col(d.name), 'left', w - 28); }
  }
  // hover and selection outlines
  for (const [t, c, lw] of [[S.hover, theme.accent, 1.5], [S.sel, theme.accent, 3]]) {
    if (!t) continue; shape(ctx, t, 2); ctx.strokeStyle = c; ctx.lineWidth = lw; ctx.stroke();
  }
  hud();
}

function neighbourhood(t) {
  const set = new Set([t.name]);
  for (const e of S.out.get(t.name) || []) set.add(e.to_table);
  for (const e of S.inn.get(t.name) || []) set.add(e.from_table);
  return set;
}

// Roads: the selected (or hovered, when zoomed in) table's relationships, drawn as curves to the other tables.
function roads(ctx) {
  if (!S.roads) return;
  const t = S.sel || (S.cam.k > 1.2 ? S.hover : null);
  if (!t || (t._grid && t.r.w * S.cam.k > 170)) return; // inside a building, only the hovered room's link is drawn
  const c = center(t);
  ctx.lineCap = 'round';
  for (const [list, dir] of [[S.out.get(t.name) || [], 1], [S.inn.get(t.name) || [], -1]]) {
    for (const e of list) {
      const o = S.byName.get(dir > 0 ? e.to_table : e.from_table); if (!o) continue;
      ctx.beginPath(); curve(ctx, c, center(o), dir > 0 ? 0.15 : -0.15);
      ctx.strokeStyle = alpha(dir > 0 ? theme['series-1'] : theme['series-2'], dir > 0 ? 0.8 : 0.65);
      ctx.lineWidth = Math.min(4, 1 + Math.log2(e.n + 1)); ctx.setLineDash(dir > 0 ? [] : [5, 4]); ctx.stroke();
    }
  }
  ctx.setLineDash([]);
}

// Transit line for a business process: a metro line through the tables it touches, with stations.
function transit(ctx) {
  const f = S.focus; if (!f || f.kind !== 'process' || !f.route.length) return;
  const pts = f.route.map((t) => toScreen(center(t).x, center(t).y));
  const c = col(f.p.area);
  ctx.lineJoin = 'round'; ctx.lineCap = 'round';
  for (const [w, s] of [[9, alpha(S.layout === 'galaxy' ? N('bg') : theme.bg, 0.85)], [5, c]]) {
    ctx.beginPath(); pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.strokeStyle = s; ctx.lineWidth = w; ctx.stroke();
  }
  pts.forEach(([x, y], i) => {
    ctx.beginPath(); ctx.arc(x, y, 7, 0, Math.PI * 2); ctx.fillStyle = S.layout === 'galaxy' ? N('surface') : theme.surface; ctx.fill(); ctx.lineWidth = 3; ctx.strokeStyle = c; ctx.stroke();
    if (S.cam.k > 0.25 || pts.length < 12) label(ctx, f.route[i].business_object || f.route[i].name, x + 10, y - 8, 160, 11, 600, S.layout === 'galaxy' ? N('ink') : theme.ink);
  });
}

// Rooms: when a building is big on screen, its columns are drawn inside it as a grid of rooms, coloured by key type.
function rooms(ctx, t, galaxy) {
  const k = S.cam.k, cs = S.columns.get(t.name) || [];
  const [x, y] = toScreen(t.r.x, t.r.y), w = t.r.w * k, h = t.r.h * k;
  const faded = S.focus?.set && !S.focus.set.has(t.name);
  ctx.globalAlpha = faded ? 0.35 : 1;
  if (!galaxy) { ctx.fillStyle = theme.panel; ctx.beginPath(); ctx.roundRect ? ctx.roundRect(x, y, w, h, 3) : ctx.rect(x, y, w, h); ctx.fill(); ctx.strokeStyle = col(t.area); ctx.lineWidth = 2; ctx.stroke(); }
  else { ctx.fillStyle = alpha(N('surface'), 0.9); ctx.fillRect(x, y, w, h); }
  const head = Math.min(34, Math.max(18, h * 0.12));
  label(ctx, t.business_object || t.name, x + 6, y + head * 0.6, w - 12, Math.min(16, head * 0.55), 700, galaxy ? N('ink') : theme.ink);
  label(ctx, `${t.name} · ${cs.length} columns`, x + 6, y + head * 0.95, w - 12, Math.min(11, head * 0.33), 400, galaxy ? N('ink-2') : theme.muted);
  const gx = x + 4, gy = y + head + 4, gw = w - 8, gh = h - head - 8;
  if (!cs.length || gh < 10) { ctx.globalAlpha = 1; return; }
  // choose a grid whose cells are about 4:1 (room for a name)
  let cols = Math.max(1, Math.round(Math.sqrt((cs.length * gw) / (gh * 4))));
  let rows = Math.ceil(cs.length / cols);
  while (cols > 1 && gh / rows > (gw / cols) / 2.2) { cols--; rows = Math.ceil(cs.length / cols); }
  const cw = gw / cols, ch = gh / rows;
  t._grid = { x: (gx - x) / k + t.r.x, y: (gy - y) / k + t.r.y, cw: cw / k, ch: ch / k, cols, rows, list: cs };
  const fs = Math.min(13, ch * 0.55, cw / 7);
  cs.forEach((c, i) => {
    const cx = gx + (i % cols) * cw, cy = gy + Math.floor(i / cols) * ch;
    if (cx > S.W || cy > S.H || cx + cw < 0 || cy + ch < 0) return;
    const kc = keyColor(c.key);
    const pinned = S.pin === c || S.hoverCol === c;
    ctx.fillStyle = pinned ? alpha(theme.accent, 0.27) : kc ? alpha(kc, galaxy ? 0.33 : 0.14) : alpha(galaxy ? N('ink') : theme.ink, galaxy ? 0.06 : 0.035);
    ctx.fillRect(cx + 0.5, cy + 0.5, cw - 1, ch - 1);
    if (kc) { ctx.fillStyle = kc; ctx.fillRect(cx + 0.5, cy + 0.5, Math.max(2, Math.min(4, cw * 0.04)), ch - 1); }
    if (fs >= 6.5) {
      label(ctx, c.field || c.column_name, cx + 6, cy + ch / 2 + fs / 3, cw - 10, fs, c.key ? 600 : 400, galaxy ? N('ink') : theme.ink);
      if (ch > fs * 2.6 && c.data_type) label(ctx, c.column_name + ' · ' + c.data_type, cx + 6, cy + ch / 2 + fs * 1.45, cw - 10, fs * 0.75, 400, galaxy ? N('ink-2') : theme.muted);
    }
  });
  // the hovered or pinned room's link to its target table
  for (const c of [S.hoverCol, S.pin]) {
    if (!c || !c.ref_tables?.length || !cs.includes(c)) continue;
    const i = cs.indexOf(c), from = { x: t._grid.x + ((i % cols) + 0.5) * t._grid.cw, y: t._grid.y + (Math.floor(i / cols) + 0.5) * t._grid.ch };
    for (const rt of c.ref_tables) {
      const o = S.byName.get(rt); if (!o) continue;
      ctx.beginPath(); curve(ctx, from, center(o), 0.2); ctx.strokeStyle = keyColor('FK'); ctx.lineWidth = 2.5; ctx.stroke();
    }
  }
  ctx.globalAlpha = 1;
}

let starCache = null;
function stars(ctx) {
  if (!starCache || starCache.w !== S.W || starCache.h !== S.H) {
    const pts = []; let s = 7;
    const rnd = () => ((s = (s * 16807) % 2147483647) / 2147483647);
    for (let i = 0; i < 400; i++) pts.push([rnd(), rnd(), rnd()]);
    starCache = { w: S.W, h: S.H, pts };
  }
  const ox = S.cam.x * S.cam.k * 0.03, oy = S.cam.y * S.cam.k * 0.03;
  for (const [a, b, c] of starCache.pts) {
    const x = ((a * S.W - ox) % S.W + S.W) % S.W, y = ((b * S.H - oy) % S.H + S.H) % S.H;
    ctx.fillStyle = alpha(N('ink'), 0.15 + c * 0.5); ctx.fillRect(x, y, c * 1.6, c * 1.6);
  }
}

// Breadcrumb and zoom level: where the middle of the screen is, from the whole map down to a room.
function hud() {
  const [wx, wy] = toWorld(S.W / 2, S.H / 2), k = S.cam.k, galaxy = S.layout === 'galaxy';
  const d = S.districts.find((d) => inside(d, wx, wy));
  const s = d && d.subs.find((s) => inside(s, wx, wy));
  const t = S.sel && S.sel.r.w * k > S.W * 0.3 ? S.sel : s && s.r.w * k > S.W * 0.5 ? s.tables.find((t) => inside(t, wx, wy)) : null;
  const names = galaxy ? ['Universe', 'Galaxy', 'Star system', 'Planet', 'Surface'] : ['Whole map', 'District', 'Neighbourhood', 'Building', 'Rooms'];
  const parts = [`<a data-c="home">${names[0]}</a>`];
  if (d && d.r.w * k > S.W * 0.4) parts.push(`<a data-c="d">${d.name}</a>`);
  if (s && s.r.w * k > S.W * 0.4) parts.push(`<a data-c="s">${esc(s.name)}</a>`);
  if (t) parts.push(`<span>${esc(t.business_object || t.name)}</span>`);
  const html = parts.join(' › ');
  const el = $('#mcrumbs');
  if (el._h !== html) {
    el._h = html; el.innerHTML = html;
    el.onclick = (e) => { const c = e.target.dataset.c; if (c === 'home') fit(true); if (c === 'd') flyTo(d.r, 0.95); if (c === 's') flyTo(s.r, 0.9); };
  }
  const lvl = t && t.r.w * k > 170 ? 4 : t ? 3 : parts.length - 1;
  const hint = (galaxy
    ? ['Scroll or pinch to zoom, drag to pan, search to fly.', 'Zoom into a star system.', 'Each planet is a table, sized by its columns.', 'Keep zooming to see the columns on its surface.', 'Each tile is a column. Gold is the key, blue links to another table.']
    : ['Scroll or pinch to zoom, drag to pan, search to fly.', 'Zoom into a neighbourhood.', 'Each block is a table, sized by its columns.', 'Keep zooming to see the columns inside.', 'Rooms are columns. Gold is the key, blue links to another table.'])[lvl];
  const lv = `<b>${names[lvl]}</b> · ${hint}`;
  if ($('#mlevel')._h !== lv) { $('#mlevel')._h = lv; $('#mlevel').innerHTML = lv; }
}
