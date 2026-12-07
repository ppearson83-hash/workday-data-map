// MOCK-UP (2026-12-07): the what-if planner's first slice, from the "What-if planning: tenant to blueprint" proposal.
// Stage security group changes on paper and see segregation of duties, persona clashes and health scores move
// before anyone touches Workday. Everything is INVENTED sample data (the model lives in view-procscore.js); nothing
// is read from or written to a tenant. The real page would be private and would rerun the SoD matrix, the operating
// model clashes and simScore() on a captured tenant.
import { $, esc, registerView } from './core.js';
import { badge, scoreGauge } from '../design/dist/charts.mjs';
import { CHECKS, GROUPS, MOCK_NOTE, PERSONAS, POLICY, PROCESSES, bandBadge, clashes, conflicts, processChecks, scoreChecks } from './view-procscore.js';

const clone = (o) => JSON.parse(JSON.stringify(o));
const RANK = { red: 3, amber: 2, green: 1 };
// Tenant-wide checks in the sample that no process owns, so the tenant score has the same shape as a real one.
const TENANT_ONLY = [
  { id: 'HC-C-001', sev: 5, status: 'green', title: 'Multi-factor sign-in' }, { id: 'HC-C-002', sev: 4, status: 'amber', title: 'Single sign-on coverage' },
  { id: 'HC-C-016', sev: 2, status: 'amber', title: 'Security group hygiene' }, { id: 'HC-I-009', sev: 3, status: 'red', title: 'Over-privileged integration groups' },
];

// A scenario: a list of typed changes over the baseline. Same verbs as the reorganisation scenarios (create, add,
// remove, compare, discard).
let changes = [];
const GRADE = { exact: ['good', 'Exact'], predicted: ['warning', 'Predicted'], estimated: ['info', 'Estimated'] };
const grade = (g) => badge(GRADE[g][0], GRADE[g][1]);

function apply(list) {
  const policy = clone(POLICY), personas = clone(PERSONAS);
  for (const c of list) {
    if (c.type === 'policy') {
      const side = policy[c.proc][c.side];
      if (c.op === 'remove') policy[c.proc][c.side] = side.filter((g) => g !== c.group);
      else if (!side.includes(c.group)) side.push(c.group);
    } else {
      const gs = personas[c.persona];
      if (c.op === 'remove') personas[c.persona] = gs.filter((g) => g !== c.group);
      else if (!gs.includes(c.group)) gs.push(c.group);
    }
  }
  return { policy, personas };
}
// Tenant-wide, a check takes its worst status over the processes, except the two the planner moves: HC-C-003 and
// HC-C-004 are graded on their tenant count, as the catalogue's thresholds do (none green, one or two amber, more red).
const byCount = (n) => (n === 0 ? 'green' : n <= 2 ? 'amber' : 'red');
function tenantScore(policy) {
  const worst = {};
  for (const p of PROCESSES) for (const c of processChecks(p, policy)) {
    if (!(c.status in RANK)) continue;
    if (!worst[c.id] || RANK[c.status] > RANK[worst[c.id]]) worst[c.id] = c.status;
  }
  worst['HC-C-003'] = byCount(conflicts(policy).length);
  worst['HC-C-004'] = byCount(Object.values(policy).filter((p) => !p.approve.length).length);
  return scoreChecks([...Object.entries(worst).map(([id, status]) => ({ id, status, link: 'direct', sev: CHECKS[id].sev })), ...TENANT_ONLY.map((c) => ({ ...c, link: 'direct' }))]);
}
function measure(list) {
  const { policy, personas } = apply(list);
  const procs = Object.fromEntries(PROCESSES.map((p) => [p.name, scoreChecks(processChecks(p, policy))]));
  return { policy, personas, conflicts: conflicts(policy), clashes: clashes(policy, personas), tenant: tenantScore(policy), procs };
}
const key = (x) => `${x.proc || x.who}|${x.group || ''}|${x.why}`;
const say = (c) => c.type === 'policy'
  ? `${c.op === 'remove' ? 'Remove' : 'Add'} ${c.group} ${c.op === 'remove' ? 'from' : 'to'} the ${c.side} side of ${c.proc}`
  : `${c.op === 'remove' ? 'Take' : 'Give'} ${c.group} ${c.op === 'remove' ? 'out of' : 'to'} the ${c.persona} persona`;
// Writes a change needs: one policy or role edit each, plus one "activate pending security policy changes" per batch.
const writes = (list) => (list.length ? list.length + (list.some((c) => c.type === 'policy') ? 1 : 0) : 0);

// Next best change: every single removal that clears a conflict or a clash, ranked by points gained per write.
function candidates(list) {
  const now = measure(list), out = [], seen = new Set();
  const tryOne = (c) => {
    const k = JSON.stringify(c); if (seen.has(k)) return; seen.add(k);
    const after = measure([...list, c]);
    const cleared = now.conflicts.length - after.conflicts.length + now.clashes.length - after.clashes.length;
    if (cleared <= 0 || after.policy[c.proc]?.approve?.length === 0) return;
    out.push({ c, gain: (after.tenant.score ?? 0) - (now.tenant.score ?? 0), cleared });
  };
  for (const x of now.conflicts) {
    for (const proc of [x.proc, x.also].filter(Boolean)) for (const side of ['initiate', 'approve']) if (now.policy[proc][side].includes(x.group)) tryOne({ type: 'policy', proc, side, group: x.group, op: 'remove' });
  }
  for (const x of now.clashes) for (const g of now.personas[x.who]) tryOne({ type: 'persona', persona: x.who, group: g, op: 'remove' });
  return out.sort((a, b) => b.gain - a.gain || b.cleared - a.cleared).slice(0, 4);
}

function renderPage() {
  const procs = Object.keys(POLICY);
  $('#v-whatif').innerHTML = `
    <section class="ds-hero hub-hero ds-sec--check"><span class="ds-eyebrow">Check · What-if planner · Mock-up</span>
      <h1 class="ds-title">Try a change before anyone touches Workday</h1>
      <p class="ds-lede">Stage security group changes on paper and see segregation of duties, persona clashes and the health score move. Every number says whether it is an exact recompute or an estimate.</p></section>
    ${MOCK_NOTE}
    <div class="wi-bar ds-card"><div><span class="ds-eyebrow">Scenario</span><b>Split finance approvals</b> <span class="desc">over the sample tenant's last capture (invented)</span></div>
      <div class="wi-actions"><button type="button" class="ds-btn ds-btn--primary" id="wi-plan">Turn into a Tenant Build plan</button><button type="button" class="ds-btn ds-btn--ghost" id="wi-discard">Discard changes</button></div></div>
    <p class="wi-planned" id="wi-planned" role="status"></p>
    <div class="wi-grid">
      <section class="wi-col" aria-labelledby="wi-h-add">
        <div class="ds-section__head"><h2 id="wi-h-add">Add a change</h2></div>
        <div class="ds-segmented" role="group" aria-label="Kind of change" id="wi-kind"><button type="button" data-k="policy" aria-pressed="true">Group on a process</button><button type="button" data-k="persona" aria-pressed="false">Group in a persona</button></div>
        <form class="ds-card wi-form" id="wi-form">
          <label>Do <select id="wi-op"><option value="remove">Remove</option><option value="add">Add</option></select></label>
          <label>Security group <select id="wi-group">${GROUPS.map((g) => `<option>${esc(g)}</option>`).join('')}</select></label>
          <label class="wi-p">Business process <select id="wi-proc">${procs.map((p) => `<option>${esc(p)}</option>`).join('')}</select></label>
          <label class="wi-p">Side <select id="wi-side"><option value="initiate">Initiate</option><option value="approve">Approve</option></select></label>
          <label class="wi-r" hidden>Persona <select id="wi-persona">${Object.keys(PERSONAS).map((p) => `<option>${esc(p)}</option>`).join('')}</select></label>
          <button type="submit" class="ds-btn">Add to scenario</button>
          <p class="desc wi-hint" id="wi-hint"></p>
        </form>
        <h3>Changes in this scenario</h3>
        <ol class="wi-changes" id="wi-changes"></ol>
        <h3>Next best change</h3>
        <p class="desc">Single changes that clear a conflict or clash, most score gained first.</p>
        <ul class="wi-next" id="wi-next"></ul>
      </section>
      <section class="wi-col" aria-labelledby="wi-h-fx">
        <div class="ds-section__head"><h2 id="wi-h-fx">Before and after</h2><p>Nothing is written to any tenant.</p></div>
        <div id="wi-fx"></div>
      </section>
    </div>`;
  $('#wi-kind').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-k]'); if (!b) return;
    $('#wi-kind').querySelectorAll('button').forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
    const pol = b.dataset.k === 'policy';
    document.querySelectorAll('#wi-form .wi-p').forEach((x) => { x.hidden = !pol; });
    $('#wi-form .wi-r').hidden = pol;
    hint();
  });
  for (const s of ['#wi-op', '#wi-group', '#wi-proc', '#wi-side', '#wi-persona']) $(s).addEventListener('change', hint);
  $('#wi-form').addEventListener('submit', (e) => { e.preventDefault(); const c = formChange(); if (noOp(c)) { hint(); return; } changes.push(c); render(); });
  $('#wi-changes').addEventListener('click', (e) => { const b = e.target.closest('button[data-i]'); if (b) { changes.splice(Number(b.dataset.i), 1); render(); } });
  $('#wi-next').addEventListener('click', (e) => { const b = e.target.closest('button[data-c]'); if (b) { changes.push(JSON.parse(b.dataset.c)); render(); } });
  $('#wi-discard').addEventListener('click', () => { changes = []; render(); });
  $('#wi-plan').addEventListener('click', () => {
    $('#wi-planned').textContent = changes.length
      ? `In the real planner this writes a dry-run Tenant Build plan with ${writes(changes)} steps for review. This mock-up writes nothing.`
      : 'Add a change first.';
  });
}

function formChange() {
  const pol = $('#wi-kind button[aria-pressed="true"]').dataset.k === 'policy';
  const op = $('#wi-op').value, group = $('#wi-group').value;
  return pol ? { type: 'policy', proc: $('#wi-proc').value, side: $('#wi-side').value, group, op } : { type: 'persona', persona: $('#wi-persona').value, group, op };
}
// A change that would do nothing (remove a group that is not there, add one that is) is not added.
function noOp(c) {
  const { policy, personas } = apply(changes);
  const has = c.type === 'policy' ? policy[c.proc][c.side].includes(c.group) : personas[c.persona].includes(c.group);
  return c.op === 'remove' ? !has : has;
}
function hint() {
  const c = formChange(), { policy, personas } = apply(changes);
  const has = c.type === 'policy' ? policy[c.proc][c.side].includes(c.group) : personas[c.persona].includes(c.group);
  const where = c.type === 'policy' ? `the ${c.side} side of ${c.proc}` : `the ${c.persona} persona`;
  $('#wi-hint').textContent = c.op === 'remove' && !has ? `${c.group} is not on ${where}, so this would change nothing.`
    : c.op === 'add' && has ? `${c.group} is already on ${where}.` : `Now on ${where}: ${(c.type === 'policy' ? policy[c.proc][c.side] : personas[c.persona]).join(', ') || 'nobody'}.`;
}

function delta(a, b, { lowerIsGood = false } = {}) {
  if (a === null || b === null) return '';
  const d = b - a;
  return d === 0 ? '<span class="ds-delta">No change</span>' : `<span class="ds-delta ds-delta--${(d > 0) !== lowerIsGood ? 'good' : 'bad'}">${d > 0 ? '▲' : '▼'} ${Math.abs(d)}</span>`;
}

function render() {
  const base = measure([]), now = measure(changes);
  $('#wi-changes').innerHTML = changes.map((c, i) => `<li><span>${esc(say(c))}</span><button type="button" class="ds-btn ds-btn--ghost" data-i="${i}" aria-label="Remove: ${esc(say(c))}">Remove</button></li>`).join('')
    || '<li class="desc">No changes yet. Add one, or pick a next best change.</li>';
  const next = candidates(changes);
  $('#wi-next').innerHTML = next.map((n) => `<li><span>${esc(say(n.c))} <span class="desc">${n.gain > 0 ? `+${n.gain} points, ` : ''}clears ${n.cleared}, ${writes([n.c])} writes</span></span><button type="button" class="ds-btn" data-c="${esc(JSON.stringify(n.c))}">Add</button></li>`).join('')
    || '<li class="desc">Nothing left that a single removal clears.</li>';
  const bk = new Set(base.conflicts.map(key)), nk = new Set(now.conflicts.map(key));
  const cleared = base.conflicts.filter((x) => !nk.has(key(x))), added = now.conflicts.filter((x) => !bk.has(key(x)));
  const cbk = new Set(base.clashes.map(key)), cnk = new Set(now.clashes.map(key));
  const clClear = base.clashes.filter((x) => !cnk.has(key(x))), clAdd = now.clashes.filter((x) => !cbk.has(key(x)));
  const moved = PROCESSES.filter((p) => base.procs[p.name].score !== now.procs[p.name].score || base.procs[p.name].band !== now.procs[p.name].band);
  const line = (x, cls) => `<li class="${cls}">${esc(x.group || x.who)} ${esc(x.why)}</li>`;
  const t0 = base.tenant, t1 = now.tenant;
  $('#wi-fx').innerHTML = `
    <div class="ds-card wi-fx wi-score"><div class="wi-fxhead"><h3>Tenant health score</h3>${grade('exact')}</div>
      <div class="wi-gauges"><div><span class="ds-eyebrow">Before</span>${scoreGauge({ score: t0.score, label: 'Score before (sample)' })}</div>
      <div><span class="ds-eyebrow">After</span>${scoreGauge({ score: t1.score, label: 'Score after (sample)' })}</div></div>
      <p class="desc">${t1.score === t0.score ? 'No change yet.' : `${t1.score > t0.score ? 'Up' : 'Down'} ${Math.abs(t1.score - t0.score)} points.`}${t1.cap ? ` Still capped at ${t1.cap} by ${t1.cappedBy.map((c) => `<span class="mono">${esc(c)}</span>`).join(', ')}.` : ''} Only checks with a certain link to a group change move (HC-C-003 and HC-C-004 here).</p></div>
    <div class="ds-card wi-fx"><div class="wi-fxhead"><h3>Segregation of duties conflicts</h3>${grade('exact')}</div>
      <p class="wi-big"><b>${base.conflicts.length}</b> → <b>${now.conflicts.length}</b> ${delta(base.conflicts.length, now.conflicts.length, { lowerIsGood: true })}</p>
      <ul class="wi-diff">${cleared.map((x) => line(x, 'wi-clear')).join('')}${added.map((x) => line(x, 'wi-add')).join('')}${now.conflicts.filter((x) => bk.has(key(x))).map((x) => line(x, 'wi-keep')).join('')}</ul></div>
    <div class="ds-card wi-fx"><div class="wi-fxhead"><h3>Persona clashes</h3>${grade('exact')}</div>
      <p class="wi-big"><b>${base.clashes.length}</b> → <b>${now.clashes.length}</b> ${delta(base.clashes.length, now.clashes.length, { lowerIsGood: true })}</p>
      <ul class="wi-diff">${clClear.map((x) => line(x, 'wi-clear')).join('')}${clAdd.map((x) => line(x, 'wi-add')).join('')}${now.clashes.filter((x) => cbk.has(key(x))).map((x) => line(x, 'wi-keep')).join('')}</ul></div>
    <div class="ds-card wi-fx"><div class="wi-fxhead"><h3>Process scores that move</h3>${grade('exact')}</div>
      ${moved.length ? `<div class="ds-table-wrap"><table class="ds-table"><caption class="ds-sr">Process scores before and after (sample)</caption><thead><tr><th scope="col">Process</th><th scope="col" class="ds-num">Before</th><th scope="col" class="ds-num">After</th><th scope="col">Band</th></tr></thead><tbody>${moved.map((p) => {
        const a = base.procs[p.name], b = now.procs[p.name];
        return `<tr><td><a href="#procscore/${encodeURIComponent(p.name)}">${esc(p.name)}</a></td><td class="ds-num">${a.score ?? '–'}</td><td class="ds-num"><b>${b.score ?? '–'}</b> ${delta(a.score, b.score)}</td><td>${bandBadge(b.band)}</td></tr>`;
      }).join('')}</tbody></table></div>` : '<p class="desc">None yet.</p>'}</div>
    <div class="ds-card wi-fx"><div class="wi-fxhead"><h3>Effort to make it real</h3>${grade('estimated')}</div>
      <p class="wi-big"><b>${writes(changes)}</b> writes</p>
      <p class="desc">One policy or role edit per change, plus one activation of pending security policy changes. Hours have no source yet, so the real page shows Small, Medium or Large.</p></div>`;
  hint();
}

registerView({ id: 'whatif', label: 'What-if planner', init: async () => { renderPage(); render(); }, route: async (arg) => {
  if (!arg || !Object.hasOwn(POLICY, arg)) return;
  $('#wi-kind button[data-k="policy"]').click();
  $('#wi-proc').value = arg;
  hint();
} });
