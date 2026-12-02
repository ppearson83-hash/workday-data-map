// The Tenant health page inlines the design system's DOM builders as source (Function.prototype.toString). What the
// browser gets is the source as the Worker bundle holds it, so this test bundles health/page.mjs the way Wrangler does
// (esbuild, bundle, keepNames, ESM) and runs the builders from the served page script against a small fake DOM.
//
// It needs the esbuild that Wrangler itself uses, from the hash-checked lock in .github/deploy (npm ci --prefix
// .github/deploy, which the deploy workflow runs before this test and before wrangler deploy, with REQUIRE_ESBUILD
// set so it cannot skip). ESBUILD_PATH points it at another copy. Otherwise (npm test in CI) it is skipped, and says so.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import vm from 'node:vm';

const root = fileURLToPath(new URL('../../', import.meta.url));
let esbuild = null;
try {
  const req = createRequire(join(root, '.github/deploy/package.json'));
  esbuild = req(process.env.ESBUILD_PATH || 'esbuild');
} catch { /* not installed: skipped below */ }
if (!esbuild && process.env.REQUIRE_ESBUILD) throw new Error('health-bundle test: esbuild is required here (REQUIRE_ESBUILD) but not installed');

function fakeDom() {
  const mk = (tag) => ({ tag, children: [], attrs: {}, textContent: '', className: '',
    appendChild(c) { this.children.push(c); return c; },
    insertBefore(c, ref) { const i = this.children.indexOf(ref); if (i < 0) this.children.push(c); else this.children.splice(i, 0, c); return c; },
    removeChild(c) { this.children = this.children.filter((x) => x !== c); return c; }, get childNodes() { return this.children; },
    setAttribute(k, v) { this.attrs[k] = String(v); }, removeAttribute(k) { delete this.attrs[k]; }, addEventListener() {} });
  return { createElement: mk, createElementNS: (ns, tag) => mk(tag), createTextNode: (t) => ({ textContent: String(t), children: [] }) };
}
const text = (n) => [n.textContent || '', ...(n.children || []).map(text)].join(' ').replace(/\s+/g, ' ').trim();

test('health page: the inlined design system builders run from a Wrangler-style bundle (esbuild keepNames)', { skip: !esbuild && 'esbuild not installed (npm ci --prefix .github/deploy, or set ESBUILD_PATH)' }, async () => {
  const out = await esbuild.build({ entryPoints: [join(root, 'health/page.mjs')], bundle: true, keepNames: true, format: 'esm', platform: 'neutral', write: false, logLevel: 'silent' });
  const code = out.outputFiles[0].text;
  assert.match(code, /__name\(/, 'keepNames is on, so the bundle wraps inner functions');
  const dir = mkdtempSync(join(tmpdir(), 'health-bundle-'));
  try {
    const file = join(dir, 'page.bundle.mjs');
    writeFileSync(file, code);
    const { pageHtml } = await import(pathToFileURL(file).href);
    const script = pageHtml('n').match(/<script nonce="n">([\s\S]*?)<\/script>/)[1];
    new vm.Script(script); // the whole page script parses
    const dsn = script.slice(script.indexOf('var dsn = (function () {'), script.indexOf('})();', script.indexOf('var dsn = (function () {')) + 5);
    assert.ok(dsn.length > 500 && dsn.includes('function insightNode(doc, ') && dsn.includes('function checkRowNode(doc, '));
    const document = fakeDom(), ctx = { document };
    vm.runInNewContext(`${dsn}\nthis.dsn = dsn;`, ctx);
    const opts = { status: 'critical', id: 'HC-1', title: 'T', found: 'F', why: 'W', todo: 'D', owner: 'O', effort: 'S', evidence: { label: 'E', href: '/x' }, tags: ['hr'] };
    const card = ctx.dsn.insightNode(document, opts);
    assert.equal(card.className, 'ds-insight ds-insight--critical');
    assert.equal(text(card), 'Critical HR HC-1 T What we found F Why it matters W What to do D Owner O Effort S E');
    const row = ctx.dsn.checkRowNode(document, { ...opts, side: document.createElement('span') });
    assert.equal(row.tag, 'details');
    assert.equal(text(row), 'T W Critical Critical HR HC-1 T What we found F Why it matters W What to do D Owner O Effort S E');
    assert.equal(text(ctx.dsn.badgeNode(document, 'good', 'Green 3')), 'Green 3');
    assert.throws(() => ctx.dsn.insightNode(document, { ...opts, why: '' }), /why/);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});
