// psa/log_time (PSA-002): a worker logs their own time, as structured entries or as one sentence of free text.
// It is one step of the Enter Time process, so its tier and rule come from the policy row for psa/enter_time
// (rule_completed, R-TIME-001). Entries are written as drafts on the worker's own assignments; submit_timesheet
// sends the week. Free text is read with no model (parse.mjs); anything it cannot place on exactly one project and
// task comes back as a clarifying choice, and nothing is written.
import { ActError } from '../../../mcp/act/engine.mjs';
import { parseTimeText, mondayOf } from './parse.mjs';
import { loadWorker, loadOptions, matchPiece, matchStructured, loadBooked } from './resolve.mjs';

const ENTRY = {
  type: 'object', required: ['work_date', 'hours', 'project_code'],
  properties: {
    project_code: { type: 'string' }, task: { type: 'string' }, work_date: { type: 'date' },
    hours: { type: 'number', minimum: 0.25, maximum: 24 }, is_billable: { type: 'boolean' }, comment: { type: 'string' },
  },
};

export const round2 = (x) => Math.round(x * 100) / 100;

export async function asOfDate(tx, input) {
  return input.as_of ?? (await tx.query(`select current_date::text as d`)).rows[0].d;
}

export function refuseOtherWorker(input, worker) {
  if (input.worker_number && input.worker_number !== worker.worker_number)
    throw new ActError('NOT_AUTHORIZED', `You can only log your own time, not ${input.worker_number}'s.`);
}

/** Turn the input into resolved entries, or throw a clarifying choice. Shared with tests. */
export async function resolveEntries(tx, input, worker, options) {
  if (!input.entries?.length === !input.free_text) throw new ActError('INPUT_INVALID', 'Give either entries or free_text, not both or neither.');
  const out = [];
  if (input.entries) {
    for (const e of input.entries) {
      const { project, task } = await matchStructured(tx, e, options);
      out.push({ project, task, work_date: e.work_date, hours: e.hours, is_billable: e.is_billable, comment: e.comment ?? null });
    }
    return out;
  }
  const asOf = await asOfDate(tx, input);
  const { pieces, problems } = parseTimeText(input.free_text, { asOf, scheduledDay: worker.scheduled_day });
  const choices = problems.map((p) => ({ text: p.raw, reason: p.reason, message: p.message, options: [] }));
  if (!pieces.length && !problems.length) choices.push({ text: input.free_text, reason: 'no_hours', message: 'I could not find any hours in that.', options: [] });
  for (const piece of pieces) {
    const m = await matchPiece(tx, piece, options);
    if (m.needs_choice) { choices.push({ ...m.needs_choice, hours: piece.hours, work_date: piece.date }); continue; }
    out.push({ project: m.project, task: m.task, work_date: piece.date, hours: piece.hours, comment: input.comment ?? null, from_text: piece.raw });
  }
  if (choices.length) {
    const what = choices.map((c) => `"${c.text}"${c.options.length ? `: ${c.options.slice(0, 6).map((o) => o.label).join(' or ')}?` : (c.message ? `: ${c.message}` : '')}`).join('; ');
    throw new ActError('INPUT_INVALID', `I need you to choose before I log anything: ${what}`, { needs_choice: choices });
  }
  return out;
}

export default {
  id: 'psa/log_time',
  // SEC-006: the billable value this write records, checked against ceilings.csv and the agent's daily ceiling.
  amount: (plan) => (plan.reads.entries ?? []).reduce((t, e) => t + Number(e.billable_value ?? 0), 0),
  policy_id: 'psa/enter_time',            // a step of Enter Time: security/autonomy/commands.csv row psa/enter_time
  // AI-034: R-TIME-001's yes here records time; it does not approve it (PSA-004 approves separately).
  rule_completion: { verb: 'Recorded as drafts', task_status: 'done', after: 'The worker sends the week with submit_timesheet; approval follows separately.' },
  title: 'Log time',
  bp_type: 'enter_time',
  event_prefix: 'time_entry',
  writes: ['time_entry'],
  input_schema: {
    type: 'object',
    properties: {
      entries: { type: 'array', minItems: 1, items: ENTRY },
      free_text: { type: 'string' },
      as_of: { type: 'date' },               // the day free text is relative to ("yesterday"); defaults to today
      worker_number: { type: 'string' },     // only ever the caller's own; anyone else's is refused
      comment: { type: 'string' },
    },
  },

  async plan(tx, input, actor) {
    const worker = await loadWorker(tx, actor);
    refuseOtherWorker(input, worker);
    const options = await loadOptions(tx, worker);
    const entries = await resolveEntries(tx, input, worker, options);
    const booked = await loadBooked(tx, worker, entries.map((e) => e.work_date));
    for (const e of entries) {
      if (booked.pending_submissions.includes(mondayOf(e.work_date)))
        throw new ActError('INPUT_INVALID', `Your timesheet for the week of ${mondayOf(e.work_date)} is waiting for your project manager, so time for ${e.work_date} cannot be added until they decide.`);
      const s = booked.sheets[mondayOf(e.work_date)];
      if (s && ['submitted', 'approved'].includes(s.status))
        throw new ActError('INPUT_INVALID', `Your timesheet for the week of ${mondayOf(e.work_date)} is already ${s.status}, so time for ${e.work_date} cannot be added. Ask your project manager to send it back first.`);
    }
    const today = (await tx.query(`select current_date::text as d`)).rows[0].d;
    const rate = Number(worker.attributes?.bill_rate ?? 0);
    const rows = entries.map((e) => {
      const billable = e.project.internal ? false : (e.is_billable ?? e.task?.is_billable ?? true);
      return {
        employment_id: worker.id, project_id: e.project.id, task_id: e.task?.id ?? null, project_role_id: e.project.project_role_id ?? null,
        work_date: e.work_date, hours: e.hours, time_type: e.project.internal ? 'internal' : 'project', is_billable: billable,
        status: 'draft', comment: e.comment ?? null, source: actor.via_agent ? 'ai_drafted' : 'manual',
      };
    });
    // The approver, if the rule does not approve: the project manager of the project with the most hours.
    const byProject = new Map();
    for (const e of entries) byProject.set(e.project.code, { p: e.project, h: (byProject.get(e.project.code)?.h ?? 0) + e.hours });
    const lead = [...byProject.values()].sort((a, b) => b.h - a.h || a.p.code.localeCompare(b.p.code))[0].p;
    const total = round2(entries.reduce((a, e) => a + e.hours, 0));
    const warnings = entries.filter((e) => !e.task && !e.project.internal).map((e) => ({ code: 'TASK_NOT_SET',
      message: `${e.project.code} on ${e.work_date}: no task named and none could be chosen; the entry has no task.` }));
    return {
      subject_type: 'employment', subject_id: worker.id, effective_date: entries.map((e) => e.work_date).sort()[0],
      summary: `${total} hours for ${worker.name}: ${entries.map((e) => `${e.hours}h ${e.project.code}${e.task ? ` ${e.task.name}` : ''} on ${e.work_date}`).join(', ')}`,
      reads: {
        employment_id: worker.id, today, scheduled_hours_per_day: worker.scheduled_day, booked,
        entries: entries.map((e) => ({ project: { id: e.project.id, code: e.project.code, status: e.project.status, internal: e.project.internal,
          assigned: e.project.assigned, start_date: e.project.start_date, end_date: e.project.end_date }, task_id: e.task?.id ?? null,
          work_date: e.work_date, hours: e.hours, billable_value: rows[entries.indexOf(e)].is_billable ? e.hours * rate : 0, from_text: e.from_text ?? null })),
      },
      approver: { role: 'Project Manager', person_id: lead.manager_person_id ?? null },
      warnings,
      changes: rows.map((row) => ({ op: 'insert', table: 'time_entry', row })),
    };
  },

  // R-TIME-001, over every entry in the request together.
  async rule(tx, input, actor, plan, rule) {
    const r = plan.reads, reasons = [];
    const day = { ...r.booked.day }, week = { ...r.booked.week };
    for (const e of r.entries) {
      const at = `${e.project.code} on ${e.work_date}`;
      if (!e.project.assigned && !e.project.internal) reasons.push(`${at}: the worker is not assigned to this project.`);
      if (e.project.status !== 'active') reasons.push(`${at}: the project is ${e.project.status}, not active.`);
      const d = new Date(`${e.work_date}T00:00:00Z`);
      if ((e.project.start_date && d < e.project.start_date) || (e.project.end_date && d > e.project.end_date)) reasons.push(`${at}: the date is outside the project dates.`);
      if (e.work_date > r.today) reasons.push(`${at}: the date is in the future.`);
      if (e.billable_value > rule.amount_limit) reasons.push(`${at}: the billable value ${e.billable_value} is over the limit of ${rule.amount_limit}.`);
      day[e.work_date] = (day[e.work_date] ?? 0) + e.hours;
      week[mondayOf(e.work_date)] = (week[mondayOf(e.work_date)] ?? 0) + e.hours;
    }
    for (const [d, h] of Object.entries(day)) if (round2(h) > r.scheduled_hours_per_day && r.entries.some((e) => e.work_date === d)) reasons.push(`${round2(h)} hours on ${d} is more than the scheduled ${r.scheduled_hours_per_day}.`);
    for (const [w, h] of Object.entries(week)) if (round2(h) > 40) reasons.push(`${round2(h)} hours in the week of ${w} is more than 40.`);
    return { pass: reasons.length === 0, reasons };
  },

  conformance: {
    session: { person: 42, via_agent: 'act-reference-agent' },
    valid: { entries: [{ project_code: 'PRJ-001', work_date: '2026-11-30', hours: 7, comment: 'Data migration workshop' }] },
    variant: { entries: [{ project_code: 'PRJ-001', work_date: '2026-11-24', hours: 6 }] },
    out_of_policy: { entries: [{ project_code: 'PRJ-001', work_date: '2026-11-25', hours: 10 }] },
    // The worker logs an hour on the same day from another device between the preview and the submit.
    async perturb(db, ids) {
      await db.query(`insert into time_entry (employment_id, project_id, work_date, hours, status)
        select $1, p.id, date '2026-11-30', 1, 'draft' from project p where p.code = 'PRJ-001'`, [ids.employment]);
    },
  },
};
