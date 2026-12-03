// psa/submit_timesheet (PSA-002): a worker sends one week of their own draft time. Like log_time it is a step of
// Enter Time, so the policy row psa/enter_time (rule_completed, R-TIME-001) decides the route: a week inside the
// rule is submitted at once; any other week goes to the project manager with the rule's reasons, and is applied
// when they approve. The write is one timesheet_submission row; its trigger (blueprint/psa/migrations/0004) marks
// the week's timesheet and draft entries submitted in the same transaction.
import { ActError } from '../../../mcp/act/engine.mjs';
import { mondayOf } from './parse.mjs';
import { loadWorker, loadPending } from './resolve.mjs';
import { asOfDate, refuseOtherWorker, round2 } from './log_time.mjs';

const addDays = (s, n) => { const d = new Date(`${s}T00:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
const day = (d) => (d instanceof Date ? d.toISOString().slice(0, 10) : String(d).slice(0, 10));

export default {
  id: 'psa/submit_timesheet',
  // SEC-006: submitting records no new value (one timesheet_submission row); each entry's value was checked against
  // the ceilings when log_time or prefill_week wrote it, so it is not counted a second time here.
  amount: () => 0,
  policy_id: 'psa/enter_time',            // the Enter Time process: security/autonomy/commands.csv row psa/enter_time
  // AI-034: R-TIME-001's yes here records time; it does not approve it (PSA-004 approves separately).
  rule_completion: { verb: 'Recorded as submitted', task_status: 'done', after: 'Approval is a separate step: the weekly PSA time rule or the project manager approves it.' },
  title: 'Submit timesheet',
  bp_type: 'enter_time',
  event_prefix: 'timesheet',
  writes: ['timesheet_submission'],
  input_schema: {
    type: 'object',
    properties: {
      week_of: { type: 'date' },            // any day of the week to submit; defaults to this week
      as_of: { type: 'date' },
      worker_number: { type: 'string' },    // only ever the caller's own
    },
  },

  async plan(tx, input, actor) {
    const worker = await loadWorker(tx, actor);
    refuseOtherWorker(input, worker);
    const start = mondayOf(input.week_of ?? await asOfDate(tx, input)), end = addDays(start, 6);
    const sheet = (await tx.query(`select status, submitted_at from timesheet where employment_id = $1 and period_start = $2`, [worker.id, start])).rows[0];
    if (sheet && ['submitted', 'approved'].includes(sheet.status)) {
      const when = sheet.submitted_at ? ` on ${day(sheet.submitted_at)}` : '';
      throw new ActError('INPUT_INVALID', `Your timesheet for the week of ${start} was already ${sheet.status === 'approved' ? 'submitted and approved' : 'submitted'}${when}, so it cannot be submitted again. If something in it is wrong, ask your project manager to send it back.`);
    }
    if ((await loadPending(tx, worker)).weeks.includes(start))
      throw new ActError('INPUT_INVALID', `Your timesheet for the week of ${start} is already waiting for your project manager, so it cannot be submitted again until they decide.`);
    const entries = (await tx.query(`select te.id, te.work_date::text as work_date, te.hours::float8 as hours, te.is_billable,
        pj.id as project_id, pj.code, pj.status as project_status, pj.start_date, pj.end_date, pj.manager_person_id,
        (pj.customer_id is null and pj.billing_type = 'non_billable') as internal,
        exists (select 1 from resource_assignment ra where ra.project_id = te.project_id and ra.employment_id = te.employment_id) as assigned
      from time_entry te left join project pj on pj.id = te.project_id
      where te.employment_id = $1 and te.status = 'draft' and te.work_date between $2 and $3
      order by te.work_date, pj.code, te.id`, [worker.id, start, end])).rows;
    if (!entries.length) throw new ActError('INPUT_INVALID', `You have no draft time in the week of ${start}, so there is nothing to submit. Log time first.`);
    const total = Math.round(entries.reduce((a, e) => a + e.hours, 0) * 100) / 100;
    const byProject = new Map();
    for (const e of entries) byProject.set(e.code ?? '', { e, h: (byProject.get(e.code ?? '')?.h ?? 0) + e.hours });
    const lead = [...byProject.values()].sort((a, b) => b.h - a.h || String(a.e.code).localeCompare(String(b.e.code)))[0].e;
    const today = (await tx.query(`select current_date::text as d`)).rows[0].d;
    const rate = Number(worker.attributes?.bill_rate ?? 0);
    return {
      subject_type: 'employment', subject_id: worker.id, effective_date: start,
      summary: `Submit ${total} hours for ${worker.name}, week of ${start} (${entries.length} entries)`,
      reads: { employment_id: worker.id, today, scheduled_hours_per_day: worker.scheduled_day, timesheet: sheet ?? null,
        entries: entries.map((e) => ({ ...e, billable_value: e.is_billable ? e.hours * rate : 0 })) },
      approver: { role: 'Project Manager', person_id: lead.manager_person_id ?? null },
      warnings: [],
      changes: [{ op: 'insert', table: 'timesheet_submission', row: {
        employment_id: worker.id, period_start: start, period_end: end, entry_count: entries.length, total_hours: total } }],
    };
  },

  // R-TIME-001 over the whole week.
  async rule(tx, input, actor, plan, rule) {
    const r = plan.reads, reasons = [], perDay = {};
    let week = 0;
    for (const e of r.entries) {
      const at = `${e.code ?? 'no project'} on ${e.work_date}`;
      if (!e.project_id) reasons.push(`${at}: the entry has no project.`);
      else {
        if (!e.assigned && !e.internal) reasons.push(`${at}: the worker is not assigned to this project.`);
        if (e.project_status !== 'active') reasons.push(`${at}: the project is ${e.project_status}, not active.`);
        const d = new Date(`${e.work_date}T00:00:00Z`);
        if ((e.start_date && d < e.start_date) || (e.end_date && d > e.end_date)) reasons.push(`${at}: the date is outside the project dates.`);
      }
      if (e.work_date > r.today) reasons.push(`${at}: the date is in the future.`);
      if (e.billable_value > rule.amount_limit) reasons.push(`${at}: the billable value ${e.billable_value} is over the limit of ${rule.amount_limit}.`);
      perDay[e.work_date] = (perDay[e.work_date] ?? 0) + e.hours;
      week += e.hours;
    }
    for (const [d, h] of Object.entries(perDay)) if (round2(h) > r.scheduled_hours_per_day) reasons.push(`${round2(h)} hours on ${d} is more than the scheduled ${r.scheduled_hours_per_day}.`);
    if (round2(week) > 40) reasons.push(`${round2(week)} hours in the week is more than 40.`);
    return { pass: reasons.length === 0, reasons };
  },

  conformance: {
    session: { person: 42, via_agent: 'act-reference-agent' },
    valid: { week_of: '2026-11-23' },
    variant: { week_of: '2026-11-11' },
    out_of_policy: { week_of: '2026-11-18' },
    // The worker logs another draft hour in the same week from another device between the preview and the submit.
    async perturb(db, ids) {
      await db.query(`insert into time_entry (employment_id, project_id, work_date, hours, status)
        select $1, p.id, date '2026-11-27', 1, 'draft' from project p where p.code = 'PRJ-001'`, [ids.employment]);
    },
  },
};
