// MAP-008: the Processes tab groups every business process by lifecycle stage, and a process shows its steps,
// tables, launching operation, security domains, target table and where each value comes from.
import { test, expect, openExplorer } from './fixtures.js';

const sql = (page, s) => page.evaluate(async s => { const { q } = await import('/explorer/core.js'); return q(s); }, s);

test('every process is listed, grouped by lifecycle stage, with the per-area counts the data gives', async ({ page }) => {
  await openExplorer(page, 'processes');
  await expect(page.locator('#psort')).toHaveValue('lifecycle');
  const want = await sql(page, `select area, count(*)::int n from proc group by 1 order by 1`);
  const total = want.reduce((s, r) => s + r.n, 0);
  await expect(page.locator('#plist .row')).toHaveCount(total);
  for (const { area, n } of want) {
    await expect(page.locator(`#pareacount [data-area="${area}"] b`)).toHaveText(String(n));
    await expect(page.locator(`#plist .row[data-area="${area}"]`)).toHaveCount(n);
  }
  const l1 = await page.locator('#plist .lc-l1').allTextContents();
  expect(l1).toEqual(expect.arrayContaining(['Hire to Retire', 'Procure to Pay', 'Project to Profit']));
  // Change Job sits under Hire to Retire > Manage workforce changes, and every process has a stage
  await expect(page.locator('#plist .lc-l2', { hasText: 'Manage workforce changes' })).toHaveCount(1);
  await expect(page.locator('#plist .row[data-p="change_job"]')).toHaveAttribute('data-stage', 'h2r.manage_workforce_changes');
  await expect(page.locator('#plist .lc-l2[data-stage="~none"]')).toHaveCount(0);
  await expect(page.locator('#plist .row[data-p="offboarding"]')).toHaveAttribute('data-stage', 'h2r.offboard');
  // grouping keeps every row; switching to a flat sort drops the headings
  await page.locator('#psort').selectOption('area');
  await expect(page.locator('#plist .lc-l1')).toHaveCount(0);
  await expect(page.locator('#plist .row')).toHaveCount(total);
});

test('Change Job shows steps, tables, launching operation, domains, target table and marks its groups inferred', async ({ page }) => {
  await openExplorer(page, 'processes/change_job');
  const d = page.locator('#pdetail');
  await expect(d.locator('h2')).toHaveText('Change Job');
  await expect(d.locator('.lifecycle')).toContainText('Hire to Retire');
  await expect(d.locator('ol.steps li').first()).toHaveText(/^Change Job \(reason:/);
  expect(await d.locator('ol.steps li').count()).toBeGreaterThan(3);
  await expect(d.locator('.p-tables a.tl').first()).toBeVisible();
  await expect(d.locator('.p-launch .pill')).toHaveText(/^Staffing\.Change_Job(workday_docs|public_api_directory|catalog|inferred) · /);
  await expect(d.locator('.p-launch [data-kind="inferred"]')).toBeVisible();
  expect(await d.locator('.p-doms a.pill').count()).toBeGreaterThan(0);
  await expect(d.locator('.p-target [data-target]')).toHaveText('person');
  await expect(d.locator('.p-target')).toContainText('employment');
  for (const part of ['.p-init', '.p-appr']) await expect(d.locator(`${part} .inferred-mark`)).toHaveText('inferred, not read from tenant');
  await expect(d.locator('.prov-table tbody tr')).toHaveCount(9);
  await page.reload();
  await expect(page.locator('#pdetail h2')).toHaveText('Change Job', { timeout: 60_000 });
});

test('a PSA process renders steps and table links and marks its groups inferred', async ({ page }) => {
  const [p] = await (async () => { await openExplorer(page, 'processes'); return sql(page,
    `select bp_id, name from proc where area = 'PSA' and n_tables > 0 and coalesce(steps, '') <> '' and initiators_status = 'known' order by bp_id limit 1`); })();
  await openExplorer(page, 'processes/' + encodeURIComponent(p.bp_id));
  const d = page.locator('#pdetail');
  await expect(d.locator('h2')).toHaveText(p.name);
  await expect(d.locator('ol.steps li').first()).toBeVisible();
  await expect(d.locator('.p-tables a.tl').first()).toBeVisible();
  await expect(d.locator('.p-init .inferred-mark')).toHaveText('inferred, not read from tenant');
});

test('Finance processes say which values come from a tenant read and which are inferred', async ({ page }) => {
  await openExplorer(page, 'processes');
  // a documented Finance process: steps and tables render
  const [doc] = await sql(page, `select bp_id, name from proc where area = 'Finance' and source = 'workday_docs' and n_tables > 0 and coalesce(steps, '') <> '' order by bp_id limit 1`);
  await openExplorer(page, 'processes/' + encodeURIComponent(doc.bp_id));
  await expect(page.locator('#pdetail h2')).toHaveText(doc.name);
  await expect(page.locator('#pdetail ol.steps li').first()).toBeVisible();
  await expect(page.locator('#pdetail .p-tables a.tl').first()).toBeVisible();
  // a process type read from the tenant capture: the process row is tenant, its groups are not published
  const [ten] = await sql(page, `select bp_id, name from proc where area = 'Finance' and source = 'tenant' order by bp_id limit 1`);
  await openExplorer(page, 'processes/' + encodeURIComponent(ten.bp_id));
  const rows = page.locator('#pdetail .prov-table tbody tr');
  await expect(rows.filter({ hasText: 'Process' }).first().locator('[data-kind="tenant"]')).toHaveText('Read from a Workday tenant (process type only)');
  await expect(rows.filter({ hasText: 'Approved by' }).locator('[data-kind="none"]')).toHaveText('Not published');
  await expect(page.locator('#pdetail .p-appr .not-known')).toHaveAttribute('data-reason', 'tenant_only_not_published');
  await expect(page.locator('#pdetail .ds-insight', { hasText: 'Approver not documented' })).toBeVisible();
});
