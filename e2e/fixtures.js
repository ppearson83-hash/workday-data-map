// Shared fixture: fails a test on any uncaught page error or Content-Security-Policy violation, and (only when
// E2E_CDN_DIR is set) serves the pinned DuckDB .wasm from a local copy of the npm package, for sandboxes that cannot
// reach cdn.jsdelivr.net (E2E_CDN_DIR=vendor/duckdb-build after npm ci there).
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
        const file = path.join(CDN_DIR, 'node_modules/@duckdb/duckdb-wasm', rel);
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
    page.on('console', m => { if (/Content Security Policy|Refused to (load|execute|connect|apply|frame)/i.test(m.text())) errors.push('CSP: ' + m.text()); });
    await use(page);
    expect(errors, 'uncaught errors or CSP violations in the page').toEqual([]);
  },
});
export { expect };

// Open the explorer and wait until DuckDB has loaded every table and the list views have rendered.
// The explorer loads Arrow IPC only (SEC-013: no DuckDB extension is downloaded at run time).
export async function openExplorer(page, hash = '', { mode = 'Arrow' } = {}) {
  await page.goto('/' + (hash ? '#' + hash : ''));
  await expect(page.locator('#status')).toHaveText(new RegExp(`[\\d,]+ columns loaded in \\d+ ms · DuckDB in your browser \\(${mode}\\)`), { timeout: 60_000 });
  // init() sets #status before rendering the views; wait for the last lists to fill.
  for (const sel of ['#hubs tbody tr', '#tlist .row', '#plist .row', '#dlist .row']) await expect(page.locator(sel).first()).toBeAttached();
}
