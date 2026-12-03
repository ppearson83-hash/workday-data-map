// Tests for the shared design system (AI-030). Run with npm test.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import * as ds from '../dist/charts.mjs';
import { css, uiJs } from '../dist/design.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const tokens = JSON.parse(fs.readFileSync(path.join(here, '../src/tokens.json'), 'utf8'));

const lum = (hex) => {
  const n = hex.replace('#', '');
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(n.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };

test('design/dist is built from design/src', () => {
  execFileSync(process.execPath, [path.join(here, '../build.mjs'), '--check'], { stdio: 'pipe' });
});

test('light and dark define the same tokens', () => {
  assert.deepEqual(Object.keys(tokens.modes.light).sort(), Object.keys(tokens.modes.dark).sort());
});

for (const mode of ['light', 'dark']) {
  const t = tokens.modes[mode];
  test(`${mode}: text tokens meet WCAG AA (4.5:1) on every surface`, () => {
    for (const ink of ['ink', 'ink-2', 'ink-3', 'accent-ink', 'good-ink', 'warning-ink', 'serious-ink', 'critical-ink', 'info-ink', 'neutral-ink']) {
      for (const bg of ['surface', 'bg', 'surface-2', 'surface-sunken']) {
        const c = contrast(t[ink], t[bg]);
        assert.ok(c >= 4.5, `${mode} --${ink} on --${bg} is ${c.toFixed(2)}:1`);
      }
    }
  });
  test(`${mode}: status inks are readable on their own soft backgrounds`, () => {
    for (const s of ['good', 'warning', 'serious', 'critical', 'info', 'neutral']) {
      const c = contrast(t[`${s}-ink`], t[`${s}-soft`]);
      assert.ok(c >= 4.5, `${mode} --${s}-ink on --${s}-soft is ${c.toFixed(2)}:1`);
    }
  });
  test(`${mode}: primary button text is readable, at rest and on hover`, () => {
    for (const bg of ['accent', 'accent-hover']) {
      const c = contrast(t['ink-on-accent'], t[bg]);
      assert.ok(c >= 4.5, `${mode} --ink-on-accent on --${bg} is ${c.toFixed(2)}:1`);
    }
  });
}

test('dark chart series clear 3:1 on the dark surface', () => {
  const t = tokens.modes.dark;
  for (let i = 1; i <= 8; i++) assert.ok(contrast(t[`series-${i}`], t.surface) >= 3, `series-${i}`);
});

test('chart output is CSP-safe (no inline style attributes) and uses no raw colours', () => {
  const html = [
    ds.barList({ title: 'B', rows: [{ label: 'a', value: 3 }, { label: '<b>', value: 1 }] }),
    ds.columnChart({ title: 'C', rows: [{ label: 'x', value: 2 }, { label: 'y', value: 5 }], highlight: 1 }),
    ds.lineChart({ title: 'L', labels: ['1', '2', '3'], series: [{ name: 'a', values: [1, 2, 3] }, { name: 'b', values: [3, null, 1] }] }),
    ds.segmentedBar({ title: 'S', parts: [{ label: 'ok', value: 2, color: 'good' }, { label: 'bad', value: 1, color: 'critical' }] }),
    ds.scoreGauge({ score: 684 }), ds.scoreGauge({}), ds.meter({ value: 40 }),
    ds.statTile({ label: 'x', value: 12345, delta: -2, trend: [1, 2, 3] }),
    ds.checkRow({ title: 't', found: 'f', why: 'w', todo: 'd', status: 'warning' }),
  ].join('');
  assert.ok(!/\sstyle=/.test(html), 'found a style attribute');
  assert.ok(!/#[0-9a-f]{6}\b/i.test(html), 'found a raw hex colour');
  assert.ok(html.includes('&lt;b&gt;'), 'labels are escaped');
});

test('insight refuses a finding without why it matters or what to do', () => {
  assert.throws(() => ds.insight({ title: 't', found: 'f', todo: 'd' }), /why/);
  assert.throws(() => ds.insight({ title: 't', found: 'f', why: 'w' }), /todo/);
  assert.match(ds.insight({ title: 't', found: 'f', why: 'w', todo: ['a', 'b'], status: 'critical' }), /Why it matters[\s\S]*What to do/);
});

test('colours are picked by slot or status, never by hex', () => {
  assert.throws(() => ds.colorClass('#ff0000'), /unknown colour/);
  assert.equal(ds.colorClass('critical'), 'ds-scritical');
  assert.equal(ds.colorClass(undefined, 2), 'ds-s3');
});

test('more than four lines is refused', () => {
  assert.throws(() => ds.lineChart({ title: 'x', labels: ['a'], series: [1, 2, 3, 4, 5].map((i) => ({ name: `${i}`, values: [i] })) }), /Other/);
});

test('score bands match the tenant health score bands', async () => {
  const { band } = await import('../../health/score.mjs');
  for (const b of ds.SCORE_BANDS) { assert.equal(band(b.min), b.label); assert.equal(band(b.max), b.label); }
});

test('score gauge bands agree with health/score.mjs for any score', async () => {
  const { band } = await import('../../health/score.mjs');
  for (const score of [300, 579.5, 669.5, 739.4, 799.9, 850, 851, 900]) {
    assert.match(ds.scoreGauge({ score }), new RegExp(`ds-score__band">${band(score)}<`), `score ${score}`);
  }
  assert.match(ds.scoreGauge({ score: NaN }), /Not scored/);
});

test('edge cases render without NaN and refuse what they cannot draw', () => {
  const html = [
    ds.columnChart({ title: 'z', rows: [{ label: 'a', value: 0 }, { label: 'b', value: 0 }] }),
    ds.columnChart({ title: 'e', rows: [] }),
    ds.columnChart({ title: 'f', rows: [{ label: 'a', value: 0.02 }, { label: 'b', value: 0.013 }] }),
    ds.lineChart({ title: 'n', labels: ['1', '2', '3'], series: [{ name: 'a', values: [-10, 5, -3] }] }),
    ds.barList({ title: 'b', rows: [] }), ds.segmentedBar({ title: 's', parts: [{ label: 'a', value: 0 }] }),
  ].join('');
  assert.ok(!/NaN|Infinity/.test(html), 'NaN in output');
  assert.ok(!/>0\.0</.test(html), 'repeated tick label');
  assert.match(ds.lineChart({ title: 'n', labels: ['1', '2'], series: [{ name: 'a', values: [-10, 5] }] }), />-10</);
  assert.throws(() => ds.columnChart({ title: 'x', rows: [{ label: 'a', value: -5 }] }), /negative/);
  assert.throws(() => ds.segmentedBar({ title: 'x', parts: [{ label: 'a', value: -2 }] }), /negative/);
  assert.throws(() => ds.barList({ title: 'x', rows: [{ label: 'a', value: -1 }] }), /negative/);
});

test('insight accepts 0 as a finding, skips empty tags and refuses unsafe links', () => {
  const html = ds.insight({ title: 't', found: 0, why: 'w', todo: 'd', tags: [''], evidence: { href: 'javascript:alert(1)', label: 'x' } });
  assert.match(html, /<p>0<\/p>/);
  assert.ok(!/href="javascript/.test(html));
  assert.match(ds.insight({ title: 't', found: 'f', why: 'w', todo: 'd', evidence: { href: '/health/x', label: 'x' } }), /href="\/health\/x"/);
});

test('fmt compacts large numbers', () => {
  assert.equal(ds.fmt(1284), '1,284');
  assert.equal(ds.fmt(12900), '12.9K');
  assert.equal(ds.fmt(null), '–');
});

test('design.mjs carries the CSS and ui.js for nonce-inlined pages', () => {
  assert.match(css, /--series-1/);
  assert.match(css, /\.ds-insight/);
  assert.match(uiJs, /data-theme-toggle/);
});

test('ui.js can be inlined inside a script element', () => {
  assert.ok(!/<\/?script/i.test(uiJs), 'ui.js contains a script tag');
});

test('the score gauge labels take the chart text colour', () => {
  assert.match(ds.scoreGauge({ score: 700 }), /<svg class="ds-svg"/);
});

test('DOM variants use only safe DOM calls and keep the same structure', () => {
  // Minimal fake document: records what was built, has no innerHTML, so any HTML-string path would fail.
  const mk = (tag) => ({ tag, className: '', textContent: '', attrs: {}, childNodes: [],
    appendChild(c) { this.childNodes.push(c); return c; }, setAttribute(k, v) { this.attrs[k] = v; } });
  const doc = { createElement: mk, createElementNS: (_ns, tag) => mk(tag) };
  const opts = { id: 'X-1', status: 'critical', title: 't <b>', found: 'f', why: ['w1', 'w2'], todo: 'd', owner: 'o',
    tags: ['hr', ''], evidence: { href: 'javascript:x', label: 'e' } };
  const n = ds.insightNode(doc, opts);
  assert.equal(n.className, 'ds-insight ds-insight--critical');
  const [head, body, foot] = n.childNodes;
  assert.deepEqual(head.childNodes.map((c) => c.className), ['ds-badge ds-badge--critical', 'ds-tag ds-tag--hr', 'ds-insight__id', 'ds-insight__title']);
  assert.equal(head.childNodes[3].textContent, 't <b>');
  assert.deepEqual(body.childNodes.map((c) => c.childNodes[0].textContent), ['What we found', 'Why it matters', 'What to do']);
  assert.equal(body.childNodes[1].childNodes[1].tag, 'ul');
  assert.ok(!foot.childNodes.some((c) => c.tag === 'a'), 'unsafe link rendered as a link');
  assert.throws(() => ds.insightNode(doc, { title: 't', found: 'f', todo: 'd' }), /why/);
  const row = ds.checkRowNode(doc, opts);
  assert.equal(row.tag, 'details');
  assert.equal(row.childNodes[0].childNodes[0].childNodes[0].textContent, 'w1');
});

test('site header and footer are CSP-safe and list every section once (BRAND-001)', () => {
  const html = ds.siteHeader({ section: 'check', page: 'Tenant health' }) + ds.siteFooter() + ds.brandMark();
  assert.ok(!/\sstyle=/.test(html), 'found a style attribute');
  assert.ok(!/#[0-9a-f]{6}\b/i.test(html), 'found a raw hex colour');
  for (const s of ds.SECTIONS) assert.equal(html.split(`ds-sec--${s.id}"`).length - 1, 1, s.id);
  assert.match(html, /aria-current="true">Check</);
  assert.match(html, /not affiliated with or endorsed by Workday/);
  // AI-041: public pages promise no tenant data; a signed-in or generated page says it can show it
  assert.match(ds.siteFooter(), /never a customer&#39;s tenant data|never a customer's tenant data/);
  const local = ds.siteFooter({ local: true });
  assert.match(local, /can show a customer(&#39;|')s tenant data/);
  assert.doesNotMatch(local, /never a customer/);
  const views = ds.SECTIONS.flatMap((s) => s.views);
  assert.equal(new Set(views).size, views.length, 'a view sits in two sections');
  assert.equal(ds.sectionOf('arch'), 'platform');
  assert.equal(ds.sectionOf('nope'), '');
});

test('signed-in pages that show tenant data use the local footer (AI-041)', async () => {
  const { readFileSync } = await import('node:fs');
  const root = new URL('../../', import.meta.url);
  for (const p of ['health/page.mjs', 'connections/page.mjs']) {
    const src = readFileSync(new URL(p, root), 'utf8');
    assert.ok(src.includes('siteFooter({ local: true })'), `${p} must pass local: true`);
    assert.ok(!src.includes('siteFooter()'), `${p} still uses the public footer`);
  }
  const { pageHtml } = await import(new URL('health/page.mjs', root).href);
  const page = pageHtml('n0nce');
  assert.match(page, /can show a customer(&#39;|')s tenant data/);
  assert.doesNotMatch(page, /never a customer/);
});
