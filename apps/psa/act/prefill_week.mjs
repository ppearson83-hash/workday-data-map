// psa/prefill_week (PSA-013): build a worker's draft timesheet for one week from their assignments, and from calendar
// events when a calendar is connected, for the worker to confirm or correct. It is a step of Enter Time, so the policy
// row psa/enter_time (rule_completed, R-TIME-001) decides the route, exactly as for log_time.
//
//   - Assignments: each confirmed (hard) booking with forecast hours that week (resource_allocation) gets those hours,
//     less what the worker already has on that project that week, spread over the week's working days up to the
//     scheduled day. Only days up to as_of are filled; a part week gets the same share of the forecast.
//   - Calendar events ({ date, hours, title, project_code }) become drafts with source 'calendar' and count toward
//     the project's forecast. An event with no project of the worker's is left out with a warning. Forecast hours that
//     do not fit in the scheduled days are reported, not drafted; calendar time over the scheduled day goes to the PM.
//   - Nothing the worker already entered is changed: the command only adds drafts. Drafts are never submitted here;
//     the worker sends the week with psa/submit_timesheet.
//   - { week_of, remove: 'calendar' } removes every calendar draft of the week in one action: one time_draft_removal
//     row, whose trigger (blueprint/psa/migrations/0006) deletes them.
import { ActError } from '../../../mcp/act/engine.mjs';
import { mondayOf } from './parse.mjs';
import { loadWorker, loadOptions, loadBooked, loadPending } from './resolve.mjs';
import logTime, { asOfDate, refuseOtherWorker, round2 } from './log_time.mjs';

const addDays = (s, n) => { const d = new Date(`${s}T00:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
const iso = (d) => (d instanceof Date ? d.toISOString().slice(0, 10) : d == null ? null : String(d).slice(0, 10));
const quarter = (x) => Math.floor(x * 4 + 1e-9) / 4;

const EVENT = {
  type: 'object', required: ['date', 'hours', 'title'],
  properties: { date: { type: 'date' }, hours: { type: 'number', minimum: 0.25, maximum: 24 }, title: { type: 'string' }, project_code: { type: 'string' } },
};

/** Time entries in the week that are routed to a project manager and not yet applied (bp_instance planned_changes). */
async function loadPendingRows(tx, worker, start, end) {
  return (await tx.query(`select c->'row'->>'project_id' as project_id, (c->'row'->>'work_date') as work_date,
      (c->'row'->>'hours')::float8 as hours, c->'row'->>'source' as source, c->'row'->>'comment' as comment
    from bp_instance b cross join lateral jsonb_array_elements(coalesce(b.input->'planned_changes', '[]')) c
    where b.bp_type = 'enter_time' and b.subject_type = 'employment' and b.subject_id = $1 and b.status in ('draft', 'in_progress')
      and c->>'table' = 'time_entry' and (c->'row'->>'work_date')::date between $2 and $3`, [worker.id, start, end])).rows;
}

async function guardWeek(tx, worker, start) {
  const sheet = (await tx.query(`select status from timesheet where employment_id = $1 and period_start = $2`, [worker.id, start])).rows[0];
  if (sheet && ['submitted', 'approved'].includes(sheet.status))
    throw new ActError('INPUT_INVALID', `Your timesheet for the week of ${start} is already ${sheet.status}, so it cannot be pre-filled or changed. Ask your project manager to send it back first.`);
  if ((await loadPending(tx, worker)).weeks.includes(start))
    throw new ActError('INPUT_INVALID', `Your timesheet for the week of ${start} is waiting for your project manager, so it cannot be pre-filled or changed until they decide.`);
}

async function planRemoval(tx, worker, start, end, source) {
  const r = (await tx.query(`select count(*)::int as n, (array_agg(p.manager_person_id order by te.hours desc, p.code))[1] as pm
    from time_entry te left join project p on p.id = te.project_id
    where te.employment_id = $1 and te.status = 'draft' and te.source = $2 and te.work_date between $3 and $4`, [worker.id, source, start, end])).rows[0];
  const n = r.n;
  const pending = (await loadPendingRows(tx, worker, start, end)).filter((x) => x.source === source).length;
  if (!n && pending) throw new ActError('INPUT_INVALID', `Your ${pending} ${source} ${pending === 1 ? 'draft' : 'drafts'} in the week of ${start} are still waiting for your project manager, so they cannot be removed yet. Ask them to reject the request, or remove the drafts once it is approved.`);
  if (!n) throw new ActError('INPUT_INVALID', `You have no ${source} drafts in the week of ${start}, so there is nothing to remove.`);
  const warnings = pending ? [{ code: 'PENDING_NOT_REMOVED', message: `${pending} more ${source} ${pending === 1 ? 'draft is' : 'drafts are'} waiting for your project manager and ${pending === 1 ? 'is' : 'are'} not removed.` }] : [];
  return {
    subject_type: 'employment', subject_id: worker.id, effective_date: start,
    summary: `Remove ${n} ${source} draft ${n === 1 ? 'entry' : 'entries'} for ${worker.name}, week of ${start}`,
    reads: { removal: true, employment_id: worker.id, entry_count: n },
    approver: { role: 'Project Manager', person_id: r.pm ?? null },
    warnings,
    changes: [{ op: 'insert', table: 'time_draft_removal', row: { employment_id: worker.id, period_start: start, period_end: end, source, entry_count: n } }],
  };
}

export default {
  id: 'psa/prefill_week',
  // SEC-006: the billable value this write records, checked against ceilings.csv and the agent's daily ceiling.
  amount: (plan) => (plan.reads.entries ?? []).reduce((t, e) => t + Number(e.billable_value ?? 0), 0),
  policy_id: 'psa/enter_time',            // the Enter Time process: security/autonomy/commands.csv row psa/enter_time
  // AI-034: R-TIME-001's yes here records time; it does not approve it (PSA-004 approves separately).
  // Removing calendar drafts (remove mode) records a removal, so it says that instead.
  rule_completion: (plan) => plan?.reads?.removal
    ? { verb: 'Drafts removed', task_status: 'done', after: 'Nothing was submitted or approved.' }
    : { verb: 'Recorded as drafts', task_status: 'done', after: 'The worker confirms the week and sends it with submit_timesheet; approval follows separately.' },
  title: 'Pre-fill timesheet',
  bp_type: 'enter_time',
  event_prefix: 'time_entry',
  writes: ['time_entry', 'time_draft_removal'],
  input_schema: {
    type: 'object',
    properties: {
      week_of: { type: 'date' },            // any day of the week; defaults to this week
      as_of: { type: 'date' },              // days after it are not filled; defaults to today
      calendar_events: { type: 'array', items: EVENT },
      remove: { type: 'string', enum: ['calendar'] },
      worker_number: { type: 'string' },    // only ever the caller's own
    },
  },

  async plan(tx, input, actor) {
    const worker = await loadWorker(tx, actor);
    refuseOtherWorker(input, worker);
    const asOf = await asOfDate(tx, input);
    const start = mondayOf(input.week_of ?? asOf), end = addDays(start, 6);
    await guardWeek(tx, worker, start);
    if (input.remove) {
      if (input.calendar_events?.length) throw new ActError('INPUT_INVALID', 'Give either calendar_events or remove, not both.');
      return planRemoval(tx, worker, start, end, input.remove);
    }

    const workdays = [0, 1, 2, 3, 4].map((i) => addDays(start, i));
    const projects = (await tx.query(`select pj.id, pj.code, pj.name, pj.status, pj.start_date, pj.end_date, pj.manager_person_id,
        pj.billing_type, ra.task_id, ra.project_role_id, coalesce(al.hours, 0)::float8 as planned
      from resource_assignment ra join project pj on pj.id = ra.project_id
      left join lateral (select sum(hours) as hours from resource_allocation a where a.resource_assignment_id = ra.id
                         and a.period_start between $2 and $3) al on true
      where ra.employment_id = $1 and ra.booking_type = 'hard'
        and not (pj.customer_id is null and pj.billing_type = 'non_billable')
      order by pj.code, ra.created_at, ra.id`, [worker.id, start, end])).rows;
    const byCode = new Map();
    for (const p of projects) {
      const seen = byCode.get(p.code);
      if (seen) seen.planned += p.planned; else byCode.set(p.code, { ...p });
    }
    const warnings = [];
    const drafts = [];
    // The task each project's time goes to: the booking's task, else the task last booked, else the only open task
    // (as log_time picks it); billable unless the task or the project says not.
    const options = new Map((await loadOptions(tx, worker)).map((o) => [o.code, o]));
    for (const p of byCode.values()) {
      const o = options.get(p.code);
      const open = o?.tasks ?? [];
      const id = [p.task_id, o?.last_task_id].find((x) => x && open.some((t) => t.id === x)) ?? (open.length === 1 ? open[0].id : null);
      p.task = open.find((t) => t.id === id) ?? null;
      p.billable = p.billing_type !== 'non_billable' && (p.task?.is_billable ?? true);
    }
    const pendingRows = await loadPendingRows(tx, worker, start, end);
    const calendarHave = new Set([
      ...(await tx.query(`select te.work_date::text as d, te.project_id, te.comment from time_entry te
        where te.employment_id = $1 and te.source = 'calendar' and te.status <> 'rejected' and te.work_date between $2 and $3`, [worker.id, start, end])).rows
        .map((r) => `${r.d}|${r.project_id}|${r.comment}`),
      ...pendingRows.filter((r) => r.source === 'calendar').map((r) => `${r.work_date}|${r.project_id}|${r.comment}`),
    ]);

    // Calendar events first: they are what the worker actually did. Each event is drafted once, however often the
    // calendar is read again.
    for (const ev of input.calendar_events ?? []) {
      const skip = (code, why) => warnings.push({ code, message: `"${ev.title}" on ${ev.date}: ${why}` });
      if (ev.date < start || ev.date > end) { skip('EVENT_NOT_PLACED', `outside the week of ${start}, so it was left out.`); continue; }
      if (ev.date > asOf) { skip('EVENT_NOT_PLACED', `after ${asOf}, so it was left out until the day has passed.`); continue; }
      const p = ev.project_code && byCode.get(String(ev.project_code).trim().toUpperCase());
      if (!p) { skip('EVENT_NOT_PLACED', 'no project of yours is named, so it was left out.'); continue; }
      if (p.status !== 'active') { skip('EVENT_NOT_PLACED', `${p.code} is ${p.status}, so it was left out.`); continue; }
      if (calendarHave.has(`${ev.date}|${p.id}|${ev.title}`)) { skip('EVENT_ALREADY_DRAFTED', 'already in your week, so it was not added again.'); continue; }
      calendarHave.add(`${ev.date}|${p.id}|${ev.title}`);
      drafts.push({ p, work_date: ev.date, hours: ev.hours, source: 'calendar', comment: ev.title });
    }

    // What the worker already has, by day (all projects) and by project for the week, including time waiting for a PM.
    const booked = await loadBooked(tx, worker, workdays);
    const have = new Map((await tx.query(`select pj.code, sum(te.hours)::float8 as h from time_entry te join project pj on pj.id = te.project_id
      where te.employment_id = $1 and te.status <> 'rejected' and te.work_date between $2 and $3 group by 1`, [worker.id, start, end])).rows.map((r) => [r.code, r.h]));
    const pend = (await tx.query(`select (c->'row'->>'project_id') as project_id, sum((c->'row'->>'hours')::float8) as h
      from bp_instance b cross join lateral jsonb_array_elements(coalesce(b.input->'planned_changes', '[]')) c
      where b.bp_type = 'enter_time' and b.subject_type = 'employment' and b.subject_id = $1 and b.status in ('draft', 'in_progress')
        and c->>'table' = 'time_entry' and (c->'row'->>'work_date')::date between $2 and $3 group by 1`, [worker.id, start, end])).rows;
    for (const r of pend) { const p = projects.find((x) => x.id === r.project_id); if (p) have.set(p.code, (have.get(p.code) ?? 0) + r.h); }
    // Days the worker is away: a full day off has no capacity; a part day has its hours_per_day taken off.
    const away = (await tx.query(`select d::date::text as d, max(coalesce(u.hours_per_day, $4))::float8 as h
      from worker_unavailability u, generate_series(greatest(u.start_date, $2::date), least(u.end_date, $3::date), interval '1 day') d
      where u.employment_id = $1 and u.start_date <= $3 and u.end_date >= $2 group by 1`, [worker.id, start, end, worker.scheduled_day])).rows;
    const dayUsed = { ...booked.day };
    for (const a of away) dayUsed[a.d] = (dayUsed[a.d] ?? 0) + a.h;
    for (const d of drafts) dayUsed[d.work_date] = (dayUsed[d.work_date] ?? 0) + d.hours;

    for (const p of byCode.values()) {
      if (!p.planned) continue;
      if (p.status !== 'active') { warnings.push({ code: 'FORECAST_NOT_PLACED', message: `${p.code} is ${p.status}, so its forecast was not drafted.` }); continue; }
      const days = workdays.filter((d) => d <= asOf && (!p.start_date || d >= iso(p.start_date)) && (!p.end_date || d <= iso(p.end_date)));
      if (!days.length) continue;
      const target = round2(p.planned * days.length / 5);
      const fromCalendar = drafts.filter((x) => x.p.code === p.code).reduce((a, x) => a + x.hours, 0);
      let left = quarter(target - (have.get(p.code) ?? 0) - fromCalendar);
      if (left < 0.25) continue;
      const add = new Map();
      // Fill each day up to the scheduled day. Hours that do not fit are not forced over it: they are reported, so the
      // worker decides where they go.
      for (const d of days) {
        const h = Math.min(left, quarter(Math.max(0, worker.scheduled_day - (dayUsed[d] ?? 0))));
        if (h >= 0.25) { add.set(d, h); dayUsed[d] = (dayUsed[d] ?? 0) + h; left = round2(left - h); }
      }
      if (left >= 0.25) warnings.push({ code: 'FORECAST_NOT_PLACED', message: `${p.code}: ${left} of the ${target} forecast hours did not fit in your scheduled days, so they were not drafted.` });
      for (const [d, h] of [...add].sort()) drafts.push({ p, work_date: d, hours: h, source: 'ai_drafted', comment: `Pre-filled from the ${p.code} forecast` });
    }
    if (!drafts.length) {
      throw new ActError('INPUT_INVALID', `Nothing to pre-fill for the week of ${start}: your forecast hours are already entered, or you have no forecast that week.`);
    }

    const today = (await tx.query(`select current_date::text as d`)).rows[0].d;
    const rate = Number(worker.attributes?.bill_rate ?? 0);
    drafts.sort((a, b) => a.work_date.localeCompare(b.work_date) || a.p.code.localeCompare(b.p.code) || a.source.localeCompare(b.source));
    const rows = drafts.map((d) => ({
      employment_id: worker.id, project_id: d.p.id, task_id: d.p.task?.id ?? null, project_role_id: d.p.project_role_id ?? null,
      work_date: d.work_date, hours: d.hours, time_type: 'project', is_billable: d.p.billable, status: 'draft', comment: d.comment,
      source: d.source, attributes: { prefill: 'PSA-013' },
    }));
    for (const p of new Set(drafts.filter((d) => !d.p.task).map((d) => d.p.code)))
      warnings.push({ code: 'TASK_NOT_SET', message: `${p}: your booking names no task and none could be chosen; pick one before you submit.` });
    const byProject = new Map();
    for (const d of drafts) byProject.set(d.p.code, { p: d.p, h: (byProject.get(d.p.code)?.h ?? 0) + d.hours });
    const lead = [...byProject.values()].sort((a, b) => b.h - a.h || a.p.code.localeCompare(b.p.code))[0].p;
    const total = round2(drafts.reduce((a, d) => a + d.hours, 0));
    return {
      subject_type: 'employment', subject_id: worker.id, effective_date: start,
      summary: `Pre-fill ${total} hours for ${worker.name}, week of ${start}: ${[...byProject.values()].map((x) => `${round2(x.h)}h ${x.p.code}`).join(', ')}. Check and correct them, then submit the week.`,
      // The same shape log_time's rule reads, so R-TIME-001 is applied in one place.
      reads: {
        employment_id: worker.id, today, scheduled_hours_per_day: worker.scheduled_day, booked,
        entries: drafts.map((d, i) => ({ project: { id: d.p.id, code: d.p.code, status: d.p.status, internal: false, assigned: true,
          start_date: d.p.start_date, end_date: d.p.end_date }, task_id: d.p.task?.id ?? null, work_date: d.work_date, hours: d.hours,
          billable_value: rows[i].is_billable ? d.hours * rate : 0, source: d.source })),
      },
      approver: { role: 'Project Manager', person_id: lead.manager_person_id ?? null },
      warnings,
      changes: rows.map((row) => ({ op: 'insert', table: 'time_entry', row })),
    };
  },

  // R-TIME-001 over the drafts, as for log_time. Removing your own calendar drafts is always inside it.
  async rule(tx, input, actor, plan, rule) {
    if (plan.reads.removal) return { pass: true, reasons: [] };
    return logTime.rule(tx, input, actor, plan, rule);
  },

  conformance: {
    session: { person: 42, via_agent: 'act-reference-agent' },
    // psaServer gives person 42 a 37.5-hour forecast on PRJ-001 each week from 2026-11-02 (45 hours that week) and 7
    // hours of drafts a day from 2026-11-09 to 2026-11-27. Out of policy: a 10-hour calendar day.
    valid: { week_of: '2026-11-23', as_of: '2026-11-27' },
    variant: { week_of: '2026-11-09', as_of: '2026-11-13' },
    out_of_policy: { week_of: '2026-11-02', as_of: '2026-11-06', calendar_events: [{ date: '2026-11-02', hours: 10, title: 'Go-live cutover', project_code: 'PRJ-001' }] },
    // The worker logs another hour in the same week from another device between the preview and the submit.
    async perturb(db, ids) {
      await db.query(`insert into time_entry (employment_id, project_id, work_date, hours, status)
        select $1, p.id, date '2026-11-24', 1, 'draft' from project p where p.code = 'PRJ-001'`, [ids.employment]);
    },
  },
};
