// Every explorer tab loads and queries the map through DuckDB-WASM.
import { test, expect, openExplorer } from './fixtures.js';

test('overview shows area cards and the most connected tables', async ({ page }) => {
  await openExplorer(page);
  const n = Number((await page.locator('#status').textContent()).match(/^([\d,]+)/)[1].replace(/,/g, ''));
  expect(n).toBeGreaterThan(15_000);
  await expect(page.locator('#areas .card')).toHaveCount(6);
  for (const area of ['HR', 'Finance', 'PSA']) await expect(page.locator('#areas .card h3', { hasText: area })).toBeVisible();
  expect(await page.locator('#hubs tbody tr').count()).toBeGreaterThan(5);
});

test('tables tab searches and opens a table with its columns', async ({ page }) => {
  await openExplorer(page);
  await page.locator('#nav button[data-v="tables"]').click();
  await expect(page.locator('#v-tables')).toBeVisible();
  await page.locator('#tq').fill('worker');
  const first = page.locator('#tlist .row').first();
  await expect(first).toBeVisible();
  await first.click();
  await expect(page).toHaveURL(/#tables\//);
  await expect(page.locator('#tdetail h2')).not.toBeEmpty();
  await expect(page.locator('#tdetail .meta')).toContainText('columns');
  expect(await page.locator('#tdetail tbody tr').count()).toBeGreaterThan(0);
});

test('processes tab lists HR, Finance and PSA processes and opens one', async ({ page }) => {
  await openExplorer(page);
  await page.locator('#nav button[data-v="processes"]').click();
  for (const area of ['HR', 'Finance', 'PSA']) {
    await page.locator('#parea').selectOption(area);
    await expect(page.locator('#plist .row').first()).toBeVisible();
  }
  await page.locator('#parea').selectOption('');
  await page.locator('#plist .row').first().click();
  await expect(page).toHaveURL(/#processes\//);
  await expect(page.locator('#pdetail h2')).not.toBeEmpty();
  await expect(page.locator('#pdetail')).toContainText('Tables touched');
});

test('security tab lists domains and security groups', async ({ page }) => {
  await openExplorer(page);
  await page.locator('#nav button[data-v="security"]').click();
  await expect(page.locator('#dlist .row').first()).toBeVisible();
  await page.locator('#dlist .row').first().click();
  await expect(page.locator('#ddetail h2')).not.toBeEmpty();
  await expect(page.locator('#ddetail')).toContainText('tables');
  await page.locator('#dkind').selectOption('__groups');
  await expect(page.locator('#dlist .row[data-g]').first()).toBeVisible();
  await page.locator('#dlist .row[data-g]').first().click();
  await expect(page.locator('#ddetail h2')).not.toBeEmpty();
});

test('blueprint tab renders the published blueprint', async ({ page }) => {
  await openExplorer(page, 'blueprint');
  await expect(page.locator('#v-blueprint')).toBeVisible();
  await expect(page.locator('#bp')).not.toContainText('Blueprint not published yet');
  expect((await page.locator('#bp').innerText()).length).toBeGreaterThan(200);
});

test('SQL tab runs the default query and an example', async ({ page }) => {
  await openExplorer(page, 'sql');
  await page.locator('#sqlrun').click();
  await expect(page.locator('#sqlout tbody tr').first()).toBeVisible();
  await expect(page.locator('#sqlout thead')).toContainText('area');
  await page.locator('#sqlq').fill('select count(*)::int as n from proc');
  await page.locator('#sqlrun').click();
  await expect(page.locator('#sqlout tbody td').first()).toHaveText(/^[1-9]\d*$/);
  await page.locator('#sqlq').fill('select * from no_such_table');
  await page.locator('#sqlrun').click();
  await expect(page.locator('#sqlout pre')).toBeVisible();
});

test('falls back to Arrow when the Parquet extension host is blocked', async ({ page }) => {
  await page.route('https://extensions.duckdb.org/**', route => route.abort());
  await openExplorer(page);
  await expect(page.locator('#status')).toContainText('(Arrow)');
  await expect(page.locator('#areas .card')).toHaveCount(6);
});
