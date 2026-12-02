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
