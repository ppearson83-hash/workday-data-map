// Shared fixture: fails a test on any uncaught page error, and (only when E2E_CDN_DIR is set)
// serves cdn.jsdelivr.net from a local mirror, for sandboxes that cannot reach the CDN.
import { test as base, expect } from '@playwright/test';
import { readFileSync, existsSync } from 'node:fs';
import path from 'node:path';

const CDN_DIR = process.env.E2E_CDN_DIR;
const DUCKDB = 'https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@1.29.0/';

export const test = base.extend({
  context: async ({ context }, use) => {
    if (CDN_DIR) {
      await context.route(`${DUCKDB}**`, route => {
        const rel = route.request().url().slice(DUCKDB.length);
        const file = rel === '+esm' ? path.join(CDN_DIR, 'esm.js') : path.join(CDN_DIR, 'node_modules/@duckdb/duckdb-wasm', rel);
        if (!existsSync(file)) return route.fulfill({ status: 404 });
        const type = file.endsWith('.wasm') ? 'application/wasm' : 'text/javascript';
        return route.fulfill({ status: 200, contentType: type, body: readFileSync(file) });
      });
    }
    await use(context);
  },
  page: async ({ page }, use) => {
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await use(page);
    expect(errors, 'uncaught errors in the page').toEqual([]);
  },
});
export { expect };

// Open the explorer and wait until DuckDB has loaded every table and the views have rendered.
export async function openExplorer(page, hash = '') {
  await page.goto('/' + (hash ? '#' + hash : ''));
  await expect(page.locator('#status')).toHaveText(/[\d,]+ columns loaded in \d+ ms · DuckDB in your browser \((Parquet|Arrow)\)/, { timeout: 60_000 });
}
