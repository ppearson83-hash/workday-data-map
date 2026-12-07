// MAP-015: the money trail. Selecting customer_invoice_line shows its upstream and downstream hops with the foreign
// key column that joins each; every step shows processes, operations and domains with sources (or "none known"); a hop
// with no key is drawn broken and listed under the gaps; the ledger hop names its operation and says it has no table.
import { test, expect, openExplorer } from './fixtures.js';

test('quote to cash: customer_invoice_line shows its hops and keys', async ({ page }) => {
  await openExplorer(page, 'lineage/o2c/customer_invoice_line');
  const v = page.locator('#v-lineage');
  await expect(v.locator('.ds-eyebrow')).toHaveText('Map · Money trail');
  await expect(v.locator('.ds-insight')).toBeVisible();
  await v.locator('#trail-catalogue summary').click();
  const sel = v.locator('.lin-sel[data-table="customer_invoice_line"]');
  await expect(sel.locator('[data-dir="upstream"]')).toContainText('billing_line.customer_invoice_line');
  await expect(sel.locator('[data-dir="downstream"]')).toContainText('customer_invoice_document');
  await expect(v.locator('.lin-node[data-table="customer_invoice_line"]')).toHaveClass(/\bon\b/);
  // Every step shows a process line or "none known", and domains or "none known"
  for (const n of await v.locator('.lin-node').all()) {
    await expect(n.locator('.lin-procs li, [data-none="process"]').first()).toBeVisible();
    await expect(n.locator('.lin-doms, [data-none="domains"]')).toHaveCount(1);
  }
  await expect(v.locator('.lin-procs .prov').first()).toBeVisible();
  // FK hops name the joining column; the ledger hop names its operation and has no table
  await expect(v.locator('.lin-hop[data-kind="fk"]').first().locator('b')).toHaveText('time_blocks_for_worker');
  await expect(v.locator('.lin-hop[data-kind="fk"]', { hasText: 'secured_to' })).toHaveCount(0);
  // The ledger shows only the journal's own rows, not the domains of tables the journal reads
  await expect(v.locator('.lin-node[data-table="ledger"]')).not.toContainText('Manage: Company');
  await expect(v.locator('.lin-hop[data-kind="api"]')).toContainText('Financial_Management.Submit_Accounting_Journal');
  await expect(v.locator('.lin-node[data-table="ledger"]')).toContainText('API-only, no catalog table');
});

test('procure to pay: a broken link is drawn and counted in the gaps', async ({ page }) => {
  await openExplorer(page, 'lineage/p2p');
  const v = page.locator('#v-lineage');
  await expect(v.getByRole('link', { name: 'Select Purchase request' })).toBeVisible();
  const broken = v.locator('.lin-hop[data-kind="broken"]');
  const n = await broken.count();
  expect(n).toBeGreaterThan(0);  // receipt_line has no key to supplier_invoice_line in the catalog
  await expect(v.locator('.lin-gaps li[data-kind="broken"]')).toHaveCount(n);
  await expect(v.locator('.lin-gaps li[data-kind="api"]')).toHaveCount(1);
  // A step from the other trail is not silently selected as something else
  await openExplorer(page, 'lineage/p2p/customer_invoice_line');
  await expect(v.locator('.lin-unknown')).toContainText('customer_invoice_line is not a step');
  // Picking a step selects it and keeps it on reload
  await v.getByRole('link', { name: 'Select Supplier payment' }).click();
  await expect(page).toHaveURL(/#lineage\/p2p\/supplier_payment$/);
  await page.reload();
  await expect(page.locator('#v-lineage .lin-sel[data-table="supplier_payment"] [data-dir="downstream"]')).toContainText('settlement_run');
});

test('reached from Processes, not from a tab; fits a phone', async ({ page }) => {
  await openExplorer(page, 'processes');
  await page.locator('#v-processes a[href="#lineage"]').click();
  await expect(page.locator('#v-lineage .trail-steps a').first()).toBeVisible();
  await expect(page.locator('#nav button[data-v="lineage"]')).toHaveCount(0);
  await expect(page.locator('#nav button[data-v="processes"]')).toHaveClass(/\bon\b/);
  await page.setViewportSize({ width: 390, height: 800 });
  await openExplorer(page, 'lineage/p2p/supplier_invoice_line');
  await expect(page.locator('#v-lineage .trail-steps a').first()).toBeVisible();
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(over).toBeLessThanOrEqual(0);
});

for (const width of [375, 684, 1280]) {
  test(`homepage to the invoice table and back at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 850 });
    await openExplorer(page);
    await expect(page.getByRole('heading', { name: 'See how Workday fits together' })).toBeVisible();
    await page.getByRole('link', { name: 'Trace project time to the ledger' }).click();
    await page.getByRole('link', { name: 'Select Customer invoice line', exact: true }).click();
    const evidence = page.locator('.lin-sel[data-table="customer_invoice_line"]');
    await expect(evidence.getByText('Verify in your tenant.')).toBeVisible();
    await expect(evidence.locator('[data-dir="upstream"] .prov').first()).toBeVisible();
    await expect(page.locator('.lin-gaps [data-kind="api"]')).toContainText('API-only');
    await evidence.getByRole('link', { name: 'Open the Customer Invoice Line table' }).click();
    await expect(page.getByRole('heading', { name: 'Customer Invoice Line', exact: true })).toBeVisible();
    const columns = page.getByRole('region', { name: 'Table columns' });
    await expect(columns.getByRole('columnheader', { name: 'column_name' })).toBeVisible();
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
    if (width === 684) {
      expect(await columns.evaluate(el => el.scrollWidth)).toBeGreaterThan(await columns.evaluate(el => el.clientWidth));
      await columns.focus();
      await page.keyboard.press('ArrowRight');
      await expect.poll(() => columns.evaluate(el => el.scrollLeft)).toBeGreaterThan(0);
    }
    await page.goBack();
    await expect(evidence).toBeVisible();
    await page.reload();
    await expect(evidence).toBeVisible();
    await evidence.getByRole('link', { name: 'Open the Customer Invoice Line table' }).click();
    await page.getByRole('link', { name: 'Back to the customer invoice line in Money trail' }).click();
    await expect(page).toHaveURL(/#lineage\/o2c\/customer_invoice_line$/);
    await expect(evidence).toBeVisible();
  });
}
