// Shared chart and component builders (AI-030). Each function returns an HTML string, so the same code
// renders in the browser, in the Cloudflare Worker (server-rendered pages) and in Node scripts.
//
// Rules this file enforces so every page looks and reads the same:
//   - Colours are picked by slot (s1..s8), by status (good, warning, serious, critical, info, neutral) or by
//     score band. Never by hex. The CSS in design/dist/design.css maps slots to the palette for light and dark.
//   - No inline style attributes, so pages with a nonce-only Content-Security-Policy work.
//   - Every chart has a title, can carry a one-line takeaway, has a legend when it has two or more series,
//     tooltips on every mark (data-tip plus <title>) and a table view for screen readers and exact values.
//   - insight() refuses to render a finding without "why it matters" and "what to do".

export const SERIES = ['s1', 's2', 's3', 's4', 's5', 's6', 's7', 's8'];
export const STATUSES = ['good', 'warning', 'serious', 'critical', 'info', 'neutral'];
export const STATUS_LABEL = { good: 'Good', warning: 'Warning', serious: 'Serious', critical: 'Critical', info: 'Info', neutral: 'Not scored' };
export const SCORE_BANDS = [
  { min: 300, max: 579, key: 'poor', label: 'Poor' },
  { min: 580, max: 669, key: 'fair', label: 'Fair' },
  { min: 670, max: 739, key: 'good', label: 'Good' },
  { min: 740, max: 799, key: 'very-good', label: 'Very good' },
  { min: 800, max: 850, key: 'exceptional', label: 'Exceptional' },
];

export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

/** 1,284 / 12.9K / 4.2M. Pass { unit: '%' } or { prefix: '$' }. */
export function fmt(n, { unit = '', prefix = '', decimals, compact = true } = {}) {
  if (n === null || n === undefined || Number.isNaN(Number(n))) return '–';
  const v = Number(n);
  const abs = Math.abs(v);
  let out;
  if (compact && abs >= 10000) {
    out = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 }).format(v);
  } else if (decimals === undefined && !Number.isInteger(v) && abs < 1) {
    out = v.toLocaleString('en-US', { maximumSignificantDigits: 2 });
  } else {
    const d = decimals ?? (Number.isInteger(v) ? 0 : abs < 10 ? 1 : 0);
    out = v.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  return `${prefix}${out}${unit}`;
}

/** Map a colour name (s1..s8, a status, 'muted' or a band key) to its CSS class. */
export function colorClass(c, i = 0) {
  if (!c) return `ds-${SERIES[i % SERIES.length]}`;
  if (SERIES.includes(c)) return `ds-${c}`;
  if (STATUSES.includes(c)) return `ds-s${c}`;
  if (c === 'muted') return 'ds-smuted';
  if (SCORE_BANDS.some((b) => b.key === c)) return `ds-b${c}`;
  throw new Error(`design/charts: unknown colour "${c}". Use s1..s8, a status (${STATUSES.join(', ')}) or "muted".`);
}

const r1 = (x) => Math.round(x * 100) / 100;
const r6 = (x) => Math.round(x * 1e6) / 1e6;

function niceMax(v) {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  const f = v / p;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p;
}
function ticks(max, count = 4, min = 0) {
  const lo0 = Math.min(min, max), hi0 = Math.max(min, max);
  const step = niceMax(Math.max(hi0 - lo0, 1e-9) / count);
  const lo = Math.floor(lo0 / step + 1e-9) * step;
  const n = Math.max(1, Math.ceil((hi0 - lo) / step - 1e-9));
  return Array.from({ length: n + 1 }, (_, i) => r6(lo + step * i));
}
// Decimals an axis needs so neighbouring ticks never print the same label.
const tickFormat = (t, format) => {
  const step = t.length > 1 ? Math.abs(t[1] - t[0]) : 1;
  return step >= 1 || format.decimals !== undefined ? format : { ...format, decimals: Math.min(6, Math.ceil(-Math.log10(step) - 1e-9)) };
};
const noNegatives = (name, vals) => {
  if (vals.some((v) => typeof v === 'number' && v < 0)) throw new Error(`design/charts: ${name} draws magnitudes from zero and cannot show negative values. Use lineChart, or a diverging chart.`);
};
// A rectangle with rounded top corners and a square base (data end rounded, baseline square).
function colPath(x, y, w, h, r = 4) {
  if (h <= 0) return '';
  const rr = Math.min(r, w / 2, h);
  return `M${r1(x)},${r1(y + h)}V${r1(y + rr)}Q${r1(x)},${r1(y)} ${r1(x + rr)},${r1(y)}H${r1(x + w - rr)}Q${r1(x + w)},${r1(y)} ${r1(x + w)},${r1(y + rr)}V${r1(y + h)}Z`;
}

/** Chart frame: title, optional subtitle, optional takeaway (the insight), body, legend, table view. */
export function chartFrame({ title, sub, takeaway, body, legendItems, table, cls = '' }) {
  if (!title) throw new Error('design/charts: every chart needs a title');
  return `<figure class="ds-chart ${esc(cls)}">
<figcaption class="ds-chart__head"><span class="ds-chart__title">${esc(title)}</span>${sub ? `<span class="ds-chart__sub">${esc(sub)}</span>` : ''}</figcaption>
${takeaway ? `<p class="ds-chart__takeaway">${esc(takeaway)}</p>` : ''}
${body}
${legendItems && legendItems.length > 1 ? legend(legendItems) : ''}
${table ? `<details class="ds-dataview"><summary>Show as table</summary>${dataTable(table)}</details>` : ''}
</figure>`;
}

/** Legend. items: [{ label, color, shape: 'square'|'line'|'dot' }] */
export function legend(items) {
  return `<ul class="ds-legend">${items.map((it, i) => {
    const c = colorClass(it.color, i);
    const mark = it.shape === 'line'
      ? `<line class="ds-line ${c}" x1="1" y1="6" x2="11" y2="6"/>`
      : it.shape === 'dot' ? `<circle class="${c}" cx="6" cy="6" r="5"/>` : `<rect class="${c}" x="1" y="1" width="10" height="10" rx="2"/>`;
    return `<li><svg viewBox="0 0 12 12" aria-hidden="true">${mark}</svg>${esc(it.label)}</li>`;
  }).join('')}</ul>`;
}

/** Plain data table. columns: [{ key, label, num }], rows: [{...}] or arrays. */
export function dataTable({ columns, rows, caption }) {
  const cell = (row, c, i) => (Array.isArray(row) ? row[i] : row[c.key]);
  return `<div class="ds-table-wrap"><table class="ds-table">${caption ? `<caption class="ds-sr">${esc(caption)}</caption>` : ''}
<thead><tr>${columns.map((c) => `<th scope="col"${c.num ? ' class="ds-num"' : ''}>${esc(c.label)}</th>`).join('')}</tr></thead>
<tbody>${rows.map((row) => `<tr>${columns.map((c, i) => {
    const v = cell(row, c, i);
    return `<td${c.num ? ' class="ds-num"' : ''}>${c.num && typeof v === 'number' ? esc(fmt(v, c.format)) : esc(v)}</td>`;
  }).join('')}</tr>`).join('')}</tbody></table></div>`;
}

/**
 * Horizontal bars, ranked. Best for "which is biggest". Rows wrap on phones.
 * rows: [{ label, value, color?, tip? }]. color defaults to s1 for all rows (one series, one colour);
 * use a status colour per row only when the bar's state is the point, and say so in the label too.
 */
export function barList({ title, sub, takeaway, rows, max, format = {}, color = 's1', sort = true, table = true }) {
  noNegatives('barList', rows.map((r) => r.value));
  const data = sort ? [...rows].sort((a, b) => b.value - a.value) : rows;
  const top = max ?? (Math.max(...data.map((r) => r.value), 0) || 1);
  const body = `<ul class="ds-bars">${data.map((r) => {
    const pct = Math.max(0, Math.min(100, (r.value / top) * 100));
    const c = colorClass(r.color || color);
    const tip = r.tip || `${r.label}: ${fmt(r.value, format)}`;
    return `<li class="ds-bar" tabindex="0" data-tip="${esc(tip)}"><span class="ds-bar__label">${esc(r.label)}</span>
<svg aria-hidden="true"><title>${esc(tip)}</title>${pct > 0 ? `<rect class="${c}" x="0" y="0" width="${r1(pct)}%" height="100%" rx="4"/>${pct > 3 ? `<rect class="${c}" x="0" y="0" width="6" height="100%"/>` : ''}` : ''}</svg>
<span class="ds-bar__value">${esc(fmt(r.value, format))}</span></li>`;
  }).join('')}</ul>`;
  return chartFrame({ title, sub, takeaway, body,
    table: table && { columns: [{ key: 'label', label: 'Item' }, { key: 'value', label: 'Value', num: true, format }], rows: data } });
}

/**
 * Columns over categories or time. rows: [{ label, value, color? }]. highlight: index to draw in the
 * accent colour while the rest are muted (use it to point at the one column the takeaway is about).
 */
export function columnChart({ title, sub, takeaway, rows, height = 200, format = {}, color = 's1', highlight, width = 20, table = true }) {
  noNegatives('columnChart', rows.map((r) => r.value));
  const t = ticks(Math.max(0, ...rows.map((r) => r.value || 0)));
  const top = t[t.length - 1] || 1;
  const tf = tickFormat(t, format);
  // Long category labels are shortened to fit their slot; the full label stays in the tooltip and table.
  const maxChars = Math.max(3, Math.floor(40 / Math.max(rows.length, 1)));
  const short = (l) => { const str = String(l ?? ''); return str.length > maxChars ? `${str.slice(0, maxChars - 1)}…` : str; };
  const padTop = 18, padBottom = 24, plot = height - padTop - padBottom;
  const y = (v) => padTop + plot - (v / top) * plot;
  const n = rows.length;
  const grid = t.map((v) => `<line class="ds-grid-line${v === 0 ? ' ds-axis-line' : ''}" x1="0" x2="100%" y1="${r1(y(v))}" y2="${r1(y(v))}"/><text x="0" y="${r1(y(v) - 4)}" class="ds-t-num">${esc(fmt(v, tf))}</text>`).join('');
  const cols = rows.map((r, i) => {
    const cx = ((i + 0.5) / n) * 100;
    const c = highlight === undefined ? colorClass(r.color || color) : i === highlight ? colorClass(r.color || color) : 'ds-smuted';
    const tip = r.tip || `${r.label}: ${fmt(r.value, format)}`;
    const h = ((r.value || 0) / top) * plot;
    const showVal = highlight === undefined ? n <= 8 : i === highlight;
    return `<svg x="${r1(cx)}%" y="0" overflow="visible"><g data-tip="${esc(tip)}"><title>${esc(tip)}</title>
<rect class="ds-hit" x="${-width}" y="${padTop}" width="${width * 2}" height="${plot}"/>
<path class="ds-col ${c}" d="${colPath(-width / 2, y(r.value || 0), width, h)}"/>
${showVal ? `<text x="0" y="${r1(y(r.value) - 6)}" text-anchor="middle" class="ds-t-strong ds-t-num">${esc(fmt(r.value, format))}</text>` : ''}</g>
<text x="0" y="${height - 6}" text-anchor="${n > 1 && i === 0 ? 'start' : n > 1 && i === n - 1 ? 'end' : 'middle'}"${n > 1 && i === 0 ? ` dx="${-width / 2}"` : n > 1 && i === n - 1 ? ` dx="${width / 2}"` : ''}>${esc(short(r.label))}</text></svg>`;
  }).join('');
  const body = `<svg class="ds-svg" width="100%" height="${height}" role="img" aria-label="${esc(title)}">${grid}${cols}</svg>`;
  return chartFrame({ title, sub, takeaway, body,
    table: table && { columns: [{ key: 'label', label: 'Category' }, { key: 'value', label: 'Value', num: true, format }], rows } });
}

/**
 * Lines over time. series: [{ name, values: [..], color? }] (at most 4; fold the rest into "Other").
 * labels: x-axis labels, same length as values. Marks the last point of each series and labels it.
 */
export function lineChart({ title, sub, takeaway, labels, series, height = 220, format = {}, table = true, min = 0 }) {
  if (series.length > 4) throw new Error('design/charts: more than 4 lines is unreadable. Fold the rest into "Other" or use small multiples.');
  const all = series.flatMap((s) => s.values.filter((v) => v != null));
  const t = ticks(Math.max(...all, min), 4, Math.min(...all, min));
  const tf = tickFormat(t, format);
  const lo = t[0], hi = t[t.length - 1];
  const padTop = 20, padBottom = 24, plot = height - padTop - padBottom;
  const n = labels.length;
  const x = (i) => r1(n === 1 ? 50 : 2 + (i / (n - 1)) * 92);
  const y = (v) => r1(padTop + plot - ((v - lo) / (hi - lo || 1)) * plot);
  const grid = t.map((v) => `<line class="ds-grid-line${v === 0 || (v === lo && lo > 0) ? ' ds-axis-line' : ''}" x1="0" x2="100%" y1="${y(v)}" y2="${y(v)}"/><text x="0" y="${y(v) - 4}" class="ds-t-num">${esc(fmt(v, tf))}</text>`).join('');
  const step = Math.ceil(n / 6);
  const xl = labels.map((l, i) => (i % step === 0 || i === n - 1)
    ? `<text x="${x(i)}%" y="${height - 6}" text-anchor="${i === 0 && n > 1 ? 'start' : i === n - 1 && n > 1 ? 'end' : 'middle'}">${esc(l)}</text>` : '').join('');
  const placed = [];
  const lines = series.map((s, si) => {
    const c = colorClass(s.color, si);
    let segs = '';
    for (let i = 1; i < s.values.length; i++) {
      if (s.values[i - 1] == null || s.values[i] == null) continue;
      segs += `<line class="ds-line ${c}" x1="${x(i - 1)}%" y1="${y(s.values[i - 1])}" x2="${x(i)}%" y2="${y(s.values[i])}"/>`;
    }
    let last = s.values.length - 1;
    while (last > 0 && s.values[last] == null) last--;
    const hits = s.values.map((v, i) => (v == null ? '' : `<svg x="${x(i)}%" y="${y(v)}" overflow="visible"><circle class="ds-hit" r="10" data-tip="${esc(`${s.name} · ${labels[i]}: ${fmt(v, format)}`)}"><title>${esc(`${s.name} · ${labels[i]}: ${fmt(v, format)}`)}</title></circle></svg>`)).join('');
    let end = '';
    if (s.values[last] != null) {
      const ey = y(s.values[last]);
      // Direct-label the end value only where it will not collide with another series' label (no stacking).
      const free = placed.every((py) => Math.abs(py - ey) >= 16);
      if (free) placed.push(ey);
      end = `<svg x="${x(last)}%" y="${ey}" overflow="visible"><circle class="ds-dot ${c}" r="4.5"/>${free ? `<text x="-8" y="-9" text-anchor="end" class="ds-t-strong ds-t-num">${esc(fmt(s.values[last], format))}</text>` : ''}</svg>`;
    }
    return `<g>${segs}${end}${hits}</g>`;
  }).join('');
  const body = `<svg class="ds-svg" width="100%" height="${height}" role="img" aria-label="${esc(title)}">${grid}${xl}${lines}</svg>`;
  return chartFrame({ title, sub, takeaway, body,
    legendItems: series.map((s, i) => ({ label: s.name, color: s.color || SERIES[i], shape: 'line' })),
    table: table && { columns: [{ key: 'x', label: 'Period' }, ...series.map((s) => ({ key: s.name, label: s.name, num: true, format }))],
      rows: labels.map((l, i) => Object.fromEntries([['x', l], ...series.map((s) => [s.name, s.values[i]])])) } });
}

/** Tiny trend line for stat tiles. Muted line, last point in the accent. */
export function sparkline(values, { color = 's1', height = 28, label = 'Trend' } = {}) {
  const vals = values.filter((v) => v != null);
  if (vals.length < 2) return '';
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const n = values.length;
  const x = (i) => r1(2 + (i / (n - 1)) * 92);
  const y = (v) => r1(4 + (height - 8) - ((v - lo) / (hi - lo || 1)) * (height - 8));
  let segs = '';
  for (let i = 1; i < n; i++) if (values[i - 1] != null && values[i] != null) segs += `<line class="ds-line ds-smuted" x1="${x(i - 1)}%" y1="${y(values[i - 1])}" x2="${x(i)}%" y2="${y(values[i])}"/>`;
  const li = n - 1;
  return `<svg class="ds-svg ds-spark" width="96" height="${height}" role="img" aria-label="${esc(label)}">${segs}${values[li] != null ? `<svg x="${x(li)}%" y="${y(values[li])}" overflow="visible"><circle class="ds-dot ${colorClass(color)}" r="3.5"/></svg>` : ''}</svg>`;
}

/** One whole split into parts, e.g. checks passed / warning / failed. parts: [{ label, value, color }] */
export function segmentedBar({ title, sub, takeaway, parts, height = 14, format = {}, table = true }) {
  noNegatives('segmentedBar', parts.map((p) => p.value));
  const total = parts.reduce((a, p) => a + (p.value || 0), 0) || 1;
  let acc = 0;
  const segs = parts.map((p, i) => {
    const w = ((p.value || 0) / total) * 100;
    const out = w > 0 ? `<rect class="ds-seg ${colorClass(p.color, i)}" x="${r1(acc)}%" y="0" width="${r1(w)}%" height="${height}" data-tip="${esc(`${p.label}: ${fmt(p.value, format)} (${Math.round(w)}%)`)}"><title>${esc(`${p.label}: ${fmt(p.value, format)} (${Math.round(w)}%)`)}</title></rect>` : '';
    acc += w;
    return out;
  }).join('');
  const body = `<svg class="ds-svg ds-segbar" width="100%" height="${height}" role="img" aria-label="${esc(title)}">${segs}</svg>`;
  return chartFrame({ title, sub, takeaway, body,
    legendItems: parts.map((p, i) => ({ label: `${p.label} ${fmt(p.value, format)}`, color: p.color || SERIES[i] })),
    table: table && { columns: [{ key: 'label', label: 'Part' }, { key: 'value', label: 'Count', num: true, format }], rows: parts } });
}

/** Progress or coverage meter. color is a status or slot. Returns a bare SVG (put it in a stat tile or row). */
export function meter({ value, max = 100, color = 's1', label = '', height = 8 }) {
  const pct = Math.max(0, Math.min(100, (value / (max || 1)) * 100));
  const tip = label ? `${label}: ${fmt(value)} of ${fmt(max)}` : `${fmt(value)} of ${fmt(max)}`;
  return `<svg class="ds-svg ds-meter" width="100%" height="${height}" role="img" aria-label="${esc(tip)}" data-tip="${esc(tip)}"><title>${esc(tip)}</title><rect class="ds-track" x="0" y="0" width="100%" height="${height}" rx="${height / 2}"/>${pct > 0 ? `<rect class="${colorClass(color)}" x="0" y="0" width="${r1(pct)}%" height="${height}" rx="${height / 2}"/>` : ''}</svg>`;
}

/** Health score gauge, 300 to 850, coloured by band. Returns the figure with value and band label. */
export function scoreGauge({ score, min = 300, max = 850, label = 'Health score', bands = SCORE_BANDS }) {
  const cx = 130, cy = 130, r = 104, th = 16;
  const ang = (v) => Math.PI * (1 - (Math.max(min, Math.min(max, v)) - min) / (max - min));
  const pt = (a, rad) => [r1(cx + rad * Math.cos(a)), r1(cy - rad * Math.sin(a))];
  const gap = 0.012;
  const arcs = bands.map((b, i) => {
    const a0 = ang(b.min) - (i === 0 ? 0 : gap), a1 = ang(i === bands.length - 1 ? b.max : b.max + 1) + (i === bands.length - 1 ? 0 : gap);
    const [x0, y0] = pt(a0, r), [x1, y1] = pt(a1, r), [x2, y2] = pt(a1, r - th), [x3, y3] = pt(a0, r - th);
    const tip = `${b.label}: ${b.min} to ${b.max}`;
    return `<path class="ds-b${b.key}" d="M${x0},${y0}A${r},${r} 0 0 1 ${x1},${y1}L${x2},${y2}A${r - th},${r - th} 0 0 0 ${x3},${y3}Z" data-tip="${esc(tip)}"><title>${esc(tip)}</title></path>`;
  }).join('');
  const has = typeof score === 'number' && Number.isFinite(score);
  // Same rule as health/score.mjs band(): the highest band whose lower bound the score reaches.
  const band = has ? [...bands].sort((a, b) => b.min - a.min).find((b) => score >= b.min) || bands[0] : null;
  const [nx, ny] = has ? pt(ang(score), r - th / 2) : [0, 0];
  const svg = `<svg class="ds-svg" viewBox="0 0 260 150" role="img" aria-label="${esc(`${label}: ${has ? `${score}, ${band.label}` : 'not scored'}`)}">${arcs}
${has ? `<circle class="ds-score__needle" cx="${nx}" cy="${ny}" r="9"/>` : ''}
<text x="${cx - r + th / 2}" y="${cy + 4}" dy="12" text-anchor="middle" class="ds-t-num">${min}</text><text x="${cx + r - th / 2}" y="${cy + 4}" dy="12" text-anchor="middle" class="ds-t-num">${max}</text></svg>`;
  return `<div class="ds-score">${svg}<div class="ds-score__value">${has ? esc(score) : '–'}</div><div class="ds-score__band">${has ? esc(band.label) : 'Not scored'}</div></div>`;
}

/** Status badge: icon + label, never colour alone. */
export function badge(status, label) {
  if (!STATUSES.includes(status)) throw new Error(`design/charts: unknown status "${status}"`);
  return `<span class="ds-badge ds-badge--${status}">${esc(label ?? STATUS_LABEL[status])}</span>`;
}

/**
 * Stat tile. delta is a signed number; deltaGood says whether up is good (default true).
 * Give it a note when the number needs a "so what".
 */
export function statTile({ label, value, unit = '', format = {}, delta, deltaGood = true, period = 'vs last run', trend, note, color = 's1' }) {
  const v = typeof value === 'number' ? fmt(value, format) : value;
  let d = '';
  if (typeof delta === 'number' && delta !== 0) {
    const good = (delta > 0) === deltaGood;
    d = `<span class="ds-delta ds-delta--${good ? 'good' : 'bad'}">${delta > 0 ? '▲' : '▼'} ${esc(fmt(Math.abs(delta), format))} <span class="ds-delta__period">${esc(period)}</span></span>`;
  } else if (delta === 0) d = `<span class="ds-delta">No change <span class="ds-delta__period">${esc(period)}</span></span>`;
  return `<div class="ds-stat"><span class="ds-stat__label">${esc(label)}</span>
<span class="ds-stat__value">${esc(v)}${unit ? `<span class="ds-stat__unit">${esc(unit)}</span>` : ''}</span>
${d || trend ? `<span class="ds-stat__foot">${d || '<span></span>'}${trend ? sparkline(trend, { color, label: `${label} trend` }) : ''}</span>` : ''}
${note ? `<span class="ds-stat__note">${esc(note)}</span>` : ''}</div>`;
}

// Links only to http(s), relative paths and in-page anchors; anything else (javascript:, data:) renders as text.
const safeHref = (h) => /^(https?:\/\/|\/(?!\/)|\.{0,2}\/|#|\?)/i.test(String(h).trim()) || !/^[a-z][a-z0-9+.-]*:/i.test(String(h).trim());
const prose = (v) => (Array.isArray(v) ? `<ul>${v.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : `<p>${esc(v)}</p>`);

/**
 * Insight card: the house pattern for every finding, check, score line and report row.
 *   found: what we saw (with the number). why: the risk or cost in plain words. todo: the next step.
 * why and todo are required. That is the definition of done for every module.
 */
export function insight({ id: iid, status = 'info', statusLabel, title, found, why, todo, evidence, owner, effort, tags = [], headingLevel = 3 }) {
  if (!title) throw new Error('design/insight: title is required');
  const missing = (v) => v === undefined || v === null || v === '' || (Array.isArray(v) && v.length === 0);
  if (missing(found)) throw new Error(`design/insight "${title}": "found" (what we saw) is required`);
  if (missing(why)) throw new Error(`design/insight "${title}": "why" (why it matters) is required`);
  if (missing(todo)) throw new Error(`design/insight "${title}": "todo" (what to do) is required`);
  const h = `h${headingLevel}`;
  const foot = [owner && `<span>Owner <b>${esc(owner)}</b></span>`, effort && `<span>Effort <b>${esc(effort)}</b></span>`,
    evidence && (evidence.href && safeHref(evidence.href) ? `<a href="${esc(evidence.href)}">${esc(evidence.label || 'Evidence')}</a>` : `<span>${esc(evidence.label || evidence)}</span>`)].filter(Boolean);
  return `<article class="ds-insight ds-insight--${esc(status)}">
<div class="ds-insight__head">${badge(status, statusLabel)}${tags.filter(Boolean).map((t) => `<span class="ds-tag ds-tag--${esc(t)}">${esc(t === 'hr' || t === 'psa' ? t.toUpperCase() : t[0].toUpperCase() + t.slice(1))}</span>`).join('')}${iid ? `<span class="ds-insight__id">${esc(iid)}</span>` : ''}
<${h} class="ds-insight__title">${esc(title)}</${h}></div>
<div class="ds-insight__body">
<div class="ds-insight__part ds-insight__part--found"><span class="ds-insight__label">What we found</span>${prose(found)}</div>
<div class="ds-insight__part ds-insight__part--why"><span class="ds-insight__label">Why it matters</span>${prose(why)}</div>
<div class="ds-insight__part ds-insight__part--do"><span class="ds-insight__label">What to do</span>${prose(todo)}</div>
</div>${foot.length ? `<div class="ds-insight__foot">${foot.join('')}</div>` : ''}</article>`;
}

/**
 * Compact, expandable row for long check lists. Shows the title and the one-line why; opens to the full insight.
 * side is trusted HTML (for example a meter() or sparkline() string); never pass user or tenant text in it.
 */
export function checkRow(opts) {
  const { title, why, status = 'info', side = '' } = opts;
  const oneLine = Array.isArray(why) ? why[0] : why;
  return `<details class="ds-check"><summary><span class="ds-check__title">${esc(title)}<span class="ds-check__why">${esc(oneLine)}</span></span>
<span class="ds-check__side">${side}${badge(status, opts.statusLabel)}<svg class="ds-check__chev" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 3l5 5-5 5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg></span></summary>
${insight({ ...opts, headingLevel: 4 })}</details>`;
}

// ---------- DOM variants, for pages where innerHTML is not allowed (Trusted Types, client-side rendering) ----------
// Same markup and classes as badge(), insight() and checkRow(), built with createElement and textContent only.

const el = (doc, tag, cls, text) => {
  const n = doc.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
};
const proseNode = (doc, v) => {
  if (!Array.isArray(v)) return el(doc, 'p', '', v);
  const ul = el(doc, 'ul');
  for (const x of v) ul.appendChild(el(doc, 'li', '', x));
  return ul;
};

/** badge() as a DOM node. */
export function badgeNode(doc, status, label) {
  if (!STATUSES.includes(status)) throw new Error(`design/charts: unknown status "${status}"`);
  return el(doc, 'span', `ds-badge ds-badge--${status}`, label ?? STATUS_LABEL[status]);
}

/** insight() as a DOM node. Same required fields: found, why and todo. */
export function insightNode(doc, { id: iid, status = 'info', title, found, why, todo, evidence, owner, effort, tags = [], headingLevel = 3 }) {
  const missing = (v) => v === undefined || v === null || v === '' || (Array.isArray(v) && v.length === 0);
  if (!title) throw new Error('design/insight: title is required');
  if (missing(found)) throw new Error(`design/insight "${title}": "found" (what we saw) is required`);
  if (missing(why)) throw new Error(`design/insight "${title}": "why" (why it matters) is required`);
  if (missing(todo)) throw new Error(`design/insight "${title}": "todo" (what to do) is required`);
  if (!STATUSES.includes(status)) throw new Error(`design/charts: unknown status "${status}"`);
  const art = el(doc, 'article', `ds-insight ds-insight--${status}`);
  const head = el(doc, 'div', 'ds-insight__head');
  head.appendChild(badgeNode(doc, status));
  for (const t of tags.filter(Boolean)) head.appendChild(el(doc, 'span', `ds-tag ds-tag--${t}`, t === 'hr' || t === 'psa' ? t.toUpperCase() : t[0].toUpperCase() + t.slice(1)));
  if (iid) head.appendChild(el(doc, 'span', 'ds-insight__id', iid));
  head.appendChild(el(doc, `h${headingLevel}`, 'ds-insight__title', title));
  art.appendChild(head);
  const body = el(doc, 'div', 'ds-insight__body');
  for (const [cls, label, v] of [['found', 'What we found', found], ['why', 'Why it matters', why], ['do', 'What to do', todo]]) {
    const part = el(doc, 'div', `ds-insight__part ds-insight__part--${cls}`);
    part.appendChild(el(doc, 'span', 'ds-insight__label', label));
    part.appendChild(proseNode(doc, v));
    body.appendChild(part);
  }
  art.appendChild(body);
  const foot = el(doc, 'div', 'ds-insight__foot');
  const kv = (k, v) => { const s = el(doc, 'span', '', `${k} `); s.appendChild(el(doc, 'b', '', v)); foot.appendChild(s); };
  if (owner) kv('Owner', owner);
  if (effort) kv('Effort', effort);
  if (evidence) {
    if (evidence.href && safeHref(evidence.href)) { const a = el(doc, 'a', '', evidence.label || 'Evidence'); a.setAttribute('href', evidence.href); foot.appendChild(a); }
    else foot.appendChild(el(doc, 'span', '', evidence.label || evidence));
  }
  if (foot.childNodes.length) art.appendChild(foot);
  return art;
}

/** checkRow() as a DOM node. side is an optional Node (for example a meter you built). */
export function checkRowNode(doc, opts) {
  const { title, why, status = 'info', side } = opts;
  const det = el(doc, 'details', 'ds-check');
  const sum = el(doc, 'summary');
  const t = el(doc, 'span', 'ds-check__title', title);
  t.appendChild(el(doc, 'span', 'ds-check__why', Array.isArray(why) ? why[0] : why));
  const s = el(doc, 'span', 'ds-check__side');
  if (side) s.appendChild(side);
  s.appendChild(badgeNode(doc, status));
  const NS = 'http://www.w3.org/2000/svg';
  const svg = doc.createElementNS(NS, 'svg');
  svg.setAttribute('class', 'ds-check__chev'); svg.setAttribute('viewBox', '0 0 16 16'); svg.setAttribute('aria-hidden', 'true');
  const path = doc.createElementNS(NS, 'path');
  for (const [k, v] of [['d', 'M6 3l5 5-5 5'], ['fill', 'none'], ['stroke', 'currentColor'], ['stroke-width', '1.8'], ['stroke-linecap', 'round'], ['stroke-linejoin', 'round']]) path.setAttribute(k, v);
  svg.appendChild(path); s.appendChild(svg);
  sum.appendChild(t); sum.appendChild(s);
  det.appendChild(sum);
  det.appendChild(insightNode(doc, { ...opts, headingLevel: 4 }));
  return det;
}

// ---------- Site structure (BRAND-001) ----------
// One list of sections for every page: the explorer's two-row nav, the Worker pages' header and docs/BRAND.md.
// Sections follow the job a person comes to do, not the module that does it. Each section opens on its own
// "Overview" view, then lists its pages. `views` are explorer hash ids in nav order.
export const BRAND = { name: 'Tenant Atlas', tagline: 'Explore Workday processes, understand the data behind them and plan changes to your tenant.' };
export const SECTIONS = [
  { id: 'map', label: 'Map', job: 'Understand Workday', href: '/#overview', views: ['overview', 'map', 'tables', 'processes', 'flows', 'cards', 'lineage', 'security', 'mydata', 'integrations', 'coverage', 'sql'] },
  { id: 'check', label: 'Check', job: 'Assess a tenant', href: '/#check', views: ['check', 'health', 'procscore', 'whatif'] },
  { id: 'build', label: 'Build', job: 'Design how work will run', href: '/#build', views: ['build', 'blueprint', 'opmodel', 'industry'] },
  { id: 'move', label: 'Move', job: 'Plan a migration', href: '/#move', views: ['move', 'connectors'] },
  { id: 'platform', label: 'Platform', job: 'Understand the platform', href: '/#platform', views: ['platform', 'arch'] },
];
// MAP-036: pages folded under a parent page. They keep their section and URL and are listed in Find a page and All
// pages, but they have no entry of their own in the section drop-down or in row two: their parent view links to them.
// docs/BRAND.md rule 6 says which pages are folded and why. MENU_MAX is rule 6's limit on a section's drop-down entries,
// counting its EXTRAS (Map's Underground layer) as well as its pages.
export const FOLDED = { flows: 'processes', cards: 'processes', lineage: 'processes', mydata: 'security', coverage: 'overview' };
export const MENU_MAX = { map: 9, default: 6 };
/** The views a section's drop-down and row two show: its views less the folded ones. */
export const menuViews = (sectionId) => (SECTIONS.find((s) => s.id === sectionId)?.views || []).filter((v) => !FOLDED[v]);
/** The section an explorer view belongs to, or '' for a view no section claims (it then shows in every section). */
export const sectionOf = (view) => SECTIONS.find((s) => s.views.includes(view))?.id || '';

// NAV-001: what each page is for, in one line, so the section menus, the "Find a page" box and the All pages index
// can say it. Keys are explorer views (#<id>) or site paths. `keys` are extra words people search with.
// `extras` are the things people look for that live inside a page (a map layer, a private sign-in page).
export const PAGES = {
  overview: { label: 'Overview', blurb: 'Find a Workday object, follow an invoice or explore a business area.', keys: 'home start summary' },
  map: { label: 'Data map', blurb: 'Every table as a street plan or a galaxy, with processes as transit lines.', keys: 'street plan galaxy universe city visual' },
  tables: { label: 'Tables', blurb: 'All 1,250 tables and their columns, relationships and APIs.', keys: 'columns fields schema catalogue' },
  processes: { label: 'Processes', blurb: 'Business processes by lifecycle stage, with the tables they touch.', keys: 'business process bp lifecycle steps approvals' },
  flows: { label: 'Process map', blurb: 'One process drawn end to end: steps, approvals and data.', keys: 'flow diagram swimlane' },
  cards: { label: 'Task cards', blurb: 'One printable card per everyday manager task: steps, who approves and what you are asked for.', keys: 'manager task card print approve move team pay timesheet requisition staff' },
  lineage: { label: 'Money trail', blurb: 'Follow an invoice line back to the hours or order behind it and forward to payment and the ledger.', keys: 'lineage audit trail order to cash quote to cash procure to pay p2p o2c invoice payment ledger journal reconciliation cfo' },
  security: { label: 'Security', blurb: 'Security domains and groups, and who can see which tables.', keys: 'domains groups access permissions sod' },
  mydata: { label: 'Data about you', blurb: 'Who can see your pay, bank details, address and other personal data, in plain words.', keys: 'employee personal data privacy who can see my pay bank address national id passport performance emergency contact gdpr' },
  integrations: { label: 'Integration types', blurb: 'Each kind of Workday integration, how to spot it and what it maps to.', keys: 'eib core connector cloud connect studio interfaces' },
  coverage: { label: 'Coverage', blurb: 'How much of the catalogue the knowledge bases explain, and the gaps.', keys: 'gaps knowledge base completeness' },
  sql: { label: 'SQL', blurb: 'Query the map in SQL, or ask in plain English.', keys: 'query duckdb ask question plain english nl2sql' },
  check: { label: 'Overview', blurb: 'What Check does: read a tenant and say what is healthy and risky.', keys: '' },
  health: { label: 'Health checks', blurb: 'The catalogue of checks a tenant health run makes.', keys: 'checks assessment audit controls' },
  procscore: { label: 'Process scores', blurb: 'Mock-up: the health score for each business process, with sample data.', keys: 'per process score business process health factors reason codes mock-up' },
  whatif: { label: 'What-if planner', blurb: 'Mock-up: stage a security group change and see conflicts and scores move, with sample data.', keys: 'what if scenario plan predict simulate sod segregation of duties persona clash security group mock-up' },
  build: { label: 'Overview', blurb: 'What Build does: blueprints for a free-to-run replacement.', keys: '' },
  blueprint: { label: 'Blueprint', blurb: 'The HR, Finance and PSA target schema built from the map.', keys: 'schema target core design replacement' },
  opmodel: { label: 'Operating model', blurb: 'Which teams and agents run each process, and how much is automated.', keys: 'teams tom target operating model roles raci agents automation task calendar sop month end close payroll cycle' },
  industry: { label: 'Industry models', blurb: 'Which financial data model fits each industry: eight decisions, signature accounts, worktags and recipe cards.', keys: 'industry fdm financial data model insurance banking saas worktags accounts recipes accelerators' },
  move: { label: 'Overview', blurb: 'What Move does: leave Workday with your data and processes.', keys: 'migrate migration' },
  connectors: { label: 'Connectors', blurb: 'Every system the migration can load, what it writes and what it cannot carry.', keys: 'salesforce scim slack business central target adapter prebuilt connector crm' },
  platform: { label: 'Overview', blurb: 'How the pieces fit, how agents connect and how sign-in works.', keys: '' },
  arch: { label: 'Architecture', blurb: 'Every module, how they connect and which AI models they use.', keys: 'modules diagram ai models system design' },
};
export const EXTRAS = [
  { section: 'map', label: 'Apps built on Workday', href: '/#integrations/apps', blurb: 'Extend and integration apps, the operations they call and the tables they reach.', keys: 'extend apps wdcli custom built dependencies impact' },
  { section: 'map', label: 'Underground', href: '/#map/underground', blurb: 'The map layer under the streets: APIs, connectors and services by access level.', keys: 'apis connectors access levels implementer layer' },
  { section: 'check', label: 'Run checks on your tenant', href: '/health', blurb: 'Sign in and check a tenant. Results stay private to you.', keys: 'tenant health sign in private', private: true },
  { section: 'build', label: 'Role task calendar', href: '/#opmodel/calendar', blurb: 'Every team\'s recurring tasks, dated from your close, payroll and HR calendar, and joined into end-to-end cycles.', keys: 'calendar sop month end close payroll cut-off tasks schedule cycles swimlane bpmn sipoc raci apqc workflow' },
  { section: 'build', label: 'Work by persona, team or group', href: '/#opmodel/lenses', blurb: 'The same tasks by persona, team, security group or business role, from the year view down to each process step.', keys: 'lens persona payroll manager controller security group role department year drill down l1 l5 separation of duties' },
  { section: 'platform', label: 'Tenant connections', href: '/connections', blurb: 'Connect a Workday tenant for the live tools.', keys: 'connect sign in oauth credentials', private: true },
  { section: 'platform', label: 'Design system', href: '/design/dist/example.html', blurb: 'Brand guidelines, page patterns, colours and type for Tenant Atlas.', keys: 'brand style tokens components' },
];
/** Every page and extra, grouped by section, in menu order: [{ section, label, href, blurb, keys, private }]. */
export function siteIndex({ base = '' } = {}) {
  const out = [];
  for (const s of SECTIONS) {
    for (const v of s.views) out.push({ section: s.id, view: v, href: `${base}/#${v}`, ...PAGES[v], label: PAGES[v]?.label || v, ...(FOLDED[v] ? { parent: FOLDED[v] } : {}) });
    for (const x of EXTRAS) if (x.section === s.id) out.push({ ...x, href: base + x.href });
  }
  return out;
}
/** The drop-down under one section: its job, then each page with one line on what it is for. Links only, no script. */
export function sectionMenu(sectionId, { base = '', tag = 'div', id = '' } = {}) {
  const s = SECTIONS.find((x) => x.id === sectionId);
  if (!s) return '';
  const items = siteIndex({ base }).filter((p) => p.section === sectionId && !p.parent).map((p) => `<li><a href="${esc(p.href)}"${p.view ? ` data-v="${esc(p.view)}"` : ''}>`
    + `<span class="ds-menu__label">${esc(p.label)}${p.private ? ' <span class="ds-menu__lock">Sign-in</span>' : ''}</span>`
    + `<span class="ds-menu__blurb">${esc(p.blurb || '')}</span></a></li>`).join('');
  return `<${tag} class="ds-menu"${id ? ` id="${esc(id)}"` : ''} data-menu="${esc(s.id)}"><p class="ds-menu__job">${esc(s.job)}</p><ul>${items}</ul></${tag}>`;
}

/** The brand mark: a 3 by 3 grid of points with one route through it. Colours come from CSS (.ds-mark). */
export function brandMark({ size = 22 } = {}) {
  const dots = [];
  for (const y of [6, 12, 18]) for (const x of [6, 12, 18]) dots.push(`<circle cx="${x}" cy="${y}" r="1.6"/>`);
  return `<svg class="ds-mark" width="${size}" height="${size}" viewBox="0 0 24 24" aria-hidden="true" focusable="false">`
    + `<rect class="ds-mark__tile" x="0" y="0" width="24" height="24" rx="6"/><g class="ds-mark__dots">${dots.join('')}</g>`
    + `<path class="ds-mark__route" d="M6 18 L12 12 L18 12 L18 6"/><circle class="ds-mark__pin" cx="18" cy="6" r="2.6"/></svg>`;
}

/**
 * The site header for pages outside the explorer (Worker pages, reports): brand, the five sections, and where you are.
 *   section  which section is current ('check', 'platform', ...)
 *   page     the page's own name, shown after the section ("Tenant health")
 *   base     prefix for links, '' on the site itself, the site origin on pages served elsewhere
 */
export function siteHeader({ section = '', page = '', base = '', toggle = true } = {}) {
  const sec = SECTIONS.find((s) => s.id === section);
  // NAV-001: each section shows its pages in a drop-down on hover or keyboard focus (CSS only, so CSP-safe).
  const links = SECTIONS.map((s) => `<span class="ds-secwrap"><a class="ds-sec ds-sec--${s.id}" href="${esc(base + s.href)}"${s.id === section ? ' aria-current="true"' : ''}>${esc(s.label)}</a>${sectionMenu(s.id, { base })}</span>`).join('');
  const crumb = sec && page ? `<span class="ds-crumb"><a href="${esc(base + sec.href)}">${esc(sec.label)}</a><span aria-hidden="true">/</span>${esc(page)}</span>` : '';
  return `<header class="ds-topbar"><div class="ds-topbar__inner">`
    + `<a class="ds-brand" href="${esc(base + '/#overview')}">${brandMark()}<span>${esc(BRAND.name)}</span></a>${crumb}`
    + `<nav class="ds-nav ds-nav--sections" aria-label="Sections">${links}</nav>`
    + (toggle ? `<button class="ds-theme-toggle" type="button" data-theme-toggle>Theme: system</button>` : '')
    + `</div></header>`;
}

// AI-041: what a page says about its data. Public pages promise catalogue metadata or sample data only; a signed-in
// page (Tenant health, Tenant connections) or a report generated from data it was given passes local: true.
export const FOOTER_DATA_NOTE = {
  public: "Every page shows catalogue metadata or sample data, never a customer's tenant data.",
  local: "This page can show a customer's tenant data. Only people signed in to it, or the person who generated it, see it, and it is not part of the public site.",
};

/** The footer every page ends with: what this is, that it is independent of Workday, and what data the page holds.
 *  local: true for a page that shows tenant data (signed in, or generated from a capture). */
export function siteFooter({ base = '', local = false } = {}) {
  const jobs = SECTIONS.map(s => `<a href="${esc(base + s.href)}">${esc(s.job)}</a>`).join('');
  return `<footer class="ds-site-footer"><div class="ds-footer-main"><div><b>${esc(BRAND.name)}</b><p>${esc(BRAND.tagline)}</p></div>`
    + `<nav aria-label="Explore Tenant Atlas">${jobs}<a href="${esc(base + '/#sitemap')}">All pages</a></nav></div>`
    + `<p>An independent open-source project, not affiliated with or endorsed by Workday, Inc. Workday is a trademark of Workday, Inc. ${esc(FOOTER_DATA_NOTE[local ? 'local' : 'public'])}</p></footer>`;
}
