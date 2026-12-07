// An illustrative six-check run from health/fixtures. The fixture test checks the displayed score
// against the tenant scorer. Only aggregate example results and public catalogue links appear here.
import { checkRow, insight, scoreGauge, segmentedBar, statTile } from '../design/dist/charts.mjs';

const labels = { critical: 'Red', warning: 'Amber', good: 'Green' };
const checks = [
  { id: 'HC-D-014', status: 'critical', title: 'A worker is missing right-to-work evidence',
    found: '1 of 50 active workers has no completed document on record.',
    why: 'HR cannot confirm the worker’s eligibility from the record.',
    todo: 'Ask the HR operations owner to review the document and update the worker record.' },
  { id: 'HC-C-002', status: 'warning', title: 'An administrator account needs review',
    found: '1 of 60 accounts was flagged in the privileged-access review.',
    why: 'An account with elevated access can change configuration and process transactions.',
    todo: 'Review the account with its security group owner and confirm whether access is still needed.' },
  { id: 'HC-D-020', status: 'good', title: 'Required HR fields are complete',
    found: 'All 50 records passed the required-field check.', why: 'Manager, location and cost centre drive approvals and costing.',
    todo: 'Keep checking new and changed worker records.' },
  { id: 'HC-C-001', status: 'good', title: 'Leaver access checks passed',
    found: 'None of the 12 terminations was flagged.', why: 'Access that survives termination can expose payroll and personal data.',
    todo: 'Keep the account review in the termination process.' },
  { id: 'HC-I-001', status: 'good', title: 'Integration runs completed successfully',
    found: 'All 40 integration events passed the failure check.', why: 'A failed feed can leave downstream systems using stale data.',
    todo: 'Continue monitoring the next scheduled runs.' },
  { id: 'HC-I-020', status: 'good', title: 'Scheduled jobs passed the ownership check',
    found: 'The check found no schedules with a flagged owner.', why: 'A scheduled load or report can fail when its owner leaves.',
    todo: 'Review schedule ownership when an administrator changes role.' },
].map(c => ({ ...c, statusLabel: labels[c.status] }));

export function sampleHealthReport(base = '') {
  const entries = checks.map(c => ({ ...c, evidence: { href: base + '#health/' + c.id, label: 'See check definition' } }));

  const issues = entries.filter(c => c.status !== 'good');
  const parts = Object.entries(labels).map(([color, label]) => ({ color, label, value: checks.filter(c => c.status === color).length }));
  return `<section class="ds-section" aria-labelledby="sample-glance">
    <div class="ds-section__head"><h2 id="sample-glance">Tenant health at a glance</h2><p>Example report · synthetic data</p></div>
    <div class="ds-health-overview">
      <div class="ds-card"><h3 class="ds-card__title">Health score</h3>${scoreGauge({ score: 635 })}<p class="ds-card__sub">Missing right-to-work evidence has the biggest effect on this score.</p></div>
      <div class="ds-stack"><div class="ds-health-stats">${[
        statTile({ label: 'Checks scored', value: checks.length, note: 'Across three pillars' }),
        statTile({ label: 'Need attention', value: issues.length, note: 'Red or amber results' }),
        statTile({ label: 'Coverage', value: '100%', note: 'Of this example run' }),
      ].join('')}</div><div class="ds-card">${segmentedBar({ title: 'Check results', parts })}</div></div>
    </div></section>
    <section class="ds-section" aria-labelledby="sample-priority"><h2 id="sample-priority">Fix these first</h2>
      <div class="ds-stack">${issues.map(c => insight(c)).join('')}</div></section>
    <section class="ds-section" aria-labelledby="sample-all"><div class="ds-section__head"><h2 id="sample-all">All checks</h2>
      <div class="ds-segmented" role="group" aria-label="Filter example results">${Object.entries({all:'All', ...labels}).map(([key, label]) =>
        `<button type="button" data-result="${key}" aria-pressed="${key === 'all'}">${label}</button>`).join('')}</div></div>
      <div class="ds-checklist" data-sample-list>${entries.map(c => `<div data-outcome="${c.status}">${checkRow(c)}</div>`).join('')}</div></section>`;
}

export function filterExample(event) {
  const button = event.target.closest('[data-result]');
  if (!button) return;
  for (const b of button.parentElement.querySelectorAll('button')) b.setAttribute('aria-pressed', String(b === button));
  for (const row of event.currentTarget.querySelectorAll('[data-outcome]')) row.hidden = button.dataset.result !== 'all' && row.dataset.outcome !== button.dataset.result;
}
