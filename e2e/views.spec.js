// MAP-013: the explorer's tabs are views on one registry (explorer/core.js). Moving them there kept every tab's row
// counts (BASELINE was read from the pre-registry app.js on the same data), and every tab and a selected table have
// a URL that restores the same state on reload.
import fs from 'node:fs';
import { test, expect, openExplorer } from './fixtures.js';

// What each list shows on load, and the SQL that gives the same number, so the check follows the data.
// Before and after the move, on the same data (2026-12-02), both versions showed exactly: 6 area cards, 25 hubs,
// 400+ tables, 322 processes, 500 domains, 140 checks, 1,250 coverage rows, 14 health tiles, 4 overview stats,
// 2 insights, 380 columns for worker and 5 tables for one security domain.
const COUNTS = {
  '#areas .card': null,
  '#hubs tbody tr': null,
  '#tlist .row': `select least(count(*), 400)::int n from tbl`,
  '#plist .row': `select count(*)::int n from proc`,
  '#dlist .row': `select least(count(distinct domain), 500)::int n from dom`,
  '#hctable tr[data-id]': `select count(*)::int n from hc`,
  // The coverage tab opens at module level since its table list moved behind a drill-down: one row per module.
  '#covmods tr.mod': `select count(distinct area)::int n from cov`,
};

async function counts(page) {
  const out = {};
  for (const sel of Object.keys(COUNTS)) out[sel] = await page.locator(sel).count();
  out['#tcount'] = await page.locator('#tcount').textContent();
  out['#pcount'] = await page.locator('#pcount').textContent();
  out['#dcount'] = await page.locator('#dcount').textContent();
  out['#hcount'] = await page.locator('#hcount').textContent();
  out['#covcount'] = await page.locator('#covcount').textContent();
  return out;
}

test('every tab shows the same row counts as before the view registry', async ({ page }) => {
  await openExplorer(page);
  await expect(page.locator('#covmods tr.mod').first()).toBeAttached();
  await expect(page.locator('#hctable tr[data-id]').first()).toBeAttached();
  const got = await counts(page);
  expect(got['#areas .card']).toBe(6);
  expect(got['#hubs tbody tr']).toBe(25);
  for (const [sel, sql] of Object.entries(COUNTS)) {
    if (!sql) continue;
    const want = await page.evaluate(async s => {
      const { q } = await import('/explorer/core.js');
      return (await q(s))[0].n;
    }, sql);
    expect(got[sel], sel).toBe(want);
  }
  expect(got['#pcount']).toBe(`${got['#plist .row']} processes`);
  expect(got['#hcount']).toBe(`${got['#hctable tr[data-id]']} checks`);
});

test('integration types page lists every type and opens one by URL', async ({ page }) => {
  await openExplorer(page, 'integrations');
  await expect(page.locator('#v-integrations .int-card').first()).toBeVisible();
  expect(await page.locator('#v-integrations .int-card').count()).toBeGreaterThan(10);
  await page.goto('/#integrations/eib_inbound');
  await expect(page.locator('#int-eib_inbound')).toHaveClass(/\bon\b/);
  await expect(page.locator('#int-eib_inbound')).toContainText('Put, Submit or Import');
});

test('every tab has a URL that restores it on reload', async ({ page }) => {
  await openExplorer(page);
  const ids = await page.evaluate(async () => (await import('/explorer/core.js')).views());
  expect(ids).toEqual(['overview', 'map', 'tables', 'processes', 'cards', 'security', 'mydata', 'lineage', 'coverage', 'health', 'procscore', 'whatif', 'blueprint', 'opmodel', 'industry', 'integrations', 'sql', 'check', 'build', 'move', 'platform', 'connectors', 'sitemap']);
  // #sitemap (All pages) has no tab of its own: it is reached from the footer and the find box, tested below.
  // Folded pages (#mydata, #cards; MAP-036) have none either: their parent view links to them, tested below.
  const folded = await page.evaluate(async () => Object.keys((await import('/design/dist/charts.mjs')).FOLDED));
  for (const id of ids.filter(v => v !== 'sitemap' && !folded.includes(v))) {
    await openExplorer(page, id);
    await page.reload();  // goto with only a new hash doesn't reload, so reload for real
    await expect(page.locator('#status')).toContainText('columns loaded', { timeout: 60_000 });
    await expect(page.locator(`#v-${id}`)).toHaveClass(/\bon\b/);
    await expect(page.locator(`#nav button[data-v="${id}"]`)).toHaveClass(/\bon\b/);
    // BRAND-001: the section that owns the view is current, and only its pages show in the second row
    const sec = await page.evaluate(async v => (await import('/design/dist/charts.mjs')).sectionOf(v), id);
    await expect(page.locator(`#sections button[data-s="${sec}"]`)).toHaveClass(/\bon\b/);
    // The Overview is a full-width landing page with no side rail (its nav button is hidden there).
    if (id !== 'overview') await expect(page.locator(`#nav button[data-v="${id}"]`)).toBeVisible();
  }
  // A folded page (and a deep link into it) restores on reload with its parent's tab lit (MAP-036)
  const parents = await page.evaluate(async () => (await import('/design/dist/charts.mjs')).FOLDED);
  for (const id of folded.filter(v => ids.includes(v))) {
    await openExplorer(page, id);
    await page.reload();
    await expect(page.locator('#status')).toContainText('columns loaded', { timeout: 60_000 });
    await expect(page.locator(`#v-${id}`)).toHaveClass(/\bon\b/);
    await expect(page.locator(`#nav button[data-v="${parents[id]}"]`)).toHaveClass(/\bon\b/);
  }
});

test('sections: each opens its overview, lists its modules and hides other sections\' pages', async ({ page }) => {
  await openExplorer(page);
  await page.locator('#sections button[data-s="check"]').click();
  await expect(page).toHaveURL(/#check$/);
  await expect(page.locator('#v-check .ds-module[data-id="health"]')).toBeVisible();
  await expect(page.locator('#v-check .ds-module[data-id="health"] a[href="/health"]')).toBeVisible();
  await expect(page.locator('#nav button[data-v="tables"]')).toBeHidden();
  await expect(page.locator('#nav button[data-v="health"]')).toBeVisible();
  await page.locator('#sections button[data-s="move"]').click();
  await expect(page.locator('#v-move .ds-module[data-id="migrate"]')).toBeVisible();
  await page.locator('#sections button[data-s="map"]').click();
  await expect(page).toHaveURL(/#overview$/);
  await expect(page.locator('#rail')).toBeHidden();
  await expect(page.getByRole('link', { name: /Explore the data map/ })).toBeVisible();
  await expect(page.locator('.ds-site-footer')).toContainText('not affiliated');
  // arch.js adds its own tab in Platform; the process map is folded under Processes (MAP-036) and has none
  await expect(page.locator('#nav button[data-v="flows"]')).toHaveCount(0);
  await expect(page.locator('#nav button[data-v="arch"]')).toBeHidden();
});

test('section overviews render without waiting for the data', async ({ page }) => {
  await page.route('**/data/*.arrow', r => r.abort());
  await page.route('**/data/*.parquet', r => r.abort());
  await page.goto('/#platform');
  await expect(page.locator('#v-platform')).toHaveClass(/\bon\b/);
  await expect(page.locator('#v-platform .ds-module[data-id="map_mcp"]')).toBeVisible();
  await expect(page.locator('#nav button[data-v="arch"]')).toBeVisible();
  await expect(page.locator('#nav button[data-v="flows"]')).toHaveCount(0);
});

test('MAP-036: the Map rail shows seven pages; folded pages sit under their parent', async ({ page }) => {
  await openExplorer(page, 'map');
  // NAV-002: seven pages in the rail, each folded page indented under its parent, then the section's extra links
  await expect(page.locator('#nav button[data-v]:visible')).toHaveCount(7);
  await expect(page.locator('#nav .rail-subs[data-parent="processes"] a')).toHaveText(['Process map', 'Task cards', 'Money trail']);
  await expect(page.locator('#nav .rail-subs[data-parent="security"] a')).toHaveText(['Data about you']);
  await expect(page.locator('#railmore a')).toHaveText(['Apps built on Workday', 'Underground', 'All pages']);
  // Each folded page: a link on its parent view opens it, and the parent's tab stays lit
  for (const [child, parent] of [['flows', 'processes'], ['cards', 'processes'], ['mydata', 'security'], ['coverage', 'overview']]) {
    await openExplorer(page, parent);
    await page.locator(`#v-${parent} a[href="#${child}"]`).first().click();
    await expect(page).toHaveURL(new RegExp(`#${child}$`));
    await expect(page.locator(`#v-${child}`)).toHaveClass(/\bon\b/);
    await expect(page.locator(`#nav button[data-v="${parent}"]`)).toHaveClass(/\bon\b/);
  }
  // ...and All pages lists them under their parent
  await openExplorer(page, 'sitemap');
  await expect(page.locator('#v-sitemap li', { has: page.locator('a[href$="#flows"]') })).toContainText('in Processes');
  await expect(page.locator('#v-sitemap li', { has: page.locator('a[href$="#cards"]') })).toContainText('in Processes');
  await expect(page.locator('#v-sitemap li', { has: page.locator('a[href$="#mydata"]') })).toContainText('in Security');
});

test('a selected table, process, domain and check survive a reload', async ({ page }) => {
  await openExplorer(page, 'tables/worker');
  await expect(page.locator('#tdetail h2')).toHaveText('Worker');
  await page.reload();
  await expect(page.locator('#tdetail h2')).toHaveText('Worker', { timeout: 60_000 });
  await expect(page.locator('#tlist .row.sel')).toHaveAttribute('data-t', 'worker');
  await expect(page.locator('#v-tables')).toHaveClass(/\bon\b/);

  const bp = await page.locator('#plist .row').first().getAttribute('data-p');
  await openExplorer(page, 'processes/' + encodeURIComponent(bp));
  await page.reload();
  await expect(page.locator('#plist .row.sel')).toHaveAttribute('data-p', bp, { timeout: 60_000 });
  const dom = await page.locator('#dlist .row').first().getAttribute('data-d');
  await openExplorer(page, 'security/' + encodeURIComponent(dom));
  await page.reload();
  await expect(page.locator('#ddetail h2')).toHaveText(dom, { timeout: 60_000 });
  await openExplorer(page, 'health');
  const id = await page.locator('#hctable tr[data-id]').first().getAttribute('data-id');
  await openExplorer(page, 'health/' + encodeURIComponent(id));
  await page.reload();
  await expect(page.locator('#hctable tr.sel')).toHaveAttribute('data-id', id, { timeout: 60_000 });
});

test('a new view needs one file and one registry line: the core adds its tab and section', async ({ page }) => {
  await openExplorer(page, 'map');
  await page.evaluate(async () => {
    const { registerView, q } = await import('/explorer/core.js');
    registerView({ id: 'stubview', label: 'Stub', route: async () => {
      document.querySelector('#v-stubview').textContent = `${(await q('select count(*)::int n from tbl'))[0].n} tables`;
    } });
  });
  await page.locator('#nav button[data-v="stubview"]').click();
  await expect(page).toHaveURL(/#stubview$/);
  await expect(page.locator('#v-stubview')).toHaveClass(/\bon\b/);
  await expect(page.locator('#v-stubview')).toContainText(/^\d[\d,]* tables$/);
});

test('operating model: teams grid, function filter and team detail', async ({ page }) => {
  await openExplorer(page, 'opmodel');
  await expect(page.locator('#v-opmodel .opm-grid tr').nth(1)).toBeVisible();
  await page.locator('#v-opmodel .opm-seg button[data-f="Finance"]').click();
  await expect(page).toHaveURL(/#opmodel\/Finance$/);
  await expect(page.locator('#v-opmodel .opm-grid')).not.toContainText('Recruiting');
  await expect(page.locator('#v-opmodel .opm-grid')).toContainText('Ledger and close');
  await page.goto('/#opmodel/team:ap');
  await expect(page.locator('#opm-team h2')).toHaveText('Accounts payable');
});

test('industry models: decisions, a model and an insurance sub-sector', async ({ page }) => {
  await openExplorer(page, 'industry');
  await expect(page.locator('#v-industry .ind-dec')).toHaveCount(8);
  await page.locator('#v-industry a.ind-card', { hasText: 'Insurance' }).click();
  await expect(page).toHaveURL(/#industry\/insurance$/);
  await expect(page.locator('#ind-detail h2')).toHaveText('Insurance');
  await expect(page.locator('#v-industry .ind-recipe').first()).toContainText('RC-01');
  await page.goto('/#industry/insurance/pc');
  await expect(page.locator('#ind-detail h2')).toHaveText('P&C carrier');
  // Choose the sub-sector first; the card below describes it and carries its solution button.
  await expect(page.locator('#v-industry .ind-seg + #ind-detail')).toHaveCount(1);
  await expect(page.locator('#v-industry')).toContainText('Annual statement line');
});

test('industry solution: SaaS build plan with tables and load files', async ({ page }) => {
  await openExplorer(page, 'industry');
  await page.goto('/#industry/saas');
  await page.locator('#v-industry a.ds-btn--primary', { hasText: 'full Workday solution' }).click();
  await expect(page).toHaveURL(/#industry\/saas\/solution$/);
  await expect(page.locator('#v-industry .ind-comp').first()).toContainText('Fiscal schedule');
  await expect(page.locator('#sol-ledger_accounts')).toContainText('ledger_account');
  await expect(page.locator('#sol-ledger_accounts a.ind-dl')).toHaveAttribute('download', 'ledger_accounts.csv');
  await expect(page.locator('#sol-companies')).toContainText('Financial_Management.Put_Company_Organization');
  await expect(page.locator('#v-industry')).toContainText('RC-01');
});

// IND-003/IND-004: every published solution (one file per industry or sub-sector, so threads add them in parallel)
// opens, says it is buildable, and offers its load files.
const PUBLISHED = new URL('../industry/published/', import.meta.url);
const SOLUTIONS = fs.readdirSync(PUBLISHED).filter(f => f.endsWith('.json'))
  .map(f => JSON.parse(fs.readFileSync(new URL(f, PUBLISHED), 'utf8')));
for (const sol of SOLUTIONS) {
  test(`industry solution ${sol.key}: opens, is buildable and has load files`, async ({ page }) => {
    await openExplorer(page, 'industry');
    await page.goto(`/#industry/${sol.industry}${sol.sub_sector ? '/' + sol.sub_sector : ''}/solution`);
    await expect(page.locator('#sol-check .ind-ok')).toHaveText('Buildable');
    await expect(page.locator('#v-industry .ind-comp').first()).toContainText(sol.components[0].title);
    await expect(page.locator('#v-industry a.ind-dl').first()).toHaveAttribute('download', /\.csv$/);
  });
}

// NAV-001/NAV-002: ways to find a page. The side rail lists the current section's pages, a breadcrumb says where you
// are, "Find a page" (press /) searches pages, map layers, modules and tables, and #sitemap lists everything.
test('navigation: side rail, breadcrumb, find a page and all pages', async ({ page }) => {
  await openExplorer(page);
  // Build in the top row opens its overview, and the rail lists Build's pages, including the operating model
  await page.locator('#sections button[data-s="build"]').click();
  await expect(page).toHaveURL(/#build$/);
  await expect(page.locator('#railhead')).toContainText('Build');
  await page.locator('#nav button[data-v="opmodel"]').click();
  await expect(page).toHaveURL(/#opmodel$/);
  await expect(page.locator('#nav button[data-v="opmodel"]')).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('#sections button[data-s="build"]')).toHaveClass(/\bon\b/);
  await expect(page.locator('#pagecrumbs')).toHaveText('Build›Operating model');
  // A folded page: the breadcrumb goes through its parent, and the rail marks it under the parent
  await openExplorer(page, 'cards');
  await expect(page.locator('#pagecrumbs a')).toHaveText(['Map', 'Processes']);
  await expect(page.locator('#nav .rail-sub[data-v="cards"]')).toHaveAttribute('aria-current', 'page');
  await page.locator('#pagecrumbs a', { hasText: 'Processes' }).click();
  await expect(page).toHaveURL(/#processes$/);
  // Find a page: "/" opens it, typing narrows it, Enter opens the first hit
  // Leave the menu link without a click: on the live site the page is scrolled under the sticky header, where a
  // click at main's corner lands on the header or <html> instead.
  await page.evaluate(() => document.activeElement?.blur());
  await page.mouse.move(0, 400);
  await page.keyboard.press('/');
  await expect(page.locator('#find')).toBeVisible();
  await page.keyboard.type('underground');
  await expect(page.locator('#findlist a.sel')).toContainText('Underground');
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/#map\/underground$/);
  await expect(page.locator('#find')).toBeHidden();
  // table names are searchable once the data has loaded
  await page.keyboard.press('Control+k');
  await page.locator('#findq').fill('integration types');
  await expect(page.locator('#findlist a').first()).toHaveAttribute('href', '#integrations');
  await page.locator('#findq').fill('worker');
  await expect(page.locator('#findlist a[href="#tables/worker"]')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator('#find')).toBeHidden();
  // All pages lists every section and is linked from the footer
  await page.locator('.ds-site-footer a[href="#sitemap"]').click();
  await expect(page.locator('#v-sitemap .ds-module')).toHaveCount(5);
  await expect(page.locator('#v-sitemap a[href="#opmodel"]')).toBeVisible();
  await expect(page.locator('#v-sitemap a[href="/health"]')).toBeVisible();
});

test('navigation on a phone: sections stay in view and a pages bar opens the section\'s pages', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openExplorer(page);
  await expect(page.locator('#sections')).toBeVisible();
  await expect(page.locator('#nav')).toBeHidden();
  await page.locator('#sections button[data-s="build"]').click();
  await expect(page.locator('#railbtn')).toContainText('Build');
  await page.locator('#railbtn').click();
  await expect(page.locator('#railbtn')).toHaveAttribute('aria-expanded', 'true');
  await page.locator('#nav button[data-v="opmodel"]').click();
  await expect(page).toHaveURL(/#opmodel$/);
  await expect(page.locator('#nav')).toBeHidden();                       // picking a page closes the bar
  await expect(page.locator('#railbtn')).toContainText('Operating model');
  // Find still lists every section and page
  await page.locator('#findbtn').click();
  await expect(page.locator('#findlist .find-sec')).toHaveCount(5);
  await page.keyboard.press('Escape');
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  expect(overflow).toBe(false);
});

test('navigation by keyboard: skip link, sections, then the rail in the order it is drawn', async ({ page }) => {
  await openExplorer(page);
  await page.keyboard.press('Tab');
  await expect(page.locator('a.skip')).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.locator('#main')).toBeFocused();
  await page.locator('#sections button[data-s="map"]').focus();
  await page.keyboard.press('Tab');
  await expect(page.locator('#sections button[data-s="check"]')).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/#check$/);
  // Tab walks the rail in the order it is drawn: a page, then the pages folded under it, then the next page
  await openExplorer(page, 'processes');
  await page.locator('#nav button[data-v="processes"]').focus();
  const order = [];
  for (let i = 0; i < 5; i++) {
    await page.keyboard.press('Tab');
    order.push(await page.evaluate(() => document.activeElement?.dataset.v));
  }
  expect(order).toEqual(['flows', 'cards', 'lineage', 'security', 'mydata']);
  // A view registered late (as arch.js and new modules do) lands in its section's place, not at the end
  const late = await page.evaluate(() => [...document.querySelectorAll('#nav > *')].map((n) => n.dataset.v || 'subs:' + n.dataset.parent));
  expect(late.indexOf('arch')).toBe(late.indexOf('platform') + 1);
  expect(late.indexOf('opmodel')).toBe(late.indexOf('blueprint') + 1);
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/#mydata$/);
});

// NAV-003: a long page lists its parts under "On this page" (a right-hand column on wide screens, a folded list
// above the page otherwise), a part opens without changing the page's address, and every page ends with
// previous and next links that walk the sections in order.
test('on this page and previous/next', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await openExplorer(page, 'opmodel');
  const toc = page.locator('#toc');
  await expect(toc).toBeVisible();
  await expect(toc).toHaveAttribute('open', '');
  await expect(page.locator('#toclist a').first()).toHaveText('Service tiers');
  // a right-hand column that cannot be folded on a wide screen
  const [tb, mb] = await Promise.all([toc.boundingBox(), page.locator('#main').boundingBox()]);
  expect(tb.x).toBeGreaterThanOrEqual(mb.x + mb.width);
  await toc.locator('summary').focus({ timeout: 1000 }).catch(() => {});
  await page.keyboard.press('Enter');
  await expect(toc).toHaveAttribute('open', '');
  const target = await page.locator('#toclist a').nth(2).getAttribute('data-to');
  await page.locator('#toclist a').nth(2).click();
  await expect(page).toHaveURL(/#opmodel$/);
  await expect(page.locator('#' + target)).toBeFocused();
  await expect(page.locator('#toclist a').nth(2)).toHaveAttribute('aria-current', 'true');
  // Continue from responsibility to timing and then to tasks by role.
  await page.locator('#pager a.next').click();
  await expect(page).toHaveURL(/#opmodel\/calendar$/);
  await expect(page.locator('#pager a.next')).toHaveAttribute('href', '#opmodel/lenses');
  await openExplorer(page, 'move');
  await page.getByRole('link', { name: 'Review migration coverage' }).click();
  await expect(page.locator('#covmore')).toHaveAttribute('open', '');
  await expect(page.locator('#covmig')).toBeFocused();
  await expect(page.locator('#pager a.next')).toHaveAttribute('href', '#move');
  // A view that switches its own tabs (Blueprint hides panes) gets a list of what is now showing
  await openExplorer(page, 'blueprint');
  const before = await page.locator('#toclist a').allTextContents();
  await page.locator('#bptabs button').nth(1).click();
  await expect.poll(() => page.locator('#toclist a').allTextContents()).not.toEqual(before);
  // The full-height data map ends at the screen's edge: no pager under it
  await openExplorer(page, 'map');
  await expect(page.locator('#pager')).toBeHidden();
  // A short page has no contents list; a phone folds it above the page
  await openExplorer(page, 'tables');
  await expect(toc).toBeHidden();
  await page.setViewportSize({ width: 390, height: 844 });
  await openExplorer(page, 'opmodel');
  await expect(toc).toBeVisible();
  await expect(toc).not.toHaveAttribute('open', '');
  const [tp, mp] = await Promise.all([toc.boundingBox(), page.locator('#main').boundingBox()]);
  expect(tp.y + tp.height).toBeLessThanOrEqual(mp.y + 1);           // folded above the page
  await toc.locator('summary').click();
  await page.locator('#toclist a').first().click();
  await expect(toc).not.toHaveAttribute('open', '');
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  expect(overflow).toBe(false);
});

test('global Find opens an expense report process by name or approval intent', async ({ page }) => {
  await openExplorer(page);
  const find = page.getByRole('button', { name: 'Find a Workday object or process' });
  await find.focus();
  await page.keyboard.press('Enter');
  const input = page.locator('#findq');
  for (const query of ['Expense Report Event', 'expense report approval']) {
    await input.fill(query);
    await expect(page.locator('#findlist a.sel')).toHaveAttribute('href', '#processes/expense_report_event');
    await expect(page.locator('#findlist a.sel')).toContainText('Process');
  }
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/#processes\/expense_report_event$/);
  const table = page.locator('#pdetail a[href="#tables/expense_report"]').first();
  await expect(table).toBeVisible();
  await table.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: 'Expense Report', exact: true })).toBeVisible();
  await page.goBack();
  await expect(table).toBeVisible();
});

test('overview sub-area is a keyboard link with a reloadable filter', async ({ page }) => {
  await openExplorer(page);
  const link = page.locator('#areas').getByRole('link', { name: /Projects & Resourcing/ });
  await link.focus();
  await page.keyboard.press('Enter');
  const areas = page.locator('#tarea');
  await expect(areas).toHaveValue('PSA|Projects & Resourcing');
  await page.reload();
  await expect(areas).toHaveValue('PSA|Projects & Resourcing');
});

test('a phone user can open an invoice result from the keyboard and read its fields', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openExplorer(page, 'tables');
  await page.getByRole('searchbox', { name: 'Search tables, fields and descriptions' }).fill('customer_invoice_line');
  const result = page.locator('#tlist a[data-t="customer_invoice_line"]');
  await result.focus();
  await result.press('Enter');
  const heading = page.locator('#tdetail h2');
  await expect(heading).toHaveText('Customer Invoice Line');
  await expect(heading).toBeFocused();
  await expect(heading).toBeInViewport();
});

test('tenant health opens on a report and a finding leads to its definition', async ({ page }) => {
  await openExplorer(page, 'check');
  const report = page.locator('#v-check');
  await expect(report.locator('.ds-score__value')).toHaveText('635');
  await report.getByRole('button', { name: 'Amber', exact: true }).click();
  const match = report.locator('[data-sample-list] details:visible');
  await expect(match).toHaveCount(1);
  await match.locator('summary').press('Enter');
  await match.getByRole('link', { name: 'See check definition' }).click();
  await expect(page).toHaveURL(/#health\/HC-C-002$/);
  await expect(page.locator('#hdetail')).toContainText('HC-C-002');
});

test('a starter missing from payroll can be traced back to the same journey stage', async ({ page }) => {
  await page.goto('/#opmodel/task:onboarding');
  const journey = page.locator('.journey');
  await journey.getByRole('navigation', { name: 'Journey stages' }).getByRole('link', { name: /Set up pay/ }).click();
  await journey.getByText('What if it fails?', { exact: true }).click();
  await expect(journey.locator('.journey-exception')).toContainText('Recovery owner: Payroll administrator');
  await expect(journey.locator('.journey-detail > .journey-rows')).toContainText('receiving payroll register');
  await journey.getByText('Systems, process and evidence links').click();
  await journey.getByRole('link', { name: 'Integration runs and monitoring SOP' }).click();
  await page.getByRole('link', { name: 'Return to Set up pay' }).click();
  await expect(journey.locator('[aria-current="step"]')).toContainText('Set up pay');
});

test('a signed deal with a staffing gap returns to Sales and the project baseline', async ({ page }) => {
  await page.goto('/#build');
  await page.getByRole('link', { name: 'From opportunity to an authorised, staffed start' }).click();
  const journey = page.locator('.journey');
  await journey.getByRole('navigation', { name: 'Journey stages' }).getByRole('link', { name: /Confirm staffing/ }).click();
  await journey.getByText('What if it fails?', { exact: true }).click();
  await expect(journey.locator('.journey-exception')).toContainText('Recovery owner: Resource manager');
  await journey.locator('.journey-next').getByRole('link', { name: 'Review a commercial change' }).click();
  await journey.locator('.journey-next').getByRole('link', { name: 'Create the project' }).click();
  await expect(journey.locator('[aria-current="step"]')).toContainText('Create the project');
});


test('early-start authority can expire or convert to a contracted baseline', async ({ page }) => {
  await page.goto('/#opmodel/journey:delivery:project');
  const detail = page.locator('.journey-detail');
  await detail.getByRole('link', { name: 'approved work at risk', exact: true }).click();
  await expect(detail.locator('#journey-stage-title')).toHaveText('Assess work at risk');
  await detail.getByText('What if it fails?', { exact: true }).click();
  await expect(detail.locator('.journey-exception')).toContainText('remaining £1,000');
  await detail.locator('.journey-next').getByRole('link', { name: 'Hold or stop work' }).click();
  await expect(detail.locator('#journey-stage-title')).toHaveText('Hold or stop work');
  await detail.locator('.journey-next').getByRole('link', { name: 'Check contractual authority' }).click();
  await detail.locator('.journey-next').getByRole('link', { name: 'Create the project' }).click();
  await expect(detail).toContainText('reconciles existing actuals and bookings');
});

test('the Move section lists every connector from the packs (INT-037)', async ({ page }) => {
  await openExplorer(page, 'connectors');
  // One card per connector in the generated list, so a new pack needs no change here.
  const list = JSON.parse(fs.readFileSync(new URL('../migrate/connectors.json', import.meta.url), 'utf8'));
  await expect(page.locator('#v-connectors .conn-card')).toHaveCount(list.connectors.length);
  await expect(page.locator('#v-connectors .conn-card[data-id="servicenow"]')).toContainText('employee_number');
  await expect(page.locator('#v-connectors .conn-card[data-id="business_central"] h3')).toContainText('Business Central');
  await expect(page.locator('#v-connectors .conn-card[data-id="salesforce"]')).toContainText('Workday_Worker_Number__c');
  await expect(page.locator('#v-connectors .conn-card[data-id="scim"]')).toContainText('Built, not yet loaded');
});
