// MAP-022: manager task cards. Each card has a URL, shows ordered steps with who approves, what the manager is asked
// for and what is probably outside their access, the banner and the map version, and fits one printed page.
import { test, expect, openExplorer } from './fixtures.js';

test('the five task cards each open from their own URL with steps, approvers and sources', async ({ page }) => {
  await openExplorer(page, 'cards');
  const links = page.locator('#v-cards .card-link');
  await expect(links).toHaveCount(5);
  const ids = await links.evaluateAll(as => as.map(a => a.dataset.card));
  for (const id of ids) {
    await openExplorer(page, 'cards/' + id);
    const card = page.locator(`#v-cards .task-card[data-card="${id}"]`);
    await expect(card).toBeVisible();
    await expect(card.locator('.card-banner')).toHaveText("Based on Workday as delivered and on inference, not on your company's configuration.");
    await expect(card.locator('.card-version')).toHaveText(/^sources of \d{4}-\d\d-\d\d, data [0-9a-f]{12}$/);
    const steps = card.locator('.card-steps li');
    expect(await steps.count()).toBeGreaterThan(1);
    // every step names a group with its source, or says the approver is not documented and why
    for (const li of await steps.all()) {
      const named = await li.locator('.step-who b').count(), sourced = await li.locator('.step-who .prov').count();
      const why = await li.locator('.step-who .not-documented').count();
      expect(named && sourced || why, await li.textContent()).toBeTruthy();
    }
    await expect(card.locator('.not-visible')).toBeVisible();
  }
});

test('the timesheet card says its approver is not documented, with the reason', async ({ page }) => {
  await openExplorer(page, 'cards/approve-timesheet');
  const nd = page.locator('.task-card li[data-kind="approval"] .not-documented');
  await expect(nd).toContainText('approver not documented');
  await expect(nd).toHaveAttribute('data-reason', 'no_documentation_source');
  await page.reload();
  await expect(page.locator('.task-card[data-card="approve-timesheet"]')).toBeVisible({ timeout: 60_000 });
});

test('a card fits one printed page', async ({ page }) => {
  for (const id of ['move-to-my-team', 'raise-requisition', 'staff-project']) {
    await openExplorer(page, 'cards/' + id);
    await page.emulateMedia({ media: 'print' });
    // the page header and nav go, but the card keeps its own title and banner
    await expect(page.locator(`.task-card[data-card="${id}"] h1`)).toBeVisible();
    await expect(page.locator(`.task-card[data-card="${id}"] .card-banner`)).toBeVisible();
    await expect(page.locator('#nav')).toBeHidden();
    const h = await page.evaluate(() => document.documentElement.scrollHeight);
    // A4 at 96 dpi is about 1123 px tall; allow the browser's default print margins
    expect(h, id).toBeLessThanOrEqual(1123);
    await page.emulateMedia({ media: 'screen' });
  }
});
