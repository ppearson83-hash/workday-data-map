// Every explorer tab loads and queries the map through DuckDB-WASM.
import { test, expect, openExplorer } from './fixtures.js';

test('overview shows area cards and the most connected tables', async ({ page }) => {
  await openExplorer(page);
  const n = Number((await page.locator('#status').textContent()).match(/^([\d,]+)/)[1].replace(/,/g, ''));
  expect(n).toBeGreaterThan(15_000);
  await expect(page.locator('#areas .card')).toHaveCount(6);
  for (const area of ['HR', 'Finance', 'PSA']) await expect(page.locator('#areas .card h3', { hasText: area })).toBeVisible();
  await page.getByText('Catalogue coverage and connections', { exact: true }).click();
  await expect(page.locator('#hubs tbody tr').nth(5)).toBeVisible();
  // shared design system: insights with why and what to do, and charts with a takeaway
  await expect(page.locator('#ovinsights .ds-insight')).toHaveCount(2);
  await expect(page.locator('#ovinsights .ds-insight').first()).toContainText('Why it matters');
  await expect(page.locator('body')).toHaveClass(/\bds\b/);
});

test('tables tab searches and opens a table with its columns', async ({ page }) => {
  await openExplorer(page);
  await page.getByRole('link', { name: /Projects & Resourcing/ }).click();
  await page.locator('#nav button[data-v="tables"]').click();
  await expect(page.locator('#v-tables')).toBeVisible();
  await expect(page.locator('#tcount')).toHaveText('400+ tables');
  await page.locator('#tq').fill('worker');
  await expect(page.locator('#tcount')).not.toHaveText('400+ tables');
  const first = page.locator('#tlist .row').first();
  await expect(first).toContainText(/worker/i);
  const id = await first.getAttribute('data-t');
  await first.click();
  await expect(page).toHaveURL(new RegExp(`#tables/${id}$`));
  await expect(page.locator('#tdetail .meta')).toContainText(id);
  await expect(page.locator('#tdetail .meta')).toContainText('columns');
  await expect(page.locator('#tdetail tbody tr').first()).toBeAttached();  // the column list renders after the meta line
});

test('processes tab lists HR, Finance and PSA processes and opens one', async ({ page }) => {
  await openExplorer(page);
  await page.getByRole('link', { name: /Explore business processes/ }).click();
  const count = async () => Number((await page.locator('#pcount').textContent()).match(/^(\d+)/)[1]);
  await expect(page.locator('#pcount')).toHaveText(/^\d+ processes$/);
  const all = await count();
  let sum = 0;
  for (const area of ['HR', 'Finance', 'PSA']) {
    const before = await page.locator('#pcount').textContent();
    await page.locator('#parea').selectOption(area);
    await expect(page.locator('#pcount')).not.toHaveText(before);
    const n = await count();
    expect(n, `${area} processes`).toBeGreaterThan(0);
    expect(n).toBeLessThan(all);
    sum += n;
  }
  expect(sum).toBe(all);
  await page.locator('#parea').selectOption('');
  await expect(page.locator('#pcount')).toHaveText(`${all} processes`);
  const first = page.locator('#plist .row').first();
  const name = (await first.locator('span').first().innerText()).split('\n')[0].trim();
  await first.click();
  await expect(page).toHaveURL(/#processes\//);
  await expect(page.locator('#pdetail h2')).toHaveText(name);
  await expect(page.locator('#pdetail')).toContainText('Tables touched');
});

test('MAP-004: processes show source, confidence and an evidence grade, and sort by grade', async ({ page }) => {
  await openExplorer(page, 'processes/create_project');
  await expect(page.locator('#pdetail h2')).toBeVisible();
  await expect(page.locator('#pdetail .meta .grade')).toHaveText(/^[A-D]$/);
  await expect(page.locator('#pdetail .meta .prov')).toHaveAttribute('data-source', /^(catalog|workday_docs|public_api_directory|tenant|inferred)$/);
  await expect(page.locator('#pdetail .pill.k .prov').first()).toBeVisible();   // each API operation carries a badge
  await page.locator('#psort').selectOption('grade');
  const grades = await page.locator('#plist .row').evaluateAll(rows => rows.map(r => r.dataset.grade));
  expect(grades.length).toBeGreaterThan(100);
  expect(grades).toEqual([...grades].sort());
  expect(new Set(grades).size).toBeGreaterThanOrEqual(3);
});

test('MAP-023: a Finance process with no documented approver says why instead of a blank cell', async ({ page }) => {
  await openExplorer(page, 'processes/bank_statement_load');  // FIN-024: most Finance BPs now have documented approvers
  await expect(page.locator('#pdetail h2')).toHaveText('Bank Statement Load');
  const nk = page.locator('#pdetail .not-known');
  await expect(nk).toContainText('Not documented');
  await expect(nk).toHaveAttribute('data-reason', /^(no_documentation_source|tenant_only_not_published)$/);
});

test('security tab lists domains and security groups', async ({ page }) => {
  await openExplorer(page);
  await page.getByRole('link', { name: /Explore the data map/ }).click();
  await page.locator('#nav button[data-v="security"]').click();
  await expect(page.locator('#dlist .row').first()).toBeVisible();
  const dom = await page.locator('#dlist .row').first().getAttribute('data-d');
  await page.locator('#dlist .row').first().click();
  await expect(page.locator('#ddetail h2')).toHaveText(dom);
  await expect(page.locator('#ddetail tbody tr').first()).toBeVisible();
  await page.locator('#dkind').selectOption('__groups');
  const group = page.locator('#dlist .row[data-g]').first();
  await expect(group).toBeVisible();
  const gname = (await group.getAttribute('data-g')).split('|')[0];
  await group.click();
  await expect(page.locator('#ddetail h2')).toHaveText(gname);
});

test('health checks tab filters the catalogue and opens a check with its tables', async ({ page }) => {
  await openExplorer(page, 'health');
  await expect(page.locator('#v-health')).toBeVisible();
  await expect(page.locator('#hcount')).toHaveText(/^\d+ checks$/);
  const rows = page.locator('#hctable tbody tr[data-id]');
  const all = await rows.count();
  expect(all).toBeGreaterThan(50);
  await expect(page.locator('#hcscore')).toContainText('300 to 850');
  for (const [sel, value] of [['#hpillar', 'integration'], ['#hsev', '5']]) {
    const before = await page.locator('#hcount').textContent();
    await page.locator(sel).selectOption(value);
    await expect(page.locator('#hcount')).not.toHaveText(before);
    const n = await rows.count();
    expect(n, `${sel}=${value}`).toBeGreaterThan(0);
    expect(n).toBeLessThan(all);
    await page.locator(sel).selectOption('');
    await expect(page.locator('#hcount')).toHaveText(`${all} checks`);
  }
  // HC-UX: laid out like the design system's reference page: a hero, the catalogue at a glance, the severity 5
  // checks as insight cards, all checks, and how the score works (an example gauge, labelled as one)
  await expect(page.locator('#v-health .ds-hero h1')).toHaveText('What a tenant health check looks for');
  await expect(page.locator('#v-health .ds-eyebrow').first()).toHaveText('Check · Health checks');
  await expect(page.locator('#hcfirst .ds-insight--critical')).toHaveCount(3);
  await expect(page.locator('#hcfirst .ds-insight').first()).toContainText('Why it matters');
  await expect(page.locator('#hcgauge')).toContainText('An example, not a tenant');
  await expect(page.locator('#toclist a')).toHaveText(['The catalogue at a glance', 'Start with these', 'All checks', 'How the health score works']);
  // at the top of the page the first part is the one marked, even though the page filled in after the list was built
  await expect(page.locator('#toclist a').first()).toHaveAttribute('aria-current', 'true');
  // summary: stat tiles, then a bar per severity, pillar and impact area; a bar filters the list and clears on a second click
  await expect(page.locator('#hctiles .ds-stat').first()).toContainText(String(all));
  await expect(page.locator('#hctiles .ds-chart')).toContainText('high or critical');
  await expect(page.locator('#hctiles button[data-f="hpillar"]')).toHaveCount(3);
  const bar = page.locator('#hctiles button[data-f="hpillar"][data-v="integration"]');
  const n = Number(await bar.locator('.hbar-n').textContent());
  await bar.click();
  await expect(page.locator('#hcount')).toHaveText(`${n} checks`);
  await expect(bar).toHaveAttribute('aria-pressed', 'true');
  await expect(page.locator('#hpillar')).toHaveValue('integration');
  await bar.click();
  await expect(page.locator('#hcount')).toHaveText(`${all} checks`);
  await page.locator('#hq').fill('zzzz-no-such-check');
  await expect(page.locator('#hcount')).toHaveText('0 checks');
  await page.locator('#hclear').click();
  await expect(page.locator('#hcount')).toHaveText(`${all} checks`);
  await expect(page.locator('#hclear')).toBeHidden();
  await page.locator('#hdomain').selectOption('sox_controls');
  await expect(page.locator('#hcount')).not.toHaveText(`${all} checks`);
  const first = rows.first();
  const id = await first.getAttribute('data-id');
  // a row opens from the keyboard too
  await first.focus();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(new RegExp(`#health/${id}$`));
  await expect(page.locator('#hdetail .meta')).toContainText(id);
  await expect(page.locator('#hdetail')).toContainText('Red');
  await expect(page.locator('#hdetail')).toContainText('Frameworks');
  // the detail leads with why the check matters, then what to do: before the thresholds and the query
  await expect(page.locator('#hdetail .hwhy')).toContainText('Why it matters');
  expect((await page.locator('#hdetail .hwhy p').innerText()).length).toBeGreaterThan(20);
  await expect(page.locator('#hdetail .hblock.next')).toContainText('Next step');
  const order = await page.locator('#hdetail').evaluate(e => [e.querySelector('.hwhy'), e.querySelector('.hblocks'), e.querySelector('.hthr'), e.querySelector('.kv')].map(x => x.getBoundingClientRect().top));
  expect(order).toEqual([...order].sort((a, b) => a - b));
  // definitions only: nothing that looks like a tenant result (SEC-003)
  await expect(page.locator('#v-health')).not.toContainText(/failing records|evidence ids|points lost/i);
  const link = page.locator('#hdetail a.pill[href^="#tables/"]').first();
  const table = decodeURIComponent((await link.getAttribute('href')).split('/')[1]);
  await link.click();
  await expect(page.locator('#v-tables')).toBeVisible();
  await expect(page.locator('#tdetail .meta')).toContainText(table);
});

test('a check link opens at the check, not the top of the page', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await openExplorer(page, 'health/HC-C-001');
  await expect(page.locator('#hdetail .meta')).toContainText('HC-C-001');
  await expect(page.locator('#hdetail h3.hc-title')).toBeInViewport();
  await expect(page.locator('#hcscore')).toContainText('Exceptional 800 to 850');
});

test('health checks tab fits a phone screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openExplorer(page, 'health');
  await expect(page.locator('#hctable tbody tr[data-id]').first()).toBeVisible();
  await page.locator('#hctable tbody tr[data-id]').first().click();
  await expect(page.locator('#hdetail h3.hc-title')).toBeInViewport();   // the detail scrolls into view under the list
  const { overflow, culprits } = await page.evaluate(() => {
    const w = document.documentElement.clientWidth;
    const culprits = [...document.querySelectorAll('body *')].filter(e => e.getBoundingClientRect().right > w + 1 && e.offsetParent)
      .slice(0, 5).map(e => `${e.tagName.toLowerCase()}${e.id ? '#' + e.id : ''}.${e.className}: ${Math.round(e.getBoundingClientRect().right)}`);
    return { overflow: document.documentElement.scrollWidth - w, culprits };
  });
  expect(overflow, 'horizontal scroll at phone width: ' + culprits.join(' | ')).toBeLessThanOrEqual(0);
});

test('blueprint tab renders the published blueprint', async ({ page }) => {
  await openExplorer(page, 'blueprint');
  await expect(page.locator('#v-blueprint')).toBeVisible();
  await expect(page.locator('#bp')).not.toContainText('Blueprint not published yet');
  expect((await page.locator('#bp').innerText()).length).toBeGreaterThan(200);
});

test('SQL tab runs the default query and an example', async ({ page }) => {
  await openExplorer(page, 'sql');
  await page.locator('#sqlrun').click();
  await expect(page.locator('#sqlout tbody tr').first()).toBeVisible();
  await expect(page.locator('#sqlout thead')).toContainText('area');
  await page.locator('#sqlq').fill('select count(*)::int as n from proc');
  await page.locator('#sqlrun').click();
  await expect(page.locator('#sqlout tbody td').first()).toHaveText(/^[1-9]\d*$/);
  await page.locator('#sqlq').fill('select * from no_such_table');
  await page.locator('#sqlrun').click();
  await expect(page.locator('#sqlout pre')).toBeVisible();
});

test('SQL tab: a plain-English question fills the editor and runs only SQL that passes the checks (AI-032)', async ({ page }) => {
  // The model is mocked here; evals/nl2sql scores the real one. Its answers are untrusted, so the browser re-checks them.
  let answer = { ok: true, sql: 'select area, count(*)::int as tables from tbl group by all order by tables desc', provider: 'test', model: 'test-model' };
  await page.route('**/api/nl2sql', route => route.request().method() === 'GET'
    ? route.fulfill({ json: { enabled: true, provider: 'test' } })
    : route.fulfill({ json: answer }));
  await openExplorer(page, 'sql');
  await expect(page.locator('#nlbox')).toBeVisible();
  await page.locator('#nlq').fill('How many tables does each area have?');
  await page.locator('#nlgo').click();
  await expect(page.locator('#sqlq')).toHaveValue(answer.sql);
  await expect(page.locator('#sqlout thead')).toContainText('tables');
  await expect(page.locator('#nlstat')).toContainText('test-model');
  // a reply that claims ok but reads a file is stopped by DuckDB's parser check, and shown but not run
  answer = { ok: true, sql: "select * from tbl, 'secret.csv'", provider: 'test', model: 'test-model' };
  await page.locator('#nlex button').first().click();
  await expect(page.locator('#nlstat')).toContainText('Not run');
  await expect(page.locator('#sqlq')).toHaveValue(answer.sql);
  await expect(page.locator('#sqlout thead')).toContainText('tables'); // the earlier result is still there
  // CTEs and unnest pass the parser gate
  answer = { ok: true, sql: 'with t as (select table_name, domains from tbl) select table_name, unnest(domains) as domain_name from t limit 5', provider: 'test', model: 'test-model' };
  await page.locator('#nlex button').nth(1).click();
  await expect(page.locator('#nlstat')).toContainText('test-model');
  await expect(page.locator('#sqlout thead')).toContainText('domain_name');
});

test('SQL tab hides the plain-English box when the site has no model', async ({ page }) => {
  await page.route('**/api/nl2sql', route => route.fulfill({ json: { enabled: false, provider: null } }));
  await openExplorer(page, 'sql');
  await page.locator('#sqlrun').click();
  await expect(page.locator('#sqlout tbody tr').first()).toBeVisible();
  await expect(page.locator('#nlbox')).toBeHidden();
});

test('needs no DuckDB extension host: loads with extensions.duckdb.org blocked', async ({ page }) => {
  await page.route('https://extensions.duckdb.org/**', route => route.abort());
  await openExplorer(page);
  await expect(page.locator('#areas .card')).toHaveCount(6);
});

test('map tab draws the whole map, searches, and zooms from districts down to columns', async ({ page }) => {
  await openExplorer(page);
  await page.getByRole('link', { name: /Explore the data map/ }).click();
  await expect(page.locator('#v-map canvas')).toBeVisible();
  await expect(page.locator('#mcrumbs')).toContainText('Whole map');
  const state = () => page.evaluate(async () => (await import('./map.js')).mapState());
  await expect.poll(async () => (await state()).columns).toBe(true);
  expect((await state()).tables).toBe(1250);
  // the canvas is not blank
  const painted = await page.evaluate(() => {
    const c = document.querySelector('#mcanvas'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
    const seen = new Set(); for (let i = 0; i < d.length; i += 4000) seen.add(d[i] + ',' + d[i + 1] + ',' + d[i + 2]);
    return seen.size;
  });
  expect(painted).toBeGreaterThan(10);
  // search flies to a table and opens its panel
  const k0 = (await state()).k;
  await page.locator('#mq').fill('worker');
  await expect(page.locator('#mres .mr').first()).toBeVisible();
  await page.locator('#mq').press('Enter');
  await expect(page.locator('#mpanel')).toBeVisible();
  await expect.poll(async () => (await state()).k).toBeGreaterThan(k0 * 3);
  expect((await state()).sel).toBe('worker');
  // a process becomes a transit line
  await page.evaluate(() => { location.hash = 'map/hire'; });
  await expect(page.locator('#mpanel')).toContainText('Transit line');
  // search also reaches columns, security groups and domains
  for (const [text, kind] of [['legal_name', 'Column'], ['administrator', 'Security group'], ['worker data', 'Domain']]) {
    await page.locator('#mq').fill(text);
    await expect(page.locator('#mres .mr .mk', { hasText: kind }).first()).toBeVisible();
  }
  await page.locator('#mq').fill('');
  // switch to the universe view
  await page.locator('#mlayout button[data-l="galaxy"]').click();
  await expect.poll(async () => (await state()).layout).toBe('galaxy');
  await expect(page.locator('#mcrumbs')).toContainText('Universe');
  // back on the street plan, the transit line sits on its stops (no stale universe positions)
  await page.locator('#mlayout button[data-l="city"]').click();
  const ok = await page.evaluate(async () => (await import('./map.js')).routeOnStops());
  expect(ok).toBe(true);
});

test('MAP-040: the underground holds the ways in, most open first, linked up to the buildings', async ({ page }) => {
  await openExplorer(page);
  await page.getByRole('link', { name: /Explore the data map/ }).click();
  const state = () => page.evaluate(async () => (await import('./map.js')).mapState());
  await expect.poll(async () => (await state()).underground).toBeGreaterThan(50);
  expect((await state()).levels).toEqual(['Public REST APIs', 'Public SOAP web services', 'Reports and delivered connectors', 'Custom builds', 'Implementer-only services']);
  expect(await page.evaluate(async () => (await import('./map.js')).undergroundInBands())).toBe(true);
  // a station lights up the buildings it reaches and says who can use it
  await page.evaluate(() => { location.hash = 'map/soap:human_resources'; });
  await expect(page.locator('#mpanel')).toContainText('level 2 of 5');
  await expect(page.locator('#mpanel')).toContainText('Get or Put access');
  expect((await state()).station).toBe('soap:human_resources');
  // the implementer-only level shows counts, never component names, on the public site
  await page.evaluate(() => { location.hash = 'map/implementer:hcm_implementation_service'; });
  await expect(page.locator('#mpanel')).toContainText('component names stay private');
  // a building lists the routes under it
  await page.evaluate(() => { location.hash = 'map/worker'; });
  await expect(page.locator('#mpanel')).toContainText('Underground routes');
  await page.locator('#mpanel a[data-s="soap:human_resources"]').click();
  await expect.poll(async () => (await state()).station).toBe('soap:human_resources');
  // search reaches stations and operations
  await page.locator('#mq').fill('find_project');
  await expect(page.locator('#mres .mr .mk', { hasText: 'Operation' }).first()).toBeVisible();
  // from the universe view, a station link goes back to the street plan; switching to the universe drops it
  await page.locator('#mlayout button[data-l="galaxy"]').click();
  expect((await state()).station).toBe(null);
  await page.evaluate(() => { location.hash = 'map/rest:projects'; });
  await expect.poll(async () => (await state()).layout).toBe('city');
  expect((await state()).station).toBe('rest:projects');
  // the toggle hides it
  await page.locator('#munder').uncheck();
  await expect.poll(async () => (await state()).station).toBe(null);
});

test('MAP-003: coverage tab is module level by default and drills down to tables', async ({ page }) => {
  await openExplorer(page, 'coverage');
  await expect(page.locator('#covbanner')).toContainText('n_columns <= 3');
  for (const area of ['HR', 'Finance', 'PSA']) await expect(page.locator('#covmods tr.mod', { hasText: area }).first()).toBeVisible();
  await expect(page.locator('#covdrill')).toBeHidden();
  await expect(page.locator('#covlist table')).toHaveCount(0);
  await page.locator('#covmods tr.mod[data-a="Finance"] .mname button').click();
  await expect(page).toHaveURL(/#coverage\/Finance$/);
  await expect(page.locator('#covmods')).toBeHidden();
  const fin = page.locator('#covareas .card', { has: page.locator('h3', { hasText: 'Finance' }) });
  await expect(fin).toContainText('KB conformance');
  await expect(fin.locator('a[href*="kb/snapshot/finance"]')).toBeVisible();
  const stubs = fin.locator('button.n[data-k="stub"]');
  const n = Number((await stubs.textContent()).replace(/,/g, ''));
  await stubs.click();
  await expect(page.locator('#covcount')).toHaveText(`${n.toLocaleString()} tables`);
  await expect(page.locator('#covlist')).toContainText('bank_statement');
  await page.locator('#covq').fill('lockbox');
  await expect(page.locator('#covlist')).toContainText('No tables match these filters');
  await expect(page.locator('#covlist')).not.toContainText('not in the catalog');
  await page.locator('#covq').fill('journal');
  await expect(page.locator('#covlist')).toContainText('not in the catalog');
  await fin.locator('button.n[data-k="stub"]').click();
  await expect(page.locator('#covq')).toHaveValue('');
  await expect(page.locator('#covcount')).toHaveText(`${n.toLocaleString()} tables`);
  await expect(page).toHaveURL(/#coverage\/Finance:stub$/);
  await page.locator('#covarea').selectOption('');
  await expect(page).toHaveURL(/#coverage\/all:stub$/);
  await page.locator('#covkind').selectOption('');
  await expect(page).toHaveURL(/#coverage\/all$/);
  await expect(page.locator('#covcount')).toHaveText(/^1,2\d\d tables$/);
  await page.goto('/#coverage/Finance:stub');
  await page.reload();  // a module deep link restores the drill-down
  await expect(page.locator('#covcount')).toHaveText(`${n.toLocaleString()} tables`, { timeout: 60_000 });
  await page.locator('#covback').click();
  await expect(page.locator('#covmods')).toBeVisible();
  await expect(page.locator('#covdrill')).toBeHidden();
});

test('MAP-003: coverage tab fits a phone screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openExplorer(page, 'coverage');
  await expect(page.locator('#covmods tr.mod').first()).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test('MAP-005: coverage tab lists unmapped operations by segment, counts sum to the total', async ({ page }) => {
  await openExplorer(page, 'coverage');
  await expect(page.locator('#opworksegs tfoot')).toBeVisible();
  const total = Number((await page.locator('#opworkcount').textContent()).match(/[\d,]+/)[0].replace(/,/g, ''));
  expect(total).toBeGreaterThan(0);
  const counts = await page.locator('#opworksegs tbody tr td:nth-child(3)').allTextContents();
  expect(counts.reduce((a, c) => a + Number(c), 0)).toBe(total);
  await expect(page.locator('#opworksegs tfoot')).toContainText(String(total));
  await page.locator('#opworksegs button[data-seg="Moments"]').click();
  await expect(page.locator('#opworkops')).toContainText('moments_get_journey_categories');
  await expect(page.locator('#opworkops')).toContainText('Weak name match to confirm');
});

test('MAP-018: SQL example joins an assessment check to its tables and security domains', async ({ page }) => {
  await openExplorer(page, 'sql');
  await page.locator('#sqlex').selectOption({ label: 'Assessment check to its tables and security domains (ORG-01)' });
  await expect(page.locator('#sqlout tbody tr').first()).toBeVisible();
  await expect(page.locator('#sqlout')).toContainText('supervisory_organization');
  await expect(page.locator('#sqlout')).toContainText('ORG-01');
});

test('ASM-008: a fix plan step can be followed in the explorer', async ({ page }) => {
  await openExplorer(page, 'sql');
  await page.locator('#sqlex').selectOption({ label: 'Follow a fix plan step (reorganisation for an org design finding)' });
  await expect(page.locator('#sqlout')).toContainText('Human_Resources.Add_Update_Organization');
  await expect(page.locator('#sqlout')).toContainText('Organization Administrator');
  await page.goto('/#processes/reorganization');
  await expect(page.locator('#v-processes')).toContainText('Reorganization');
});

test('ASM-006: coverage tab shows assessment checks before and after the setup layer', async ({ page }) => {
  await openExplorer(page, 'coverage');
  await page.locator('#covmore > summary').click();
  const panel = page.locator('#covsetup');
  await expect(panel).toContainText(/Assessment checks supported: 36 → 60 of 72 with the setup layer/);
  await expect(panel).toContainText('Why it matters');
  await panel.locator('summary', { hasText: 'setup objects, their read paths' }).click();
  await expect(panel).toContainText('domain_security_policies');
  await expect(panel).toContainText('truncated');
  await page.setViewportSize({ width: 390, height: 844 });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test('MAP-030: migration feeds show set-by-system columns apart from the worklist', async ({ page }) => {
  await openExplorer(page, 'coverage');
  await page.locator('#covmore > summary').click();
  const panel = page.locator('#covmig');
  await expect(panel).toContainText(/Migration feeds: \d+ of \d+ target columns have a Workday source, \d+ are set by the new system/);
  await expect(panel).toContainText('Worklist: the');
  await panel.locator('summary', { hasText: 'Set by the new system' }).click();
  await expect(panel).toContainText('audit_log');
});

test('ASM-006: SQL example lists the setup each unsupported check needs', async ({ page }) => {
  await openExplorer(page, 'sql');
  await page.locator('#sqlex').selectOption({ label: 'Setup layer: what each partial or unsupported check needs (ASM-006)' });
  await expect(page.locator('#sqlout')).toContainText('bp_definitions_and_steps');
  await expect(page.locator('#sqlout')).toContainText('evidenced');
});

test('MAP-035: a table\'s APIs filter on implementation tooling and loader-only objects', async ({ page }) => {
  await openExplorer(page, 'tables/region');
  await page.locator('#ttabs button[data-k="api"]').click();
  const rows = page.locator('#tbody tbody tr');
  await expect(rows.first()).toBeAttached();
  const all = await rows.count();
  await expect(page.locator('#tbody')).toContainText('Loader-only means');
  await page.locator('#api-filters input[data-f="loader_only"]').check();
  await expect(page.locator('#tbody tbody')).toContainText('financial_management_get_regions');
  expect(await rows.count()).toBeLessThanOrEqual(all);
  await page.locator('#api-filters input[data-f="loader_only"]').uncheck();
  await page.locator('#api-filters input[data-f="impl_tooling"]').check();
  await expect(page.locator('#api-filters input[data-f="impl_tooling"]')).toBeChecked();
  expect(await rows.count()).toBeLessThanOrEqual(all);
});

test('MAP-025: the apps page shows invented sample apps with their operations and tables', async ({ page }) => {
  await page.goto('/#integrations/apps');
  const v = page.locator('#v-integrations');
  await expect(v.locator('h1')).toHaveText('Apps built on Workday');
  await expect(v.locator('.int-card')).toHaveCount(3);
  await expect(v).toContainText('Invented sample apps');
  await expect(v.locator('#app-onboarding_buddy')).toContainText('staffing_hire_employee');
  await expect(v.locator('#app-project_time_bridge')).toContainText('not in the catalog');
  await expect(v.locator('#app-invoice_digest a.pill[href="#tables/customer_invoice_line"]')).toBeVisible();
});
