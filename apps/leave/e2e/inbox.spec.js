// HR-003: the one inbox at phone width. A leave request lands in the manager's inbox; the manager hands their
// approvals to a colleague for today; the colleague approves it in one tap, recorded on the manager's behalf.
import { test, expect } from '@playwright/test';

const PHONE = { width: 375, height: 740 };
const EMPLOYEE = 'person44@demo.invalid';   // team 18
const MANAGER = 'person18@demo.invalid';
const COLLEAGUE = 'person19@demo.invalid';  // another manager

function futureDay() {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + ((8 - d.getUTCDay()) % 7 || 7) + 7 * (40 + Math.floor(Math.random() * 30)));
  return d.toISOString().slice(0, 10);
}
const today = () => new Date().toISOString().slice(0, 10);

async function signIn(browser, email) {
  const ctx = await browser.newContext({ viewport: PHONE });
  const page = await ctx.newPage();
  await page.goto('/sign-in');
  await page.getByLabel('Work email').fill(email);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { name: 'My leave' })).toBeVisible();
  return page;
}
async function noHorizontalScroll(page) {
  const { scroll, client } = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }));
  expect(scroll, `page is ${scroll}px wide in a ${client}px viewport`).toBeLessThanOrEqual(client);
}

test('a delegate decides from the inbox in one tap, on the manager\'s behalf', async ({ browser }) => {
  const day = futureDay();
  const emp = await signIn(browser, EMPLOYEE);
  await emp.getByLabel('First day').fill(day);
  await emp.getByLabel('Last day').fill(day);
  await emp.getByRole('button', { name: 'Send request' }).click();
  await expect(emp.getByRole('status')).toHaveText('Request sent to your manager.');

  const mgr = await signIn(browser, MANAGER);
  await mgr.getByRole('link', { name: 'Inbox' }).click();
  const item = mgr.locator('li[data-task]', { hasText: day });
  await expect(item).toContainText('Demo Person 44');
  await noHorizontalScroll(mgr);
  await mgr.getByLabel('Their work email').fill(COLLEAGUE);
  await mgr.getByLabel('From').fill(today());
  await mgr.getByLabel('To').fill(today());
  await mgr.getByRole('button', { name: 'Delegate' }).click();
  await expect(mgr.getByRole('status')).toHaveText('Delegated.');
  await noHorizontalScroll(mgr);

  const col = await signIn(browser, COLLEAGUE);
  await col.getByRole('link', { name: 'Inbox' }).click();
  const theirs = col.locator('li[data-task]', { hasText: day });
  await expect(theirs).toContainText('delegated to you');
  await noHorizontalScroll(col);
  await theirs.getByRole('button', { name: 'Approve' }).click();          // the one tap from the list
  await expect(col.getByRole('status')).toHaveText('Done: approved.');
  await expect(col.locator('li[data-task]', { hasText: day })).toHaveCount(0);

  await emp.goto('/leave');
  await expect(emp.locator('li', { hasText: day })).toContainText('approved');
  // Stop the delegation so reruns start clean.
  await mgr.goto('/inbox');
  await mgr.getByRole('button', { name: 'Stop' }).first().click();
  await expect(mgr.getByRole('status')).toHaveText('Delegation stopped.');
});
