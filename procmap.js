import { workshopPage } from './explorer/view-process-workshops.js';
import { LANDSCAPES, landscapeForChain, chainExchanges } from './explorer/view-business-systems.js';
// Process map tab: L1 value chains > L2 process groups > L3 business processes > L4 BPMN-style swimlanes > L5 task cards.
// Self-registering: adds its own nav button, view and styles, so app.js and index.html only load it.
// Data: data/process_model.json (pipeline/process_model.py). Public, tenant-free: lanes are standard security group names.
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const LEVEL_TXT = {risk: 'Risk', info: 'Insight', good: 'Strength', caution: 'Check'};
const KIND = {
  initiation: {label: 'Start (user task)', icon: 'play'}, approval: {label: 'Approval (user task)', icon: 'check'},
  review: {label: 'Review (user task)', icon: 'eye'}, 'to-do': {label: 'Manual task outside the system', icon: 'hand'},
  action: {label: 'User task', icon: 'user'}, subprocess: {label: 'Sub-process', icon: 'plus'},
  completion: {label: 'Completion (service task)', icon: 'gear'}, system: {label: 'Service task (automated)', icon: 'gear'},
  integration: {label: 'Integration (automated)', icon: 'bolt'}, notification: {label: 'Notification (automated)', icon: 'mail'},
};
const ICON = { // 14px glyphs drawn as paths so they theme with currentColor
  play: 'M4 2.5v9l7.5-4.5z', check: 'M2.5 7.5l3 3 6-7', eye: 'M1 7s2.5-4.5 6-4.5S13 7 13 7s-2.5 4.5-6 4.5S1 7 1 7zm6 2a2 2 0 100-4 2 2 0 000 4z',
  hand: 'M4 7V3.5a1 1 0 012 0V7m0-1V2.5a1 1 0 012 0V7m0-.5V3.5a1 1 0 012 0V8c0 3-1.5 4.5-4 4.5S2.5 11 2 9.5L1.5 8a1 1 0 011.8-.8L4 8.5',
  user: 'M7 7a2.5 2.5 0 100-5 2.5 2.5 0 000 5zm-4.5 5.5c0-2.5 2-4 4.5-4s4.5 1.5 4.5 4', plus: 'M7 3v8M3 7h8',
  gear: 'M7 4.5a2.5 2.5 0 100 5 2.5 2.5 0 000-5zM7 1v2M7 11v2M1 7h2M11 7h2M2.8 2.8l1.4 1.4M9.8 9.8l1.4 1.4M2.8 11.2l1.4-1.4M9.8 4.2l1.4-1.4',
  bolt: 'M8 1L3 8h4l-1 5 5-7H7z', mail: 'M1.5 3.5h11v7h-11zM1.5 3.5L7 8l5.5-4.5',
};
const icon = (k, x, y, cls = '') => `<path class="pm-ic ${cls}" transform="translate(${x},${y})" d="${ICON[k] || ICON.user}"/>`;

let M = null, byBp = {}, byL1 = {}, byL2 = {}, deptOf = {}, flowIn = {}, flowOut = {}, dataIn = {}, dataOut = {};
const showData = {on: false};

/* ------------------------------------------------------------------ setup */
const CSS = `
/* Department colours come from the shared design system (design/, PR #45): one --series-N per function family, assigned in its colour-blind-safe order. Lanes in the same family share a colour; the band label tells them apart. Hex values are fallbacks for pages that don't load design/dist/tokens.css. */
#v-flows{--d-external:var(--series-5, #ee7fac);--d-self:var(--series-4, #f2a600);--d-line:var(--series-7, #6a4ce2);--d-sales:var(--series-8, #ec4647);--d-ta:var(--series-3, #00b894);--d-hr:var(--series-3, #00b894);--d-payroll:var(--series-3, #00b894);--d-projects:var(--series-2, #f47230);--d-billing:var(--series-6, #008a17);--d-procure:var(--series-1, #257de0);--d-treasury:var(--series-1, #257de0);--d-finance:var(--series-1, #257de0);--d-it:var(--series-muted, #c5ccd5);--d-other:var(--series-muted, #c5ccd5);--d-system:var(--series-muted, #c5ccd5)}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]) #v-flows{--d-external:var(--series-5, #e24d8b);--d-self:var(--series-4, #d28e05);--d-line:var(--series-7, #9887ef);--d-sales:var(--series-8, #eb6263);--d-ta:var(--series-3, #00a888);--d-hr:var(--series-3, #00a888);--d-payroll:var(--series-3, #00a888);--d-projects:var(--series-2, #e76624);--d-billing:var(--series-6, #0aac23);--d-procure:var(--series-1, #338ced);--d-treasury:var(--series-1, #338ced);--d-finance:var(--series-1, #338ced);--d-it:var(--series-muted, #3a4450);--d-other:var(--series-muted, #3a4450);--d-system:var(--series-muted, #3a4450)}}
:root[data-theme="dark"] #v-flows{--d-external:var(--series-5, #e24d8b);--d-self:var(--series-4, #d28e05);--d-line:var(--series-7, #9887ef);--d-sales:var(--series-8, #eb6263);--d-ta:var(--series-3, #00a888);--d-hr:var(--series-3, #00a888);--d-payroll:var(--series-3, #00a888);--d-projects:var(--series-2, #e76624);--d-billing:var(--series-6, #0aac23);--d-procure:var(--series-1, #338ced);--d-treasury:var(--series-1, #338ced);--d-finance:var(--series-1, #338ced);--d-it:var(--series-muted, #3a4450);--d-other:var(--series-muted, #3a4450);--d-system:var(--series-muted, #3a4450)}
#v-flows .pm-top{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
#v-flows .pm-crumbs{display:flex;gap:6px;align-items:center;flex-wrap:wrap;font-size:13px}
#v-flows .pm-crumbs a{color:var(--accent);cursor:pointer;text-decoration:none}#v-flows .pm-crumbs span.sep{color:var(--muted)}
#v-flows .pm-lv{display:inline-block;font:600 10.5px var(--sans);letter-spacing:.04em;border-radius:4px;padding:1px 5px;margin-right:4px;background:var(--accent-soft);color:var(--accent)}
#v-flows .pm-search{margin-left:auto;min-width:220px;flex:0 1 300px;border:1px solid var(--line);border-radius:7px;padding:7px 10px;background:var(--panel);color:var(--ink);font:13px var(--sans)}
#v-flows .pm-tools{display:flex;gap:6px;flex-wrap:wrap}
#v-flows .pm-btn{border:1px solid var(--line);background:var(--panel);color:var(--ink);border-radius:7px;padding:6px 11px;font:500 12.5px var(--sans);cursor:pointer}
#v-flows .pm-btn.on{border-color:var(--accent);color:var(--accent);background:var(--accent-soft)}
#v-flows .pm-grid{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:16px;align-items:start}
@media (max-width:1000px){#v-flows .pm-grid{grid-template-columns:1fr}}
#v-flows .pm-card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
#v-flows .pm-canvas{background:var(--panel);border:1px solid var(--line);border-radius:12px;overflow:auto;position:relative}
#v-flows .pm-canvas svg{display:block}
#v-flows h2.pm-h{font-size:20px;margin:0 0 4px;letter-spacing:-.01em}#v-flows .pm-sub{color:var(--muted);font-size:13px;margin:0 0 12px;max-width:80ch}
#v-flows h4{margin:14px 0 6px;font-size:11.5px;color:var(--muted);font-weight:600;text-transform:uppercase;letter-spacing:.04em}
#v-flows .pm-ins{border-left:3px solid var(--accent);background:var(--bg);border-radius:0 8px 8px 0;padding:8px 10px;margin:8px 0;font-size:13px}
#v-flows .pm-ins b{display:block;margin-bottom:2px}#v-flows .pm-ins small{display:block;color:var(--muted);line-height:1.45}
#v-flows .pm-ins .tag{font:600 10px var(--sans);text-transform:uppercase;letter-spacing:.05em;margin-right:6px}
#v-flows .pm-ins.risk{border-color:var(--bad)}#v-flows .pm-ins.risk .tag{color:var(--bad)}
#v-flows .pm-ins.good{border-color:var(--ok)}#v-flows .pm-ins.good .tag{color:var(--ok)}
#v-flows .pm-ins.caution{border-color:var(--warn)}#v-flows .pm-ins.caution .tag{color:var(--warn)}
#v-flows .pm-ins.info .tag{color:var(--accent)}
#v-flows .pm-tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(110px,1fr));gap:8px;margin:10px 0 14px}
#v-flows .pm-tile{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:8px 10px}
#v-flows .pm-tile b{display:block;font-size:20px;line-height:1.2;font-variant-numeric:tabular-nums}#v-flows .pm-tile span{font-size:11.5px;color:var(--muted)}
#v-flows .pm-tile.bad b{color:var(--bad)}#v-flows .pm-tile.good b{color:var(--ok)}
#v-flows .pm-legend{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:12px;color:var(--muted);margin:10px 0 2px}
#v-flows .pm-legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}
#v-flows .pm-std{display:grid;grid-template-columns:auto 1fr;gap:4px 10px;font-size:12.5px}#v-flows .pm-std div:nth-child(odd){font-weight:600}
#v-flows .pm-chips{display:flex;flex-wrap:wrap;gap:6px}
#v-flows .pm-chip{border:1px solid var(--line);border-radius:999px;padding:3px 10px;font-size:12px;cursor:pointer;background:var(--panel);color:var(--ink)}
#v-flows .pm-chip:hover{border-color:var(--accent);color:var(--accent)}
#v-flows .pm-chip small{color:var(--muted);margin-left:4px}
#v-flows .pm-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px}
#v-flows .pm-bp{border:1px solid var(--line);border-radius:10px;padding:10px 12px;background:var(--panel);cursor:pointer;transition:border-color .15s}
#v-flows .pm-bp:hover{border-color:var(--accent)}#v-flows .pm-bp b{display:block;font-size:13.5px}
#v-flows .pm-bp .meta{font-size:11.5px;color:var(--muted);margin-top:4px}
#v-flows .pm-dna{display:flex;gap:2px;margin-top:7px}#v-flows .pm-dna i{flex:1;height:7px;border-radius:2px;min-width:4px}
#v-flows .pm-dna i.auto{opacity:.35}#v-flows .pm-dna i.off{background-image:repeating-linear-gradient(45deg,transparent 0 2px,var(--panel) 2px 4px)}
#v-flows .pm-flag{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;vertical-align:0}
#v-flows .pm-step{font-size:13px}#v-flows .pm-step .kv{display:grid;grid-template-columns:96px 1fr;gap:5px 10px;margin:8px 0}#v-flows .pm-step .kv div:nth-child(odd){color:var(--muted)}
#v-flows .pm-field{font:11.5px var(--mono);color:var(--muted)}
#v-flows table.pm-heat{border-collapse:separate;border-spacing:3px;font-size:12px;width:100%}
#v-flows table.pm-heat th{font-weight:500;color:var(--muted);text-align:left;padding:2px 4px;white-space:nowrap}
#v-flows table.pm-heat td{text-align:center;border-radius:5px;padding:5px 2px;font-variant-numeric:tabular-nums;min-width:38px}
#v-flows svg text{fill:var(--ink);font-family:var(--sans)}
#v-flows svg .muted{fill:var(--muted)}
#v-flows .pm-ic{fill:none;stroke:currentColor;stroke-width:1.4;stroke-linecap:round;stroke-linejoin:round}
#v-flows .pm-ic.fill{fill:currentColor;stroke:none}
#v-flows svg .node{cursor:pointer}#v-flows svg .node:hover rect.box{stroke:var(--accent);stroke-width:2}
#v-flows svg .edge{fill:none;transition:opacity .15s}
#v-flows svg.focus .edge{opacity:.06}#v-flows svg.focus .edge.hi{opacity:.95}
#v-flows svg.focus .node{opacity:.35}#v-flows svg.focus .node.hi{opacity:1}
#v-flows svg .task.sel rect.box{stroke:var(--accent);stroke-width:2.5}
#v-flows .pm-note{font-size:12px;color:var(--muted);margin-top:8px}
@media (max-width:700px){#v-flows .pm-search{margin-left:0;flex:1 1 100%}}
`;
function setup() {
  const st = document.createElement('style'); st.textContent = CSS; document.head.appendChild(st);
  // MAP-036: the process map is folded under Processes (no tab of its own); Processes links to it.
  const sec = document.createElement('section'); sec.className = 'view'; sec.id = 'v-flows';
  sec.innerHTML = `<h1 class="ds-sr">Explore the business process map</h1><div class="pm-top"><div class="pm-crumbs" id="pm-crumbs"></div>
    <input class="pm-search" id="pm-q" list="pm-dl" placeholder="Jump to a business process…" aria-label="Find a business process"><datalist id="pm-dl"></datalist></div>
    <div id="pm-body"><p class="pm-sub">Loading process model…</p></div>`;
  $('main').appendChild(sec);
  $('#pm-q', sec).addEventListener('change', e => {
    const v = e.target.value.trim().toLowerCase();
    const bp = M && M.bps.find(b => b.name.toLowerCase() === v || b.id === v);
    if (bp) { location.hash = `flows/bp:${bp.id}`; e.target.value = ''; }
  });
  window.addEventListener('hashchange', route);
  route();
}

let loading = null;
function load() { return loading ||= fetchModel().catch(e => { loading = null; throw e; }); }
async function fetchModel() {
  const res = await fetch('data/process_model.json');
  if (!res.ok) throw new Error(`data/process_model.json: HTTP ${res.status}`);
  M = await res.json();
  M.bps.forEach(b => byBp[b.id] = b); M.l1.forEach(x => byL1[x.id] = x); M.l2.forEach(x => byL2[x.id] = x);
  M.departments.forEach(d => deptOf[d.id] = d.label);
  for (const e of M.edges) {
    const [o, i] = e.kind === 'data' ? [dataOut, dataIn] : [flowOut, flowIn];
    (o[e.s] ||= []).push(e); (i[e.t] ||= []).push(e);
  }
  $('#pm-dl').innerHTML = M.bps.map(b => `<option value="${esc(b.name)}">${esc(byL1[b.l1]?.name)} · ${esc(byL2[b.l2]?.name)}</option>`).join('');
}

let workshopLoad;
async function loadWorkshops() {
  const response = await fetch('architecture/process-workshops.json');
  if (!response.ok) throw new Error('Workshop material could not be loaded (HTTP ' + response.status + ')');
  return response.json();
}

async function route() {
  const h = decodeURIComponent(location.hash.slice(1));
  if (!h.startsWith('flows')) return;
  document.querySelectorAll('.view').forEach(e => e.classList.toggle('on', e.id === 'v-flows'));
  document.querySelectorAll('#nav button').forEach(b => b.classList.toggle('on', b.dataset.v === 'processes'));
  try { await load(); } catch (e) { $('#pm-body').innerHTML = `<p class="pm-sub">Couldn't load the process model (${esc(e.message)}). Reload the page to try again.</p>`; return; }
  if (decodeURIComponent(location.hash.slice(1)) !== h) return;
  const arg = h.split('/')[1] || '';
  const [kind, id, step] = arg.split(':');
  const body = $('#pm-body');
  if (kind === 'workshop') {
    let rooms;
    try {
      rooms = await (workshopLoad ||= loadWorkshops().catch(error => { workshopLoad = null; throw error; }));
    } catch (error) {
      if (decodeURIComponent(location.hash.slice(1)) === h) body.innerHTML = `<p>${esc(error.message)}. Reload to try again.</p>`;
      return;
    }
    if (decodeURIComponent(location.hash.slice(1)) !== h) return;
    const stepId = arg.split(':')[3];
    const parts = [['', 'Process workshops', byL1[id] ? 'workshop' : null]];
    if (byL1[id]) parts.push(['L1', byL1[id].name, byBp[step]?.l1 === id ? 'workshop:' + id : null]);
    if (byBp[step]?.l1 === id && byL1[id]) parts.push(['L3', byBp[step].name, null]);
    crumbs(parts);
    body.innerHTML = workshopPage(rooms, M, id, step, stepId);
    const target = stepId && document.getElementById('ws-step-' + stepId);
    (target || body).scrollIntoView({block: 'start'});
    return;
  }
  if (kind === 'systems') return renderSystems(body, id);
  if (kind === 'integrations') return renderIntegrations(body);
  if (kind === 'l1' && byL1[id]) return renderL1(body, byL1[id]);
  if (kind === 'l2' && byL2[id]) return renderL2(body, byL2[id]);
  if (kind === 'bp' && byBp[id]) return renderBP(body, byBp[id], step);
  renderHome(body);
}
const go = h => { location.hash = 'flows/' + h; };
function crumbs(parts) {
  $('#pm-crumbs').innerHTML = [`<a href="#flows" data-h="">All value chains</a>`, ...parts.map(([lv, name, h]) =>
    h != null ? `<a href="#flows/${esc(h)}" data-h="${esc(h)}"><span class="pm-lv">${lv}</span>${esc(name)}</a>` : `<span><span class="pm-lv">${lv}</span><b>${esc(name)}</b></span>`)]
    .join('<span class="sep">›</span>');
  $('#pm-crumbs').querySelectorAll('a').forEach(a => a.onclick = () => go(a.dataset.h));
}

/* ------------------------------------------------------------------ shared bits */
const SHORT = {external: 'External', self: 'Self-service', line: 'Managers', sales: 'Sales', ta: 'Recruiting', hr: 'HR', payroll: 'Payroll', projects: 'Projects', billing: 'Billing', procure: 'Procurement', treasury: 'Treasury', finance: 'Finance', it: 'IT', other: 'Other', system: 'System'};
const dcol = d => `var(--d-${d || 'other'})`;
const insights = list => list.map(i => `<div class="pm-ins ${i.level}"><b><span class="tag">${LEVEL_TXT[i.level] || i.level}</span>${esc(i.title)}</b><small>${esc(i.why)}</small></div>`).join('') || '<p class="pm-note">No issues flagged.</p>';
const dna = b => `<div class="pm-dna" title="One block per step, coloured by department. Faded = automated, striped = manual to-do">${b.steps.map(s =>
  `<i class="${s.auto ? 'auto' : ''} ${s.offline ? 'off' : ''}" style="background-color:${dcol(s.dept)}"></i>`).join('')}</div>`;
const pl = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
const friction = b => b.score >= 10 ? 'var(--bad)' : b.score >= 5 ? 'var(--warn)' : 'var(--ok)';
function bpCard(b) {
  const m = b.metrics;
  return `<div class="pm-bp" data-bp="${esc(b.id)}"><b><span class="pm-flag" style="background:${friction(b)}" title="Friction score ${b.score}"></span>${esc(b.name)}</b>
    <div class="meta">${m.steps} steps · ${pl(m.handoffs, 'hand-off')} · ${pl(m.approvals, 'approval')}${m.offline ? ` · <span style="color:var(--bad)">${m.offline} manual</span>` : ''}${m.write_apis ? '' : ' · no write API'}</div>${dna(b)}</div>`;
}
const wireCards = el => el.querySelectorAll('.pm-bp').forEach(c => c.onclick = () => go('bp:' + c.dataset.bp));
function deptLegend(depts) {
  return `<div class="pm-legend">${depts.map(d => `<span><i style="background:${dcol(d)}"></i>${esc(deptOf[d] || d)}</span>`).join('')}</div>`;
}
function tiles(list) {
  return `<div class="pm-tiles">${list.map(([v, l, c]) => `<div class="pm-tile ${c || ''}"><b>${v}</b><span>${esc(l)}</span></div>`).join('')}</div>`;
}
function wrapText(t, max, lines = 2) {
  const words = String(t).split(/\s+/); const out = []; let cur = '';
  for (const w of words) {
    if ((cur + ' ' + w).trim().length > max && cur) { out.push(cur); cur = w; if (out.length === lines) break; } else cur = (cur + ' ' + w).trim();
  }
  if (out.length < lines && cur) out.push(cur);
  if (out.length === lines && words.join(' ').length > out.join(' ').length) out[lines - 1] = out[lines - 1].replace(/.{0,2}$/, '…');
  return out;
}
const tspans = (lines, x, y, lh = 14) => lines.map((l, i) => `<tspan x="${x}" y="${y + i * lh}">${esc(l)}</tspan>`).join('');

/* ------------------------------------------------------------------ L0: architecture map */
const CHAIN_ORDER = ['p2perf', 'h2r', 'p2p', 'p2pr', 'q2c', 'a2r', 'r2r'];
function solutionExamples(selected) {
  const evidence = LANDSCAPES[selected].evidence;
  if (evidence) return `<h3>Software examples and sources</h3><div class="ds-grid ds-grid--2">${evidence.map(([name, summary, url]) =>
    `<article class="ds-card"><h4>${esc(name)}</h4><p>${esc(summary)}</p><a href="${esc(url)}">Read the ${esc(name)} documentation</a></article>`).join('')}</div>`;
  if (selected === 'payroll') return `<h3>Payroll solution examples</h3><p>Workday Payroll can calculate pay in a supported country. Another deployment keeps HR in Workday and uses an external provider such as ADP or CloudPay. Confirm the country, payroll engine and connector in your architecture. <a href="https://www.workday.com/en-gb/products/payroll/global-payroll.html">Workday global payroll</a> · <a href="https://forms.workday.com/content/dam/web/en-us/documents/datasheets/workday-global-payroll.pdf">Partner coverage</a></p>`;
  return `<div class="ds-card"><h3>Where CRM and PSA overlap</h3>
    <p><b>Before signature · CRM → PSA → CRM and CPQ.</b> Sales supplies scope and timing. Delivery returns a feasible team, start date and cost. A change to the promise goes back through estimating and pricing.</p>
    <p><b>During delivery · PSA → CRM → PSA.</b> The project manager flags a delay, scope change or expansion. The account owner updates the opportunity. An approved change returns to PSA as a revised project baseline.</p>
    <p><b>Finance hand-off.</b> PSA owns approved delivery actuals in this example. Billing applies the contract terms, and Finance owns the posted invoice and journal.</p></div>
    <h3>Commercial software examples</h3><p class="ds-meta">Published product capabilities. Select the system of record, integration method and direction for each field during design.</p>
    <div class="ds-grid ds-grid--2">
      <article class="ds-card"><h4>Salesforce and Certinia</h4><p>Build a services estimate from the Salesforce opportunity and use its detail in a Certinia PSA project. Certinia documents an integration with Salesforce CPQ for working on estimates alongside quotes.</p><a href="https://help.certinia.com/main/2025.1/Content/ServicesEstimator/Overview.htm">Certinia Services Estimator</a></article>
      <article class="ds-card"><h4>Workday Services CPQ and Workday PSA</h4><p>Services CPQ connects opportunity data from CRM with services quoting. Workday PSA covers project planning, resources, time, expenses and project billing.</p><a href="https://www.workday.com/en-gb/products/professional-services-automation/overview.html">Workday PSA capabilities</a></article>
      <article class="ds-card"><h4>Dynamics 365 Sales and Project Operations</h4><p>Project Operations extends the Sales opportunity. A project quote can become a project contract for delivery. Project actuals can feed Finance through the ERP integration.</p><a href="https://learn.microsoft.com/en-us/dynamics365/project-operations/sales/manage-project-based-opportunities">Microsoft opportunity flow</a><a href="https://learn.microsoft.com/en-us/dynamics365/project-operations/environment/resource-dual-write-estimates-actuals">Estimates and actuals</a></article>
      <article class="ds-card"><h4>Salesforce Agentforce Revenue Management</h4><p>A commercial quoting option with CPQ capabilities. Assign a separate owner for the delivery estimate and confirm how the approved quote reaches the project baseline.</p><a href="https://www.salesforce.com/sales/revenue-lifecycle-management/pricing">Salesforce CPQ capabilities</a></article>
    </div>`;
}

function architectureIndex(body) {
  crumbs([['', 'Business systems architecture', null]]);
  body.innerHTML = `<header class="ds-page-intro"><h2 class="pm-h">Business systems architecture</h2>
    <p>Choose a value chain to see which systems own the work, what they exchange and who confirms the outcome.</p></header>
    <p><a href="#flows/workshop">See the role workshops and proposed hand-offs</a></p>
    <div class="ds-grid ds-grid--2">${CHAIN_ORDER.map(id => {
      const key = landscapeForChain[id], model = LANDSCAPES[key];
      return `<article class="ds-card"><h3><a href="#flows/systems:${key}">${esc(byL1[id].name)}</a></h3>
        <p>${esc(model.label)}</p><p class="ds-meta">${esc(model.stages.join(' → '))}</p>
        ${id === 'h2r' ? '<a href="#flows/systems:payroll">Follow payroll through to payment</a>' : ''}</article>`;
    }).join('')}</div>
    <h3>How the chains connect</h3><div class="ds-table-wrap"><table class="ds-table">
    <thead><tr><th>From</th><th>What crosses the boundary</th><th>To</th></tr></thead><tbody>
    ${chainExchanges.map(([from, to, data]) => `<tr><td>${systemLink(from)}</td><td>${esc(data)}</td><td>${systemLink(to)}</td></tr>`).join('')}
    </tbody></table></div>
    <section><h3>Where industry changes the picture</h3><p>The seven chains follow this Workday catalogue. APQC offers a broader process taxonomy and industry-specific variants. Microsoft also distinguishes prospecting, customer service, manufacturing and distribution as end-to-end processes.</p>
    <p><a href="https://www.apqc.org/process-frameworks">APQC process frameworks</a> · <a href="https://learn.microsoft.com/en-us/dynamics365/guidance/business-processes/">Microsoft business process catalogue</a></p>
    <ul><li><b>Professional services.</b> Start with the <a href="#flows/systems:revenue">sales and delivery loop</a>. Test how an estimate becomes a staffing request and how a change to scope returns to the account team.</li>
    <li><b>Financial services.</b> The product ledger sits upstream of Finance. For a bank, trace lending and deposit events to the ledger. For an insurer, trace premiums and claim payments. <a href="https://www.temenos.com/press_release/temenos-launches-composable-retail-deposits-and-composable-retail-lending-to-enable-progressive-core-modernization/">Temenos lending and deposits</a> · <a href="https://docs.guidewire.com/cloud/is/202603/cloudapibf/cloudAPI/Framework/activities.html">Guidewire policy, billing and claims</a> · <a href="#industry">Industry finance models</a></li>
    <li><b>Service and product businesses.</b> Map customer cases into service delivery and disputed invoices. For physical goods, add production, warehouse fulfilment and inventory movements between order and billing. <a href="https://learn.microsoft.com/en-us/dynamics365/guidance/business-processes/case-to-resolution-overview">Case to resolution</a> · <a href="https://learn.microsoft.com/en-us/dynamics365/guidance/business-processes/inventory-to-deliver-overview">Inventory to deliver</a></li></ul></section>
    <section><h3>From a reference flow to an integration run</h3><p>For each exchange, record the sending and receiving applications, business key, event or schedule, and accountable owner. A payroll file might run at cut-off while a hire triggers provisioning. Match the receiving acknowledgement to the originating record and give rejected items an owner.</p>
      <p><a href="#flows/integrations">Explore mapped integration steps and the monitoring SOP</a> · <a href="https://learn.microsoft.com/en-us/azure/architecture/integration/integration-start-here">Microsoft integration architecture patterns</a></p></section>`;
}

function systemLink(key) {
  return `<a href="#flows/systems:${esc(key)}">${esc(LANDSCAPES[key].label)}</a>`;
}

function renderSystems(body, selected) {
  if (!Object.hasOwn(LANDSCAPES, selected)) return architectureIndex(body);
  const model = LANDSCAPES[selected];
  const chain = byL1[Object.keys(landscapeForChain).find(id => landscapeForChain[id] === selected) || 'h2r'];
  crumbs([['', 'Business systems architecture', 'systems'], ['', model.label, null]]);
  const columns = model.stages ? model.stages.map(s => [s]) : [model.sources, [model.core], model.destinations];
  const diagram = columns.map((group, i) => `<li><div>${group.map(system => `<strong>${esc(system)}</strong>`).join('')}</div>
    ${i < columns.length - 1 ? '<span aria-hidden="true">→</span>' : ''}</li>`).join('');
  body.innerHTML = `<header class="ds-page-intro"><h2 class="pm-h">Business systems architecture</h2>
    <p>Follow a business hand-off across applications, then open the related Workday process or operating procedure.</p></header>
    <nav class="ds-row" aria-label="System landscapes"><a class="ds-btn" href="#flows/systems">All system architectures</a>
      <a class="ds-btn" href="#flows/l1:${esc(chain.id)}">${esc(chain.name)} processes</a></nav>
    <section class="ds-section"><h3>${esc(model.label)}</h3><p>${esc(model.description)}</p>
      ${selected === 'people' || selected === 'payroll' ? '<p><a href="#opmodel/journey:onboarding">Follow a new starter from hire to day one</a></p>' : ''}
      ${selected === 'revenue' || selected === 'projects' ? '<p><a href="#opmodel/journey:delivery">Trace staffing, authority to start and work at risk</a></p>' : ''}
      <ol class="system-map" aria-label="Systems in the reference flow">${diagram}</ol>
      ${selected === 'revenue' ? `<div class="system-returns" role="group" aria-label="Return flows into CRM">
        <button class="ds-btn" type="button" data-return="PSA estimating">↶ PSA estimate to CRM and CPQ · revise the deal</button>
        <button class="ds-btn" type="button" data-return="PSA project">↶ PSA project to CRM · review account changes</button>
      </div>` : ''}
      <p class="ds-meta">Reference architecture · confirm application names, interface IDs, triggers and owners in your tenant.</p>
      ${solutionExamples(selected)}
      <h3>Interface hand-offs</h3><div class="ds-checklist">${model.exchanges.map(([from,to,data,trigger,owner,verify,bp,task]) =>
        `<details class="ds-check" data-source="${esc(from)}" data-destination="${esc(to)}"><summary><span class="ds-check__title">${esc(from)} → ${esc(to)}<span class="ds-check__why">${esc(data)}</span></span></summary>
          <div class="ds-card"><p><b>Trigger</b> · ${esc(trigger)}</p><p><b>Example owner</b> · ${esc(owner)}</p><p><b>Confirm receipt</b> · ${esc(verify)}</p>
            <div class="ds-row"><a href="#flows/bp:${esc(bp)}">Related process · ${esc(byBp[bp].name)}</a>
            ${task ? `<a href="#opmodel/task:${esc(task)}">Open related task SOP</a>` : ''}</div></div></details>`).join('')}</div>
      <h3>Connections to other systems</h3><ul>${chainExchanges.filter(([from,to]) => from === selected || to === selected).map(([from,to,data]) =>
        `<li>${from === selected ? 'Sends to' : 'Receives from'} ${systemLink(from === selected ? to : from)} · ${esc(data)}</li>`).join('')}</ul>
      <div class="ds-row"><a href="#opmodel/cycle:${esc(model.cycle)}">View the ${esc(model.cycleName.toLowerCase())} swimlane</a>
      <a href="#flows/integrations">Explore integration steps and run monitoring</a></div>
    </section>`;
  for (const link of body.querySelectorAll('[data-return]')) {
    link.addEventListener('click', () => {
      const exchange = [...body.querySelectorAll('details[data-source]')].find(d =>
        d.dataset.source === link.dataset.return && d.dataset.destination.startsWith('CRM'));
      if (exchange) {
        exchange.open = true;
        exchange.querySelector('summary').focus({ preventScroll: true });
        exchange.scrollIntoView({ block: 'center' });
      }
    });
  }
}

function renderIntegrations(body) {
  crumbs([['', 'Integration steps and runs', null]]);
  const groups = M.bps.map(bp => ({ bp, steps: bp.steps.filter(step => step.kind === 'integration') }))
    .filter(group => group.steps.length).sort((a, b) => a.bp.name.localeCompare(b.bp.name));
  const count = groups.reduce((total, group) => total + group.steps.length, 0);
  body.innerHTML = `<header class="ds-page-intro"><h2 class="pm-h">Integration steps and runs</h2>
    <p>Find where a process hands work to a system, then see who checks the outcome in Workday.</p></header>
    <div class="ds-grid ds-grid--2">
      <article class="ds-card"><h3>Review overnight runs</h3><p>The integration administrator reviews Integration Events and Business Process Errors each day and contacts the receiving system owner when a feed fails.</p>
        <a href="#opmodel/task:integration_watch">Open the daily monitoring SOP</a></article>
      <article class="ds-card"><h3>Investigate failures and warnings</h3><p>Use the Integration Events report in your tenant to see a particular execution. Tenant Health provides checks for event failures and warnings.</p>
        <a href="#health/HC-I-001">Inspect the failure check</a><a href="#health/HC-I-011">Inspect the warning check</a></article>
    </div>
    <p><a href="#flows/systems">Explore the business systems and interface hand-offs</a></p>
    <h3>Integration steps in the process map</h3><p class="pm-sub">${count} steps across ${groups.length} processes carry the integration label in this model. Select a step to open its swimlane. Actual schedules, run statuses and downstream acknowledgements need tenant evidence.</p>
    <div class="ds-table-wrap"><table class="ds-table"><thead><tr><th>Business process</th><th>System step</th></tr></thead><tbody>
      ${groups.map(({ bp, steps }) => `<tr><th scope="row"><a href="#flows/bp:${esc(bp.id)}">${esc(bp.name)}</a></th><td><ul>${steps.map(step => `<li><a href="#flows/bp:${esc(bp.id)}:${esc(step.id)}">${esc(step.name)}</a></li>`).join('')}</ul></td></tr>`).join('')}
    </tbody></table></div>`;
}

function renderHome(body) {
  crumbs([]);
  const chains = CHAIN_ORDER.map(i => byL1[i]).filter(Boolean);
  const CW = 188, GAP = 22, BW = 168, BH = 70, VG = 12, TOP = 92, PAD = 14;
  const pos = {};
  let maxRows = 0;
  chains.forEach((c, ci) => {
    c.l2.forEach((id, ri) => { pos[id] = {x: PAD + ci * (CW + GAP) + (CW - BW) / 2, y: TOP + ri * (BH + VG), ci}; });
    maxRows = Math.max(maxRows, c.l2.length);
  });
  const W = PAD * 2 + chains.length * (CW + GAP) - GAP, H = TOP + maxRows * (BH + VG) + 20;
  const maxN = Math.max(...M.l2_edges.map(e => e.n));
  const edges = M.l2_edges.filter(e => pos[e.s] && pos[e.t]).map(e => {
    const a = pos[e.s], b = pos[e.t]; const flow = (e.kinds.triggers || 0) + (e.kinds.subprocess || 0);
    let d;
    if (a.ci === b.ci) { const x = a.x + BW, y1 = a.y + BH / 2, y2 = b.y + BH / 2; d = `M${x},${y1} C${x + 40},${y1} ${x + 40},${y2} ${x},${y2}`; }
    else {
      const fwd = b.ci > a.ci; const x1 = fwd ? a.x + BW : a.x, x2 = fwd ? b.x : b.x + BW, y1 = a.y + BH / 2 + (fwd ? -6 : 6), y2 = b.y + BH / 2 + (fwd ? -6 : 6);
      const dx = Math.max(40, Math.abs(x2 - x1) / 2) * (fwd ? 1 : -1); d = `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`;
    }
    const w = 1 + 5 * e.n / maxN;
    const tip = `${byL2[e.s].name} → ${byL2[e.t].name}: ${e.n} hand-off${e.n > 1 ? 's' : ''}` + (flow ? ` (${flow} process trigger or sub-process)` : ' (shared data)') + (e.via.length ? `\nvia ${e.via.join(', ')}` : '');
    return `<path class="edge" data-s="${e.s}" data-t="${e.t}" d="${d}" stroke="${flow ? 'var(--accent)' : 'var(--muted)'}" stroke-width="${w.toFixed(1)}" stroke-dasharray="${flow ? '' : '4 4'}" opacity="${flow ? .55 : .18}" marker-end="url(#pm-arr)"><title>${esc(tip)}</title></path>`;
  }).join('');
  const heads = chains.map((c, ci) => {
    const x = PAD + ci * (CW + GAP), y = 14, w = CW + (ci < chains.length - 1 ? 10 : 0), h = 56, n = 14;
    const pts = ci === 0 ? `${x},${y} ${x + w - n},${y} ${x + w},${y + h / 2} ${x + w - n},${y + h} ${x},${y + h}` :
      `${x},${y} ${x + w - n},${y} ${x + w},${y + h / 2} ${x + w - n},${y + h} ${x},${y + h} ${x + n},${y + h / 2}`;
    const col = {HR: 'var(--domain-hr, var(--hr))', Finance: 'var(--domain-finance, var(--fin))', PSA: 'var(--domain-psa, var(--psa))'}[c.area];
    const pct = c.metrics.steps ? Math.round(100 * c.metrics.auto / c.metrics.steps) : 0;
    return `<g class="node chain" data-l1="${c.id}"><polygon points="${pts}" fill="${col}" opacity=".92"/>
      <text x="${x + (ci ? 22 : 12)}" y="${y + 24}" style="fill:#fff;font-weight:700;font-size:13.5px">${esc(c.name)}</text>
      <text x="${x + (ci ? 22 : 12)}" y="${y + 42}" style="fill:#fff;opacity:.85;font-size:11px">L1 · ${c.metrics.bps} processes · ${pct}% automated</text><title>${esc(c.why)}</title></g>`;
  }).join('');
  const boxes = chains.flatMap(c => c.l2.map(id => {
    const l2 = byL2[id], p = pos[id], m = l2.metrics, hum = m.human || 0, tot = m.steps || 1;
    const depts = Object.entries(m.depts).sort((a, b) => b[1] - a[1]);
    let dx = p.x + 10; const bar = depts.map(([d, n]) => { const w = (BW - 20) * n / Math.max(1, hum); const r = `<rect x="${dx.toFixed(1)}" y="${p.y + BH - 16}" width="${Math.max(1, w - 1).toFixed(1)}" height="7" rx="2" fill="${dcol(d)}"><title>${esc(deptOf[d] || d)}: ${n} human steps</title></rect>`; dx += w; return r; }).join('');
    const risk = m.offline + m.no_write_api > 0;
    return `<g class="node l2" data-l2="${id}"><rect class="box" x="${p.x}" y="${p.y}" width="${BW}" height="${BH}" rx="9" fill="var(--panel)" stroke="var(--line)"/>
      <text x="${p.x + 10}" y="${p.y + 19}" style="font-weight:600;font-size:12.5px">${tspans(wrapText(l2.name, 20, 1), p.x + 10, p.y + 19)}</text>
      <text class="muted" x="${p.x + 10}" y="${p.y + 36}" style="font-size:11px">${l2.bps.length} BPs · ${m.handoffs} hand-offs</text>
      <text x="${p.x + BW - 10}" y="${p.y + 19}" text-anchor="end" style="font-size:11px;font-weight:600;fill:var(--ok)">${Math.round(100 * m.auto / tot)}%<title>steps automated</title></text>
      ${m.offline ? `<text x="${p.x + BW - 10}" y="${p.y + 36}" text-anchor="end" style="font-size:11px;fill:var(--bad)">✋${m.offline}</text>` : ''}
      ${bar}<title>${esc(l2.name)}: ${l2.bps.length} business processes. Bar = who does the human steps, by department.${risk ? '' : ''}</title></g>`;
  })).join('');
  const svg = `<svg id="pm-arch" viewBox="0 0 ${W} ${H}" width="${W}" style="width:100%;height:auto;min-width:980px" role="img" aria-label="Business architecture map: value chains, process groups and the hand-offs between them">
    <defs><marker id="pm-arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="var(--muted)"/></marker></defs>
    ${edges}${heads}${boxes}</svg>`;
  // department x value chain heat map
  const depts = M.departments.map(d => d.id).filter(d => d !== 'system' && chains.some(c => c.metrics.depts[d]));
  const max = Math.max(...chains.flatMap(c => depts.map(d => c.metrics.depts[d] || 0)));
  const heat = `<table class="pm-heat"><tr><th></th>${chains.map(c => `<th title="${esc(c.name)}">${esc(c.name.replace(' to ', '→'))}</th>`).join('')}</tr>${depts.map(d =>
    `<tr><th><i class="pm-flag" style="background:${dcol(d)}"></i>${esc(deptOf[d])}</th>${chains.map(c => { const n = c.metrics.depts[d] || 0;
      return `<td style="background:color-mix(in srgb, ${dcol(d)} ${n ? Math.round(12 + 70 * n / max) : 0}%, transparent);color:${n / max > .55 ? '#fff' : 'var(--ink)'}" title="${esc(deptOf[d])} does ${n} human steps in ${esc(c.name)}">${n || ''}</td>`; }).join('')}</tr>`).join('')}</table>`;
  const T = M.bps.reduce((a, b) => (a.steps += b.metrics.steps, a.auto += b.metrics.auto, a.hand += b.metrics.handoffs, a.off += b.metrics.offline, a.now += b.metrics.write_apis ? 0 : 1, a), {steps: 0, auto: 0, hand: 0, off: 0, now: 0});
  body.innerHTML = `<div>
      <h2 class="pm-h">Business architecture map</h2><p><a class="ds-btn" href="#flows/workshop">Explore the role workshops</a></p>
      <p class="pm-sub">Seven value chains (L1) and their process groups (L2), with every hand-off between them. Solid blue lines are process triggers and sub-processes; dashed grey lines are shared data objects. Hover a group to trace its hand-offs, click to drill down to L3, L4 swimlanes and L5 tasks.</p>
      <div class="pm-card pm-calendar-entry"><h3>Where calendar tasks fit</h3>
        <p class="pm-sub">A calendar SOP describes work owned by a role. Open a linked business process for its Workday swimlane and step instructions.</p>
        <div class="ds-row"><a href="#flows/bp:payroll_input">See the Payroll Input process</a><a href="#opmodel/sops">Browse calendar SOPs</a><a href="#flows/systems">Business systems architecture</a><a href="#flows/integrations">Explore integration steps and runs</a></div></div>
      ${tiles([[M.bps.length, 'business processes (L3)'], [T.steps, 'steps (L4)'], [Math.round(100 * T.auto / T.steps) + '%', 'steps automated', 'good'], [T.hand, 'hand-offs between people', 'bad'], [T.off, 'manual to-do steps', 'bad'], [T.now, 'processes with no write API']])}
      <div class="pm-canvas">${svg}</div>
      <div class="pm-legend"><span><i style="background:var(--accent)"></i>Process trigger or sub-process</span><span><i style="background:var(--muted)"></i>Shared data object</span><span>✋ manual to-do steps</span><span>% = steps automated</span><span>Bar under each group: who does the human work</span></div>
    </div><div class="pm-grid" style="margin-top:18px"><div>
      <h4 style="margin-top:4px">Who pulls each value chain together</h4>
      <p class="pm-sub" style="margin-bottom:6px">Human steps by department. Not everything is automated: these are the people and teams that stitch the processes together.</p>
      <div class="pm-card" style="overflow-x:auto">${heat}</div>
    </div><aside>
      <div class="pm-card"><h4 style="margin-top:0">Insights</h4>${insights(M.arch_insights)}</div>
      <div class="pm-card" style="margin-top:12px"><h4 style="margin-top:0">The L1 to L5 standard</h4><div class="pm-std">${M.standard.levels.map(l => `<div>${l.level} ${esc(l.name)}</div><div>${esc(l.what)}</div>`).join('')}</div>
      <p class="pm-note">Notation: ${esc(M.standard.notation)}. L4 diagrams download as BPMN 2.0 XML, which opens in Visio, Camunda Modeler and bpmn.io.</p>
      <p class="pm-note">Public view: Workday-standard process names and typical security groups as personas. Tenant-specific lanes stay in the local or private views.</p>
      <p class="pm-note">Shared master data (${esc(M.master_data.join(', '))}) is read by almost every process, so it is left out of the hand-off lines.</p></div>
    </aside></div>`;
  const svgEl = $('#pm-arch');
  svgEl.querySelectorAll('.node.l2').forEach(g => {
    const id = g.dataset.l2;
    g.onmouseenter = () => { svgEl.classList.add('focus'); const nb = new Set([id]);
      svgEl.querySelectorAll('.edge').forEach(e => { const hi = e.dataset.s === id || e.dataset.t === id; e.classList.toggle('hi', hi); if (hi) { nb.add(e.dataset.s); nb.add(e.dataset.t); } });
      svgEl.querySelectorAll('.node.l2').forEach(n => n.classList.toggle('hi', nb.has(n.dataset.l2))); };
    g.onmouseleave = () => svgEl.classList.remove('focus');
    g.onclick = () => go('l2:' + id);
  });
  svgEl.querySelectorAll('.node.chain').forEach(g => g.onclick = () => go('l1:' + g.dataset.l1));
}

/* ------------------------------------------------------------------ L1: value chain */
function renderL1(body, c) {
  crumbs([['L1', c.name]]);
  const groups = c.l2.map(id => byL2[id]);
  const n = groups.length, W = Math.max(760, n * 150), cw = W / n, h = 58;
  const chev = groups.map((g, i) => {
    const x = i * cw, w = cw + (i < n - 1 ? 10 : 0), k = 14;
    const pts = i === 0 ? `${x},0 ${x + w - k},0 ${x + w},${h / 2} ${x + w - k},${h} ${x},${h}` : `${x},0 ${x + w - k},0 ${x + w},${h / 2} ${x + w - k},${h} ${x},${h} ${x + k},${h / 2}`;
    return `<g class="node" data-l2="${g.id}"><polygon points="${pts}" fill="var(--accent-soft)" stroke="var(--accent)" stroke-width="1"/>
      <text x="${x + (i ? 24 : 12)}" y="24" style="font-weight:600;font-size:12.5px;fill:var(--accent)">${tspans(wrapText(g.name, Math.floor(cw / 7.5), 1), x + (i ? 24 : 12), 24)}</text>
      <text class="muted" x="${x + (i ? 24 : 12)}" y="42" style="font-size:11px">L2 · ${g.bps.length} processes</text></g>`;
  }).join('');
  const m = c.metrics;
  body.innerHTML = `<div class="pm-grid"><div>
    <h2 class="pm-h">${esc(c.name)}</h2><p class="pm-sub"><b>Why it matters.</b> ${esc(c.why)} <span class="pm-note">(${esc(c.pcf)})</span></p><p><a href="#flows/systems:${esc(landscapeForChain[c.id])}">See systems and hand-offs for ${esc(c.name)}</a> · <a href="#flows/workshop:${esc(c.id)}">Open the role workshop</a></p>
    ${tiles([[m.bps, 'business processes'], [m.steps, 'steps'], [Math.round(100 * m.auto / Math.max(1, m.steps)) + '%', 'automated', 'good'], [m.handoffs, 'hand-offs', 'bad'], [m.approvals, 'approvals'], [m.offline, 'manual to-dos', m.offline ? 'bad' : '']])}
    <div class="pm-canvas" style="padding:10px"><svg id="pm-chev" viewBox="-2 -2 ${W + 14} ${h + 4}" width="100%" style="min-width:640px" role="img" aria-label="${esc(c.name)} process groups in sequence">${chev}</svg></div>
    ${groups.map(g => `<h4 style="margin-top:18px"><span class="pm-lv">L2</span>${esc(g.name)} <a class="pm-chip" style="margin-left:6px;text-transform:none;letter-spacing:0;font-weight:500" data-l2="${g.id}">Open flow ›</a></h4><div class="pm-list">${g.bps.map(id => bpCard(byBp[id])).join('')}</div>`).join('')}
    ${deptLegend(Object.keys(m.depts))}
  </div><aside><div class="pm-card"><h4 style="margin-top:0">Insights</h4>${insights(c.insights)}</div>
    <div class="pm-card" id="pm-opm" style="margin-top:12px" hidden></div>
    <div class="pm-card" style="margin-top:12px"><h4 style="margin-top:0">How to read the cards</h4><p class="pm-note" style="margin-top:0">The coloured strip is the process's steps in order, one block per step, coloured by the department that does it. Faded blocks are automated; striped blocks are manual to-dos done outside the system. The dot is a friction score from hand-offs, to-dos, approval layers and missing write APIs.</p></div></aside></div>`;
  wireCards(body);
  body.querySelectorAll('[data-l2]').forEach(g => g.onclick = () => go('l2:' + g.dataset.l2));
  opmLinks($('#pm-opm'), C => ({tasks: [], cycles: C.cycles.filter(x => x.value_chain === c.id)}));
}

/* ------------------------------------------------------------------ L2: process group flow */
function renderL2(body, g) {
  const c = byL1[g.l1];
  crumbs([['L1', c.name, 'l1:' + c.id], ['L2', g.name]]);
  const ids = new Set(g.bps);
  const inner = M.edges.filter(e => e.kind !== 'data' && ids.has(e.s) && ids.has(e.t));
  // layered layout: longest path from sources over flow edges (cycle-safe)
  const layer = {}; g.bps.forEach(id => layer[id] = 0);
  for (let it = 0; it < g.bps.length; it++) { let ch = false; for (const e of inner) if (layer[e.t] < layer[e.s] + 1 && layer[e.s] + 1 < g.bps.length) { layer[e.t] = layer[e.s] + 1; ch = true; } if (!ch) break; }
  const cols = {};
  if (inner.length) g.bps.forEach(id => (cols[layer[id]] ||= []).push(id));
  else { const per = Math.ceil(g.bps.length / Math.min(4, g.bps.length)); g.bps.forEach((id, i) => (cols[Math.floor(i / per)] ||= []).push(id)); }
  const BW = 190, BH = 62, CG = 60, RG = 14, nc = Object.keys(cols).length;
  const rows = Math.max(...Object.values(cols).map(x => x.length));
  const W = nc * (BW + CG) - CG + 20, H = rows * (BH + RG) + 10, pos = {};
  Object.entries(cols).forEach(([ci, list]) => list.forEach((id, ri) => pos[id] = {x: 10 + ci * (BW + CG), y: 5 + ri * (BH + RG)}));
  const edgeSvg = inner.map(e => { const a = pos[e.s], b = pos[e.t]; const x1 = a.x + BW, y1 = a.y + BH / 2, x2 = b.x, y2 = b.y + BH / 2;
    const d = x2 > x1 ? `M${x1},${y1} C${x1 + 30},${y1} ${x2 - 30},${y2} ${x2},${y2}` : `M${a.x + BW / 2},${a.y + BH} C${a.x + BW / 2},${a.y + BH + 30} ${b.x + BW / 2},${b.y - 30} ${b.x + BW / 2},${b.y}`;
    return `<path class="edge" d="${d}" stroke="var(--accent)" stroke-width="1.6" marker-end="url(#pm-arr2)" opacity=".75"><title>${esc(byBp[e.s].name)} ${e.kind === 'subprocess' ? 'runs sub-process' : 'triggers'} ${esc(byBp[e.t].name)}</title></path>`; }).join('');
  const nodes = g.bps.map(id => { const b = byBp[id], p = pos[id], n = b.steps.length, sw = (BW - 20) / Math.max(1, n);
    return `<g class="node" data-bp="${id}"><rect class="box" x="${p.x}" y="${p.y}" width="${BW}" height="${BH}" rx="9" fill="var(--panel)" stroke="var(--line)"/>
      <circle cx="${p.x + 12}" cy="${p.y + 15}" r="4" fill="${friction(b)}"/>
      <text x="${p.x + 22}" y="${p.y + 19}" style="font-weight:600;font-size:12px">${tspans(wrapText(b.name, 26, 1), p.x + 22, p.y + 19)}</text>
      <text class="muted" x="${p.x + 10}" y="${p.y + 36}" style="font-size:10.5px">${b.metrics.steps} steps · ${b.metrics.handoffs} hand-offs${b.metrics.offline ? ' · ✋' + b.metrics.offline : ''}</text>
      ${b.steps.map((s, i) => `<rect x="${(p.x + 10 + i * sw).toFixed(1)}" y="${p.y + 45}" width="${Math.max(2, sw - 2).toFixed(1)}" height="7" rx="2" fill="${dcol(s.dept)}" opacity="${s.auto ? .35 : 1}"/>`).join('')}
      <title>${esc(b.name)}: ${esc(b.purpose)}</title></g>`; }).join('');
  const ext = (dir) => { const agg = {};
    for (const e of M.edges) { const mine = dir === 'in' ? ids.has(e.t) && !ids.has(e.s) : ids.has(e.s) && !ids.has(e.t); if (!mine) continue;
      const other = byBp[dir === 'in' ? e.s : e.t].l2; (agg[other] ||= {n: 0, via: new Set()}).n++; e.via.forEach(v => agg[other].via.add(v)); }
    return Object.entries(agg).sort((a, b) => b[1].n - a[1].n).map(([id, v]) => `<a class="pm-chip" data-l2="${id}" title="via ${esc([...v.via].slice(0, 5).join(', '))}">${esc(byL2[id].name)}<small>${esc(byL1[byL2[id].l1].name)} · ${v.n}</small></a>`).join('') || '<span class="pm-note">None</span>'; };
  const m = g.metrics;
  body.innerHTML = `<div class="pm-grid"><div>
    <h2 class="pm-h">${esc(g.name)}</h2><p class="pm-sub">Process group in <b>${esc(c.name)}</b> (${esc(g.subareas.join(', '))}). Arrows show which process starts or runs which; processes with no arrows are started on their own.</p>
    ${tiles([[m.bps, 'processes'], [m.steps, 'steps'], [Math.round(100 * m.auto / Math.max(1, m.steps)) + '%', 'automated', 'good'], [m.handoffs, 'hand-offs', 'bad'], [m.offline, 'manual to-dos', m.offline ? 'bad' : ''], [m.no_write_api, 'no write API']])}
    <div class="pm-canvas" style="padding:8px"><svg id="pm-l2" viewBox="0 0 ${W} ${H}" width="${W}" style="max-width:100%;height:auto;min-width:${Math.min(W, 640)}px" role="img" aria-label="${esc(g.name)} process flow">
      <defs><marker id="pm-arr2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0L10,5L0,10z" fill="var(--accent)"/></marker></defs>${edgeSvg}${nodes}</svg></div>
    ${deptLegend(Object.keys(m.depts))}
    <h4>Hand-offs in from</h4><div class="pm-chips">${ext('in')}</div>
    <h4>Hand-offs out to</h4><div class="pm-chips">${ext('out')}</div>
    <h4>Processes</h4><div class="pm-list">${g.bps.map(id => bpCard(byBp[id])).join('')}</div>
  </div><aside><div class="pm-card" id="pm-opm" hidden></div><div class="pm-card"><h4 style="margin-top:0">Insights</h4>${insights(g.insights)}</div></aside></div>`;
  opmLinks($('#pm-opm'), C => calendarForProcesses(C, g.bps));
  wireCards(body);
  body.querySelectorAll('#pm-l2 .node').forEach(n => n.onclick = () => go('bp:' + n.dataset.bp));
  body.querySelectorAll('[data-l2]').forEach(a => a.onclick = () => go('l2:' + a.dataset.l2));
}

/* ------------------------------------------------------------------ L3/L4: BPMN swimlane, L5: task card */
function laneLayout(b) {
  const order = M.departments.map(d => d.id);
  const lanes = []; const seen = new Set();
  b.steps.forEach(s => { if (!seen.has(s.lane)) { seen.add(s.lane); lanes.push({name: s.lane, dept: s.dept, first: lanes.length}); } });
  lanes.sort((a, c) => (order.indexOf(a.dept) - order.indexOf(c.dept)) || a.first - c.first);
  return lanes;
}
function swimlane(b, sel) {
  const lanes = laneLayout(b), li = Object.fromEntries(lanes.map((l, i) => [l.name, i]));
  const HEAD = 168, BAND = 22, LH = 92, CW = 164, TW = 136, TH = 56, X0 = HEAD + BAND + 64;
  const W = X0 + b.steps.length * CW + 80, H = lanes.length * LH;
  const cx = i => X0 + i * CW, cy = s => li[s.lane] * LH + LH / 2;
  // pools: consecutive lanes of the same department share a coloured band
  const bands = []; lanes.forEach((l, i) => { const last = bands[bands.length - 1]; if (last && last.dept === l.dept) last.n++; else bands.push({dept: l.dept, i, n: 1}); });
  let s = `<defs><marker id="pm-sq" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" fill="var(--ink)"/></marker>
    <marker id="pm-sq2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" fill="var(--muted)"/></marker></defs>`;
  s += lanes.map((l, i) => `<rect x="${BAND}" y="${i * LH}" width="${W - BAND}" height="${LH}" fill="${i % 2 ? 'var(--bg)' : 'var(--panel)'}" stroke="var(--line)"/>
    ${(t => `<text style="font-weight:600;font-size:12px">${tspans(t, BAND + 12, i * LH + LH / 2 + 4 - (t.length - 1) * 7)}</text>`)(wrapText(l.name, 21, 3))}
    <line x1="${BAND + HEAD}" y1="${i * LH}" x2="${BAND + HEAD}" y2="${(i + 1) * LH}" stroke="var(--line)"/>`).join('');
  s += bands.map(bd => { const y = bd.i * LH, h = bd.n * LH; return `<rect x="0" y="${y}" width="${BAND}" height="${h}" fill="${dcol(bd.dept)}"/>
    <text transform="translate(${BAND / 2 + 4},${y + h / 2}) rotate(-90)" text-anchor="middle" style="fill:${['self', 'external'].includes(bd.dept) ? 'var(--ink-on-warm, #0b0b0b)' : '#fff'};font-size:10.5px;font-weight:600">${esc(h >= (deptOf[bd.dept] || '').length * 6.5 ? deptOf[bd.dept] : SHORT[bd.dept] || bd.dept)}</text>`; }).join('');
  // start and end events
  const f = b.steps[0], l = b.steps[b.steps.length - 1];
  s += `<circle cx="${X0 - 42}" cy="${cy(f)}" r="13" fill="var(--panel)" stroke="var(--ok)" stroke-width="2"><title>Start event</title></circle>`;
  s += `<line x1="${X0 - 29}" y1="${cy(f)}" x2="${cx(0) - TW / 2 - 4}" y2="${cy(f)}" stroke="var(--ink)" stroke-width="1.3" marker-end="url(#pm-sq)"/>`;
  const ex = cx(b.steps.length - 1) + TW / 2 + 46;
  s += `<line x1="${cx(b.steps.length - 1) + TW / 2}" y1="${cy(l)}" x2="${ex - 17}" y2="${cy(l)}" stroke="var(--ink)" stroke-width="1.3" marker-end="url(#pm-sq)"/>`;
  s += `<circle cx="${ex}" cy="${cy(l)}" r="13" fill="var(--panel)" stroke="var(--bad)" stroke-width="4"><title>End event</title></circle>`;
  // sequence flows, hand-off badges, send-back loop
  let handNo = 0;
  b.steps.forEach((st, i) => {
    if (!i) return; const p = b.steps[i - 1];
    const x1 = cx(i - 1) + TW / 2, y1 = cy(p), x2 = cx(i) - TW / 2 - 4, y2 = cy(st), mx = (x1 + x2 + 4) / 2;
    s += `<path d="M${x1},${y1} H${mx} V${y2} H${x2}" fill="none" stroke="var(--ink)" stroke-width="1.3" marker-end="url(#pm-sq)"/>`;
    if (st.handoff) { handNo++;
      s += `<g><circle cx="${mx}" cy="${(y1 + y2) / 2}" r="9" fill="var(--bad)"/><text x="${mx}" y="${(y1 + y2) / 2 + 3.5}" text-anchor="middle" style="fill:#fff;font-size:10px;font-weight:700">${handNo}</text><title>Hand-off ${handNo}: to ${esc(st.lane)}. Work waits in an inbox here.</title></g>`; }
  });
  const ini = b.steps.findIndex(x => x.kind === 'initiation'), ap = b.steps.findIndex(x => x.kind === 'approval');
  if (ini >= 0 && ap > ini) { const a = b.steps[ap], q = b.steps[ini]; const y1 = cy(a) + TH / 2, y0 = cy(q) + TH / 2;
    const yb = Math.max(y1, y0) + 14;
    s += `<path d="M${cx(ap)},${y1} V${yb} H${cx(ini)} V${y0 + 4}" fill="none" stroke="var(--muted)" stroke-width="1.2" stroke-dasharray="4 3" marker-end="url(#pm-sq2)"/><text class="muted" x="${cx(ini) + 8}" y="${yb - 4}" style="font-size:10px">send back</text>`; }
  // tasks
  s += b.steps.map((st, i) => {
    const x = cx(i) - TW / 2, y = cy(st) - TH / 2, k = KIND[st.kind] || KIND.action;
    const fill = st.auto ? 'var(--bg)' : 'var(--panel)', dash = st.offline ? '5 3' : '';
    const col = st.auto ? 'var(--muted)' : dcol(st.dept);
    return `<g class="node task ${sel === st.id ? 'sel' : ''}" data-step="${st.id}" style="color:${col}">
      <rect class="box" x="${x}" y="${y}" width="${TW}" height="${TH}" rx="10" fill="${fill}" stroke="${col}" stroke-width="1.6" stroke-dasharray="${dash}"/>
      ${icon(k.icon, x + 8, y + 7)}
      <text x="${x + 26}" y="${y + 17}" class="muted" style="font-size:9.5px;text-transform:uppercase;letter-spacing:.04em">${esc(st.kind === 'to-do' ? 'manual' : st.kind)}</text>
      <text x="${x + 8}" y="${y + 33}" style="font-size:11px">${tspans(wrapText(st.name.replace(/^Initiation\s*/, 'Start '), 21), x + 8, y + 33, 12.5)}</text>
      ${st.kind === 'subprocess' ? `<rect x="${x + TW / 2 - 6}" y="${y + TH - 12}" width="12" height="10" fill="var(--panel)" stroke="${col}"/><path d="M${x + TW / 2 - 3},${y + TH - 7}h6M${x + TW / 2},${y + TH - 10}v6" stroke="${col}"/>` : ''}
      <title>${esc(st.name)} · ${esc(k.label)} · ${esc(st.lane)}. Click for the L5 task card.</title></g>`;
  }).join('');
  return {svg: `<svg id="pm-lane" viewBox="0 0 ${W} ${H + 8}" width="${W}" style="max-width:none" role="img" aria-label="Swimlane for ${esc(b.name)}">${s}</svg>`, lanes};
}
function stepCard(b, st) {
  const x = st.l5, k = KIND[st.kind] || KIND.action, sub = st.link && byBp[st.link];
  const tables = x.tables.map(t => `<div style="margin:4px 0"><a class="tl" href="#tables/${encodeURIComponent(t)}">${esc(t)}</a><div class="pm-field">${(M.fields[t] || []).map(f => esc(f.f) + (f.k ? ` (${f.k})` : '')).join(' · ')}</div></div>`).join('') || '<span class="pm-note">None recorded</span>';
  return `<div class="pm-step"><h4 style="margin-top:0"><span class="pm-lv">L5</span>Task card</h4>
    <b style="font-size:15px">${esc(st.name)}</b>
    <div class="kv"><div>Who</div><div><i class="pm-flag" style="background:${dcol(st.dept)}"></i>${esc(st.lane)}<br><span class="pm-note">${esc(deptOf[st.dept] || st.dept)}</span></div>
    <div>Type</div><div>${esc(k.label)}${st.auto ? ' · no person' : st.offline ? ' · done outside the system' : ''}</div>
    <div>Workday task</div><div>${esc(x.task)}</div>
    ${sub ? `<div>Sub-process</div><div><a class="pm-chip" data-bp="${sub.id}">${esc(sub.name)} ›</a><br><span class="pm-note">Has its own L4 swimlane (${sub.steps.length} steps)</span></div>` : ''}</div>
    <h4>Work instruction</h4><p style="margin:0">${esc(x.wi)}</p>
    <h4>Control</h4><p style="margin:0">${esc(x.control)}</p>
    <h4>Data touched</h4>${tables}
    <h4>APIs</h4>${x.apis.length ? x.apis.map(a => `<div class="pm-field">${esc(a)}</div>`).join('') : '<span class="pm-note">None. This step happens in the Workday UI or inbox.</span>'}
    <p class="pm-note">Generated from the process model, not from a tenant. Fields are the table's keys and first business fields.</p></div>`;
}
function renderBP(body, b, sel) {
  const c = byL1[b.l1], g = byL2[b.l2];
  crumbs([['L1', c.name, 'l1:' + c.id], ['L2', g.name, 'l2:' + g.id], ['L3', b.name, sel ? 'bp:' + b.id : null], ...(sel ? [['L5', (b.steps.find(s => s.id === sel) || {}).name || sel]] : [])]);
  const m = b.metrics, {svg, lanes} = swimlane(b, sel);
  const chips = (list, end) => (list || []).map(e => `<a class="pm-chip" data-bp="${e[end]}">${esc(byBp[e[end]].name)}<small>${e.kind === 'subprocess' ? 'sub-process' : e.kind}${e.via.length ? ' · ' + esc(e.via.slice(0, 2).join(', ')) : ''}</small></a>`).join('');
  const dIn = (dataIn[b.id] || []).length, dOut = (dataOut[b.id] || []).length;
  const st = sel && b.steps.find(s => s.id === sel);
  body.innerHTML = `<div class="pm-grid"><div>
    <h2 class="pm-h"><span class="pm-lv">L3</span>${esc(b.name)}</h2>
    <p class="pm-sub">${esc(b.purpose || 'Workday-delivered business process type.')}</p>
    ${tiles([[m.steps, 'steps'], [m.human, 'need a person'], [m.auto, 'automated', 'good'], [m.handoffs, 'hand-offs', m.handoffs >= 3 ? 'bad' : ''], [m.departments, 'departments'], [m.approvals, 'approvals'], [m.offline, 'manual to-dos', m.offline ? 'bad' : ''], [m.write_apis, 'write APIs', m.write_apis ? 'good' : 'bad']])}
    ${(flowIn[b.id] || []).length ? `<h4>Triggered by</h4><div class="pm-chips">${chips(flowIn[b.id], 's')}</div>` : ''}
  </div><aside class="pm-card"><h4 style="margin-top:0">Why it matters</h4>${insights(b.insights.filter(i => i.level === 'risk').slice(0, 2).concat(b.insights.filter(i => i.level !== 'risk')).slice(0, 2))}<p class="pm-note">All insights are below the diagram.</p></aside></div>
    <p><a href="#flows/workshop:${esc(c.id)}:${esc(b.id)}${st ? ':'+esc(st.id) : ''}">Review this ${st ? 'step' : 'process'} with the workshop team</a></p>
    <h4><span class="pm-lv">L4</span>Process flow (BPMN swimlane)</h4>
    <div class="pm-tools" style="margin-bottom:8px"><button class="pm-btn" id="pm-bpmn">Download BPMN 2.0</button><button class="pm-btn" id="pm-svg">Download SVG</button><span class="pm-note" style="margin:6px 0 0">Click a step for its L5 task card. Red numbers mark hand-offs between people.</span></div>
    <div class="pm-canvas">${svg}</div>
    <div class="pm-legend">${[...new Set(lanes.map(l => l.dept))].map(d => `<span><i style="background:${dcol(d)}"></i>${esc(deptOf[d] || d)}</span>`).join('')}<span><i style="border:1.5px dashed var(--muted)"></i>Manual to-do</span><span><i style="background:var(--bg);border:1px solid var(--muted)"></i>Automated</span></div>
    <div class="pm-grid" style="margin-top:14px"><div>
    ${(flowOut[b.id] || []).length ? `<h4>Leads to</h4><div class="pm-chips">${chips(flowOut[b.id], 't')}</div>` : ''}
    <h4>Shared data</h4><p class="pm-note" style="margin-top:0">Reads data written by ${dIn} other process${dIn === 1 ? '' : 'es'}; writes data read by ${dOut}. ${dOut ? 'Top readers: ' : ''}</p><div class="pm-chips">${chips((dataOut[b.id] || []).slice(0, 10), 't')}</div>
  </div><aside>
    <div class="pm-card" id="pm-side">${st ? stepCard(b, st) : `<h4 style="margin-top:0">Insights</h4>${insights(b.insights)}
      <h4>Personas (security groups)</h4><div class="pm-chips">${lanes.map(l => `<span class="pm-chip" style="cursor:default"><i class="pm-flag" style="background:${dcol(l.dept)}"></i>${esc(l.name)}</span>`).join('')}</div>
      <p class="pm-note">Source: ${esc(b.source)}${b.confidence ? ` (${esc(b.confidence)} confidence)` : ''}.</p>`}</div>
    ${st ? `<div class="pm-card" style="margin-top:12px"><h4 style="margin-top:0">Insights for this process</h4>${insights(b.insights)}</div>` : ''}
    <div class="pm-card" id="pm-opm" style="margin-top:12px" hidden></div>
  </aside></div>`;
  opmLinks($('#pm-opm'), C => calendarForProcesses(C, [b.id]));
  if (st) $('#pm-side').scrollIntoView({block: 'nearest', behavior: 'smooth'});
  body.querySelectorAll('#pm-lane .task').forEach(n => n.onclick = () => go(`bp:${b.id}${n.dataset.step === sel ? '' : ':' + n.dataset.step}`));
  body.querySelectorAll('.pm-chip[data-bp]').forEach(a => a.onclick = () => go('bp:' + a.dataset.bp));
  $('#pm-bpmn').onclick = () => download(`${b.id}.bpmn`, bpmnXml(b, lanes), 'application/xml');
  $('#pm-svg').onclick = () => download(`${b.id}.svg`, inlineSvg($('#pm-lane')), 'image/svg+xml');
}

/* ------------------------------------------------------------------ links to the operating model (OPM-006) */
// The role task calendar (opmodel/operating_model.json) names the recurring tasks that use each business process and
// the end-to-end cycles that run through each value chain. Loaded only when a page wants it.
let opm = null;
const loadOpm = () => opm ||= fetch('opmodel/operating_model.json').then(r => { if (!r.ok) throw new Error(r.status); return r.json(); })
  .then(m => m.calendar || null).catch(() => { opm = null; return null; }); // a failed fetch is tried again on the next page
function calendarForProcesses(calendar, bpIds) {
  const processes = new Set(bpIds);
  const tasks = calendar.tasks.filter(t => t.processes.some(p => processes.has(p.bp_id)));
  const related = new Set(tasks.map(t => t.id));
  return { tasks, cycles: calendar.cycles.filter(c => c.tasks.some(id => related.has(id))) };
}
async function opmLinks(el, pick) {
  const C = await loadOpm();
  if (!C || !el.isConnected) return;
  const {tasks, cycles} = pick(C);
  if (!tasks.length && !cycles.length) return;
  el.innerHTML = `<h4 style="margin-top:0">Calendar SOPs and cycles</h4>
    ${cycles.length ? `<p class="pm-note" style="margin-top:0">End-to-end cycles</p><div class="pm-chips">${cycles.map(c => `<a class="pm-chip" href="#opmodel/cycle:${esc(c.id)}">${esc(c.name)}<small>${c.tasks.length} tasks</small></a>`).join('')}</div>` : ''}
    ${tasks.length ? `<p class="pm-note">Task SOPs linked to this process or group</p><div class="pm-chips">${tasks.map(t => `<a class="pm-chip" href="#opmodel/task:${esc(t.id)}">${esc(t.title)}<small>${esc(t.role)}</small></a>`).join('')}</div>` : ''}`;
  el.hidden = false;
}

/* ------------------------------------------------------------------ exports */
function download(name, text, type) {
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([text], {type})); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
function inlineSvg(el) {
  // bake computed paint into attributes: the page stylesheet doesn't travel with the file
  const clone = el.cloneNode(true), src = el.querySelectorAll('*'), dst = clone.querySelectorAll('*');
  src.forEach((n, i) => { if (!(n instanceof SVGGraphicsElement) && n.tagName !== 'tspan') return; const c = getComputedStyle(n);
    for (const k of ['fill', 'stroke', 'stroke-width', 'font-size', 'font-weight', 'opacity']) dst[i].setAttribute(k, c.getPropertyValue(k)); dst[i].removeAttribute('class'); });
  clone.setAttribute('style', `font-family:Inter,system-ui,sans-serif;background:${getComputedStyle(document.body).backgroundColor}`);
  const cs = getComputedStyle(document.body);
  let txt = new XMLSerializer().serializeToString(clone);
  txt = txt.replace(/var\(--([a-z0-9-]+)\)/g, (_, v) => (cs.getPropertyValue('--' + v) || getComputedStyle($('#v-flows')).getPropertyValue('--' + v)).trim() || '#888');
  return txt.includes('xmlns="http://www.w3.org/2000/svg"') ? txt : txt.replace('<svg', '<svg xmlns="http://www.w3.org/2000/svg"');
}
function bpmnXml(b, lanes) {
  const X = s => esc(s);
  const tag = k => ({approval: 'userTask', review: 'userTask', initiation: 'userTask', action: 'userTask', 'to-do': 'manualTask', subprocess: 'callActivity', notification: 'sendTask', integration: 'serviceTask', system: 'serviceTask', completion: 'serviceTask'}[k] || 'task');
  const LH = 120, CW = 170, X0 = 200, li = Object.fromEntries(lanes.map((l, i) => [l.name, i]));
  const ids = ['start', ...b.steps.map(s => s.id), 'end'];
  const flows = ids.slice(1).map((t, i) => ({id: `f${i}`, s: ids[i], t}));
  const node = id => id === 'start' ? `<startEvent id="start" name="Start"/>` : id === 'end' ? `<endEvent id="end" name="End"/>` :
    (s => `<${tag(s.kind)} id="${s.id}" name="${X(s.name)}"><documentation>${X(s.l5.wi)}</documentation></${tag(s.kind)}>`)(b.steps.find(x => x.id === id));
  const laneOf = id => id === 'start' ? b.steps[0].lane : id === 'end' ? b.steps[b.steps.length - 1].lane : b.steps.find(x => x.id === id).lane;
  const pos = id => { const i = ids.indexOf(id); const isEv = id === 'start' || id === 'end'; const w = isEv ? 36 : 140, h = isEv ? 36 : 70;
    return {x: X0 + i * CW - w / 2, y: li[laneOf(id)] * LH + LH / 2 - h / 2, w, h}; };
  const W = X0 + ids.length * CW;
  return `<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL" xmlns:bpmndi="http://www.omg.org/spec/BPMN/20100524/DI" xmlns:dc="http://www.omg.org/spec/DD/20100524/DC" xmlns:di="http://www.omg.org/spec/DD/20100524/DI" id="defs_${X(b.id)}" targetNamespace="https://workday-data-map/process" exporter="Workday Data Map" exporterVersion="1">
  <collaboration id="collab"><participant id="pool" name="${X(b.name)}" processRef="proc"/></collaboration>
  <process id="proc" name="${X(b.name)}" isExecutable="false">
    <documentation>${X(b.purpose)} Source: ${X(b.source)}. Lanes are Workday security groups shown as personas.</documentation>
    <laneSet id="ls">${lanes.map((l, i) => `
      <lane id="lane${i}" name="${X(l.name)}">${ids.filter(id => laneOf(id) === l.name).map(id => `<flowNodeRef>${id}</flowNodeRef>`).join('')}</lane>`).join('')}
    </laneSet>
    ${ids.map(node).join('\n    ')}
    ${flows.map(f => `<sequenceFlow id="${f.id}" sourceRef="${f.s}" targetRef="${f.t}"/>`).join('\n    ')}
  </process>
  <bpmndi:BPMNDiagram id="dia"><bpmndi:BPMNPlane id="plane" bpmnElement="collab">
    <bpmndi:BPMNShape id="pool_di" bpmnElement="pool" isHorizontal="true"><dc:Bounds x="0" y="0" width="${W}" height="${lanes.length * LH}"/></bpmndi:BPMNShape>
    ${lanes.map((l, i) => `<bpmndi:BPMNShape id="lane${i}_di" bpmnElement="lane${i}" isHorizontal="true"><dc:Bounds x="30" y="${i * LH}" width="${W - 30}" height="${LH}"/></bpmndi:BPMNShape>`).join('\n    ')}
    ${ids.map(id => { const p = pos(id); return `<bpmndi:BPMNShape id="${id}_di" bpmnElement="${id}"><dc:Bounds x="${p.x}" y="${p.y}" width="${p.w}" height="${p.h}"/></bpmndi:BPMNShape>`; }).join('\n    ')}
    ${flows.map(f => { const a = pos(f.s), c = pos(f.t); const x1 = a.x + a.w, y1 = a.y + a.h / 2, x2 = c.x, y2 = c.y + c.h / 2, mx = (x1 + x2) / 2;
      return `<bpmndi:BPMNEdge id="${f.id}_di" bpmnElement="${f.id}"><di:waypoint x="${x1}" y="${y1}"/><di:waypoint x="${mx}" y="${y1}"/><di:waypoint x="${mx}" y="${y2}"/><di:waypoint x="${x2}" y="${y2}"/></bpmndi:BPMNEdge>`; }).join('\n    ')}
  </bpmndi:BPMNPlane></bpmndi:BPMNDiagram>
</definitions>
`;
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', setup); else setup();
