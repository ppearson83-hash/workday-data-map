// Shared fixture: fails a test on any uncaught page error, any Content-Security-Policy violation, or any request to
// a host other than the site's own (MAP-010: the explorer is self-hosted, DuckDB-WASM and fonts included). Such a
// request is aborted, so a test also shows what the page does when another host is unreachable.
import { test as base, expect } from '@playwright/test';

export const test = base.extend({
  offsite: async ({}, use) => { await use([]); },
  context: async ({ context, baseURL, offsite }, use) => {
    const own = new URL(baseURL).origin;
    await context.route('**/*', route => {
      const u = route.request().url();
      if (u.startsWith('blob:') || u.startsWith('data:') || new URL(u).origin === own) return route.fallback();
      offsite.push(u);
      return route.abort('blockedbyclient');
    });
    await use(context);
    expect(offsite, 'requests to another host (MAP-010: everything is served from the site itself)').toEqual([]);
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
