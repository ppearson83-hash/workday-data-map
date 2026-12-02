// OPM-001: the Operating model page (#opmodel). A layer on top of the process map: which teams run each process
// (delivered Workday security groups grouped into teams), where teams overlap, the service tiers, RACI per process
// area, segregation of duties between teams and where AI agents fit. Data: opmodel/operating_model.json, built by
// opmodel/build.py. Public page (SEC-003): roles and team names only, never people or tenant names.
// #opmodel/<HR|Finance|PSA> filters the team grid to one function.
import { $, esc, registerView } from './core.js';
import { insight, barList, statTile, badge } from '../design/dist/charts.mjs';

const STREAMS = ['Hire to retire', 'Reward', 'Procure to pay', 'Order to cash', 'Record to report', 'Treasury', 'Plan to perform', 'Project to profit', 'Other'];
const FUNCS = ['All', 'HR', 'Finance', 'PSA'];
const STREAM_FUNC = { 'Hire to retire': 'HR', Reward: 'HR', 'Procure to pay': 'Finance', 'Order to cash': 'Finance', 'Record to report': 'Finance', Treasury: 'Finance', 'Plan to perform': 'Finance', 'Project to profit': 'PSA' };

let M = null, loading = null, fn = 'All';
const load = () => loading ||= fetch(new URL('../opmodel/operating_model.json', import.meta.url))
  .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
  .catch(e => { loading = null; throw e; });

const team = id => M.teams.find(t => t.id === id);
const tname = id => team(id)?.name || id;
const chips = ids => ids.length ? ids.map(id => `<a class="pill opm-chip" href="#opmodel/team:${esc(id)}">${esc(tname(id))}</a>`).join(' ') : '<span class="desc">None documented</span>';

function tiers() {
  return `<div class="opm-tiers">${M.tiers.map((t, i) => {
    const ts = M.teams.filter(x => x.tier === t.id);
    return `<article class="ds-card opm-tier"><span class="ds-eyebrow">Tier ${i + 1}</span><h3>${esc(t.name)}</h3><p>${esc(t.about)}</p>
      <div class="opm-chips">${chips(ts.map(x => x.id))}</div>
      <p class="opm-agent"><b>Agent fit.</b> ${esc(t.agent)}</p></article>`;
  }).join('')}</div>`;
}

function grid() {
  let areas = M.areas.filter(a => fn === 'All' || a.functions.includes(fn) || STREAM_FUNC[a.stream] === fn)
    .sort((a, b) => STREAMS.indexOf(a.stream) - STREAMS.indexOf(b.stream) || a.area.localeCompare(b.area));
  const heat = new Map(M.heat.map(h => [h.team + '|' + h.area, h]));
  const empty = areas.filter(a => !M.heat.some(h => h.area === a.area));
  areas = areas.filter(a => !empty.includes(a));
  const teams = M.teams.filter(t => areas.some(a => heat.has(t.id + '|' + a.area)));
  const max = Math.max(1, ...M.heat.map(h => h.initiates + h.approves + h.consulted + h.informed));
  const head = `<tr><th scope="col">Team</th>${areas.map(a => `<th scope="col" class="opm-col"><span>${esc(a.area)}</span></th>`).join('')}</tr>`;
  const rows = teams.map(t => `<tr><th scope="row"><a href="#opmodel/team:${esc(t.id)}">${esc(t.name)}</a><small>${esc(M.tiers.find(x => x.id === t.tier)?.name || '')}</small></th>${areas.map(a => {
    const h = heat.get(t.id + '|' + a.area);
    if (!h) return '<td></td>';
    const n = h.initiates + h.approves + h.consulted + h.informed;
    const q = Math.min(7, 1 + Math.floor(6 * n / max));
    const tip = `${t.name} in ${a.area}: starts ${h.initiates}, approves ${h.approves}, consulted ${h.consulted}, informed ${h.informed}${h.inferred ? ` (${h.inferred} inferred)` : ''}`;
    const mark = (h.initiates ? 'S' : '') + (h.approves ? 'A' : '') + (!h.initiates && !h.approves ? (h.consulted ? 'C' : 'I') : '');
    return `<td class="opm-cell opm-q${q}${h.inferred ? ' opm-inf' : ''}" data-tip="${esc(tip)}" title="${esc(tip)}">${mark}</td>`;
  }).join('')}</tr>`).join('');
  const seg = FUNCS.map(f => `<button type="button" data-f="${f}"${f === fn ? ' aria-pressed="true" class="on"' : ''}>${f === 'All' ? 'All functions' : f}</button>`).join('');
  return `<div class="ds-segmented opm-seg" role="group" aria-label="Function">${seg}</div>
    <div class="ds-table-wrap opm-gridwrap"><table class="opm-grid">${head}${rows}</table></div>
    <p class="desc">S starts the process, A approves it, C is consulted (a review or to-do step), I is informed. Darker means more processes. A dashed border means at least one link was inferred rather than documented.${empty.length ? ` No security groups are documented yet for ${empty.map(a => `${esc(a.area)} (${a.processes} processes)`).join(', ')}, so they are left out.` : ''}</p>`;
}

function overlaps() {
  const top = M.overlaps.filter(o => o.processes >= 3).slice(0, 14);
  return barList({
    title: 'Teams that act on the same processes',
    takeaway: 'HR operations, HR business partners and managers share most of the people processes; in Finance the overlap is accounting with controllership and treasury.',
    rows: top.map(o => ({ label: `${tname(o.a)} and ${tname(o.b)}`, value: o.processes, tip: `${tname(o.a)} and ${tname(o.b)}: ${o.processes} shared processes, ${o.handoffs} hand-offs (${o.areas.join(', ')})` })),
  });
}

function raci() {
  const rows = [...M.raci].sort((a, b) => STREAMS.indexOf(a.stream) - STREAMS.indexOf(b.stream) || a.area.localeCompare(b.area));
  const cell = ids => ids.length ? ids.map(id => esc(tname(id))).join(', ') : '<span class="desc">-</span>';
  return `<div class="ds-table-wrap"><table class="ds-table opm-raci"><thead><tr><th>Value stream</th><th>Process area</th><th>Responsible (starts)</th><th>Accountable (approves)</th><th>Consulted</th><th>Informed</th><th>Basis</th></tr></thead><tbody>
    ${rows.map(r => `<tr><td>${esc(r.stream)}</td><td>${esc(r.area)}</td><td>${cell(r.R)}</td><td>${cell(r.A)}</td><td>${cell(r.C)}</td><td>${cell(r.I)}</td>
      <td>${!r.links ? badge('neutral', 'No groups documented') : r.inferred_share >= 0.5 ? badge('warning', `${Math.round(r.inferred_share * 100)}% inferred`) : r.inferred_share > 0 ? badge('info', `${Math.round(r.inferred_share * 100)}% inferred`) : badge('good', 'Documented')}</td></tr>`).join('')}
    </tbody></table></div>`;
}

function sod() {
  const WHY = {
    bank_and_payroll: 'Whoever can change bank details and also run payroll can redirect pay with no second person.',
    rate_card_and_invoice: 'Whoever sets the price and approves the invoice it produces can bill or pay at a rate nobody else checked.',
    roles_and_hr_data: 'Whoever assigns security roles and also holds HR data can grant themselves wider access to people records.',
  };
  const tp = M.sod.toxic_pairs.map(p => insight({
    status: p.same_team.length ? 'serious' : 'warning',
    title: p.label,
    found: `One side sits with ${p.teams_a.map(tname).join(', ')}; the other with ${p.teams_b.map(tname).join(', ')}.${p.same_team.length ? ` ${p.same_team.map(tname).join(', ')} holds both, so the split has to be inside that team.` : ''}`,
    why: WHY[p.rule] || 'Whoever holds both duties can make a change and approve its effect with no second person.',
    todo: p.same_team.length ? 'Split the two duties between named roles inside the team, and log any short-term exception as an override with an end date.' : 'Keep the two teams separate, and check that nobody holds a group from each side.',
    tags: ['Inferred from group names'],
  })).join('');
  const same = M.sod.same_team.filter(s => s.same_group);
  const money = same.filter(s => s.money_event);
  const row = s =>
    `<tr><td>${esc(s.process)}</td><td>${esc(s.area)}</td><td>${s.teams.map(id => esc(tname(id))).join(', ')}</td><td>${s.money_event ? badge('serious', 'Money event') : ''}</td><td>${s.source === 'inferred' ? badge('warning', 'Inferred') : badge('info', 'Documented')}</td></tr>`;
  const head = '<thead><tr><th>Process</th><th>Area</th><th>Team</th><th></th><th>Basis</th></tr></thead>';
  const rest = same.filter(s => !s.money_event).sort((a, b) => a.area.localeCompare(b.area) || a.process.localeCompare(b.process));
  return `${tp}
    ${insight({
      status: money.length ? 'serious' : 'warning',
      title: `${same.length} processes can be started and approved by the same security group`,
      found: `${money.length} of them move money. They are listed below; the same rows are in the segregation of duties matrix on the Security page and the SQL table sod.`,
      why: 'Workday stops one person approving their own event, but when one group holds both steps that rule is the only control, and a delegate or a second person in the same team can still approve it.',
      todo: 'Give the approval step to a different team (usually controllership, a partner or the manager), or add a second approval for money events.',
    })}
    ${money.length ? `<div class="ds-table-wrap"><table class="ds-table">${head}<tbody>${money.map(row).join('')}</tbody></table></div>` : ''}
    <details class="opm-more"><summary>The other ${rest.length} processes, which don't move money</summary><div class="ds-table-wrap"><table class="ds-table">${head}<tbody>${rest.map(row).join('')}</tbody></table></div></details>`;
}

function agents() {
  const ts = M.teams.filter(t => t.initiates).sort((a, b) => b.initiates - a.initiates);
  return `<div class="ds-table-wrap"><table class="ds-table"><thead><tr><th>Team</th><th>Tier</th><th>Starts</th><th>Agent drafts, a person submits</th><th>Agent completes under a rule</th><th>People only</th></tr></thead><tbody>
    ${ts.map(t => `<tr><td><a href="#opmodel/team:${esc(t.id)}">${esc(t.name)}</a></td><td>${esc(M.tiers.find(x => x.id === t.tier)?.name)}</td><td>${t.initiates}</td><td>${t.agent.draft_only}</td><td>${t.agent.rule_completed}</td><td>${t.agent.human_only}</td></tr>`).join('')}
    </tbody></table></div>
    <p class="desc">Counts come from the autonomy policy: every process has one tier, and an agent is never the deciding actor. People only covers employment, pay and money events, where an agent may gather evidence and remind but not start the change.</p>`;
}

function teamDetail(id) {
  const t = team(id);
  if (!t) return '';
  const rac = M.raci.filter(r => ['R', 'A', 'C', 'I'].some(k => r[k].includes(id)));
  const pairs = M.overlaps.filter(o => o.a === id || o.b === id).slice(0, 6);
  return `<article class="ds-card opm-detail" id="opm-team"><span class="ds-eyebrow">${esc(t.function)} · ${esc(M.tiers.find(x => x.id === t.tier)?.name)}</span>
    <h2>${esc(t.name)}</h2>
    <p>Holds the groups <span class="mono">${t.groups.map(esc).join(', ')}</span>. Acts on ${t.processes} processes: starts ${t.initiates}, approves ${t.approves}.</p>
    <p><b>RACI.</b> ${rac.map(r => `${esc(r.area)} (${['R', 'A', 'C', 'I'].filter(k => r[k].includes(id)).join('')})`).join(', ') || 'None'}</p>
    <p><b>Works most with.</b> ${pairs.map(o => `${esc(tname(o.a === id ? o.b : o.a))} (${o.processes})`).join(', ') || 'No shared processes'}</p>
    <p><a class="ds-btn ds-btn--ghost" href="#opmodel">Close</a></p></article>`;
}

function render(arg = '') {
  const el = $('#v-opmodel');
  if (FUNCS.includes(arg)) fn = arg;
  const b = M.basis;
  el.innerHTML = `<section class="ds-hero hub-hero ds-sec--build"><span class="ds-eyebrow">Build · Operating model</span>
      <h1 class="ds-title">Who runs each process, and how the work is shared</h1>
      <p class="ds-lede">The process map grouped into the teams that run it: ${M.teams.length} teams across ${M.tiers.length} service tiers, where they overlap, who is responsible and accountable in each area, where duties must be split, and where agents help.</p></section>
    ${arg.startsWith('team:') ? teamDetail(arg.slice(5)) : ''}
    <div class="ds-callout ds-callout--warning"><b>How sure this is.</b> Teams group the delivered Workday security groups by role. Of ${b.links} links between a team and a process, ${b.links - b.inferred_links} come from Workday documentation and ${b.inferred_links} were inferred; ${b.areas_inferred} processes were placed in an area by their name. None is checked against a tenant yet, and documented approval chains have often been wrong against a real one, so treat this as the starting design and confirm it with the tenant's own routing.</div>
    <div class="ds-grid ds-grid--stats">
      ${statTile({ label: 'Teams', value: M.teams.length, note: `${M.tiers.length} service tiers` })}
      ${statTile({ label: 'Process areas', value: M.areas.length, note: `${new Set(M.areas.map(a => a.stream)).size} value streams` })}
      ${statTile({ label: 'Team pairs sharing work', value: M.overlaps.length, note: `${M.overlaps.reduce((s, o) => s + o.handoffs, 0)} hand-offs` })}
      ${statTile({ label: 'Start and approve in one group', value: M.sod.same_team.filter(s => s.same_group).length, note: 'segregation of duties' })}
    </div>
    <h2>Service tiers</h2><p class="desc">Work moves down this list only when the tier above can't finish it: self service first, then managers, partners for judgement, centres of excellence for policy, shared services for volume, and the systems team underneath all of them.</p>
    ${tiers()}
    <h2>Teams on the process map</h2>${grid()}
    <h2>Where teams overlap</h2>${overlaps()}
    <h2>RACI per process area</h2><p class="desc">Responsible: the teams that start most processes in the area. Accountable: the teams that approve them. Consulted: review and to-do steps, and smaller approvers. Informed: notification steps.</p>${raci()}
    <h2>Segregation of duties between teams</h2>${sod()}
    <h2>Where AI agents fit</h2>${agents()}`;
  el.querySelector('.opm-seg')?.addEventListener('click', e => {
    const f = e.target.closest('button')?.dataset.f;
    if (f) location.hash = 'opmodel/' + f;
  });
  if (arg.startsWith('team:')) el.querySelector('#opm-team')?.scrollIntoView({ block: 'start' });
}

async function open(arg) {
  const el = $('#v-opmodel');
  try { M = M || await load(); } catch (e) { el.innerHTML = `<p class="desc">Couldn't load the operating model (${esc(e.message)}). Reload the page to try again.</p>`; return; }
  render(arg || '');
}

registerView({ id: 'opmodel', label: 'Operating model', route: (arg) => { routed = true; return open(arg); } });
// Needs only its JSON, not DuckDB, so it renders as soon as it is opened (like the section overviews).
// core.js calls route() once the data has loaded; until then this listener renders the page, then steps aside.
let routed = false;
const now = () => { if (routed) return; const [v, arg] = decodeURIComponent(location.hash.slice(1)).split('/'); if (v === 'opmodel') open(arg); };
window.addEventListener('hashchange', now);
now();
