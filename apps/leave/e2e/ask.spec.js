// AI-009: ask a people question as the signed-in person. The same saved question gives a manager their team and an
// employee only their own row; the answer shows the SQL, the views with their column comments and the data date;
// a pay question about another team is answered "I cannot see that"; a policy question is out of scope.
import { test, expect } from '@playwright/test';

async function signIn(page, email) {
  await page.goto('/sign-in');
  await page.getByLabel('Work email').fill(email);
  await page.getByRole('button', { name: 'Sign in' }).click();
}
const visible = async (page) => Number((await page.getByTestId('ask-notes').innerText()).match(/you can see (\d+) row/)[1]);

test('a saved question reruns as each person, with its SQL, views and data date', async ({ page }) => {
  await signIn(page, 'person18@demo.invalid');
  await page.getByRole('link', { name: 'Ask', exact: true }).click();
  await page.getByRole('link', { name: 'How many people can I see, by status?' }).click();
  await expect(page.getByTestId('ask-status')).toContainText('Answered');
  await expect(page.getByTestId('ask-data-date')).toHaveText(/^\d{4}-\d{2}-\d{2}$/);
  await expect(page.getByTestId('ask-sql')).toContainText('from rpt_headcount');
  await expect(page.getByTestId('ask-views')).toContainText('rpt_headcount');
  const manager = await visible(page);
  expect(manager).toBeGreaterThan(1);

  await page.getByRole('button', { name: 'Sign out' }).click();
  await signIn(page, 'person42@demo.invalid');
  await page.goto('/ask?saved=headcount-by-status');
  expect(await visible(page)).toBe(1);
});

test('the person writes SQL, saves it and reruns it; pay of people they cannot see and policy are refused plainly', async ({ page, request }) => {
  await signIn(page, 'person42@demo.invalid');
  await page.goto('/ask');
  await page.getByLabel('Question', { exact: true }).fill('Headcount by worker type');
  await page.getByLabel(/^SQL/).fill('select worker_type, count(*) as people from rpt_headcount group by worker_type order by 1');
  await page.getByRole('button', { name: 'Ask', exact: true }).click();
  await expect(page.getByTestId('ask-rows')).toContainText('employee');
  await page.getByRole('button', { name: 'Save this question' }).click();
  await expect(page.getByTestId('ask-mine')).toContainText('Headcount by worker type');
  await expect(page.getByTestId('ask-status')).toContainText('Answered');

  await page.getByLabel('Question', { exact: true }).fill('Average pay of everyone else');
  await page.getByLabel(/^SQL/).fill('select avg(annual_base_pay) as average_pay from rpt_headcount where person_id <> (select person_id from rpt_headcount limit 1)');
  await page.getByRole('button', { name: 'Ask', exact: true }).click();
  await expect(page.getByTestId('ask-status')).toContainText('I cannot see that');

  const r = await page.request.post('/ask.json', { data: { question: 'What is the parental leave policy?' } });
  const a = await r.json();
  expect(a.status).toBe('out_of_scope'); expect(a.kind).toBe('policy');
  const g = await page.request.post('/ask.json', { data: { question: 'x', sql: 'select * from person' } });
  expect((await g.json()).reason).toMatch(/not run/);
});

test('/ask.json ignores person_id and sub in the body, wants a JSON object, and runs as the signed-in person', async ({ page }) => {
  await signIn(page, 'person18@demo.invalid');
  const me = await (await page.request.post('/ask.json', { data: { saved: 'headcount-by-status' } })).json();
  const own = me.visible.rpt_headcount;
  await page.getByRole('button', { name: 'Sign out' }).click();
  await signIn(page, 'person42@demo.invalid');
  const other = await (await page.request.post('/ask.json', { data: { saved: 'headcount-by-status', person_id: 'x', sub: 'y' } })).json();
  expect(other.visible.rpt_headcount).toBe(1);
  expect(other.visible.rpt_headcount).toBeLessThan(own);
  expect((await page.request.post('/ask.json', { data: 'null', headers: { 'content-type': 'application/json' } })).status()).toBe(400);
  expect((await page.request.post('/ask.json', { data: 'question=x', headers: { 'content-type': 'application/x-www-form-urlencoded' } })).status()).toBe(415);
});
