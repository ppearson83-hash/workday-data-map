// HR-011: the employee's own page at phone width. They see their record, change their phone with a preview, and
// change their pay account: preview with the first pay period, sign in again, the code from their second channel.
// The test reads the code from the outbox as the database owner, standing in for the person's phone or email.
import { test, expect } from '@playwright/test';
import pg from 'pg';

const PHONE = { width: 375, height: 740 };
const EMAIL = 'person45@demo.invalid';

async function admin(q, args = []) {
  const c = new pg.Client({ database: process.env.LEAVE_DB || 'leave_demo' });   // PGHOST, PGUSER, PGPASSWORD from the environment
  await c.connect();
  try { return (await c.query(q, args)).rows; } finally { await c.end(); }
}
async function noHorizontalScroll(page) {
  const { scroll, client } = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }));
  expect(scroll, `page is ${scroll}px wide in a ${client}px viewport`).toBeLessThanOrEqual(client);
}

test('an employee sees their own page, changes their phone and their pay account', async ({ browser, request }) => {
  const [{ id: me }] = await admin("select id from person where public_id = 'P-000045'");
  const [{ id: other }] = await admin("select id from person where public_id = 'P-000046'");
  // As a load would bring them: contact details with no person behind the change (so both count as unchanged), and
  // no change already planned or waiting from an earlier run.
  await admin(`insert into person_contact (person_id, personal_email, phone) values ($1, 'p045@home.example', '+44 7700 900045')
               on conflict (person_id) do update set personal_email = excluded.personal_email, phone = excluded.phone`, [me]);
  await admin("update bank_change_request set status = 'cancelled', closed_at = now() where person_id = $1 and status = 'awaiting_code'", [me]);
  await admin('delete from person_bank_account where person_id = $1 and lower(valid_during) > current_date', [me]);

  const ctx = await browser.newContext({ viewport: PHONE });
  const page = await ctx.newPage();
  await page.goto('/sign-in');
  await page.getByLabel('Work email').fill(EMAIL);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.getByRole('link', { name: 'Me', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'My job' })).toBeVisible();
  await expect(page.getByTestId('phone')).toHaveText('+44 7700 900045');
  await noHorizontalScroll(page);

  // Another person's id answers like no record.
  expect((await page.request.get(`/me.json?person=${other}`)).status()).toBe(404);
  expect((await (await page.request.get(`/me.json?person=${me}`)).json()).person_id).toBe(me);

  // Pay account: preview first, then sign in again, then the code. A change starts 5 days out at the earliest.
  const from = new Date(Date.now() + 7 * 864e5).toISOString().slice(0, 10);
  await page.getByRole('link', { name: 'Change my pay account' }).click();
  await page.getByLabel('IBAN', { exact: true }).fill('GB33BUKB20201555555555');
  await page.getByLabel('Pay goes to the new account from').fill(from);
  await page.getByRole('button', { name: 'Check the change' }).click();
  await expect(page.getByTestId('effective-from')).toHaveText(from);
  await expect(page.getByTestId('first-period')).toContainText(`${from.slice(0, 8)}01 to`);
  await noHorizontalScroll(page);
  await page.getByLabel('Sign in again: your work email').fill(EMAIL);
  await page.getByRole('button', { name: 'Sign in again' }).click();
  await page.getByRole('button', { name: 'Send me the code' }).click();
  await expect(page.getByRole('status')).toHaveText('We sent you a code.');
  const [{ code }] = await admin(`select payload ->> 'code' as code from outbox where topic = 'notify.bank_change.code' and subject_id = $1
                                  order by id desc limit 1`, [me]);
  await page.getByLabel('Code').fill(code === '000000' ? '111111' : '000000');
  await page.getByRole('button', { name: 'Confirm the change' }).click();
  await expect(page.getByRole('alert')).toHaveText('That code is not right.');
  await page.getByLabel('Code').fill(code);
  await page.getByRole('button', { name: 'Confirm the change' }).click();
  await expect(page.getByRole('status')).toHaveText(`Your pay account changes on ${from}.`);
  await expect(page.getByText(`Changes to •••• 5555 from ${from}.`)).toBeVisible();

  // Phone: a preview of the change, then one save.
  await page.getByLabel('Phone').fill('+44 7700 111045');
  await page.getByRole('button', { name: 'Check the change' }).click();
  await expect(page.getByTestId('contact-preview')).toContainText('+44 7700 900045');
  await page.getByLabel('Sign in again: your work email').fill(EMAIL);   // the phone receives codes, so a fresh sign-in
  await page.getByRole('button', { name: 'Save this change' }).click();
  await expect(page.getByRole('status')).toHaveText('Contact details saved.');
  await expect(page.getByTestId('phone')).toHaveText('+44 7700 111045');
  const [{ actor }] = await admin(`select actor_person_id::text as actor from event_log where subject_id = $1 and subject_type = 'person_detail'
                                   order by id desc limit 1`, [me]);
  expect(actor).toBe(me);
  await ctx.close();
});

// SEC-011: "My data" lists the stores that show the signed-in person rows of their own, and the download is their own
// record as they may see it.
test('an employee sees and downloads everything held about them, and nobody else', async ({ browser }) => {
  const [{ id: me }] = await admin("select id from person where public_id = 'P-000045'");
  const ctx = await browser.newContext({ viewport: PHONE });
  const page = await ctx.newPage();
  await page.goto('/sign-in');
  await page.getByLabel('Work email').fill(EMAIL);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.getByRole('link', { name: 'Me', exact: true }).click();
  await page.getByRole('link', { name: 'See everything held about me' }).click();
  await expect(page.getByRole('heading', { name: 'My data', level: 1 })).toBeVisible();
  await expect(page.locator('[data-store="public.employment"]')).toContainText('1 row');
  await expect(page.locator('[data-store="event_log"]').first()).toBeVisible();
  await noHorizontalScroll(page);
  const r = await page.request.get('/me/data.json');
  expect(r.headers()['content-disposition']).toContain('attachment');
  const d = await r.json();
  expect(d.subject_person_id).toBe(me);
  expect(d.person.id).toBe(me);
  expect(d.gaps).toEqual([]);
  // Read with the person's own rights: the stores they cannot open are named, not counted, and the page says so.
  expect(d.scope).toBe('self_service');
  expect(d.withheld.map((x) => x.store)).toContain('sod_audit');
  await expect(page.getByTestId('my-data-withheld')).toContainText('ask the privacy officer');
  // The route takes no person: a query string changes nothing.
  expect((await (await page.request.get('/me/data.json?person=00000000-0000-0000-0000-000000000000')).json()).subject_person_id).toBe(me);
  await ctx.close();
  // Signed out, there is no page.
  const anon = await browser.newContext();
  const res = await anon.request.get('/me/data.json', { maxRedirects: 0 });
  expect(res.status()).not.toBe(200);
  await anon.close();
});
