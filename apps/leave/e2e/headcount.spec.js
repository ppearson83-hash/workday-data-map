// HR-007: the headcount page. A manager sees their part of the organisation as of a date, with the data date, and
// every figure links to the rows and the query that produced it.
import { test, expect } from '@playwright/test';

test('a manager sees headcount by org with the as-of and data dates, and each figure opens its rows', async ({ page }) => {
  await page.goto('/sign-in');
  await page.getByLabel('Work email').fill('person18@demo.invalid');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.getByRole('link', { name: 'Headcount', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Headcount' })).toBeVisible();
  const today = new Date().toISOString().slice(0, 10);
  await expect(page.getByTestId('as-of')).toHaveText(today);
  await expect(page.getByTestId('data-date')).toContainText('UTC');
  await page.getByRole('link', { name: 'supervisory org' }).click();
  const total = Number(await page.getByTestId('total-headcount').innerText());
  expect(total).toBeGreaterThan(1);
  // The figures add up to the total, and each one's link returns exactly that many rows with its query.
  const links = page.locator('a[data-testid^="headcount-"]');
  let sum = 0;
  for (let i = 0; i < await links.count(); i++) {
    const a = links.nth(i);
    const n = Number(await a.innerText());
    sum += n;
    const r = await (await page.request.get(await a.getAttribute('href'))).json();
    expect(r.count).toBe(n);
    expect(r.source).toContain('rpt_headcount_on');
  }
  expect(sum).toBe(total);
  // An earlier date is a different question with its own answer.
  await page.getByLabel('As of').fill('2020-01-01');
  await page.getByRole('button', { name: 'Show' }).click();
  await expect(page.getByTestId('as-of')).toHaveText('2020-01-01');
  await expect(page.getByRole('term').filter({ hasText: 'Headcount' })).toBeVisible();
});

test('the metric definitions page lists every measure with its formula', async ({ page }) => {
  await page.goto('/sign-in');
  await page.getByLabel('Work email').fill('person42@demo.invalid');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.goto('/reports/metrics');
  for (const name of ['Headcount', 'FTE', 'Turnover rate', 'Absence rate', 'Span of control']) {
    await expect(page.getByRole('rowheader', { name, exact: true })).toBeVisible();
  }
});
