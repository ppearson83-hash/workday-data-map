// Guided examples compose the existing task SOPs, process map and system architectures.
import { esc } from './core.js';
import { LANDSCAPES } from './view-business-systems.js';

const journeys = {
  onboarding: {
    title: 'Get a new starter ready for day one',
    start: 'An offer is accepted.', outcome: 'HR has confirmed the hire, Payroll has accepted the starter and the manager has confirmed access.',
    exercise: 'HR has approved the hire, but Payroll cannot find the starter. Which stage would you inspect, who owns recovery and what confirms it worked?',
    phases: [['First', ['hire']], ['In parallel after approval', ['pay', 'access']], ['When both are ready', ['ready']]],
    stages: {
      hire: {
        title: 'Confirm the hire', owner: 'HR administrator', system: 'Workday HCM', from: 'Recruiting',
        action: 'HR matches the accepted offer to the right person and submits the hire for approval.',
        record: 'Person reference, position and agreed start date.',
        evidence: 'An approved hire event links the worker and position back to the accepted offer.',
        problem: 'The offer has no matching worker, or the candidate matches a former worker.',
        recovery: 'HR resolves the identity match and checks that exactly one approved hire exists before handing it on.',
        sop: 'onboarding', architecture: 'people', process: 'hire', processName: 'Hire', next: ['pay', 'access'],
      },
      pay: {
        title: 'Set up pay', owner: 'Payroll administrator', system: 'Payroll engine', from: 'Workday HCM',
        action: 'Payroll checks that the approved starter is included before the applicable pay cut-off.',
        record: 'Worker ID, effective date and pay group.',
        evidence: 'The receiving payroll register contains the worker once, in the correct pay group and period.',
        problem: 'HR has approved the hire, but the starter is missing from the payroll register.',
        recovery: 'Payroll traces the worker ID through the outbound run and the payroll response. HR corrects rejected source data if needed. Payroll checks the next accepted response against the register and flags any missed cut-off.',
        sop: 'payroll_inputs', architecture: 'payroll', process: 'hire:s4', processName: 'Assign pay group', monitoring: true, next: ['access', 'ready'],
      },
      access: {
        title: 'Prepare access', owner: 'Identity operations', system: 'Company identity directory', from: 'Workday HCM',
        action: 'IT provisions the account and the manager confirms which applications the starter needs.',
        record: 'Worker ID, start date, manager and role.',
        evidence: 'The directory account matches the worker ID and the manager confirms the required access.',
        problem: 'The hire is approved, but the starter cannot sign in.',
        recovery: 'Identity operations checks the provisioning response, resolves the identity or role mismatch and confirms access with the manager.',
        sop: 'onboarding', architecture: 'people', process: 'hire:s10', processName: 'Payroll and IT provisioning step', monitoring: true, next: ['pay', 'ready'],
      },
      ready: {
        title: 'Confirm readiness', owner: 'HR administrator', system: 'Onboarding dashboard', from: 'Payroll and identity operations',
        action: 'HR checks both team responses with the manager before closing onboarding.',
        record: 'Hire reference and confirmation from each receiving team.',
        evidence: 'The manager confirms access and Payroll confirms the starter is included for the first applicable payday.',
        problem: 'The onboarding tasks are finished but one team has yet to confirm receipt.',
        recovery: 'HR keeps the missing confirmation open with the receiving owner and rechecks it before marking the starter ready.',
        sop: 'onboarding', architecture: 'people', process: 'onboarding', processName: 'Onboarding', next: ['pay', 'access'],
      },
    },
  },
  delivery: {
    title: 'From opportunity to an authorised, staffed start',
    start: 'Start when Sales has credible demand and a proposed delivery date.',
    outcome: 'Release the first tranche of work when its commercial authority, project controls and named team all cover the same scope and dates.',
    exercise: 'Discovery starts Monday. The statement of work is still with the customer and your architect is on a soft hold. Trace who can commit spend, what the architect can do, and what happens on Friday if the contract still has not arrived.',
    phaseNotes: ['Plan roles before signature. A soft hold can still be displaced.', 'Choose one route for each tranche. Missing authority leads to a hold.', 'Set up cost capture and secure named bookings. Both must support the release.'],
    phases: [
      ['Forecast demand', ['demand']],
      ['Decide what can start', ['scope', 'risk', 'hold']],
      ['Mobilise in parallel', ['project', 'staff']],
    ],
    stages: {
      demand: {
        title: 'Estimate demand and reserve capacity', owner: 'Delivery lead', from: 'CRM and services estimate', system: 'PSA resource planning',
        action: 'Sales qualifies the opportunity. Delivery estimates effort by role, grade, week and location. The resource manager tests capacity, records tentative holds and agrees when to reconfirm or release them.',
        record: 'Opportunity, estimate version, fee model, probability, required skills, hours and proposed start.',
        evidence: 'The estimate and dated role requests agree. The forecast distinguishes unfilled demand, tentative holds and confirmed bookings.',
        problem: 'Sales promises an architect whose availability depends on another opportunity.',
        recovery: 'Resource Management resolves the clash or proposes another person or date. Sales updates the promise before signature. Release stale holds if the deal slips or is lost.',
        sop: 'resource_plan', architecture: 'revenue', process: 'opportunity_event', processName: 'Opportunity', next: ['scope','risk','hold'],
      },
      scope: {
        title: 'Check contractual authority', owner: 'Commercial operations', from: 'CRM and contract management', system: 'Engagement record',
        action: 'Check the effective statement of work or order against the estimate and any master agreement. Verify contracting entity, scope, dates, rates or fixed fee, expenses, acceptance and payment terms. Check for a purchase order or notice to proceed where required. Route deviations to the delegated approver.',
        record: 'Effective order or statement of work, version, customer authority, applicable start conditions and delivery acceptance.',
        evidence: 'The contract owner identifies exactly which tranche can start, for which customer and from which date. Project Accounting confirms how that work should be set up.',
        problem: 'The master agreement is signed, but the order for this phase or a required purchase order is outstanding.',
        recovery: 'Commercial records the missing condition and owner. Hold delivery or request an explicitly limited early start where company policy and customer permissions allow it.',
        architecture: 'revenue', process: 'customer_contract_event', processName: 'Customer contract', next: ['project','staff','risk','hold'],
      },
      risk: {
        title: 'Assess work at risk', owner: 'Delegated risk approver', from: 'Account sponsor and delivery lead', system: 'Risk approval and PSA cost tracking',
        action: 'The sponsor documents why work must start early, the missing authority, permitted tasks, customer permissions, expected signature date and fallback funding. Finance checks labour at cost, expenses and subcontract commitments. Commercial checks customer permission for the activities and access requested. If a mandatory permission is missing, hold that work. The authorised decision-maker records approval or refusal under the local delegation policy before anyone starts.',
        record: 'Approval reference, sponsor, scope and exclusions, named cost owner, cost or hours ceiling, currency, start, expiry and next review.',
        evidence: 'Before release, a dated approval identifies who may work, on which tasks, for how long and at whose cost. A restricted project or task code captures time, expenses and commitments against the cap. The budget owner accepts the downside. Finance controls billing and separately assesses revenue treatment.',
        problem: 'An illustrative £10,000 discovery authority has £7,000 incurred and £2,000 still committed. Another £2,000 of work would exceed the remaining £1,000.',
        recovery: 'Hold the extra work before commitment. At expiry or exhaustion, stop further delivery and keep recording costs already incurred. Seek fresh approval for any extension. On signature, reconcile covered work line by line. If terms exclude it or the deal is lost, Finance assigns the residual cost and closes the exposure.',
        architecture: 'projects', next: ['project','staff','hold','scope'],
      },
      hold: {
        title: 'Hold or stop work', owner: 'Delivery lead', from: 'Commercial, Finance or Resource Management', system: 'PSA project and resource plan',
        action: 'Record the blocker and next decision date. Tell the team and customer contact what is on hold. Release or reschedule capacity and block new spend on the affected scope. Continue separately authorised work only within its limits.',
        record: 'Hold reason, impacted tasks and bookings, decision owner, outstanding cost and review date.',
        evidence: 'Affected staff have received the stop instruction. Finance can trace incurred costs and open commitments. Restart requires new authority and confirmed capacity.',
        problem: 'The contract slips again, or a subcontractor continues charging after expiry.',
        recovery: 'Capture the liability, cancel avoidable commitments and escalate uncovered cost to the sponsor and Finance. If the opportunity is lost, release holds, close the code to new work and record the cost disposition.',
        architecture: 'projects', next: ['scope','risk','demand'],
      },
      project: {
        title: 'Create the project', owner: 'Project manager', system: 'PSA and project accounting', from: 'Contract or approved risk decision',
        action: 'Delivery and Project Accounting create or update the project against the authorised tranche. Baseline deliverables, dates, labour mix, cost and margin. For time and materials, check rates and ceilings. For fixed fee, check milestones and acceptance. For work at risk, enable only the approved tasks, dates and cost limit.',
        record: 'Engagement and tranche, contract line or risk approval, project tasks, cost budget, fee basis, time codes and billing rules.',
        evidence: 'The authorised scope can capture time and cost against a reconciled baseline. A billing hold protects uncovered work. When a contract arrives, the team reconciles existing actuals and bookings before activating covered lines.',
        problem: 'A signed contract arrives after discovery started on an at-risk code.',
        recovery: 'Match scope, effective dates and actuals to the contract. Project Accounting resolves differences and records which items may be billed. Preserve original entries, approvals and uncovered costs.',
        sop: 'project_review', architecture: 'projects', process: 'create_project', processName: 'Create project', monitoring: true, next: ['staff','release','hold'],
      },
      staff: {
        title: 'Confirm staffing', owner: 'Resource manager', system: 'PSA resource planning', from: 'Opportunity demand and authorised delivery scope',
        action: 'Convert the required starting roles from demand or holds into named bookings. Check skills, availability, competing assignments, location and allocation by week. Confirm subcontractor commitments and access prerequisites where applicable. Record later-phase demand separately.',
        record: 'Role request, named resource, capacity, booking status, allocation, booking dates and tranche authority.',
        evidence: 'The resource owner and delivery lead agree coverage for the starting tranche. A tentative booking, unapproved subcontract or unnamed critical role remains an open gap.',
        problem: 'The lead consultant is still tentative or an early-start approval only covers discovery.',
        recovery: 'Resolve a capacity-only issue through substitution or resequencing within agreed terms. If scope, fees, named-person commitments or customer dates change, route the proposal to Commercial. Escalate or hold the uncovered work.',
        sop: 'resource_plan', architecture: 'projects', process: 'project_resource_request', processName: 'Project resource request', next: ['release','change','hold'],
      },
      release: {
        title: 'Decide whether to start', owner: 'Delivery lead', from: 'Commercial, project accounting and resource management', system: 'Mobilisation decision record',
        action: 'Review authority, baseline and named capacity together. Confirm client-side dependencies such as access, data and kickoff availability. Record a full start, a restricted start for approved tasks, or a hold. Tell the customer and delivery team what may begin.',
        record: 'Decision time, authorised tranche, critical role coverage, customer dependencies, outstanding conditions and next checkpoint.',
        evidence: 'The release names the people, tasks and dates covered. A restricted start carries its cost ceiling and expiry into the delivery plan. The project manager owns the next review.',
        problem: 'The team is booked, but customer access is missing or the risk authority expires tomorrow.',
        recovery: 'Release only work that is authorised and feasible. Assign each blocker and review date. If no viable scope remains, hold and replan.',
        architecture: 'projects', next: ['hold','risk','change'],
      },
      change: {
        title: 'Review a commercial change', owner: 'Account owner', system: 'CRM and contract management', from: 'PSA project',
        action: 'The project manager quantifies scope, schedule, cost and margin impact. Commercial checks the existing authority and obtains the required internal and customer decisions. Continue the unaffected baseline. Hold incremental work or seek a separate bounded risk approval.',
        record: 'Change request, estimate delta, signed amendment or separate exception, effective date and original baseline.',
        evidence: 'The approved version is traceable to revised project tasks and bookings. Original dates and costs remain available for comparison.',
        problem: 'The customer asks for extra configuration while the change order is being negotiated.',
        recovery: 'Identify the incremental work and its cost owner. Once authorised, update the baseline, rebook roles and repeat the release decision. On refusal, remove the incremental demand.',
        sop: 'project_review', architecture: 'revenue', process: 'customer_contract_amendment_event', processName: 'Customer contract amendment', next: ['scope','risk','project','staff','hold'],
      },
    },
  },
};

// Reference definitions for workshops. Observed counts come from the customer's own records.
const measures = {
  onboarding: {
    outcome: 'Day-one readiness rate',
    definition: 'Among distinct starters due in the month, count those with an approved hire, payroll acceptance for the first applicable payday and confirmed access by their agreed start time.',
    source: 'Join the hire event, payroll acceptance and manager or directory confirmation using the worker ID and employment start date.',
    stages: {
      hire: ['Hires approved by start', 'Starters due in the month', 'An approved hire matched the offer by the agreed start time.'],
      pay: ['Payroll acceptance by cut-off', 'Starters whose first applicable payroll cut-off fell in the month', 'Payroll accepted the worker once in the correct pay group and period by cut-off.'],
      access: ['Access ready on day one', 'Starters due in the month', 'The directory account was active and the manager confirmed required access by the agreed start time.'],
      ready: ['Day-one readiness rate', 'Starters due in the month', 'Hire, payroll acceptance and access confirmations were all recorded by the agreed start time.'],
    },
  },
  delivery: {
    outcome: 'Full mobilisation by the original contracted start',
    definition: 'Of contracted starting tranches originally due in the month, count those released with effective contractual authority, an accepted baseline and all critical starting roles confirmed by that date. Keep the original date when replanning and show deferred or cancelled tranches separately. Report early starts under exception separately.',
    source: 'Join the contract tranche and original start to the release decision, baseline version and confirmed bookings. Track exception approvals and actual costs separately by approval reference.',
    stages: {
      demand: ['Demand reviewed before the quote', 'Services estimates submitted in the month', 'Delivery and Resource Management reviewed dated role demand before the quote was issued.'],
      scope: ['Contract authority checked before release', 'Contract-backed tranches first released in the month', 'The effective authority and applicable start conditions were recorded before release.'],
      project: ['Baselines accepted by setup deadline', 'Authorised tranches due for setup in the month, split by contract or exception', 'Project Accounting and Delivery accepted the scoped baseline and cost controls by the agreed setup deadline.'],
      staff: ['Critical roles booked by start', 'Starting tranches due in the month, split by contract or exception', 'All required starting roles had accepted named bookings by the original tranche start.'],
      release: ['Full mobilisation by the original contracted start', 'Contracted starting tranches originally due in the month', 'Contractual authority, baseline and confirmed critical-role bookings supported a full release by the original start.'],
      hold: ['Stops actioned on time', 'Hold or stop instructions effective in the month', 'Affected work and new commitments stopped by the effective time.'],
      change: ['Changes authorised before incremental work', 'Changes on which incremental work first occurred in the month', 'A customer-approved amendment or valid scoped risk exception preceded the first incremental work. Report the routes separately.'],
    },
  },
};

function referenceMeasure(id, key, stage) {
  const metric = measures[id];
  if (id === 'delivery' && key === 'risk') return `<details class="ds-reference journey-metric"><summary>Reference metric · Open cost exposure and remaining authority</summary>
    <p>For each open exception, add recorded labour at cost, expenses and outstanding non-cancellable commitments. Remove a commitment when its cost posts so it is counted once. Include accrued time through the review date.</p>
    <p><b>Remaining authority</b> = approved cost cap less that exposure, in the approval currency. Show hours against any separate hours cap. Flag expired authority, a negative balance or forecast work that would exceed either limit.</p>
    <p><b>Review</b> before new commitments and at the agreed checkpoint. Show age, expiry, cost owner and uncovered actuals without approval separately. A later signature closes exposure only for reconciled items. This is a delivery exposure measure, not a revenue forecast.</p></details>`;
  const [title, population, success] = metric.stages[key];
  return `<details class="ds-reference journey-metric"><summary>Reference metric · ${esc(title)}</summary>
    <dl class="journey-rows">
      <dt>Calculation</dt><dd>Cases meeting the check ÷ eligible cases × 100. Higher is better.</dd>
      <dt>Eligible cases</dt><dd>${esc(population)}. Count each case once, including those still unresolved at the deadline.</dd>
      <dt>Count as on time</dt><dd>${esc(success)}</dd>
      <dt>Compare with</dt><dd>Pool the previous three complete months using the same scope and deadlines. Compare rates in percentage points. Report the counts alongside each rate. A period with zero eligible cases has no rate.</dd>
      <dt>Worked example</dt><dd>18 of 20 on time = 90%. A prior baseline of 51 of 60 = 85%. The difference is +5 percentage points. These counts are illustrative.</dd>
      <dt>Stage evidence</dt><dd>${esc(stage.from)} → ${esc(stage.system)}. Trace the dated records using the stage record. ${esc(stage.record)}</dd>
      <dt>Review owner</dt><dd>${esc(stage.owner)} · monthly</dd>
      <dt>Journey outcome</dt><dd><strong>${esc(metric.outcome)}</strong>. ${esc(metric.definition)}</dd>
      <dt>Journey evidence</dt><dd>${esc(metric.source)}</dd>
    </dl></details>`;
}

const href = (id, stage) => '#opmodel/journey:' + id + (stage ? ':' + stage : '');

function stageLink(id, key, current) {
  const stage = journeys[id].stages[key];
  return `<a class="journey-stage" href="${href(id, key)}"${key === current ? ' aria-current="step"' : ''}><strong>${esc(stage.title)}</strong><small>${esc(stage.owner)}</small></a>`;
}

export function journeyMethod() {
  return `<details class="ds-reference journey-method"><summary>How to review a journey with your team</summary>
    <ol><li><b>Agree the outcome.</b> Pick one real case, its trigger and what the receiving team would accept as complete. Agree the reference metric and record a baseline.</li>
    <li><b>Trace the hand-offs.</b> Draw each role, system and decision, including work that happens in parallel or returns to an earlier stage.</li>
    <li><b>Check the evidence.</b> Match the source record, receiving acknowledgement and business outcome. Record differences between this reference and your tenant.</li>
    <li><b>Prove the improvement.</b> Give each gap an owner, prioritise the change and rerun the case against the same evidence. Compare the next full period with the agreed baseline.</li></ol>
    <p>Keep the journey blueprint, the list of hand-offs and owners, the gaps with their evidence, and the prioritised improvement plan.</p></details>`;
}

function earlyStartCase() {
  return `<section class="ds-card" aria-labelledby="early-start-case"><h3 id="early-start-case">Can discovery start before signature?</h3>
    <p>A customer wants discovery on Monday. The order is still with Procurement and another project wants the same specialist. Walk this fictional engagement through the four teams, then compare the decisions with a case of your own.</p>
    <ol>
      <li><strong>Friday · Sales requests an early start.</strong> The sponsor attaches the draft scope, the customer’s written permission for interviews and the expected signature date to the opportunity. Production data access is outside that permission. Delivery accepts an interviews-only plan.</li>
      <li><strong>Friday · Delivery and Finance bound the risk.</strong> The delivery lead costs the plan. The budget owner accepts the downside and the delegated approver authorises up to £10,000 of discovery costs through Wednesday. Project Accounting records the approval against a restricted PSA task with billing held. The PM checks that the task dates and scope match the decision.</li>
      <li><strong>Monday · Resourcing confirms who can start.</strong> The resource manager resolves the competing booking with the other PM and confirms a named specialist for Monday to Wednesday. The PM checks the dated allocation and approval before releasing interviews. The proposal for the following week stays tentative. <a href="#flows/workshop:p2pr:project_resource_request:s2">Inspect the resource manager’s review</a>.</li>
      <li><strong>Wednesday · Finance flags the limit and Delivery stops.</strong> Recorded labour and expenses total £7,000. A further £2,000 is committed to a subcontractor. Only £1,000 remains. The PM declines a requested £2,000 extension, tells both teams to stop at expiry and releases the next booking. Finance keeps the code available for costs already incurred.</li>
      <li><strong>Friday · Commercial reconciles the signed scope with Finance.</strong> The signed order covers the interviews from Monday onwards but excludes the subcontractor. Finance matches £7,000 to the covered work and checks invoice eligibility against the order. The £2,000 commitment posts once to the sponsor’s cost centre. Finance closes the exception after reconciling both entries. Delivery obtains a fresh booking before restarting.</li>
    </ol>
    <details class="ds-reference"><summary>Challenge this case with your team</summary>
      <p><b>Sales and Delivery</b> · Can you show the customer permission, the delegated approval and the first time entry in date order? Who could stop the work if signature slipped?</p>
      <p><b>Resourcing</b> · Which booking history shows when the named person became committed and when the competing PM accepted the change?</p>
      <p><b>Finance</b> · Which cost lines did the signed order cover? If it had never arrived, who would own the full £9,000 exposure and how would you prove closure?</p>
      <p><b>BA readout</b> · Trace one anonymised engagement. For each decision capture the role, timestamp, redacted record reference and what the receiver accepted. Mark it confirmed, different in practice or missing evidence. Assign each unresolved hand-off an owner and review date.</p>
    </details></section>`;
}

export function guidedJourney(arg, tasks, taskDetail) {
  const [, id, requestedStage] = arg.split(':');
  if (!Object.hasOwn(journeys, id)) return '<h1>Journey unavailable</h1><a href="#build">Browse guided journeys</a>';
  const journey = journeys[id];
  const key = Object.hasOwn(journey.stages, requestedStage) ? requestedStage : journey.phases[0][1][0];
  const stage = journey.stages[key];
  const task = tasks.find(t => t.id === stage.sop);
  const phase = ([label, keys], i) => `<div class="journey-phase"><span>${esc(label)}</span>${journey.phaseNotes ? `<p class="journey-phase-note">${esc(journey.phaseNotes[i])}</p>` : ''}${keys.map(k => stageLink(id, k, key)).join('')}</div>`;
  const nextLabel = id === 'delivery' ? 'Decision paths' : (stage.next.length > 1 ? 'Related stages' : 'Continue the journey');
  return `<article class="journey ds-sec--build" data-stage-route="${href(id, key)}">
    <header class="ds-page-intro"><a href="#build">‹ Design how work will run</a><h1>${esc(journey.title)}</h1><p>${esc(journey.start)} ${esc(journey.outcome)}</p><p class="ds-meta">Reference journey · confirm local owners and evidence with your team.</p>
    <details class="ds-reference"><summary>Try a hand-off scenario</summary><p>${esc(journey.exercise)}</p></details></header>
    <nav aria-label="Journey stages"><div class="journey-path">${journey.phases.map(phase).join('')}</div>
    ${id === 'delivery' ? `<div class="journey-loop"><span>Once the baseline and staffing are ready</span>${stageLink(id, 'release', key)}</div>
      <div class="journey-loop"><span>If the customer commitment changes</span>${stageLink(id, 'change', key)}</div>` : ''}</nav>
    <section class="journey-detail ds-card" aria-labelledby="journey-stage-title"><h2 id="journey-stage-title" tabindex="-1">${esc(stage.title)}</h2>
    ${id === 'delivery' && key === 'project' ? '<p><b>Basis for setup</b> · <a href="#opmodel/journey:delivery:scope">Effective contract</a> or <a href="#opmodel/journey:delivery:risk">approved work at risk</a>. A project record alone cannot release work.</p>' : ''}
    <dl class="journey-rows"><dt>People</dt><dd><strong>${esc(stage.owner)}</strong> · ${esc(stage.action)}</dd>
    <dt>Systems</dt><dd><strong>${esc(stage.from)} → ${esc(stage.system)}</strong><br>${esc(stage.record)}</dd>
    <dt>Evidence to look for</dt><dd>${esc(stage.evidence)}</dd></dl>
    ${id === 'delivery' && key === 'risk' ? earlyStartCase() : ''}
    ${referenceMeasure(id, key, stage)}
    <details class="journey-exception"><summary>What if it fails?</summary><p><strong>Example:</strong> ${esc(stage.problem)}</p><p><strong>Recovery owner:</strong> ${esc(stage.owner)}</p><p>${esc(stage.recovery)}</p></details>
    ${task ? `<details class="ds-reference"><summary>Related operating procedure · ${esc(task.title)}</summary>${taskDetail(task.id)}</details>` : ''}
    <details class="ds-reference"><summary>Systems, process and evidence links</summary><p>Reference design. Check the receiving record and timestamp for your own case.</p><ul>
      <li><a href="#flows/systems:${stage.architecture}">${esc(LANDSCAPES[stage.architecture].label)} architecture</a></li>
      ${stage.process ? `<li><a href="#flows/bp:${stage.process}">${esc(stage.processName)} in the process map</a></li>` : ''}
      ${stage.monitoring ? '<li><a href="#flows/integrations">Integration runs and monitoring SOP</a></li><li><a href="#health/HC-I-001">Tenant Health integration failure check</a></li>' : ''}</ul></details>
    <nav class="journey-next" aria-label="${nextLabel}"><strong>${nextLabel}</strong> ${stage.next.map(k => `<a href="${href(id,k)}">${esc(journey.stages[k].title)}</a>`).join('')}</nav>
    </section><p>${id === 'delivery' ? '<a href="#flows/workshop:p2pr">Project to Profit workshop</a> · <a href="#flows/workshop:q2c">Quote to Cash workshop</a>' : '<a href="#flows/workshop:h2r">Hire to Retire workshop</a>'}</p>${id === 'delivery' ? `<details class="ds-reference"><summary>Sources and local policy decisions</summary>
    <p><a href="https://help.certinia.com/main/2026.1/Content/PSA/Features/ResourceRequests/AboutResourceRequests.htm">Certinia resource requests</a> and <a href="https://learn.microsoft.com/en-us/dynamics365/project-operations/psa/resource-management-softbook-requirements">Microsoft booking guidance</a> illustrate planning demand and tentative capacity.</p>
    <p><a href="https://www.dot.ny.gov/main/business-center/consultants/consultants-repository/murk1d.pdf">NYSDOT consultant procedure, §3.3</a> gives a sector-specific early-start example. The cap, expiry, delegation and hold paths here are proposed operating controls. Agree them with your commercial and finance owners.</p>
    <p>Finance determines invoice eligibility under the customer terms and applies its applicable accounting policy. <a href="https://www.ifrs.org/issued-standards/list-of-standards/ifrs-15-revenue-from-contracts-with-customers/">IFRS 15 revenue framework</a>.</p></details>` : ''}${journeyMethod()}</article>`;
}

// Keep the origin when a reader opens a reference from a stage in this tab.
let referenceVisit;
document.addEventListener('click', event => {
  const link = event.target.closest?.('.journey-detail a[href^="#"]');
  if (!link || link.closest('.journey-next') || link.hash.startsWith('#opmodel/journey:') || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const journey = link.closest('.journey');
  referenceVisit = {
    destination: link.hash,
    origin: journey.dataset.stageRoute,
    label: journey.querySelector('#journey-stage-title').textContent,
  };
});
window.addEventListener('hashchange', () => {
  document.querySelector('#journey-return')?.remove();
  if (location.hash !== referenceVisit?.destination) {
    referenceVisit = undefined;
    return;
  }
  const link = document.createElement('a');
  link.id = 'journey-return';
  link.className = 'ds-btn';
  link.href = referenceVisit.origin;
  link.textContent = '‹ Return to ' + referenceVisit.label;
  document.querySelector('main').prepend(link);
});
