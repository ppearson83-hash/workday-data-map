// PSA-006: the project page renders get_project_health JSON into a page that leads with what to do and why the
// margin moved, escapes every value, and shows only the cost basis the database chose.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { headline, renderProject } from '../render.mjs';

const base = {
  project: { code: 'PRJ-007', name: 'Data migration <script>', customer: 'Contoso', billing_type: 'time_and_materials', start_date: '2026-09-07', end_date: '2026-12-18' },
  as_of: '2026-10-25', cost_basis: 'standard', cost_basis_text: "Cost is at standard: hours by role times the role band, so no one's own rate shows.",
  to_date: { hours: 877.5, billable_hours: 787.5, revenue: 98503.3, billed: 0, cost: 42067.5, margin: 56435.8, margin_pct: 57.3, utilisation_pct: 89.7,
    budget_version: 1, budget_hours: 1687.5, hours_used_pct: 52, eac_margin_pct: 57.3, currency: 'GBP' },
  last_4_weeks: { from: '2026-09-28', hours: 540, billable_hours: 450, revenue: 56287.5, cost: 25035, margin_pct: 55.5, currency: 'GBP' },
  prior_4_weeks: { from: '2026-08-31', hours: 337.5, billable_hours: 337.5, revenue: 42215.7, cost: 15637.5, margin_pct: 63.0, currency: 'GBP' },
  margin_change_pts: -7.5, schedule_elapsed_pct: 47.1, budget_margin_pct: null,
  drivers: [
    { driver: 'non_billable_share', impact: -11257.5, text: 'Hours not billed went from 0% to 17% of time.' },
    { driver: 'no_rate', impact: -3752.5, text: '30 hours have no bill rate, so they earn nothing until a rate is set.' },
  ],
  actions: [
    { action: 'add_rate', text: "Add a bill rate for Senior consultant on the contract's rate card: 30 hours are held with no rate." },
    { action: 'review_non_billable', text: 'Review time that is not billed: Build took 60 hours of it in the last four weeks.' },
  ],
  budget_versions: [{ version: 1, from: '2026-09-07', reason: 'Baseline' }],
};

test('the headline says how far the margin moved and the biggest reason', () => {
  assert.equal(headline(base), 'Margin fell 7.5 points to 55.5% over the last four weeks (from 63.0%). Biggest reason: hours not billed went from 0% to 17% of time.');
  assert.match(headline({ ...base, margin_change_pts: 0.2 }), /^Margin held at 55\.5%/);
  assert.match(headline({ ...base, last_4_weeks: { hours: 0 } }), /^No time was booked/);
});

test('the page leads with actions and reasons, in the order given, and escapes values', () => {
  const html = renderProject(base);
  assert.ok(html.indexOf('What to do') < html.indexOf('Why the margin moved') && html.indexOf('Why the margin moved') < html.indexOf('To date'));
  assert.ok(html.indexOf('data-action="add_rate"') < html.indexOf('data-action="review_non_billable"'));
  assert.ok(html.indexOf('data-driver="non_billable_share"') < html.indexOf('data-driver="no_rate"'));
  assert.ok(html.includes('Data migration &lt;script&gt;') && !html.includes('<script>'));
  assert.ok(html.includes('−GBP 11,258'));
  assert.ok(html.includes('standard cost') && html.includes('no one&#39;s own rate shows'));
  assert.ok(html.includes('aria-label="52.0% of budget hours used with 47.1% of the schedule gone"'));
});

test('quiet projects say nothing needs action', () => {
  const html = renderProject({ ...base, drivers: [], actions: [] });
  assert.ok(html.includes('Nothing needs action.') && html.includes('Rates, mix and billable share were steady'));
});

import { renderDigest } from '../render.mjs';

const digest = {
  week: '2026-11-16', approver: { name: 'Ann <Archer>' },
  kill_switch: { on: false, text: 'The kill switch for time approval by rule is OFF (it has never been turned on). Rule R-TIME-001 may approve time.' },
  rules: [{ rule_id: 'R-TIME-001', rule_version: 1, entries: 6, hours: 37, amount: 3515, pulled_back: 1, thresholds: [
    { threshold: 'daily_hours', label: 'Hours that day against the daily limit', nearest: [
      { time_entry_id: 'a', worker: 'Ann', project: 'PRJ-001', date: '2026-11-16', observed: 7.5, limit: 7.5, margin: 0, pulled_back: false },
      { time_entry_id: 'b', worker: 'Bo', project: 'PRJ-001', date: '2026-11-20', observed: 7.5, limit: 7.5, margin: 0, pulled_back: true }] }] }],
};

test('the digest shows the switch, totals per rule and a pull-back form only where it still applies', () => {
  const html = renderDigest(digest);
  assert.ok(html.includes('data-testid="kill-switch"') && html.includes('is OFF'));
  assert.ok(html.includes('Rule R-TIME-001 v1') && html.includes('37 h') && html.includes('1 pulled back'));
  assert.equal((html.match(/action="\/digest\/pull-back"/g) || []).length, 1);
  assert.ok(html.includes('Ann &lt;Archer&gt;') && !html.includes('<Archer>'));
  assert.ok(html.includes('nothing here needs clearing'));
});

test('with the switch on and nothing approved by rule, the digest says so', () => {
  const html = renderDigest({ ...digest, rules: [], kill_switch: { on: true, text: 'The kill switch for time approval by rule is ON (rule:R-TIME-001) since 23 Nov 2026 10:00: no time is approved by rule.' } });
  assert.ok(html.includes('switch on') && html.includes('No time was approved by rule this week.'));
});
