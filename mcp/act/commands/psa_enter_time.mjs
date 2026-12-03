// psa/enter_time: rule_completed by R-TIME-001 (security/autonomy). Time inside the worker's schedule on a project
// they are assigned to is recorded as submitted at once; anything else goes to the project manager with the rule's
// reasons. Approving the time is a separate step (PSA-004: psa.time_route, policy row psa/review_project_time), so this
// command never writes approved time.
import { ActError } from '../engine.mjs';
import { REGISTRY } from '../registry/generated/commands.mjs';

// AI-004: the input schema, validator and examples come from the registry entry (registry/commands/*.json).
const R = REGISTRY['psa/enter_time'];

export default {
  id: 'psa/enter_time',
  title: 'Enter time',
  bp_type: 'enter_time',
  event_prefix: 'time_entry',
  writes: ['time_entry'],
  // SEC-006: the amount checked against ceilings.csv and the agent's daily ceiling.
  amount: (plan) => Number(plan.reads.billable_value ?? 0),   // NaN is refused by the engine, never read as 0
  input_schema: R.input_schema,
  validate: R.validate,
  // AI-034: R-TIME-001's yes here records the time as submitted. It is not an approval, so the system task, the
  // statement and the manager's note say that, and point at the step that does approve it.
  rule_completion: {
    verb: 'Recorded as submitted',
    task_status: 'done',
    after: 'Approval is a separate step: the weekly PSA time rule or the project manager approves it.',
  },

  async plan(tx, input, actor) {
    // PSA-001: a worker is the person's active core employment, with PSA facts in worker_profile.
    const w = (await tx.query(`select e.id, p.preferred_name as full_name, coalesce(wp.weekly_capacity_hours, 37.5) as weekly_capacity_hours,
        coalesce(wp.attributes, '{}') as attributes from employment e join person p on p.id = e.person_id
        left join worker_profile wp on wp.employment_id = e.id
      where e.person_id = $1 and e.status = 'active' order by e.is_primary desc, e.hire_date limit 1`, [actor.person_id])).rows[0];
    if (!w) throw new ActError('INPUT_INVALID', 'The signed-in person has no active employment');
    const p = (await tx.query(`select id, code, name, status, start_date, end_date, manager_person_id from project where code = $1`, [input.project_code])).rows[0];
    if (!p) throw new ActError('INPUT_INVALID', `No project ${input.project_code}`);
    const q = async (sql, args) => Number((await tx.query(sql, args)).rows[0].v);
    const assigned = await q(`select count(*)::int as v from resource_assignment where project_id = $1 and employment_id = $2`, [p.id, w.id]);
    const dayHours = await q(`select coalesce(sum(hours), 0) as v from time_entry where employment_id = $1 and work_date = $2 and status <> 'rejected'`, [w.id, input.work_date]);
    const weekHours = await q(`select coalesce(sum(hours), 0) as v from time_entry where employment_id = $1 and status <> 'rejected'
      and date_trunc('week', work_date) = date_trunc('week', $2::date)`, [w.id, input.work_date]);
    const future = (await tx.query(`select $1::date > current_date as f`, [input.work_date])).rows[0].f;
    const pm = p.manager_person_id ?? null;
    const billable = input.is_billable ?? true;
    const rate = Number(w.attributes?.bill_rate ?? 0);
    return {
      subject_type: 'project', subject_id: p.id, effective_date: input.work_date,
      summary: `${input.hours} hours on ${p.code} ${p.name} for ${w.full_name} on ${input.work_date}`,
      reads: {
        employment_id: w.id, project: { id: p.id, status: p.status, start_date: p.start_date, end_date: p.end_date }, assigned: assigned > 0,
        scheduled_hours_per_day: Number(w.weekly_capacity_hours) / 5, hours_already_that_day: dayHours, hours_already_that_week: weekHours,
        future_date: future, billable_value: billable ? input.hours * rate : 0,
      },
      approver: { role: 'Project Manager', person_id: pm },
      warnings: [],
      changes: [{ op: 'insert', table: 'time_entry', row: {
        employment_id: w.id, project_id: p.id, work_date: input.work_date, hours: input.hours, time_type: 'project',
        is_billable: billable, status: 'submitted', comment: input.comment ?? null, source: actor.via_agent ? 'ai_drafted' : 'manual' } }],
    };
  },

  // R-TIME-001. PSA has no time period table yet, so "an open period" is a past or current date inside the project's dates.
  async rule(tx, input, actor, plan, rule) {
    const r = plan.reads, reasons = [];
    const day = r.hours_already_that_day + input.hours, week = r.hours_already_that_week + input.hours;
    if (!r.assigned) reasons.push('The worker is not assigned to this project.');
    if (r.project.status !== 'active') reasons.push(`The project is ${r.project.status}, not active.`);
    const d = new Date(`${input.work_date}T00:00:00Z`);
    if ((r.project.start_date && d < r.project.start_date) || (r.project.end_date && d > r.project.end_date)) reasons.push('The date is outside the project dates.');
    if (r.future_date) reasons.push('The date is in the future.');
    if (day > r.scheduled_hours_per_day) reasons.push(`${day} hours that day is more than the scheduled ${r.scheduled_hours_per_day}.`);
    if (week > 40) reasons.push(`${week} hours that week is more than 40.`);
    if (r.billable_value > rule.amount_limit) reasons.push(`The billable value ${r.billable_value} is over the limit of ${rule.amount_limit}.`);
    return { pass: reasons.length === 0, reasons };
  },

  conformance: {
    session: { person: 42, via_agent: 'act-reference-agent' },
    valid: R.examples.valid,
    variant: R.examples.variant,
    out_of_policy: R.examples.out_of_policy,
    // The worker logs an hour on the same day from another device between the preview and the submit.
    async perturb(db, ids) {
      await db.query(`insert into time_entry (employment_id, project_id, work_date, hours, status)
        select $1, p.id, date '2026-11-30', 1, 'submitted' from project p where p.code = 'PRJ-001'`, [ids.employment]);
    },
  },
};
