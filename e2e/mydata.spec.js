// MAP-021: "Data about you". Each topic opens from its own URL, survives a reload, lists the locks and the groups with
// where each line came from, explains its terms, says no integrations are published, and never shows a person's data.
import { test, expect, openExplorer } from './fixtures.js';

test('each topic page has its own URL, locks, groups with sources and a glossary', async ({ page }) => {
  await openExplorer(page, 'mydata');
  const links = page.locator('#v-mydata .card-link');
  await expect(links).toHaveCount(8);
  await expect(page.locator('#v-mydata .ds-eyebrow').first()).toHaveText('Map · Data about you');
  const ids = await links.evaluateAll(as => as.map(a => a.dataset.topic));
  for (const id of ids) {
    await openExplorer(page, 'mydata/' + id);
    const v = page.locator('#v-mydata');
    await expect(v.locator('h1')).toBeVisible();
    await expect(v.locator('.mydata-locks tbody tr').first()).toBeVisible();
    // Every topic answers who should see and change it, even where no delivered group is documented.
    await expect(v.locator('.mydata-should dd[data-kind=view]')).toContainText('You, on your own record');
    await expect(v.locator('.mydata-locks tbody tr').first().locator('.prov')).toBeVisible();
    await expect(v.locator('.ds-insight')).toBeVisible();
    for (const g of await v.locator('.mydata-groups li').all()) await expect(g.locator('.prov')).toContainText('not read from');
    await expect(v.locator('.mydata-sent')).toHaveText(/^No integrations published yet/);
    await expect(v.locator('.mydata-glossary dt')).toHaveText(['Record', 'Security domain', 'Security group']);
  }
  // A topic's URL reopens the same page on reload.
  await openExplorer(page, 'mydata/bank');
  const q = await page.locator('#v-mydata h1').textContent();
  await page.reload();
  await expect(page.locator('#v-mydata h1')).toHaveText(q);
});

test('the topic pages fit a phone screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await openExplorer(page, 'mydata/national_id');
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test('reached from the Security view and the Worker table, not from a Map tab', async ({ page }) => {
  await openExplorer(page, 'security');
  await expect(page.locator('#nav button[data-v="mydata"]')).toHaveCount(0);
  await page.locator('#v-security .mydata-entry').click();
  await expect(page.locator('#v-mydata .card-link')).toHaveCount(8);
  await openExplorer(page, 'tables/worker');
  await expect(page.locator('#tdetail .mydata-entry')).toHaveAttribute('href', '#mydata');
});
