// SEC-003 regression check: once the site serves only public/ (pipeline/publish.json), these known
// non-public paths must not be served. Locally, e2e/serve.mjs serves public/ once it exists, like Vercel. Fixed list only: the SEC-003 spec rules out probing to discover exposure.
import { test, expect } from '@playwright/test';
import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const PUBLISH = fileURLToPath(new URL('../pipeline/publish.json', import.meta.url));

const NOT_PUBLIC = [
  '/kb/snapshot/finance/security/bp_security.csv',
  '/pipeline/source/workday_core_catalog.xlsx',
  '/backlog/BACKLOG.md',
  '/kb/reports/hr.md',
  '/tests/test_pipeline.py',
  '/mcp/data/map.json.gz',
  '/vercel.json',
  '/README.md',
  '/LESSONS.md',
  '/wrangler.jsonc',
  '/worker/index.js',
];
const PUBLIC = ['/', '/index.html', '/app.js', '/data/manifest.json', '/data/blueprint/core.json', '/data/tables.parquet', '/data/tables.arrow'];

test.describe('only published files are served', () => {
  test.skip(!existsSync(PUBLISH), 'SEC-003 (publish only public/) has not landed in this checkout');

  for (const p of NOT_PUBLIC) test(`not served: ${p}`, async ({ request }) => {
    const res = await request.get(p, { maxRedirects: 0 });
    expect([401, 403, 404]).toContain(res.status());
  });
  for (const p of PUBLIC) test(`served: ${p}`, async ({ request }) => {
    expect((await request.get(p)).status()).toBe(200);
  });
});
