// PSA-002: who the worker is, what they may book time to, and how words or codes pick a project and task.
// Only the signed-in person's own assignments are candidates, plus internal projects (no customer, non_billable),
// which every worker may book to. Nothing here writes.
import { ActError } from '../../../mcp/act/engine.mjs';
import { words, mondayOf } from './parse.mjs';

/** The signed-in person's active employment, with PSA capacity and bill rate. */
export async function loadWorker(tx, actor) {
  const w = (await tx.query(`select e.id, e.worker_number, p.preferred_name as name,
      coalesce(wp.weekly_capacity_hours, 37.5)::float8 as weekly_capacity_hours, coalesce(wp.attributes, '{}') as attributes
    from employment e join person p on p.id = e.person_id left join worker_profile wp on wp.employment_id = e.id
    where e.person_id = $1 and e.status = 'active' order by e.is_primary desc, e.hire_date limit 1`, [actor.person_id])).rows[0];
  if (!w) throw new ActError('INPUT_INVALID', 'The signed-in person has no active employment, so there is nowhere to book time.');
  return { ...w, scheduled_day: Number(w.weekly_capacity_hours) / 5 };
}

/** Projects the worker may book to, each with its tasks and the words that name it. */
export async function loadOptions(tx, worker) {
  const projects = (await tx.query(`select pj.id, pj.code, pj.name, pj.status, pj.start_date, pj.end_date, pj.manager_person_id,
      pj.billing_type, c.name as customer, (pj.customer_id is null and pj.billing_type = 'non_billable') as internal,
      ra.task_id as assigned_task_id, ra.project_role_id, (ra.id is not null) as assigned
    from project pj left join customer c on c.id = pj.customer_id
    left join lateral (select * from resource_assignment r where r.project_id = pj.id and r.employment_id = $1
                       order by r.created_at, r.id limit 1) ra on true
    where ra.id is not null or (pj.customer_id is null and pj.billing_type = 'non_billable')
    order by pj.code`, [worker.id])).rows;
  const tasks = projects.length ? (await tx.query(`select t.id, t.project_id, t.name, t.closed_for_time, t.is_billable,
      ph.name as phase, ph.start_date, ph.end_date
    from project_task t left join project_phase ph on ph.id = t.phase_id
    where t.project_id = any($1) order by t.sort_order, t.name, t.id`, [projects.map((p) => p.id)])).rows : [];
  const last = projects.length ? (await tx.query(`select distinct on (project_id) project_id, task_id from time_entry
    where employment_id = $1 and task_id is not null and project_id = any($2) order by project_id, work_date desc, created_at desc, id`,
  [worker.id, projects.map((p) => p.id)])).rows : [];
  const lastTask = new Map(last.map((r) => [r.project_id, r.task_id]));
  return projects.map((p) => {
    const ts = tasks.filter((t) => t.project_id === p.id && !t.closed_for_time);
    return {
      ...p, tasks: ts, last_task_id: lastTask.get(p.id) ?? null,
      vocab: new Set([...words(`${p.code} ${p.name} ${p.customer ?? ''} ${p.internal ? 'internal' : ''}`), p.code.toLowerCase()]),
      label: `${p.code} ${p.name}${p.customer ? ` (${p.customer})` : ''}`,
    };
  });
}

const near = (a, b) => a === b || (a.length >= 4 && b.length >= 4 && (a.startsWith(b) || b.startsWith(a)));
const hits = (ws, vocab) => ws.filter((w) => [...vocab].some((v) => near(w, v))).length;
const taskWords = (t) => new Set(words(`${t.name} ${t.phase ?? ''}`));
const choice = (p, t) => ({ project_code: p.code, task: t?.name ?? null, label: t ? `${p.label}, ${t.name}` : p.label });

/** Pick the task: one the words name, else the assignment's task, else the one last booked, else the only one. */
function pickTask(p, ws, date) {
  const scored = p.tasks.map((t) => ({ t, n: hits(ws, taskWords(t)) })).filter((x) => x.n > 0);
  const best = Math.max(0, ...scored.map((x) => x.n));
  const named = scored.filter((x) => x.n === best);
  if (named.length === 1) return { task: named[0].t };
  if (named.length > 1) return { ambiguous: named.map((x) => x.t) };
  const byId = (id) => p.tasks.find((t) => t.id === id);
  if (p.assigned_task_id && byId(p.assigned_task_id)) return { task: byId(p.assigned_task_id) };
  if (p.last_task_id && byId(p.last_task_id)) return { task: byId(p.last_task_id) };
  if (p.tasks.length === 1) return { task: p.tasks[0] };
  const open = p.tasks.filter((t) => (!t.start_date || date >= iso(t.start_date)) && (!t.end_date || date <= iso(t.end_date)));
  if (open.length === 1) return { task: open[0] };
  return { task: null };
}
const iso = (d) => (d instanceof Date ? d.toISOString().slice(0, 10) : String(d).slice(0, 10));

/**
 * Match one piece of free text to a project and task among the options. Returns { project, task } or { needs_choice }.
 * A project code the worker is not assigned to is refused outright (NOT_AUTHORIZED), not offered as a choice.
 */
export async function matchPiece(tx, piece, options) {
  // A word shaped like a project code counts as one only if such a project exists ("covid-19" is just a word).
  const codes = [];
  for (const code of (piece.target.match(/\b[a-z]{2,5}-\d{2,5}\b/g) || []).map((c) => c.toUpperCase())) {
    if (options.some((p) => p.code === code)) codes.push(code);
    else if ((await tx.query(`select 1 from project where code = $1`, [code])).rows.length) await refuseProject(tx, code);
  }
  const ws = piece.words;
  // A project scores one point per word that names it, its customer or one of its tasks (each word counts once).
  const scored = options.map((p) => ({ p, n: codes.includes(p.code) ? 100 : hits(ws, new Set([...p.vocab, ...p.tasks.flatMap((t) => [...taskWords(t)])])) }));
  const best = Math.max(0, ...scored.map((x) => x.n));
  const top = scored.filter((x) => x.n > 0 && x.n === best).map((x) => x.p);
  const ask = (reason, opts) => ({ needs_choice: { text: piece.raw, reason, options: opts } });
  if (top.length === 0) {
    return ask(ws.length ? 'no_match' : 'no_project_named', options.flatMap((p) => (p.internal ? p.tasks.map((t) => choice(p, t)) : [choice(p)])));
  }
  if (top.length > 1) return ask('more_than_one_match', top.map((p) => choice(p)));
  const p = top[0];
  const t = pickTask(p, ws, piece.date);
  if (t.ambiguous) return ask('more_than_one_task', t.ambiguous.map((x) => choice(p, x)));
  if (p.internal && !t.task) return ask('which_internal_task', p.tasks.map((x) => choice(p, x)));
  return { project: p, task: t.task };
}

/** A project the worker named but may not book to: say whether it exists, without listing anything else about it. */
export async function refuseProject(tx, code) {
  const exists = (await tx.query(`select 1 from project where code = $1`, [code])).rows.length > 0;
  if (exists) throw new ActError('NOT_AUTHORIZED', `You are not assigned to ${code}, so you cannot book time to it. Ask its project manager to add you.`);
  throw new ActError('INPUT_INVALID', `There is no project ${code}.`);
}

/** Resolve one structured entry exactly: the project by code (own assignment or internal), the task by name. */
export async function matchStructured(tx, entry, options) {
  const code = String(entry.project_code).trim().toUpperCase();
  const p = options.find((o) => o.code === code);
  if (!p) await refuseProject(tx, code);
  let task = null;
  if (entry.task) {
    task = p.tasks.find((t) => t.name.toLowerCase() === entry.task.toLowerCase());
    if (!task) throw new ActError('INPUT_INVALID', `${p.code} has no open task "${entry.task}". Its tasks: ${p.tasks.map((t) => t.name).join(', ') || 'none'}.`);
  } else {
    const t = pickTask(p, [], entry.work_date);
    if (p.internal && !t.task) throw new ActError('INPUT_INVALID', `Say which internal task: ${p.tasks.map((t) => t.name).join(', ')}.`);
    task = t.task ?? null;
  }
  return { project: p, task };
}

/** Hours the worker already has on each day and week touched by the dates, and the state of those weeks. */
export async function loadBooked(tx, worker, dates) {
  const weeks = [...new Set(dates.map(mondayOf))];
  const rows = (await tx.query(`select work_date::text as d, sum(hours)::float8 as h from time_entry
    where employment_id = $1 and status <> 'rejected' and work_date >= $2::date and work_date <= ($3::date + 6)
    group by 1 order by 1`, [worker.id, weeks.slice().sort()[0], weeks.slice().sort().at(-1)])).rows;
  const sheets = (await tx.query(`select period_start::text as w, status, submitted_at from timesheet
    where employment_id = $1 and period_start = any($2::date[])`, [worker.id, weeks])).rows;
  // Time and submissions still waiting for a project manager live only in bp_instance.input.planned_changes.
  const pending = await loadPending(tx, worker);
  const day = Object.fromEntries(rows.map((r) => [r.d, r.h]));
  for (const [d, h] of Object.entries(pending.day)) if (weeks.includes(mondayOf(d))) day[d] = (day[d] ?? 0) + h;
  return {
    day,
    week: Object.fromEntries(weeks.map((w) => [w, Object.entries(day).filter(([d]) => mondayOf(d) === w).reduce((a, [, h]) => a + h, 0)])),
    sheets: Object.fromEntries(sheets.map((s) => [s.w, s])),
    pending_submissions: pending.weeks.filter((w) => weeks.includes(w)),
  };
}

/** Hours per day and submitted weeks that are routed to a person and not yet applied (Enter Time, this worker). */
export async function loadPending(tx, worker) {
  const rows = (await tx.query(`select c->>'table' as t, c->'row'->>'work_date' as d, (c->'row'->>'hours')::float8 as h,
      c->'row'->>'period_start' as w
    from bp_instance b cross join lateral jsonb_array_elements(coalesce(b.input->'planned_changes', '[]')) c
    where b.bp_type = 'enter_time' and b.subject_type = 'employment' and b.subject_id = $1 and b.status in ('draft', 'in_progress')`,
  [worker.id])).rows;
  const day = {};
  for (const r of rows.filter((x) => x.t === 'time_entry')) day[r.d] = (day[r.d] ?? 0) + r.h;
  return { day, weeks: [...new Set(rows.filter((x) => x.t === 'timesheet_submission').map((r) => r.w))].sort() };
}
