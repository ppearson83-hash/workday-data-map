import * as ds from './charts.mjs';
const $ = (id) => document.getElementById(id);

$('score').innerHTML = `<h3 class="ds-card__title">Health score</h3>${ds.scoreGauge({ score: 684 })}
<p class="ds-card__sub">Capped at 669 until the 2 critical findings are fixed. Fixing them is worth about 70 points.</p>`;

$('stats').innerHTML = [
  ds.statTile({ label: 'Checks run', value: 87, delta: 6, trend: [61, 64, 70, 72, 80, 81, 87], note: 'Coverage 92% of the catalogue' }),
  ds.statTile({ label: 'Critical findings', value: 2, delta: -1, deltaGood: false, trend: [5, 4, 4, 3, 3, 3, 2], color: 'critical', note: 'Down from 3 last run' }),
  ds.statTile({ label: 'Est. hours to fix', value: 14, unit: 'h', delta: 0, note: 'Mostly security config' }),
].join('');

$('checks-split').innerHTML = ds.segmentedBar({
  title: 'Check results', sub: '87 checks across 6 pillars',
  parts: [{ label: 'Passed', value: 61, color: 'good' }, { label: 'Warning', value: 17, color: 'warning' }, { label: 'Serious', value: 7, color: 'serious' }, { label: 'Critical', value: 2, color: 'critical' }],
});

const findings = [
  { id: 'TH-SEC-004', status: 'critical', tags: ['hr'], title: '3 integration users can also sign in to the UI',
    found: '3 of 41 integration system users have a password and no "web services only" flag.',
    why: 'A leaked integration password becomes a full interactive login with that user\'s security groups, including payroll data.',
    todo: ['Set "Require web services only" on the 3 users.', 'Rotate their passwords after the change.'],
    owner: 'Security admin', effort: '30 min', evidence: { label: 'See the 3 users' } },
  { id: 'TH-FIN-012', status: 'serious', tags: ['finance'], title: 'Supplier invoices skip approval under $5,000',
    found: '1,240 invoices last quarter (38%) went through with no approval step.',
    why: 'Small invoices are the usual route for duplicate or fraudulent payments, and auditors test this control first.',
    todo: 'Add a manager approval for invoices without a matching purchase order, whatever the amount.',
    owner: 'Finance process owner', effort: '2 h' },
];
$('insights').innerHTML = findings.map(ds.insight).join('');

const checks = [
  ...findings,
  { id: 'TH-HR-021', status: 'warning', tags: ['hr'], title: '112 workers have no manager',
    found: '112 active workers sit in organisations with no manager assigned.',
    why: 'Their time off, expenses and changes route to nobody and stall, and managers miss their reviews.',
    todo: 'Assign managers to the 9 organisations listed in the evidence.', owner: 'HR admin', effort: '1 h' },
  { id: 'TH-PLT-003', status: 'good', tags: ['platform'], title: 'All API clients have token expiry set',
    found: 'All 14 API clients expire refresh tokens within 90 days.',
    why: 'Long-lived tokens are the most common way integrations get abused after someone leaves.',
    todo: 'Nothing to do. Keep the 90 day rule for new clients.' },
];
const renderChecks = (f) => { $('checklist').innerHTML = checks.filter((c) => f === 'all' || c.status === f || (f === 'critical' && c.status === 'serious')).map(ds.checkRow).join('') || '<p class="ds-empty">Nothing in this filter.</p>'; };
renderChecks('all');
document.querySelector('.ds-segmented').addEventListener('ds-change', (e) => renderChecks(e.detail.value));

$('c-line').innerHTML = ds.lineChart({
  title: 'Open findings by pillar', sub: 'Last 8 weekly runs',
  takeaway: 'Security findings halved after the role clean-up in week 5. Finance is flat.',
  labels: ['W1', 'W2', 'W3', 'W4', 'W5', 'W6', 'W7', 'W8'],
  series: [
    { name: 'Security', values: [22, 21, 23, 20, 14, 12, 11, 10] },
    { name: 'Finance', values: [9, 10, 9, 9, 10, 9, 9, 9] },
    { name: 'HR data', values: [15, 14, 12, 12, 11, 9, 8, 8] },
  ],
});
$('c-bars').innerHTML = ds.barList({
  title: 'Security groups with the most domain access', sub: 'Count of domains with modify access',
  takeaway: 'Two groups hold more than half of all modify access.',
  rows: [{ label: 'HR Partner', value: 212 }, { label: 'Finance Administrator', value: 188 }, { label: 'Payroll Partner', value: 96 }, { label: 'Benefits Partner', value: 61 }, { label: 'Manager', value: 34 }],
});
$('c-cols').innerHTML = ds.columnChart({
  title: 'Business process failures by month', sub: 'Events ending in error',
  takeaway: 'September spiked when the new hire template changed.',
  rows: [{ label: 'Jun', value: 14 }, { label: 'Jul', value: 18 }, { label: 'Aug', value: 16 }, { label: 'Sep', value: 47 }, { label: 'Oct', value: 21 }, { label: 'Nov', value: 12 }],
  highlight: 3,
});
$('c-meters').innerHTML = `<div class="ds-chart"><div class="ds-chart__head"><span class="ds-chart__title">Coverage by pillar</span><span class="ds-chart__sub">Share of checks that could run</span></div>
${[['Security', 96, 'good'], ['Finance', 88, 'good'], ['HR data', 72, 'warning'], ['Integrations', 41, 'critical']].map(([l, v, c]) => `<div class="ds-stack ds-stack--tight"><div class="ds-row ds-row--between"><span>${l}</span><b>${v}%</b></div>${ds.meter({ value: v, color: c, label: l })}</div>`).join('')}
<p class="ds-chart__takeaway">Integrations is low because the signed-in person cannot see integration events. Ask for the Integration Event domain.</p></div>`;

$('table').innerHTML = ds.dataTable({
  columns: [{ key: 'id', label: 'Check' }, { key: 'title', label: 'Finding' }, { key: 'pillar', label: 'Pillar' }, { key: 'pts', label: 'Points at stake', num: true }],
  rows: [
    { id: 'TH-SEC-004', title: 'Integration users can sign in to the UI', pillar: 'Security', pts: 42 },
    { id: 'TH-FIN-012', title: 'Invoices skip approval under $5,000', pillar: 'Finance', pts: 28 },
    { id: 'TH-HR-021', title: 'Workers with no manager', pillar: 'HR data', pts: 12 },
  ],
});

const sw = (vars) => vars.map((v) => `<div class="sw"><i data-var="${v}"></i><span>--${v}</span></div>`).join('');
$('sw-series').innerHTML = sw(['series-1', 'series-2', 'series-3', 'series-4', 'series-5', 'series-6', 'series-7', 'series-8']);
$('sw-status').innerHTML = sw(['good', 'warning', 'serious', 'critical', 'info', 'neutral']);
$('sw-bands').innerHTML = sw(['band-poor', 'band-fair', 'band-good', 'band-very-good', 'band-exceptional']);
$('badges').innerHTML = ds.STATUSES.map((s) => ds.badge(s)).join('');
$('tags').innerHTML = ['finance', 'hr', 'psa', 'platform'].map((t) => `<span class="ds-tag ds-tag--${t}">${t === 'hr' || t === 'psa' ? t.toUpperCase() : t[0].toUpperCase() + t.slice(1)}</span>`).join('');
for (const el of document.querySelectorAll('[data-var]')) el.style.background = `var(--${el.dataset.var})`;
