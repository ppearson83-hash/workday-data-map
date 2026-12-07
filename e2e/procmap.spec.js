// Process map tab (procmap.js): L1 architecture map > L2 group > L3/L4 swimlane > L5 task card, plus BPMN export.
// Runs without DuckDB: the tab reads data/process_model.json directly.
import { test, expect } from '@playwright/test';

test('process map drills from value chains to a swimlane task card', async ({ page }) => {
  await page.goto('/#flows');
  await expect(page.locator('#v-flows')).toBeVisible();
  await expect(page.locator('#pm-arch .node.chain')).toHaveCount(7);
  expect(await page.locator('#pm-arch .node.l2').count()).toBeGreaterThan(20);
  await expect(page.locator('#v-flows .pm-ins').first()).toBeVisible();
  await page.locator('#pm-arch .node.chain[data-l1="h2r"]').click();
  await expect(page).toHaveURL(/#flows\/l1:h2r$/);
  await page.locator('#pm-body .pm-bp[data-bp="hire"]').click();
  await expect(page.locator('#pm-lane .task')).toHaveCount(12);
  await expect(page.locator('#pm-body .pm-ins.risk').first()).toBeVisible();
  await page.locator('#pm-lane .task').nth(3).click();
  await expect(page).toHaveURL(/#flows\/bp:hire:s4$/);
  await expect(page.locator('#pm-side')).toContainText('Work instruction', { ignoreCase: true });
  const dl = page.waitForEvent('download');
  await page.locator('#pm-bpmn').click();
  expect((await dl).suggestedFilename()).toBe('hire.bpmn');
});

test('both sales feedback loops open their hand-off and link to run monitoring', async ({ page }) => {
  await page.goto('/#flows/systems:revenue');
  const map = page.locator('#pm-body');
  for (const [button, source] of [
    [/PSA estimate to CRM/, 'PSA estimating'],
    [/PSA project to CRM/, 'PSA project'],
  ]) {
    await map.getByRole('button', { name: button }).click();
    const exchange = map.locator(`details[data-source="${source}"][data-destination^="CRM"]`);
    await expect(exchange.locator('summary')).toBeFocused();
    await expect(exchange.getByRole('link', { name: /Related process/ })).toBeVisible();
  }
  await map.getByRole('link', { name: 'Explore integration steps and run monitoring' }).click();
  await expect(map.getByRole('link', { name: 'Open the daily monitoring SOP' }))
    .toHaveAttribute('href', '#opmodel/task:integration_watch');
  await expect(map.locator('tbody td a').first()).toHaveAttribute('href', /^#flows\/bp:[^:]+:[^:]+$/);
});
