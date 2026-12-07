// OPM-001: the Operating model page (#opmodel). A layer on top of the process map: which teams run each process
// (delivered Workday security groups grouped into teams), where teams overlap, the service tiers, RACI per process
// area, segregation of duties between teams and where AI agents fit. Data: opmodel/operating_model.json, built by
// opmodel/build.py. Public page (SEC-003): roles and team names only, never people or tenant names.
// #opmodel/<HR|Finance|PSA> filters the team grid to one function. #opmodel/calendar opens the role task calendar
// (OPM-005): each team's recurring tasks, dated from assumptions a reader can change (explorer/view-opmodel-calendar.js).
import { guidedJourney } from './view-journeys.js';
import { landscapeForChain } from './view-business-systems.js';
import { $, esc, registerView } from './core.js';
import { insight, barList, statTile, badge } from '../design/dist/charts.mjs';
import { isWorkingDay, occurrences, when, cycleLayout, cycleBpmn, wrap } from './view-opmodel-calendar.js';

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

// ---- Role task calendar (OPM-005) ----
const MODE = { automate: ['good', 'Automate'], agent_assist: ['info', 'Agent assists'], human_only: ['warning', 'Human only'] };
const modeBadge = m => badge(...MODE[m]);
const STORE = 'opm-assumptions';
const today = new Date();
let cal = { y: today.getUTCFullYear(), m: today.getUTCMonth() + 1 };
let lens = 'month'; // OPM-008: month, team, persona, group or role
let monthView = 'timeline', monthScope = '';
function assumptions() {
  const a = Object.fromEntries(Object.entries(M.calendar.assumptions).filter(([k]) => !k.startsWith('_')).map(([k, v]) => [k, v.value]));
  try { Object.assign(a, JSON.parse(localStorage.getItem(STORE) || '{}')); } catch { /* ignore a bad saved value */ }
  return a;
}
const inFn = t => fn === 'All' || [fn, 'Cross-functional'].includes(team(t.team)?.function);
const MONTHS = Array.from({ length: 12 }, (_, i) => new Date(Date.UTC(2000, i, 1)).toLocaleString('en-GB', { month: 'long', timeZone: 'UTC' }));
const DAYNAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri'];

function assumptionForm(a) {
  const meta = M.calendar.assumptions;
  const field = (k) => {
    const v = a[k], m = meta[k];
    let input;
    if (k === 'holidays') input = `<input type="text" data-k="${k}" value="${esc(v.join(', '))}" placeholder="2027-01-01, 2027-12-25">`;
    else if (Array.isArray(v)) input = `<input type="text" data-k="${k}" data-list="month" value="${esc(v.join(', '))}">`;
    else if (k.endsWith('_weekday')) input = `<select data-k="${k}">${DAYNAMES.map(d => `<option${d === v ? ' selected' : ''}>${d}</option>`).join('')}</select>`;
    else if (k.endsWith('_month')) input = `<select data-k="${k}" data-num="1">${MONTHS.map((n, i) => `<option value="${i + 1}"${i + 1 === v ? ' selected' : ''}>${n}</option>`).join('')}</select>`;
    else input = `<input type="number" min="1" max="${k === 'payroll_pay_day' ? 31 : 15}" data-k="${k}" data-num="1" value="${esc(v)}">`;
    return `<label class="opm-field"><span>${esc(m.label)}</span>${input}<small>Moves: ${esc(m.drives)}</small></label>`;
  };
  return `<details class="opm-more" id="opm-assume"><summary>Your calendar: change the assumptions and every date below moves</summary>
    <div class="opm-fields">${Object.keys(meta).filter(k => !k.startsWith('_')).map(field).join('')}</div>
    <p><button class="ds-btn ds-btn--ghost" type="button" id="opm-reset">Back to the defaults</button>
    <span class="desc">Kept in this browser only. Lists are months as numbers, such as 6, 12.</span></p>
    <p class="desc" id="opm-assume-note" role="status"></p></details>`;
}

function agenda(occ) {
  const byDay = new Map();
  const first = `${cal.y}-${String(cal.m).padStart(2, '0')}-01`;
  for (const o of occ) { const k = o.task.at.anchor === 'month' ? 'month' : (o.start < first ? first : o.start); byDay.set(k, [...(byDay.get(k) || []), o]); }
  const fmtDay = d => d === 'month' ? 'Through the month' : new Date(d + 'T00:00:00Z').toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' });
  const rows = [...byDay.entries()].sort(([p], [q]) => (p === 'month' ? -1 : q === 'month' ? 1 : 0)).map(([d, os]) => `<tr><th scope="row" class="opm-day">${esc(fmtDay(d))}</th><td><ul class="opm-agenda">${os.map(o => `<li>
    <a href="#opmodel/task:${esc(o.task.id)}">${esc(o.task.title)}</a> ${modeBadge(o.task.mode)}
    <small>${esc(tname(o.task.team))}${o.end !== o.start && o.task.at.anchor !== 'month' ? ` · until ${esc(fmtDay(o.end))}` : ''}${o.period !== `${cal.y}-${String(cal.m).padStart(2, '0')}` ? ` · for ${esc(o.period)}` : ''}</small></li>`).join('')}</ul></td></tr>`).join('');
  return `<div class="ds-table-wrap"><table class="ds-table opm-cal"><tbody>${rows || '<tr><td>No dated tasks match this selection.</td></tr>'}</tbody></table></div>
    <p class="desc">Daily tasks show on the first working day only.</p>`;
}

function monthCalendar(a) {
  const allTasks = M.calendar.tasks.filter(inFn);
  const [kind, id] = monthScope.split(':');
  const personaTasks = kind === 'persona' ? per(id)?.tasks : null;
  const matching = allTasks.filter(t => kind === 'team' ? t.team === id : !personaTasks || personaTasks.includes(t.id));
  if (!matching.length) monthScope = '';
  const tasks = monthScope ? matching : allTasks;
  const occ = occurrences(tasks, a, cal.y, cal.m);
  const options = (kind, entries) => entries.map(([key, name]) => {
    const value = `${kind}:${key}`;
    return `<option value="${esc(value)}"${value === monthScope ? ' selected' : ''}>${esc(name)}</option>`;
  }).join('');
  const teams = [...new Set(allTasks.map(t => t.team))].map(id => [id, tname(id)]).sort((p, q) => p[1].localeCompare(q[1]));
  const taskIds = new Set(allTasks.map(t => t.id));
  const personas = M.calendar.lenses.personas.filter(p => p.tasks.some(id => taskIds.has(id))).map(p => [p.id, p.name]);
  const events = tasks.filter(t => t.at.anchor === 'event');
  return `<h3>${esc(MONTHS[cal.m - 1])} ${cal.y}</h3>
    <div class="opm-cal-head">
      <div class="ds-segmented opm-month-view" role="group" aria-label="Monthly calendar view">
        ${[['timeline', 'Timeline'], ['agenda', 'Agenda']].map(([key, name]) => `<button type="button" data-month-view="${key}" aria-pressed="${monthView === key}">${name}</button>`).join('')}
      </div>
      <label>Month <select id="opm-month">${MONTHS.map((n, i) => `<option value="${i + 1}"${i + 1 === cal.m ? ' selected' : ''}>${n}</option>`).join('')}</select></label>
      <label>Year <input id="opm-year" type="number" min="2000" max="2100" value="${cal.y}"></label>
      <label>Show <select id="opm-month-scope"><option value="">All teams and personas</option><optgroup label="Teams">${options('team', teams)}</optgroup><optgroup label="Personas">${options('persona', personas)}</optgroup></select></label>
    </div>
    ${monthView === 'timeline' ? timeline(occ, a) : agenda(occ)}
    ${events.length ? `<details class="opm-more"><summary>Tasks triggered by an event (${events.length})</summary><ul>${events.map(t => `<li>${taskLink(t)} · ${esc(tname(t.team))}</li>`).join('')}</ul></details>` : ''}`;
}

/** Date columns show the visible portion of each occurrence, including either end of a month boundary. */
function timeline(occ, a) {
  const days = new Date(Date.UTC(cal.y, cal.m, 0)).getUTCDate();
  const period = `${cal.y}-${String(cal.m).padStart(2, '0')}`;
  const day = (date, edge) => date.slice(0, 7) === period ? Number(date.slice(-2)) : edge;
  const formatDate = d => new Date(d + 'T00:00:00Z').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
  const daily = occ.filter(o => o.task.at.anchor === 'daily');
  const dated = occ.filter(o => o.task.at.anchor !== 'daily');
  const listed = new Set(M.calendar.cycles.map(c => c.id));
  const lanes = M.calendar.cycles.map(c => ({ name: c.name, id: c.id, items: dated.filter(o => o.task.cycles.includes(c.id)) }));
  lanes.push({ name: 'Other scheduled work', items: dated.filter(o => !o.task.cycles.some(id => listed.has(id))) });
  const dates = Array.from({ length: days }, (_, i) => new Date(Date.UTC(cal.y, cal.m - 1, i + 1)));
  const background = dates.map((d, i) => `<span class="opm-time-day${isWorkingDay(d, a.holidays) ? '' : ' opm-time-off'}" style="grid-column:${i + 1}" aria-hidden="true"></span>`).join('');
  const rangeLabel = o => o.start === o.end ? formatDate(o.start) : `${formatDate(o.start)} to ${formatDate(o.end)}`;
  const row = ({ name, id, items }) => {
    const trackEnds = [];
    const entries = items.map(o => {
      const start = day(o.start, 1), end = day(o.end, days);
      const track = trackEnds.findIndex(last => last < start);
      const index = track < 0 ? trackEnds.length : track;
      trackEnds[index] = end;
      const t = o.task, human = t.mode === 'human_only';
      const label = `${t.title} · ${tname(t.team)} · ${rangeLabel(o)} · ${MODE[t.mode][1]}`;
      return `<a class="opm-time-task opm-time-task--${esc(t.mode)}" href="#opmodel/task:${esc(t.id)}" style="grid-column:${start}/${end + 1};grid-row:${index + 1}" title="${esc(label)}" aria-label="${esc(label)}">${start === end ? `<span aria-hidden="true">${human ? '◆' : '•'}</span>` : `<span>${human ? '◆ ' : ''}${esc(t.title)}</span>`}</a>`;
    }).join('');
    return `<div class="opm-time-row">
      <h4>${id ? `<a href="#opmodel/cycle:${esc(id)}">${esc(name)}</a>` : esc(name)}</h4>
      <div class="opm-time-track" style="--tracks:${trackEnds.length}">${background}${entries}</div></div>`;
  };
  return `
    ${dated.length ? `<p class="opm-time-legend"><span>• One day</span><span>━ Date range</span><span>◆ Human only</span><span>Shading shows non-working days.</span></p>
    <div class="opm-time-scroll" role="region" aria-label="Monthly timeline by operating cycle" tabindex="0">
      <div class="opm-time" style="--days:${days}">
        <div class="opm-time-row opm-time-header" aria-hidden="true"><span>Operating cycle</span><div class="opm-time-track">
          ${dates.map(d => `<span${isWorkingDay(d, a.holidays) ? '' : ' class="opm-time-off"'}>${d.getUTCDate()}</span>`).join('')}
        </div></div>
        ${lanes.filter(l => l.items.length).map(row).join('')}
      </div>
    </div>` : '<p class="desc">No dated cycle tasks match this selection.</p>'}
    ${daily.length ? `<details class="opm-more"><summary>Daily tasks (${daily.length})</summary><ul>${daily.map(({ task }) => `<li>${taskLink(task)} ${modeBadge(task.mode)} · ${esc(tname(task.team))}</li>`).join('')}</ul></details>` : ''}`;
}

// ---- Lenses (OPM-008): one set of tasks seen by month, team, security group or business role ----
const LENSES = [['month', 'By month'], ['team', 'By team'], ['persona', 'By persona'], ['group', 'By security group'], ['role', 'By business role']];
const per = id => M.calendar.lenses.personas.find(p => p.id === id);
const personasOf = pred => M.calendar.lenses.personas.filter(pred);
const personaLink = p => `<a class="pill" href="#opmodel/persona:${esc(p.id)}">${esc(p.name)}</a>`;
const grp = s => M.calendar.lenses.groups.find(g => g.slug === s);
const rol = s => M.calendar.lenses.roles.find(r => r.slug === s);
const groupLink = g => `<a class="pill" href="#opmodel/group:${esc(g.slug)}" title="${g.in_map === false ? 'Assumed from the team: the map does not link this group to these processes' : 'The map links this group to the task\'s business processes'}">${esc(g.name)}${g.in_map === false ? ' (assumed)' : ''}</a>`;
const roleLink = t => `<a href="#opmodel/role:${esc(t.role_slug)}">${esc(t.role)}</a>`;
const taskLink = t => `<a href="#opmodel/task:${esc(t.id)}">${esc(t.title)}</a>`;

/** Which months of cal.y each task falls in (a task spanning two months counts in both). */
function monthsOf(tasks, a) {
  const by = new Map(tasks.map(t => [t.id, new Set()]));
  for (let m = 1; m <= 12; m++) for (const o of occurrences(tasks, a, cal.y, m)) by.get(o.task.id)?.add(m);
  for (const t of tasks) if (t.at.anchor === 'event') by.set(t.id, null);
  return by;
}

function lensRows(tasks) {
  if (lens === 'team') return [...new Set(tasks.map(t => t.team))].map(id => ({ key: id, name: tname(id), href: `#opmodel/team:${id}`, sub: team(id)?.function || '', tasks: tasks.filter(t => t.team === id) }))
    .sort((p, q) => p.sub.localeCompare(q.sub) || p.name.localeCompare(q.name));
  if (lens === 'persona') return M.calendar.lenses.personas.map(p => ({ key: p.id, name: p.name, href: `#opmodel/persona:${p.id}`, sub: p.teams.map(tname).join(', '), tasks: tasks.filter(t => p.tasks.includes(t.id)) })).filter(r => r.tasks.length);
  if (lens === 'group') return M.calendar.lenses.groups.map(g => ({ key: g.slug, name: g.name, href: `#opmodel/group:${g.slug}`, sub: g.teams.map(tname).join(', '), tasks: tasks.filter(t => g.tasks.includes(t.id)) })).filter(r => r.tasks.length);
  return M.calendar.lenses.roles.map(r => ({ key: r.slug, name: r.name, href: `#opmodel/role:${r.slug}`, sub: r.teams.map(tname).join(', '), tasks: tasks.filter(t => r.tasks.includes(t.id)) })).filter(r => r.tasks.length);
}

/** The macro view: one row per team, group or role, one column per month, the number of tasks that fall in it. */
function yearGrid(a) {
  const tasks = M.calendar.tasks.filter(inFn), mo = monthsOf(tasks, a), rows = lensRows(tasks);
  const cell = (r, m) => { const n = r.tasks.filter(t => mo.get(t.id)?.has(m)).length; return `<td class="opm-yr${m === cal.m ? ' opm-yr-now' : ''}">${n ? `<button type="button" class="opm-yr-n" data-m="${m}" data-scope="${lens}" data-key="${esc(r.key)}" style="--n:${Math.min(1, n / 8)}" title="${esc(r.name)}: ${n} tasks in ${esc(MONTHS[m - 1])}">${n}</button>` : ''}</td>`; };
  const head = `<tr><th scope="col">${esc(LENSES.find(l => l[0] === lens)[1].replace('By ', ''))}</th>${MONTHS.map((n, i) => `<th scope="col" class="opm-yr${i + 1 === cal.m ? ' opm-yr-now' : ''}">${esc(n.slice(0, 3))}</th>`).join('')}<th scope="col">On an event</th></tr>`;
  const body = rows.map(r => `<tr><th scope="row"><a href="${esc(r.href)}">${esc(r.name)}</a><small>${esc(r.sub)}</small></th>${MONTHS.map((_, i) => cell(r, i + 1)).join('')}
    <td class="opm-yr">${r.tasks.filter(t => mo.get(t.id) === null).length || ''}</td></tr>`).join('');
  return `<p class="desc">The year at a glance for ${cal.y}: how many recurring tasks each ${{ team: 'team', persona: 'persona', group: 'security group', role: 'business role' }[lens]} has in each month. Pick a number to open that month; pick a name to see its tasks, the process steps it does and the domains it needs.</p>
    <div class="ds-table-wrap"><table class="ds-table opm-year"><thead>${head}</thead><tbody>${body}</tbody></table></div>`;
}

function lensBar() {
  return `<div class="ds-segmented opm-lens" role="group" aria-label="Look at the work">${LENSES.map(([k, l]) => `<button type="button" data-lens="${k}" aria-pressed="${lens === k}">${esc(l)}</button>`).join('')}</div>
    ${lens === 'month' ? '' : `<div class="opm-cal-head"><label>Year <input id="opm-year" type="number" min="2000" max="2100" value="${cal.y}"></label></div>`}`;
}

/** A 12-month strip for one task list: the months each task falls in. */
function taskYear(tasks, a) {
  const mo = monthsOf(tasks, a);
  return `<div class="ds-table-wrap"><table class="ds-table opm-year"><thead><tr><th scope="col">Task</th>${MONTHS.map(n => `<th scope="col" class="opm-yr">${esc(n.slice(0, 1))}</th>`).join('')}<th scope="col">When</th></tr></thead><tbody>
    ${tasks.map(t => `<tr><th scope="row">${taskLink(t)}<small>${esc(tname(t.team))}</small></th>${MONTHS.map((_, i) => `<td class="opm-yr">${mo.get(t.id)?.has(i + 1) ? '<span class="opm-yr-dot" aria-label="yes">●</span>' : ''}</td>`).join('')}<td><small>${esc(when(t, a))}</small></td></tr>`).join('')}
    </tbody></table></div>`;
}

function stepsList(steps) {
  return steps.length ? `<ul>${steps.map(x => `<li><a href="#flows/bp:${esc(x.bp_id)}:${esc(x.id)}">${esc(x.name)}</a> <small class="desc">in <a href="#flows/bp:${esc(x.bp_id)}">${esc(x.bp)}</a></small></li>`).join('')}</ul>`
    : '<p class="desc">The map has no business process step in this group\'s lane for these tasks: the work is Workday tasks, reports and steps outside Workday.</p>';
}

function groupDetail(slugId, a) {
  const g = grp(slugId);
  if (!g) return '';
  const ts = M.calendar.tasks.filter(t => g.tasks.includes(t.id));
  const doms = [...new Set(ts.flatMap(t => t.domains))];
  return `<article class="ds-card opm-detail" id="opm-lensdetail"><span class="ds-eyebrow">Security group · ${g.teams.map(id => `<a href="#opmodel/team:${esc(id)}">${esc(tname(id))}</a>`).join(', ')}</span>
    <h2>${esc(g.name)}</h2>
    <p><b>Business roles.</b> ${[...new Map(ts.map(t => [t.role_slug, t])).values()].map(roleLink).join(', ')}</p>
    <p><b>Personas who hold it.</b> ${personasOf(p => p.groups.some(x => x.slug === g.slug)).map(personaLink).join(' ') || '<span class="desc">None of the named personas</span>'}</p>
    <h3>Through the year</h3>${taskYear(ts, a)}
    <h3>Business process steps in this group's lane (L5)</h3>${stepsList(g.steps)}
    <h3>Security domains the tasks need</h3><p>${doms.map(d => `${domLink(d)}${g.typical_domains.includes(d) ? '' : ' <small class="desc">(not in this group\'s usual domains)</small>'}`).join(' ') || '<span class="desc">None named</span>'}</p>
    <p><a class="ds-btn ds-btn--ghost" href="#opmodel/calendar">Close</a></p></article>`;
}

function roleDetail(slugId, a) {
  const r = rol(slugId);
  if (!r) return '';
  const ts = M.calendar.tasks.filter(t => r.tasks.includes(t.id));
  const steps = ts.flatMap(t => t.processes.flatMap(p => p.steps.filter(x => x.mine).map(x => ({ ...x, bp_id: p.bp_id, bp: p.name }))));
  return `<article class="ds-card opm-detail" id="opm-lensdetail"><span class="ds-eyebrow">Business role · ${r.teams.map(id => `<a href="#opmodel/team:${esc(id)}">${esc(tname(id))}</a>`).join(', ')}</span>
    <h2>${esc(r.name)}</h2>
    <p><b>Through the security groups.</b> ${r.groups.map(groupLink).join(' ')}</p>
    <p><b>Personas.</b> ${personasOf(p => p.roles.includes(r.slug)).map(personaLink).join(' ') || '<span class="desc">None of the named personas</span>'}</p>
    <h3>Through the year</h3>${taskYear(ts, a)}
    <h3>Business process steps this role does (L5)</h3>${stepsList([...new Map(steps.map(x => [x.bp_id + x.id, x])).values()])}
    <p><a class="ds-btn ds-btn--ghost" href="#opmodel/calendar">Close</a></p></article>`;
}

function personaDetail(id, a) {
  const p = per(id);
  if (!p) return '';
  const ts = M.calendar.tasks.filter(t => p.tasks.includes(t.id)), held = new Set(p.groups.map(g => g.name.toLowerCase()));
  const steps = ts.flatMap(t => t.processes.flatMap(pr => pr.steps.filter(x => held.has(x.lane.toLowerCase())).map(x => ({ ...x, bp_id: pr.bp_id, bp: pr.name }))));
  const c = p.conflicts, issues = [
    ...c.approves_own.map(x => `<li>Does <a href="#opmodel/task:${esc(x.task)}">${esc(byId()[x.task].title)}</a> and also holds a group of <a href="#opmodel/team:${esc(x.approver)}">${esc(tname(x.approver))}</a>, the team that approves it: someone else must approve when this persona did the work.</li>`),
    ...c.toxic_pairs.map(x => `<li>Its teams carry both sides of the toxic pair <b>${esc(x.label)}</b> (${esc(x.rule)}).</li>`)];
  return `<article class="ds-card opm-detail" id="opm-lensdetail"><span class="ds-eyebrow">Persona · ${p.teams.map(id2 => `<a href="#opmodel/team:${esc(id2)}">${esc(tname(id2))}</a>`).join(', ')}</span>
    <h2>${esc(p.name)}</h2><p>${esc(p.about)}</p>
    <p><b>Holds the security groups.</b> ${p.groups.map(g => groupLink(g)).join(' ')}</p>
    <p><b>Business roles it covers.</b> ${p.roles.map(r => `<a href="#opmodel/role:${esc(r)}">${esc(rol(r)?.name || r)}</a>`).join(', ')}</p>
    ${p.cycles.length ? `<p><b>Takes part in.</b> ${p.cycles.map(cid => `<a href="#opmodel/cycle:${esc(cid)}">${esc(M.calendar.cycles.find(x => x.id === cid)?.name || cid)}</a>`).join(', ')}</p>` : ''}
    <h3>Separation of duties</h3>${issues.length ? `<ul class="opm-issues">${issues.join('')}</ul>` : '<p class="desc">No clash found: this persona never holds a group of the team that approves its own tasks, and its teams do not carry both sides of a toxic pair.</p>'}
    <h3>Through the year</h3>${taskYear(ts, a)}
    <h3>Business process steps in its groups' lanes (L5)</h3>${stepsList([...new Map(steps.map(x => [x.bp_id + x.id, x])).values()])}
    <p><a class="ds-btn ds-btn--ghost" href="#opmodel/lenses">Close</a></p></article>`;
}

/** Task detail drill-down: each business process from value chain (L1) to its steps (L5), marking the steps in this task's groups' lanes. */
function drill(t) {
  if (!t.processes.length) return '';
  return `<h3>Drill down: value chain to step</h3><ol class="opm-drill">${t.processes.map(p => `<li><div class="opm-crumbs">
    ${p.l1 ? `<a href="#flows/l1:${esc(p.l1)}"><small>L1</small> ${esc(p.l1_name)}</a> › <a href="#flows/l2:${esc(p.l2)}"><small>L2</small> ${esc(p.l2_name)}</a> › ` : ''}<a href="#flows/bp:${esc(p.bp_id)}"><small>L3</small> ${esc(p.name)}</a> › <a href="#flows/bp:${esc(p.bp_id)}"><small>L4</small> flow</a></div>
    <ul class="opm-steps">${p.steps.map(x => `<li class="${x.mine ? 'opm-mine' : ''}"><a href="#flows/bp:${esc(p.bp_id)}:${esc(x.id)}"><small>L5</small> ${esc(x.name)}</a> <small class="desc">${x.auto ? 'system' : esc(x.lane || 'no lane')}${x.mine ? ' · this task\'s group' : ''}</small></li>`).join('')}</ul></li>`).join('')}</ol>`;
}

const WD_KIND = { task: 'Workday task', setup: 'Workday set-up task', report: 'Workday report' };
const domLink = d => `<a class="pill" href="#security/${encodeURIComponent(d)}">${esc(d)}</a>`;
/** OPM-007: one Workday task, set-up task or report, with the security domain that secures it and whether the task's groups usually hold it. */
function wdItem(w) {
  const dom = w.domain ? ` <small class="desc">domain ${domLink(w.domain)}${w.group_has_domain ? '' : ' · not in the usual domains of the groups named here, so check their access'}</small>` : '';
  return `<li><span class="opm-where opm-w-wd">${WD_KIND[w.kind]}</span> ${esc(w.name)}${dom}</li>`;
}

function sopTable(a, tasks = M.calendar.tasks.filter(inFn)) {
  const row = t => `<tr><td><a href="#opmodel/task:${esc(t.id)}">${esc(t.title)}</a><small class="opm-why">${esc(t.why)}</small></td>
    <td>${esc(t.role)}<small class="opm-why">${esc(tname(t.team))}</small></td><td>${esc(when(t, a))}</td>
    <td>${t.processes.map(p => `<a class="mono" href="#flows/bp:${esc(p.bp_id)}">${esc(p.name)}</a>`).join(', ') || `<span class="desc">${t.workday.map(w => esc(w.name)).join(', ')}</span>`}</td>
    <td>${t.blueprint.map(b => esc(b.id)).join(', ') || '<span class="desc">None yet</span>'}</td><td>${modeBadge(t.mode)}</td></tr>`;
  return `<div class="ds-table-wrap"><table class="ds-table"><thead><tr><th>Task and why</th><th>Role and team</th><th>When</th><th>Workday business processes</th><th>Blueprint</th><th>Agent fit</th></tr></thead>
    <tbody>${tasks.map(row).join('')}</tbody></table></div>`;
}

function taskDetail(id, a, inline = false) {
  const t = M.calendar.tasks.find(x => x.id === id);
  if (!t) return '';
  const li = xs => xs.length ? `<ul>${xs.join('')}</ul>` : '<p class="desc">None</p>';
  return `<article class="ds-card opm-detail" id="opm-task"><span class="ds-eyebrow">${esc(tname(t.team))} · ${esc(when(t, a))}</span>
    ${inline ? '' : `<h2>${esc(t.title)}</h2>`}
    <p><b>Why.</b> ${esc(t.why)}</p>
    <p><b>Personas.</b> ${personasOf(p => p.tasks.includes(t.id)).map(personaLink).join(' ') || '<span class="desc">None of the named personas</span>'}</p>
    <p><b>Who.</b> ${roleLink(t)} in <a href="#opmodel/team:${esc(t.team)}">${esc(tname(t.team))}</a>, through the Workday security groups ${t.groups.map(groupLink).join(' ')}</p>
    ${t.cycles.length ? `<p><b>Part of.</b> ${t.cycles.map(c => `<a href="#opmodel/cycle:${esc(c)}">${esc(M.calendar.cycles.find(x => x.id === c)?.name || c)}</a>`).join(', ')}</p>` : ''}
    ${t.id === 'integration_watch' ? '<p><a href="#flows/integrations">Explore integration steps and runs</a> · <a href="#health/HC-I-001">Review the integration failure check</a></p>' : ''}
    <h3>Activities</h3>
    <ol class="opm-acts">${[
      ...(t.mode !== 'human_only' ? [`<li><span class="opm-where opm-w-agent">Agent</span> ${esc(t.agent)}</li>`] : []),
      ...t.processes.map(p => `<li><span class="opm-where opm-w-wd">Workday</span> ${p.autonomy === 'rule_completed' ? 'Rule completes' : 'Run or approve'} the business process <a href="#flows/bp:${esc(p.bp_id)}">${esc(p.name)}</a>${p.l2_name ? ` <small class="desc">(${esc(p.l2_name)})</small>` : ''}</li>`),
      ...t.workday.filter(w => w.kind !== 'report').map(wdItem),
      ...t.workday.filter(w => w.kind === 'report').map(wdItem),
      ...t.manual.map(m => `<li><span class="opm-where opm-w-man">Outside Workday</span> ${esc(m)}</li>`)].join('')}</ol>
    ${drill(t)}
    <p><b>Agent fit.</b> ${modeBadge(t.mode)} ${esc(t.mode_why)}</p>
    <p><b>What an agent does.</b> ${esc(t.agent)}</p>
    ${t.redesign ? `<p><b>Redesign.</b> ${esc(t.redesign)}</p>` : ''}
    <h3>In Workday</h3>
    ${t.processes.length ? '' : '<p class="desc">No business process: this work is done through Workday tasks, so nothing routes it for approval and the controls below carry the weight.</p>'}
    ${t.processes.length ? li(t.processes.map(p => `<li>Business process <a href="#flows/bp:${esc(p.bp_id)}">${esc(p.name)}</a> <small class="desc">autonomy: ${esc(p.autonomy.replace('_', ' '))}${p.start_and_approve ? ' · one group can start and approve it' : ''}</small></li>`)) : ''}
    <p><b>Tasks and reports.</b> ${t.workday.map(w => `${esc(w.name)} <small class="desc">(${esc(WD_KIND[w.kind].replace('Workday ', ''))})</small>`).join(', ') || 'None'}</p>
    <p><b>Security domains.</b> ${t.domains.map(domLink).join(' ') || 'None'}${t.domains_more ? ` and ${t.domains_more} more` : ''}</p>
    <h3>Controls</h3>
    ${li([...t.controls.map(c => `<li>${esc(c)}</li>`),
      ...(t.sod_note ? [`<li>Separation of duties: ${esc(t.sod_note)}</li>`] : []),
      ...(t.sod ? [`<li>Separation of duties: ${esc(t.sod.label)} (${esc(t.sod.rule)})</li>`] : []),
      ...(t.approver ? [`<li>Approved by: <a href="#opmodel/team:${esc(t.approver)}">${esc(tname(t.approver))}</a></li>`] : []),
      ...(t.consulted.length ? [`<li>Consulted in Workday: ${t.consulted.map(x => esc(tname(x))).join(', ')}</li>`] : []),
      ...(t.close_check ? [`<li>Close checklist task: ${esc(t.close_check.title)}</li>`] : [])])}
    <h3>In the blueprint</h3>
    ${li(t.blueprint.map(b => `<li><b>${esc(b.id)}</b> ${esc(b.title)} <small class="desc">${esc(b.status.replace('_', ' '))}</small></li>`))}
    ${inline ? '' : '<p><a class="ds-btn ds-btn--ghost" href="#opmodel/calendar">Close</a></p>'}</article>`;
}

// ---- End-to-end cycles (OPM-006): swimlane by team, SIPOC, RACI ----
const byId = () => Object.fromEntries(M.calendar.tasks.map(t => [t.id, t]));
const MODE_FILL = { automate: 'var(--good-soft, #e3f5e8)', agent_assist: 'var(--accent-soft, #e8f0fd)', human_only: 'var(--warn-soft, #fdf3e1)' };
function swimlane(c) {
  const L = cycleLayout(c, byId());
  const lanes = L.lanes.map((tm, i) => {
    const roles = [...new Set(L.boxes.filter(b => b.t.team === tm).map(b => b.t.role))];
    return `<rect x="0" y="${i * L.LH}" width="${L.W}" height="${L.LH}" class="opm-lane${i % 2 ? ' opm-lane--alt' : ''}"/>
      <text x="10" y="${i * L.LH + 26}" class="opm-lane-t">${esc(tname(tm))}</text>
      ${wrap(roles.join(', '), 28, 2).map((r, k) => `<text x="10" y="${i * L.LH + 44 + k * 14}" class="opm-lane-r">${esc(r)}</text>`).join('')}`;
  }).join('');
  const edges = L.edges.map(({ a, b, handoff }) => {
    const x1 = a.x + a.w, y1 = a.y + a.h / 2, x2 = b.x, y2 = b.y + b.h / 2, mx = (x1 + x2) / 2;
    return `<path d="M${x1},${y1} H${mx} V${y2} H${x2 - 6}" class="opm-edge${handoff ? ' opm-edge--hand' : ''}" marker-end="url(#opm-arrow)"/>`;
  }).join('');
  const boxes = L.boxes.map(({ t, x, y, w, h }, i) => {
    const wd = t.processes.length + t.workday.length, man = t.manual.length;
    return `<a href="#opmodel/task:${esc(t.id)}" class="opm-node"><title>${esc(t.title)}: ${esc(t.role)}. ${wd} Workday steps, ${man} outside Workday. ${esc(MODE[t.mode][1])}.</title>
      <rect x="${x}" y="${y}" width="${w}" height="${h}" rx="8" fill="${MODE_FILL[t.mode]}" class="opm-box${t.mode === 'automate' ? ' opm-box--auto' : ''}"/>
      <text x="${x + 8}" y="${y + 15}" class="opm-box-n">${i + 1}</text>
      ${wrap(t.title, 19, 4).map((l, k) => `<text x="${x + 22}" y="${y + 15 + k * 13}" class="opm-box-t">${esc(l)}</text>`).join('')}
      <text x="${x + 8}" y="${y + h - 8}" class="opm-box-m">Workday ${wd} · Manual ${man}</text></a>`;
  }).join('');
  return `<div class="ds-table-wrap opm-swim"><svg viewBox="0 0 ${L.W} ${L.H}" width="${L.W}" height="${L.H}" role="group" aria-label="${esc(c.name)} as a swimlane: ${L.lanes.length} teams, ${c.tasks.length} tasks">
    <defs><marker id="opm-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="opm-arrowhead"/></marker></defs>
    ${lanes}${edges}${boxes}</svg></div>
    <p class="desc">Numbered in the order the work happens. Box colour is the agent fit (${Object.entries(MODE).map(([k, v]) => v[1].toLowerCase()).join(', ')}). A heavy line is a hand-off between teams. Each box counts its steps in Workday and its activities outside Workday; click it for the procedure.</p>`;
}
function sipoc(c, ids = byId()) {
  const col = (h, xs) => `<td><b>${h}</b><ul>${xs.map(x => `<li>${esc(x)}</li>`).join('')}</ul></td>`;
  return `<div class="ds-table-wrap"><table class="ds-table opm-sipoc"><tbody><tr>${col('Suppliers', c.sipoc.suppliers)}${col('Inputs', c.sipoc.inputs)}
    ${col('Process', c.tasks.map(id => ids[id].title))}${col('Outputs', c.sipoc.outputs)}${col('Customers', c.sipoc.customers)}</tr></tbody></table></div>`;
}
function cycleRaci(c, ids = byId()) {
  const ts = c.tasks.map(id => ids[id]);
  const cols = [...new Set(ts.flatMap(t => [t.team, t.approver, ...t.consulted, ...t.informed]).filter(Boolean))];
  const cell = (t, tm) => [t.team === tm ? 'R' : '', (t.approver || t.team) === tm ? 'A' : '', t.consulted.includes(tm) ? 'C' : '', t.informed.includes(tm) ? 'I' : ''].join('');
  return `<div class="ds-table-wrap"><table class="ds-table opm-raci"><thead><tr><th>Task</th>${cols.map(tm => `<th>${esc(tname(tm))}</th>`).join('')}</tr></thead>
    <tbody>${ts.map(t => `<tr><td><a href="#opmodel/task:${esc(t.id)}">${esc(t.title)}</a></td>${cols.map(tm => `<td class="mono">${cell(t, tm)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>
    <p class="desc">R: the team that does it. A: the team that signs it off (the doer when no one else is named). C and I: teams the map's business process steps consult or notify.</p>`;
}
function cycleActions(c) {
  const tasks = byId();
  const rows = c.tasks.map(id => {
    const t = tasks[id];
    const processes = t.processes.map(p => `<li>Business process · <a href="#flows/bp:${esc(p.bp_id)}">${esc(p.name)}</a></li>`);
    const workday = t.workday.map(w => `<li>${esc(WD_KIND[w.kind])} · ${esc(w.name)}</li>`);
    return `<tr><th scope="row"><a href="#opmodel/task:${esc(t.id)}">${esc(t.title)}</a><small class="opm-why">${esc(t.role)}</small></th>
      <td>${t.manual.length ? `<ul>${t.manual.map(m => `<li>${esc(m)}</li>`).join('')}</ul>` : 'No outside activity listed.'}</td>
      <td><ul>${[...processes, ...workday].join('')}</ul></td></tr>`;
  });
  return `<h3 id="opm-action-heading">Business and Workday actions</h3>
    <p class="desc">Rows follow the swimlane order. Open a task for its SOP or select a business process to see its mapped steps. Actions in the same row belong to the same task. Confirm their sequence and configuration in your tenant.</p>
    <div class="ds-table-wrap" role="region" aria-labelledby="opm-action-heading" tabindex="0"><table class="ds-table opm-actions"><thead><tr>
      <th scope="col">Business task and owner</th><th scope="col">Work outside Workday</th><th scope="col">Workday processes, tasks and reports</th>
    </tr></thead><tbody>${rows.join('')}</tbody></table></div>`;
}

function cycleDetail(id) {
  const c = M.calendar.cycles.find(x => x.id === id);
  if (!c) return '';
  const architecture = c.id === 'payroll_cycle' ? 'payroll' : landscapeForChain[c.value_chain];
  return `<article class="ds-card opm-detail" id="opm-cycle"><span class="ds-eyebrow">End-to-end cycle · ${esc(c.apqc)}</span>
    <h2>${esc(c.name)}</h2>
    <p><b>Starts when</b> ${esc(c.trigger.charAt(0).toLowerCase() + c.trigger.slice(1))}. <b>Ends with</b> ${esc(c.outcome.charAt(0).toLowerCase() + c.outcome.slice(1))}. ${c.tasks.length} tasks across ${c.lanes.length} teams, ${c.handoffs} hand-offs, ${c.workday_steps} steps in Workday and ${c.manual_steps} outside it.
    ${c.value_chain ? `In the process map: <a href="#flows/l1:${esc(c.value_chain)}">${esc(c.value_chain_name)}</a>.` : ''}</p>
    <p><button class="ds-btn ds-btn--ghost" type="button" id="opm-bpmn" data-c="${esc(c.id)}">Download BPMN 2.0</button></p>
    ${architecture ? `<p><a href="#flows/systems:${esc(architecture)}">See the systems and interface hand-offs for this cycle</a></p>` : ''}
    <h3>Swimlane by team</h3><p class="desc">Follow the numbered tasks across teams. Select any task to open its standard operating procedure.</p>${swimlane(c)}
    ${cycleActions(c)}
    <h3>SIPOC</h3>${sipoc(c)}
    <h3>RACI</h3>${cycleRaci(c)}
    <p><a class="ds-btn ds-btn--ghost" href="#opmodel/calendar">Close</a></p></article>`;
}
function cycleCards() {
  return `<div class="opm-tiers">${M.calendar.cycles.map(c => `<a class="ds-card opm-cyc" href="#opmodel/cycle:${esc(c.id)}"><span class="ds-eyebrow">${esc(c.apqc)}${c.value_chain_name ? ` · ${esc(c.value_chain_name)}` : ''}</span>
    <h3>${esc(c.name)}</h3><p>${esc(c.trigger)}, to ${esc(c.outcome.charAt(0).toLowerCase() + c.outcome.slice(1))}.</p>
    <p class="opm-agent">${c.tasks.length} tasks · ${c.lanes.length} teams · ${c.handoffs} hand-offs · ${c.manual_steps} manual activities · ${c.by_mode.automate + c.by_mode.agent_assist} where agents help</p></a>`).join('')}</div>`;
}

function calendarSection(a) {
  const C = M.calendar, s = C.summary;
  return `<h2 id="opm-calendar">Role task calendar</h2>
    <p class="desc">Select a scheduled task to see who owns it, what they do in Workday and what happens outside it.</p>
    <nav class="ds-row" aria-label="Calendar guides"><a class="ds-btn ds-btn--primary" href="#opmodel/cycles">View cycle swimlanes</a>
    <a class="ds-btn" href="#opmodel/sops">Browse task SOPs</a></nav>
    <details class="opm-more"><summary>How to interpret this calendar</summary><p>${esc(C.note)}</p></details>
    <div class="ds-grid ds-grid--stats">
      ${statTile({ label: 'Recurring tasks', value: s.tasks, note: `${Object.keys(s.by_team).length} teams` })}
      ${statTile({ label: 'Automate', value: s.by_mode.automate, note: 'rule completed, exceptions to a person' })}
      ${statTile({ label: 'Agent assists', value: s.by_mode.agent_assist, note: 'agent prepares, a person decides' })}
      ${statTile({ label: 'Human only', value: s.by_mode.human_only, note: 'money, employment and filings' })}
      ${statTile({ label: 'Workday tasks', value: s.workday_items.task + s.workday_items.setup, note: `${s.workday_items.setup} set-up tasks; ${s.outside_bps} recurring tasks run with no business process` })}
    </div>
    ${assumptionForm(a)}
    <h3 id="opm-lenses">Look at the work</h3>${lensBar()}
    ${lens === 'month' ? monthCalendar(a) : yearGrid(a)}
    <h3 id="opm-cycles">End-to-end cycles</h3><p class="desc">The tasks joined into the cycles they belong to, each drawn as a swimlane by team with its SIPOC and RACI, and linked to the value chain in the <a href="#flows">process map</a>. Grouped by APQC Process Classification Framework category.</p>
    ${cycleCards()}
    <details class="opm-more" id="opm-sops"><summary>Every task as a standard operating procedure</summary>${sopTable(a)}</details>`;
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
    ${M.calendar.tasks.some(x => x.team === id) ? `<h3>Recurring tasks</h3>${sopTable(assumptions(), M.calendar.tasks.filter(x => x.team === id))}` : ''}
    <p><a class="ds-btn ds-btn--ghost" href="#opmodel">Close</a></p></article>`;
}

function render(arg = '') {
  const el = $('#v-opmodel');
  if (arg.startsWith('journey:') || arg === 'task:onboarding') {
    const stageHadFocus = el.querySelector('.journey')?.contains(document.activeElement);
    const route = arg === 'task:onboarding' ? 'journey:onboarding:hire' : arg;
    el.innerHTML = guidedJourney(route, M.calendar.tasks, id => taskDetail(id, assumptions(), true));
    if (stageHadFocus) el.querySelector('#journey-stage-title')?.focus();
    else el.scrollIntoView({ block: 'start' });
    return;
  }
  if (FUNCS.includes(arg)) fn = arg;
  if (arg === 'lenses' && lens === 'month') lens = 'persona';
  const b = M.basis;
  el.innerHTML = `<section class="ds-hero hub-hero ds-sec--build"><span class="ds-eyebrow">Build · Operating model</span>
      <h1 class="ds-title">Who runs each process, and how the work is shared</h1>
      <p class="ds-lede">The process map grouped into the teams that run it: ${M.teams.length} teams across ${M.tiers.length} service tiers, where they overlap, who is responsible and accountable in each area, where duties must be split, and where agents help.</p></section>
    ${arg.startsWith('team:') ? teamDetail(arg.slice(5)) : ''}${arg.startsWith('task:') ? taskDetail(arg.slice(5), assumptions()) : ''}${arg.startsWith('cycle:') ? cycleDetail(arg.slice(6)) : ''}${arg.startsWith('group:') ? groupDetail(arg.slice(6), assumptions()) : ''}${arg.startsWith('role:') ? roleDetail(arg.slice(5), assumptions()) : ''}${arg.startsWith('persona:') ? personaDetail(arg.slice(8), assumptions()) : ''}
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
    <h2>Where AI agents fit</h2>${agents()}
    <div id="opm-calwrap">${calendarSection(assumptions())}</div>`;
  wireCalendar(el);
  el.querySelector('.opm-seg')?.addEventListener('click', e => {
    const f = e.target.closest('button')?.dataset.f;
    if (f) location.hash = 'opmodel/' + f;
  });
  if (arg.startsWith('team:')) el.querySelector('#opm-team')?.scrollIntoView({ block: 'start' });
  if (arg.startsWith('task:')) el.querySelector('#opm-task')?.scrollIntoView({ block: 'start' });
  if (arg.startsWith('cycle:')) el.querySelector('#opm-cycle')?.scrollIntoView({ block: 'start' });
  if (/^(group|role|persona):/.test(arg)) el.querySelector('#opm-lensdetail')?.scrollIntoView({ block: 'start' });
  el.querySelector('#opm-bpmn')?.addEventListener('click', e => {
    const c = M.calendar.cycles.find(x => x.id === e.target.dataset.c);
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([cycleBpmn(c, byId(), tname)], { type: 'application/xml' }));
    a.download = `${c.id}.bpmn`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  });
  if (arg === 'calendar') el.querySelector('#opm-calendar')?.scrollIntoView({ block: 'start' });
  if (arg === 'sops') {
    const directory = el.querySelector('#opm-sops');
    directory.open = true;
    directory.querySelector('summary').focus({ preventScroll: true });
    directory.scrollIntoView({ block: 'start' });
  }
  if (arg === 'cycles') el.querySelector('#opm-cycles')?.scrollIntoView({ block: 'start' });
  if (arg === 'lenses') el.querySelector('#opm-lenses')?.scrollIntoView({ block: 'start' });
}

function wireCalendar(el) {
  const wrap = el.querySelector('#opm-calwrap');
  const redraw = (keepOpen = wrap.querySelector('#opm-assume')?.open) => { wrap.innerHTML = calendarSection(assumptions()); if (keepOpen) wrap.querySelector('#opm-assume').open = true; wireCalendar(el); };
  wrap.querySelector('.opm-month-view')?.addEventListener('click', e => {
    const view = e.target.closest('button')?.dataset.monthView;
    if (!view || view === monthView) return;
    monthView = view;
    redraw();
    wrap.querySelector(`[data-month-view="${view}"]`)?.focus();
  });
  wrap.querySelector('#opm-month-scope')?.addEventListener('change', e => {
    monthScope = e.target.value;
    redraw();
    wrap.querySelector('#opm-month-scope')?.focus();
  });
  wrap.querySelector('#opm-month')?.addEventListener('change', e => { cal.m = +e.target.value; redraw(); });
  wrap.querySelector('.opm-lens')?.addEventListener('click', e => { const k = e.target.closest('button')?.dataset.lens; if (k) { lens = k; redraw(); wrap.querySelector(`[data-lens="${k}"]`)?.focus(); } });
  wrap.querySelectorAll('.opm-yr-n').forEach(b => b.addEventListener('click', () => { cal.m = +b.dataset.m; lens = 'month'; monthScope = ['team', 'persona'].includes(b.dataset.scope) ? `${b.dataset.scope}:${b.dataset.key}` : ''; redraw(); wrap.querySelector('#opm-lenses')?.scrollIntoView({ block: 'start' }); }));
  wrap.querySelector('#opm-year')?.addEventListener('change', e => { const y = +e.target.value; if (y >= 2000 && y <= 2100) { cal.y = y; redraw(); } });
  wrap.querySelector('#opm-reset')?.addEventListener('click', () => { localStorage.removeItem(STORE); redraw(true); });
  wrap.querySelectorAll('#opm-assume [data-k]').forEach(inp => inp.addEventListener('change', () => {
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(STORE) || '{}'); } catch { /* start again */ }
    const k = inp.dataset.k, raw = inp.value.trim();
    let v = raw;
    if (k === 'holidays') v = raw.split(/[\s,]+/).filter(x => /^\d{4}-\d{2}-\d{2}$/.test(x));
    else if (inp.dataset.list) v = raw.split(/[\s,]+/).map(Number).filter(n => n >= 1 && n <= 12);
    else if (inp.dataset.num) v = Number(raw);
    const max = k.endsWith('_month') ? 12 : k === 'payroll_pay_day' ? 31 : 15;
    if ((inp.dataset.num && !(Number.isInteger(v) && v >= 1 && v <= max)) || (Array.isArray(v) && !v.length && k !== 'holidays')) {
      redraw(true); // put back the value in use, so the field never shows one the dates ignore
      wrap.querySelector('#opm-assume-note').textContent = `That value was not used: ${inp.closest('label').querySelector('span').textContent} takes ${inp.dataset.list ? 'months 1 to 12' : `1 to ${max}`}.`;
      return;
    }
    saved[k] = v;
    localStorage.setItem(STORE, JSON.stringify(saved));
    redraw(true);
  }));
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
