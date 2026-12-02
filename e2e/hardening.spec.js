// SEC-013: security headers on the site, and a DuckDB .wasm with one changed byte is refused.
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { test, expect } from './fixtures.js';

const WASM = 'https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@1.29.0/dist/duckdb-eh.wasm';

test('security headers are sent with the explorer', async ({ request }) => {
  const res = await request.get('/');
  expect(res.status()).toBe(200);
  const h = res.headers();
  expect(h['content-security-policy']).toContain("frame-ancestors 'none'");
  expect(h['content-security-policy']).toContain("default-src 'self'");
  expect(h['content-security-policy']).not.toContain('extensions.duckdb.org');
  expect(h['x-content-type-options']).toBe('nosniff');
  expect(h['referrer-policy']).toBe('strict-origin-when-cross-origin');
});

test('a DuckDB wasm with one changed byte is refused', async ({ page }) => {
  await page.route(WASM, async route => {
    const dir = process.env.E2E_CDN_DIR;
    const body = dir ? readFileSync(path.join(dir, 'node_modules/@duckdb/duckdb-wasm/dist/duckdb-eh.wasm'))
                     : await (await route.fetch()).body();
    const bad = Buffer.from(body);
    bad[1000] ^= 0x01;
    await route.fulfill({ status: 200, contentType: 'application/wasm', body: bad });
  });
  await page.goto('/');
  await expect(page.locator('#status')).toHaveText(/Failed to load: DuckDB wasm failed its integrity check/, { timeout: 60_000 });
});

test('the design reference page renders under the CSP (no inline script)', async ({ page }) => {
  const errors = [];
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  await page.goto('/design/dist/example.html');
  await expect(page.locator('#score > *').first()).toBeVisible();
  expect(errors).toEqual([]);
});
