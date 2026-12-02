// HR-021: an employee asks for leave, their manager approves it, the balance goes down. Phone width, two people.
import { test, expect } from '@playwright/test';

const EMPLOYEE = 'person42@demo.invalid';   // seeded: sits in team 18
const MANAGER = 'person18@demo.invalid';    // seeded: leads team 18
const PHONE = { width: 375, height: 740 };

// A Monday to Wednesday some weeks ahead (three working days). The week varies so reruns on one database do not overlap.
function futureWeek() {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + ((8 - d.getUTCDay()) % 7 || 7) + 7 * (1 + Math.floor(Math.random() * 30)));
  const iso = (x) => x.toISOString().slice(0, 10);
  const end = new Date(d); end.setUTCDate(d.getUTCDate() + 2);
  return { start: iso(d), end: iso(end) };
}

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

test('employee requests leave, manager approves it, balance goes down', async ({ browser }) => {
  const { start, end } = futureWeek();
  const emp = await signIn(browser, EMPLOYEE);
  const before = Number(await emp.getByTestId('available').textContent());
  await noHorizontalScroll(emp);

  await emp.getByLabel('First day').fill(start);
  await emp.getByLabel('Last day').fill(end);
  await emp.getByLabel(/Note for your manager/).fill('e2e trip');
  await emp.getByRole('button', { name: 'Send request' }).click();
  await expect(emp.getByRole('status')).toHaveText('Request sent to your manager.');
  const mine = emp.locator('li', { hasText: `${start} to ${end}` });
  await expect(mine).toContainText('submitted');
  await expect(mine).toContainText('3 days');
  await expect(emp.getByTestId('pending')).not.toHaveText('0');

  // The employee has nothing to approve, and cannot see the task.
  await emp.getByRole('link', { name: /Approvals/ }).click();
  await expect(emp.locator('li', { hasText: `${start} to ${end}` })).toHaveCount(0);

  const mgr = await signIn(browser, MANAGER);
  await mgr.getByRole('link', { name: /Approvals/ }).click();
  await noHorizontalScroll(mgr);
  const task = mgr.locator('li', { hasText: `${start} to ${end}` });
  await expect(task).toContainText('Demo Person 42');
  await task.getByLabel(/Comment/).fill('Enjoy it');
  await task.getByRole('button', { name: 'Approve' }).click();
  await expect(mgr.getByRole('status')).toHaveText('Request approved.');
  await expect(mgr.locator('li', { hasText: `${start} to ${end}` })).toContainText('approved');
  await noHorizontalScroll(mgr);

  await emp.goto('/leave');
  await expect(emp.locator('li', { hasText: `${start} to ${end}` })).toContainText('approved');
  await expect(emp.getByTestId('available')).toHaveText(String(before - 3));
  await noHorizontalScroll(emp);
});

test('a wrong email does not sign in', async ({ page }) => {
  await page.goto('/sign-in');
  await page.getByLabel('Work email').fill('nobody@demo.invalid');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('alert')).toContainText('No seeded person');
});
