// MOCK-UP (2026-12-07): health by business process, from the "Per-process health score" proposal. Nothing here is
// computed from a tenant. Every process, status and number on this page is INVENTED sample data so the layout can be
// reviewed; the real page would be private (/health, signed in, SEC-003) and would read the runner's per-process
// counts. The what-if planner mock-up (view-whatif.js) imports the sample model from here so both pages agree.
import { $, esc, registerView } from './core.js';
import { badge, scoreGauge, statTile, SCORE_BANDS } from '../design/dist/charts.mjs';

// ---------- the invented sample ----------
// Check ids and titles are the public catalogue's (data/health_checks.parquet); their statuses are made up.
export const CHECKS = {
  'HC-C-003': { sev: 5, title: 'Segregation of duties conflicts in security and business process policies', factor: 'control' },
  'HC-C-004': { sev: 5, title: 'Key processes with no approval step or approvals skipped', factor: 'control' },
  'HC-C-034': { sev: 3, title: 'Key process types that a security group can manually advance', factor: 'control' },
  'HC-C-035': { sev: 3, title: 'Business process definitions with autocomplete enabled', factor: 'control' },
  'HC-D-001': { sev: 5, title: 'Completed transactions approved by their own initiator', factor: 'history' },
  'HC-D-011': { sev: 3, title: 'Overridden validation warnings and invoice match exceptions', factor: 'history' },
  'HC-D-012': { sev: 2, title: 'Rescinded and corrected transactions volume', factor: 'history' },
  'HC-D-061': { sev: 2, title: 'Staff self-service changes reversed or redone by HR', factor: 'history' },
  'HC-D-021': { sev: 2, title: 'HR business process events aged in inboxes', factor: 'flow' },
  'HC-D-060': { sev: 2, title: 'Staff requests waiting more than 10 working days', factor: 'flow' },
  'HC-C-006': { sev: 4, title: 'Security group grants made outside an approved request', factor: 'access' },
  'HC-C-009': { sev: 4, title: 'Business process delegations open-ended or creating self-approval', factor: 'access' },
  'HC-C-014': { sev: 4, title: 'Modify or sensitive View access granted to broad groups', factor: 'access' },
  'HC-C-008': { sev: 4, title: 'Business process configuration changed outside change management', factor: 'change' },
  'HC-C-038': { sev: 2, title: 'Custom business process definitions never used', factor: 'change' },
  'HC-D-002': { sev: 5, title: 'Duplicate supplier invoices or payments', factor: 'data' },
  'HC-D-003': { sev: 5, title: 'Supplier bank details changed without independent approval', factor: 'data' },
  'HC-D-004': { sev: 4, title: 'Prior ledger periods open late and unposted journals at period end', factor: 'data' },
  'HC-D-008': { sev: 3, title: 'Duplicate suppliers by name, tax id or bank account', factor: 'data' },
  'HC-D-019': { sev: 3, title: 'Duplicate workers and illogical dates', factor: 'data' },
  'HC-D-025': { sev: 5, title: 'Pay results not completed or not settled before pay date', factor: 'data' },
  'HC-D-027': { sev: 5, title: 'Worker payment elections changed near pay date or without an approved event', factor: 'data' },
  'HC-D-029': { sev: 4, title: 'Payroll inputs and one-time payments without independent approval', factor: 'data' },
  'HC-D-045': { sev: 3, title: 'Active employees with no compensation plan', factor: 'data' },
  'HC-D-054': { sev: 3, title: 'Active employees with inconsistent job data', factor: 'data' },
};
export const FACTORS = [
  { id: 'control', label: 'Control design', twin: 'Derogatory marks', ask: 'Is there an independent approval? Can the initiator approve?' },
  { id: 'history', label: 'Execution history', twin: 'Payment history', ask: 'Do real events follow the design?' },
  { id: 'flow', label: 'Flow and backlog', twin: 'Utilisation', ask: 'How much is stuck, and for how long?' },
  { id: 'access', label: 'Access exposure', twin: 'Credit mix', ask: 'Who can start or approve it, and how broad are those groups?' },
  { id: 'change', label: 'Change stability', twin: 'New inquiries', ask: 'Was the definition changed outside change management?' },
  { id: 'data', label: 'Data it produces', twin: 'Account accuracy', ask: 'Is the data this process writes clean? (half weight, never caps)' },
];

// Who may initiate and approve each process, in the sample. HC-C-003 (a group on both sides, or a toxic pair) and
// HC-C-004 (no approver) are worked out from this, so the what-if planner can move them.
export const GROUPS = ['AP Specialists', 'AP Managers', 'Procurement Agents', 'Treasury', 'Accountants', 'Finance Controllers',
  'Payroll Admins', 'Payroll Partners', 'HR Partners', 'Managers', 'Employee self-service'];
export const POLICY = {
  'Supplier Invoice': { initiate: ['AP Specialists', 'Procurement Agents'], approve: ['AP Managers', 'AP Specialists'] },
  'Ad Hoc Payment': { initiate: ['Treasury', 'AP Managers'], approve: ['Finance Controllers'] },
  'Journal Entry': { initiate: ['Accountants', 'Finance Controllers'], approve: ['Finance Controllers'] },
  'Payment Election Change': { initiate: ['Employee self-service', 'Payroll Admins'], approve: [] },
  'Payroll Input': { initiate: ['Payroll Admins'], approve: ['Payroll Partners'] },
  'Request Compensation Change': { initiate: ['Managers', 'HR Partners'], approve: ['HR Partners', 'Finance Controllers'] },
};
// Pairs that must not sit with one group or one persona (initiate one, approve or initiate the other).
export const TOXIC = [
  { a: ['Supplier Invoice', 'initiate'], b: ['Ad Hoc Payment', 'initiate'], why: 'can enter an invoice and pay it' },
  { a: ['Payment Election Change', 'initiate'], b: ['Payroll Input', 'approve'], why: 'can redirect pay and approve the pay input' },
];
export const PERSONAS = {
  'AP lead': ['AP Managers', 'Treasury'],
  'Finance controller': ['Finance Controllers', 'Accountants'],
  'Payroll lead': ['Payroll Admins', 'Payroll Partners'],
  'HR partner': ['HR Partners'],
};

// Each process: value chain, attached checks [id, link, status] (statuses of HC-C-003 and HC-C-004 come from POLICY
// where the process has one), last run's score, and the documentation complexity shown as context.
export const PROCESSES = [
  { name: 'Supplier Invoice', chain: 'Procure to pay', last: 604, cx: [3, 1, 2, false],
    checks: [['HC-C-003', 'direct'], ['HC-C-004', 'direct'], ['HC-C-034', 'direct', 'amber'], ['HC-C-035', 'direct', 'green'], ['HC-D-001', 'direct', 'red'], ['HC-D-011', 'direct', 'amber'], ['HC-D-012', 'direct', 'green'], ['HC-C-009', 'direct', 'green'], ['HC-C-008', 'direct', 'amber'], ['HC-D-002', 'data', 'amber'], ['HC-D-008', 'data', 'red']] },
  { name: 'Ad Hoc Payment', chain: 'Procure to pay', last: 690, cx: [2, 0, 1, false],
    checks: [['HC-C-003', 'direct'], ['HC-C-004', 'direct'], ['HC-C-034', 'direct', 'green'], ['HC-D-001', 'direct', 'green'], ['HC-C-014', 'direct', 'amber'], ['HC-C-008', 'direct', 'green'], ['HC-D-002', 'data', 'amber'], ['HC-D-003', 'data', 'green']] },
  { name: 'Supplier Change', chain: 'Procure to pay', last: null, cx: [2, 1, 1, false],
    checks: [['HC-C-034', 'direct', 'skipped'], ['HC-C-009', 'direct', 'skipped'], ['HC-C-008', 'direct', 'skipped'], ['HC-D-003', 'data', 'green'], ['HC-D-008', 'data', 'red']] },
  { name: 'Journal Entry', chain: 'Record to report', last: 598, cx: [2, 1, 1, false],
    checks: [['HC-C-003', 'direct'], ['HC-C-004', 'direct'], ['HC-C-035', 'direct', 'red'], ['HC-D-001', 'direct', 'amber'], ['HC-D-012', 'direct', 'amber'], ['HC-C-008', 'direct', 'green'], ['HC-D-004', 'data', 'amber']] },
  { name: 'Payment Election Change', chain: 'Payroll', last: 561, cx: [1, 0, 0, false],
    checks: [['HC-C-003', 'direct'], ['HC-C-004', 'direct'], ['HC-D-001', 'direct', 'green'], ['HC-C-009', 'direct', 'green'], ['HC-D-061', 'direct', 'amber'], ['HC-D-027', 'data', 'amber']] },
  { name: 'Payroll Input', chain: 'Payroll', last: 716, cx: [2, 1, 1, false],
    checks: [['HC-C-003', 'direct'], ['HC-C-004', 'direct'], ['HC-C-034', 'direct', 'green'], ['HC-D-001', 'direct', 'green'], ['HC-D-012', 'direct', 'amber'], ['HC-D-029', 'data', 'amber'], ['HC-D-025', 'data', 'green']] },
  { name: 'Request Compensation Change', chain: 'Hire to retire', last: 745, cx: [3, 0, 2, false],
    checks: [['HC-C-003', 'direct'], ['HC-C-004', 'direct'], ['HC-C-035', 'direct', 'green'], ['HC-D-001', 'direct', 'green'], ['HC-D-021', 'direct', 'amber'], ['HC-C-014', 'direct', 'green'], ['HC-D-045', 'data', 'amber']] },
  { name: 'Hire', chain: 'Hire to retire', last: 702, cx: [4, 3, 2, false],
    checks: [['HC-C-004', 'direct', 'green'], ['HC-C-034', 'direct', 'green'], ['HC-D-021', 'direct', 'amber'], ['HC-C-008', 'direct', 'green'], ['HC-C-038', 'direct', 'amber'], ['HC-D-019', 'data', 'amber'], ['HC-D-054', 'data', 'red']] },
  { name: 'Termination', chain: 'Hire to retire', last: 735, cx: [3, 2, 1, false],
    checks: [['HC-C-004', 'direct', 'green'], ['HC-C-035', 'direct', 'green'], ['HC-D-012', 'direct', 'amber'], ['HC-D-021', 'direct', 'green'], ['HC-D-019', 'data', 'amber']] },
  { name: 'Change Job', chain: 'Hire to retire', last: 758, cx: [2, 1, 1, false],
    checks: [['HC-C-004', 'direct', 'green'], ['HC-D-021', 'direct', 'green'], ['HC-D-060', 'direct', 'amber'], ['HC-C-008', 'direct', 'green'], ['HC-D-054', 'data', 'red']] },
  { name: 'Expense Report', chain: 'Procure to pay', last: null, cx: [2, 0, 1, false],
    checks: [['HC-C-004', 'direct', 'skipped'], ['HC-D-001', 'direct', 'skipped'], ['HC-C-009', 'direct', 'skipped'], ['HC-D-011', 'direct', 'green']] },
  { name: 'Absence Request', chain: 'Hire to retire', last: null, cx: [1, 0, 1, true],
    checks: [['HC-D-021', 'direct', 'skipped'], ['HC-D-060', 'direct', 'skipped'], ['HC-D-061', 'direct', 'amber']] },
];
export const CHAINS = [...new Set(PROCESSES.map((p) => p.chain))];

// ---------- the mock-up arithmetic ----------
// The tenant score's scale, bands, severity weights, status credit, caps and 60% coverage rule (health/scoring.json),
// over one process's checks. Data-produced checks weigh half and never cap. Pillar weights and the repeat-red weight
// are left out of the mock-up; the real build reuses score() and simScore() unchanged.
export const SW = { 1: 1, 2: 2, 3: 4, 4: 7, 5: 10 };
const CREDIT = { green: 1, amber: 0.5, red: 0 };
const bandOf = (s) => [...SCORE_BANDS].sort((a, b) => b.min - a.min).find((b) => s >= b.min);

/** SoD conflicts in a policy: one group on both sides of a process, or one group holding both halves of a toxic pair. */
export function conflicts(policy) {
  const out = [];
  for (const [proc, p] of Object.entries(policy)) for (const g of p.initiate) if (p.approve.includes(g)) out.push({ proc, group: g, why: `can initiate and approve ${proc}` });
  for (const t of TOXIC) {
    const ga = policy[t.a[0]]?.[t.a[1]] || [], gb = policy[t.b[0]]?.[t.b[1]] || [];
    for (const g of ga) if (gb.includes(g)) out.push({ proc: t.a[0], also: t.b[0], group: g, why: t.why });
  }
  return out;
}
/** Persona clashes: the groups a persona holds together give it both sides of a process or a toxic pair. */
export function clashes(policy, personas) {
  const out = [];
  for (const [who, gs] of Object.entries(personas)) {
    const has = (proc, side) => (policy[proc]?.[side] || []).some((g) => gs.includes(g));
    for (const proc of Object.keys(policy)) if (has(proc, 'initiate') && has(proc, 'approve')) out.push({ who, why: `approves own ${proc}` });
    for (const t of TOXIC) if (has(...t.a) && has(...t.b)) out.push({ who, why: t.why });
  }
  return out;
}
/** A process's checks with statuses, HC-C-003 and HC-C-004 worked out from the policy. */
export function processChecks(proc, policy) {
  const cs = conflicts(policy);
  return proc.checks.map(([id, link, st]) => {
    let status = st;
    if (policy[proc.name] && id === 'HC-C-003') status = cs.some((c) => c.proc === proc.name || c.also === proc.name) ? 'red' : 'green';
    if (policy[proc.name] && id === 'HC-C-004') status = policy[proc.name].approve.length ? 'green' : 'red';
    return { id, link, status, ...CHECKS[id] };
  });
}
/** Score one process's checks: {score, raw, band, coverage, cap, cappedBy, lost: [{id, points}]}. */
export function scoreChecks(checks) {
  let total = 0, tested = 0, earned = 0;
  for (const c of checks) {
    const w = SW[c.sev] * (c.link === 'data' ? 0.5 : 1);
    total += w;
    if (c.status in CREDIT) { tested += w; earned += w * CREDIT[c.status]; }
  }
  const coverage = total ? tested / total : 0;
  const lost = checks.filter((c) => c.status in CREDIT && CREDIT[c.status] < 1)
    .map((c) => ({ id: c.id, points: 550 * SW[c.sev] * (c.link === 'data' ? 0.5 : 1) * (1 - CREDIT[c.status]) / tested }))
    .sort((a, b) => b.points - a.points);
  if (coverage < 0.6) return { score: null, raw: null, band: 'Not scored', coverage, cap: null, cappedBy: [], lost, missing: checks.filter((c) => !(c.status in CREDIT)).map((c) => c.id) };
  const raw = Math.round(300 + 550 * earned / tested);
  const top = checks.filter((c) => c.link === 'direct' && c.sev === 5);
  const reds = top.filter((c) => c.status === 'red').map((c) => c.id), untested = top.filter((c) => !(c.status in CREDIT)).map((c) => c.id);
  let cap = 850;
  if (reds.length >= 3) cap = 579; else if (reds.length || untested.length) cap = 669;
  const score = Math.min(raw, cap), holds = raw > cap;  // a cap is reported only when it lowers the score
  return { score, raw, band: bandOf(score).label, coverage, cap: holds ? cap : null, cappedBy: holds ? (reds.length ? reds : untested) : [], lost, missing: [] };
}
export const scoreProcess = (proc, policy = POLICY) => scoreChecks(processChecks(proc, policy));

const BAND_STATUS = { Poor: 'critical', Fair: 'serious', Good: 'warning', 'Very good': 'good', Exceptional: 'good', 'Not scored': 'neutral' };
const ST_STATUS = { green: 'good', amber: 'warning', red: 'critical', skipped: 'neutral', error: 'neutral' };
const ST_LABEL = { green: 'Green', amber: 'Amber', red: 'Red', skipped: 'Not tested', error: 'Not tested' };
export const bandBadge = (band) => badge(BAND_STATUS[band] || 'neutral', band);
export const statusBadge = (st) => badge(ST_STATUS[st] || 'neutral', ST_LABEL[st] || st);
const pts = (n) => (n >= 9.5 ? Math.round(n) : n.toFixed(1));
export const MOCK_NOTE = `<div class="ds-callout ds-callout--warning mock-note" role="note"><span><strong>Mock-up with invented sample data.</strong> No tenant is read and no number here is real. It shows how the page would look and behave; when built, results stay on the private, signed-in health page.</span></div>`;

// ---------- the page ----------
let chain = '', showAll = true, rows = [];
const fixes = new Set();  // "Try a fix" ticks in the open drawer: check ids turned green

function rollup() {
  return CHAINS.map((ch) => {
    const ps = rows.filter((r) => r.p.chain === ch);
    const by = {};
    for (const r of ps) by[r.s.band] = (by[r.s.band] || 0) + 1;
    const worst = ps.filter((r) => r.s.score !== null).sort((a, b) => a.s.score - b.s.score)[0];
    return { ch, n: ps.length, by, worst };
  });
}

function renderPage() {
  rows = PROCESSES.map((p) => ({ p, s: scoreProcess(p) }));
  const scored = rows.filter((r) => r.s.score !== null);
  const poor = scored.filter((r) => r.s.band === 'Poor').length, capped = scored.filter((r) => r.s.cap).length;
  const worst = [...scored].sort((a, b) => a.s.score - b.s.score)[0];
  $('#v-procscore').innerHTML = `
    <section class="ds-hero hub-hero ds-sec--check"><span class="ds-eyebrow">Check · Process scores · Mock-up</span>
      <h1 class="ds-title">Health by business process</h1>
      <p class="ds-lede">The same 300 to 850 score as the whole tenant, worked out for each business process from the checks that are about it. Worst first, with what is costing it points and what one fix would do.</p>
      <div class="ds-row"><a class="ds-btn ds-btn--primary" href="#whatif">Plan a change in the what-if planner</a><a class="ds-btn" href="#health">Browse the check catalogue</a></div></section>
    ${MOCK_NOTE}
    <section class="ps-sec" aria-labelledby="ps-h-glance">
      <div class="ds-section__head"><h2 id="ps-h-glance">At a glance</h2><p>Sample tenant, last run (invented).</p></div>
      <div class="ps-stats">
        ${statTile({ label: 'Processes scored', value: `${scored.length} of ${rows.length}`, note: 'the rest have under 60% of their checks tested' })}
        ${statTile({ label: 'In the Poor band', value: poor, note: 'below 580' })}
        ${statTile({ label: 'Held down by a cap', value: capped, note: 'a severity-5 red or untested check on the process itself' })}
        ${statTile({ label: 'Worst process', value: worst ? worst.p.name : '–', note: worst ? `${worst.s.score}, ${worst.s.band}` : '' })}
      </div>
      <div class="ps-roll" id="ps-roll"></div>
    </section>
    <section class="ps-sec" aria-labelledby="ps-h-all">
      <div class="ds-section__head"><h2 id="ps-h-all">Every process, worst first</h2><p>Pick a process to see its factors, reasons and a fix to try.</p></div>
      <div class="ps-controls">
        <div class="ds-segmented" role="group" aria-label="Value chain" id="ps-chain"><button type="button" data-ch="" aria-pressed="true">All</button>${CHAINS.map((c) => `<button type="button" data-ch="${esc(c)}" aria-pressed="false">${esc(c)}</button>`).join('')}</div>
        <label class="ps-toggle"><input type="checkbox" id="ps-all" checked> Show processes that are not scored</label>
      </div>
      <div class="ps-split">
        <div class="ds-table-wrap" id="ps-table"></div>
        <div class="ds-card ps-drawer" id="ps-drawer" tabindex="-1"><p class="desc">Pick a process to open its score.</p></div>
      </div>
    </section>
    <section class="ps-sec" aria-labelledby="ps-h-how">
      <div class="ds-section__head"><h2 id="ps-h-how">How a process gets its score</h2></div>
      <div class="ps-how">
        <div class="ds-card"><h3>Direct checks</h3><p>The check looks at the process itself: its policy, approvals, delegations or events. Full weight, and a severity-5 red caps the process at 669 (three cap it at 579).</p></div>
        <div class="ds-card"><h3>Data it produces</h3><p>The check tests a table the process creates or updates. Half weight and never caps, so one bad master-data table does not drag every process into Poor.</p></div>
        <div class="ds-card"><h3>Tenant-wide checks</h3><p>Sign-in rules, MFA, release adoption. Not scored per process; they stay in the tenant score only.</p></div>
      </div>
    </section>`;
  $('#ps-chain').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-ch]'); if (!b) return;
    chain = b.dataset.ch;
    $('#ps-chain').querySelectorAll('button').forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
    renderTable();
  });
  $('#ps-all').addEventListener('change', (e) => { showAll = e.target.checked; renderTable(); });
  const pick = (tr) => { location.hash = 'procscore/' + encodeURIComponent(tr.dataset.p); };
  $('#ps-table').addEventListener('click', (e) => { const tr = e.target.closest('tr[data-p]'); if (tr) pick(tr); });
  $('#ps-table').addEventListener('keydown', (e) => { const tr = e.target.closest('tr[data-p]'); if (tr && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); pick(tr); } });
  $('#ps-drawer').addEventListener('change', (e) => {
    const cb = e.target.closest('input[data-fix]'); if (!cb) return;
    if (cb.checked) fixes.add(cb.dataset.fix); else fixes.delete(cb.dataset.fix);
    renderSim();
  });
  renderRoll();
  renderTable();
}

function renderRoll() {
  const order = ['Poor', 'Fair', 'Good', 'Very good', 'Exceptional', 'Not scored'];
  $('#ps-roll').innerHTML = rollup().map((r) => `<div class="ds-card ps-chain"><h3>${esc(r.ch)}</h3>
    <p class="ps-chain__counts">${order.filter((b) => r.by[b]).map((b) => `${bandBadge(b)}<b>${r.by[b]}</b>`).join(' ')}</p>
    <p class="desc">${r.worst ? `Worst: <a href="#procscore/${encodeURIComponent(r.worst.p.name)}">${esc(r.worst.p.name)}</a>, ${r.worst.s.score}` : 'Nothing scored yet'}</p></div>`).join('');
}

function renderTable() {
  const sel = decodeURIComponent((location.hash.split('/')[1] || ''));
  const list = rows.filter((r) => (!chain || r.p.chain === chain) && (showAll || r.s.score !== null))
    .sort((a, b) => (a.s.score ?? 9999) - (b.s.score ?? 9999) || a.p.name.localeCompare(b.p.name));
  $('#ps-table').innerHTML = `<table class="ds-table ps-rows"><caption class="ds-sr">Process scores, worst first (sample data)</caption>
    <thead><tr><th scope="col">Process</th><th scope="col" class="ds-num">Score</th><th scope="col">Band</th><th scope="col" class="ds-num ps-hide">Since last run</th></tr></thead>
    <tbody>${list.map(({ p, s }) => {
      const top = s.score === null ? `Not scored: ${s.missing.length} checks not tested` : s.lost[0] ? CHECKS[s.lost[0].id].title : 'Nothing losing points';
      const move = s.score !== null && p.last !== null ? s.score - p.last : null;
      return `<tr data-p="${esc(p.name)}" tabindex="0" class="${p.name === sel ? 'sel' : ''}" aria-label="${esc(p.name)}, ${s.score ?? 'not scored'}">
        <td><span class="ps-name">${esc(p.name)}</span><span class="ps-sub">${esc(p.chain)} · ${Math.round(s.coverage * 100)}% tested${s.cap ? ` · capped at ${s.cap}` : ''}</span><span class="ps-reason">${s.score !== null && s.lost[0] ? 'Top reason: ' : ''}${esc(top)}</span></td>
        <td class="ds-num"><b>${s.score ?? '–'}</b></td><td>${bandBadge(s.band)}</td>
        <td class="ds-num ps-hide">${move === null ? '<span class="desc">–</span>' : move === 0 ? 'No change' : `<span class="ds-delta ds-delta--${move > 0 ? 'good' : 'bad'}">${move > 0 ? '▲' : '▼'} ${Math.abs(move)}</span>`}</td></tr>`;
    }).join('')}</tbody></table>`;
}

let open = null;
function closeProcess() {
  open = null; fixes.clear();
  document.querySelectorAll('#ps-table tr[data-p]').forEach((tr) => { tr.classList.remove('sel'); tr.removeAttribute('aria-current'); });
  const d = $('#ps-drawer'); if (d) d.innerHTML = '<p class="desc">Pick a process to open its score.</p>';
}
function openProcess(name) {
  const p = PROCESSES.find((x) => x.name === name);
  if (!p) { $('#ps-drawer').innerHTML = `<p>No sample process called ${esc(name)}.</p>`; return; }
  if (open !== name) fixes.clear();
  open = name;
  document.querySelectorAll('#ps-table tr[data-p]').forEach((tr) => { const on = tr.dataset.p === name; tr.classList.toggle('sel', on); if (on) tr.setAttribute('aria-current', 'true'); else tr.removeAttribute('aria-current'); });
  const checks = processChecks(p, POLICY), s = scoreChecks(checks);
  const factor = (f) => {
    const cs = checks.filter((c) => c.factor === f.id);
    if (!cs.length) return `<li class="ps-factor"><span class="ps-factor__l">${esc(f.label)}<small>${esc(f.ask)}</small></span>${badge('neutral', 'No checks yet')}</li>`;
    const fs = scoreChecks(cs.map((c) => ({ ...c, link: 'direct' })));
    return `<li class="ps-factor"><span class="ps-factor__l">${esc(f.label)}<small>${esc(f.ask)}</small></span>${bandBadge(fs.band)}</li>`;
  };
  const [handoffs, manual, approvals, noApi] = p.cx;
  $('#ps-drawer').innerHTML = `<div class="ps-dhead"><div><span class="ds-eyebrow">${esc(p.chain)} · sample</span><h3 class="ps-dtitle">${esc(p.name)}</h3></div>
      ${POLICY[p.name] ? `<a class="ds-btn" href="#whatif/${encodeURIComponent(p.name)}">Plan a change</a>` : ''}</div>
    <div class="ps-gauge" id="ps-gauge"></div>
    <h4>Score factors</h4>
    <ul class="ps-factors">${FACTORS.map(factor).join('')}</ul>
    <h4>What is costing it points</h4>
    <ol class="ps-reasons">${s.lost.slice(0, 4).map((l) => `<li><a href="#health/${encodeURIComponent(l.id)}" class="mono">${esc(l.id)}</a> ${esc(CHECKS[l.id].title)} ${s.score === null ? '' : `<span class="desc">−${pts(l.points)} points</span>`}</li>`).join('') || '<li class="desc">Nothing: every tested check is green.</li>'}</ol>
    ${s.missing.length ? `<p class="ds-callout">Not scored: under 60% of this process's checks were tested. Missing: ${s.missing.map((m) => `<span class="mono">${esc(m)}</span>`).join(', ')}.</p>` : ''}
    <h4>Try a fix</h4>
    <p class="desc">Tick a check to see the score if it turned green. Nothing is changed anywhere.</p>
    <div class="ps-fixes">${checks.filter((c) => c.status !== 'green').map((c) => `<label class="ps-fix"><input type="checkbox" data-fix="${esc(c.id)}"${fixes.has(c.id) ? ' checked' : ''}> <span><span class="mono">${esc(c.id)}</span> ${esc(c.title)}</span>${statusBadge(c.status)}<span class="ps-link">${c.link === 'data' ? 'data, half weight' : 'direct'}</span></label>`).join('')}</div>
    <h4>Context from the process map</h4>
    <p class="desc">How the shipped design looks, not this tenant: ${handoffs} hand-offs, ${manual} manual steps, ${approvals} approval layers${noApi ? ', no write API' : ''}. Not part of the score.</p>`;
  renderSim();
}

function renderSim() {
  const p = PROCESSES.find((x) => x.name === open); if (!p) return;
  const base = scoreChecks(processChecks(p, POLICY));
  const after = scoreChecks(processChecks(p, POLICY).map((c) => (fixes.has(c.id) ? { ...c, status: 'green' } : c)));
  const d = after.score !== null && base.score !== null ? after.score - base.score : null;
  $('#ps-gauge').innerHTML = `${scoreGauge({ score: after.score ?? undefined, label: `${p.name} score (sample)` })}
    <p class="ps-gnote">${fixes.size ? (d === null ? `With ${fixes.size} fix${fixes.size > 1 ? 'es' : ''}: ${after.score ?? 'still not scored'}.` : `With ${fixes.size} fix${fixes.size > 1 ? 'es' : ''}: <b>${d >= 0 ? '+' : ''}${d}</b> points, from ${base.score} ${esc(base.band)} to ${after.score} ${esc(after.band)}.`) : `${Math.round(base.coverage * 100)}% of its checks tested.`}
    ${after.cap ? ` Capped at ${after.cap} by ${after.cappedBy.map((c) => `<span class="mono">${esc(c)}</span>`).join(', ')}${after.raw > after.cap ? ` (${after.raw} without the cap)` : ''}.` : ''}</p>`;
}

let first = true;
registerView({ id: 'procscore', label: 'Process scores', init: async () => renderPage(), route: async (arg) => {
  const wasFirst = first; first = false;
  if (!arg) { closeProcess(); return; }
  openProcess(arg);
  if (wasFirst || matchMedia('(max-width: 860px)').matches) $('#ps-drawer').scrollIntoView({ block: 'start' });
} });
