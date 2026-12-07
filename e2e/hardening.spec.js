// SEC-013 / MAP-010: security headers on the site, a DuckDB .wasm with one changed byte is refused, and the explorer
// works with every other host blocked.
import { gunzipSync, gzipSync } from 'node:zlib';
import { test, expect, openExplorer } from './fixtures.js';

test('security headers are sent with the explorer', async ({ request }) => {
  const res = await request.get('/');
  expect(res.status()).toBe(200);
  const h = res.headers();
  expect(h['content-security-policy']).toContain("frame-ancestors 'none'");
  expect(h['content-security-policy']).toContain("default-src 'self'");
  expect(h['content-security-policy']).not.toContain('extensions.duckdb.org');
  expect(h['content-security-policy']).not.toMatch(/https?:/);  // MAP-010: no other origin at all
  expect(h['x-content-type-options']).toBe('nosniff');
  expect(h['referrer-policy']).toBe('strict-origin-when-cross-origin');
});

test('a DuckDB wasm with one changed byte is refused', async ({ page }) => {
  await page.route('**/vendor/duckdb/duckdb-eh.wasm.gz', async route => {
    const wasm = gunzipSync(await (await route.fetch()).body());
    wasm[1000] ^= 0x01;
    await route.fulfill({ status: 200, contentType: 'application/octet-stream', body: gzipSync(wasm) });
  });
  await page.goto('/');
  await expect(page.locator('#status')).toHaveText(/Failed to load: DuckDB wasm failed its integrity check/, { timeout: 60_000 });
});

test('the explorer loads with every other host blocked, shows its runtime chip and answers the default query', async ({ page }) => {
  // The fixture aborts and records every request to another host; it fails the test if there was one.
  await openExplorer(page, 'sql');
  await expect(page.locator('#runtime')).toHaveText(/^Arrow · data \d{4}-\d{2}-\d{2} \([0-9a-f]{8}\) · DuckDB \d+\.\d+\.\d+$/);
  await page.locator('#sqlrun').click();
  await expect(page.locator('#sqlout tbody tr').first()).toBeVisible({ timeout: 30_000 });
});

test('the design reference page renders under the CSP (no inline script)', async ({ page }) => {
  const errors = [];
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  await page.goto('/design/dist/example.html');
  await expect(page.locator('#health > *').first()).toBeVisible();
  expect(errors).toEqual([]);
});
