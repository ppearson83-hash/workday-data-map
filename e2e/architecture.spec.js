// Architecture tab (architecture/arch.js): the diagram, a module's detail with its connections, and the AI models table.
// Runs without DuckDB: the tab reads architecture/modules.json directly.
import { test, expect } from './fixtures.js';

test('architecture tab draws every module and explains a selected one', async ({ page }) => {
  await page.goto('/#arch');
  await expect(page.locator('#v-arch')).toBeVisible();
  await expect(page.locator('#nav button[data-v="arch"]')).toHaveClass(/\bon\b/);
  // The tab fetches modules.json and draws after it loads: wait for the diagram before counting (count() does not wait).
  await expect(page.locator('#v-arch .ar-node').nth(20)).toBeAttached();
  const n = await page.locator('#v-arch .ar-node').count();
  expect(n).toBeGreaterThan(20);
  await expect(page.locator('#ar-edges path[marker-end]').first()).toBeAttached();
  await page.locator('#v-arch .ar-node[data-id="nl2sql"]').click();
  await expect(page).toHaveURL(/#arch\/nl2sql$/);
  await expect(page.locator('#ar-detail')).toContainText('Plain-English SQL');
  await expect(page.locator('#ar-detail')).toContainText('AI model providers');
  await expect(page.locator('#ar-edges path.hot')).toHaveCount(2);
  await expect(page.locator('#v-arch .ar-ai')).toContainText('@cf/qwen/qwen2.5-coder-32b-instruct');
  await expect(page.locator('#v-arch .ar-ai')).toContainText('claude-opus-5-5');
  await page.locator('#v-arch .ar-card[data-id="migrate"]').click();
  await expect(page.locator('#ar-detail')).toContainText('No model at run time');
});
