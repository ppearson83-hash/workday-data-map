// HR-014: an HR partner opens the demo reorganisation and sees its before and after: counts, insights with why they
// matter and what to do, both org charts, spans of control and who changes. A manager cannot open it.
import { test, expect } from '@playwright/test';

async function signIn(page, email) {
  await page.goto('/sign-in');
  await page.getByLabel('Work email').fill(email);
  await page.getByRole('button', { name: 'Sign in' }).click();
}

test('an HR partner sees the before and after of a draft reorganisation', async ({ page }) => {
  await signIn(page, 'person7@demo.invalid');
  await page.goto('/reorg');
  await page.getByRole('link', { name: 'Split the platform team' }).click();
  await expect(page.getByRole('heading', { name: 'Split the platform team' })).toBeVisible();
  await expect(page.getByTestId('kpi-team')).toHaveText('2');
  await expect(page.getByTestId('kpi-open')).toHaveText('1');
  await expect(page.getByTestId('before-SUP-019')).toBeVisible();
  await expect(page.getByTestId('after-SUP-PLT')).toContainText('new');
  await expect(page.getByTestId('before-SUP-PLT')).toHaveCount(0);
  const insight = page.getByTestId('insight').first();
  await expect(insight).toContainText('Why it matters');
  await expect(insight).toContainText('What to do');
  await expect(page.getByTestId('spans').getByRole('row')).not.toHaveCount(1);
  await expect(page.getByTestId('people')).toContainText('Platform Services');
});

test('a manager cannot see the reorganisation', async ({ page }) => {
  await signIn(page, 'person7@demo.invalid');
  await page.goto('/reorg');
  const href = await page.getByRole('link', { name: 'Split the platform team' }).getAttribute('href');
  await page.getByRole('button', { name: 'Sign out' }).click();
  await signIn(page, 'person18@demo.invalid');
  await page.goto('/reorg');
  await expect(page.getByText('No reorganisations you can see')).toBeVisible();
  const r = await page.request.get(`${href}.json`);
  expect(r.status()).toBe(404);
});
