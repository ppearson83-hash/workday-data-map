// hr/request_time_off: rule_completed by R-TOFF-001 (security/autonomy). A rule may approve time off inside the
// worker's balance; anything else goes to the worker's manager with the rule's reasons. The rule never refuses.
import { ActError } from '../engine.mjs';

export function workingDays(start, end) {
  let n = 0;
  for (let d = new Date(`${start}T00:00:00Z`); d <= new Date(`${end}T00:00:00Z`); d.setUTCDate(d.getUTCDate() + 1)) {
    const w = d.getUTCDay();
    if (w !== 0 && w !== 6) n++;
  }
  return n;
}

async function employmentOf(tx, personId) {
  return (await tx.query(`select id, person_id from employment where person_id = $1 and status = 'active' order by is_primary desc, hire_date limit 1`, [personId])).rows[0];
}

export async function managerOf(tx, employmentId) {
  return (await tx.query(`select m.person_id from worker_current w join employment m on m.id = w.manager_employment_id where w.id = $1`, [employmentId])).rows[0]?.person_id ?? null;
}

export default {
  id: 'hr/request_time_off',
  title: 'Request time off',
  bp_type: 'request_time_off',
  event_prefix: 'time_off_request',
  writes: ['time_off_request', 'time_off_ledger'],
  input_schema: {
    type: 'object', required: ['plan_code', 'start_date', 'end_date'],
    properties: {
      plan_code: { type: 'string' }, start_date: { type: 'date' }, end_date: { type: 'date' },
      employment_id: { type: 'string' }, comment: { type: 'string' },
    },
  },

  async plan(tx, input, actor) {
    if (input.end_date < input.start_date) throw new ActError('INPUT_INVALID', 'end_date is before start_date');
    const emp = await employmentOf(tx, actor.person_id);
    if (!emp) throw new ActError('INPUT_INVALID', 'No active employment for this request');
    // Until delegation exists (SEC-005), a person requests time off only for themselves.
    if (input.employment_id && input.employment_id !== emp.id) throw new ActError('NOT_AUTHORIZED', 'You can request time off only for yourself.');
    const plan = (await tx.query(`select code, name from time_off_plan where code = $1`, [input.plan_code])).rows[0];
    if (!plan) throw new ActError('INPUT_INVALID', `No time off plan ${input.plan_code}`);
    const days = workingDays(input.start_date, input.end_date);
    if (!days) throw new ActError('INPUT_INVALID', 'The dates hold no working days');
    const ledger = Number((await tx.query(`select coalesce(sum(quantity), 0) as b from time_off_ledger where employment_id = $1 and plan_code = $2`,
      [emp.id, plan.code])).rows[0].b);
    // Requests still waiting for a person are not in time_off_request yet; they hold days and dates all the same.
    const pending = (await tx.query(`select coalesce(sum((input->'planned_changes'->0->'row'->>'quantity')::numeric), 0) as days,
        count(*) filter (where daterange((input->'input'->>'start_date')::date, (input->'input'->>'end_date')::date, '[]') && daterange($3::date, $4::date, '[]'))::int as overlapping
      from bp_instance where bp_type = 'request_time_off' and subject_id = $1 and status in ('draft', 'in_progress')
        and input->'input'->>'plan_code' = $2`, [emp.id, plan.code, input.start_date, input.end_date])).rows[0];
    const balance = ledger - Number(pending.days);
    const overlapping = Number(pending.overlapping) + Number((await tx.query(
      `select count(*)::int as n from time_off_request where employment_id = $1 and status not in ('cancelled', 'denied', 'withdrawn')
       and days && daterange($2::date, $3::date, '[]')`, [emp.id, input.start_date, input.end_date])).rows[0].n);
    const who = (await tx.query(`select preferred_name from person where id = $1`, [emp.person_id])).rows[0].preferred_name;
    const warnings = balance - days < 2 && balance >= days ? [{ code: 'LOW_BALANCE', message: `Leaves ${balance - days} days of ${plan.name}.` }] : [];
    return {
      subject_type: 'employment', subject_id: emp.id, effective_date: input.start_date,
      summary: `${plan.name} for ${who}, ${input.start_date} to ${input.end_date} (${days} working days)`,
      reads: { employment_id: emp.id, worker_person_id: emp.person_id, balance, pending_days: Number(pending.days), working_days: days, overlapping_requests: overlapping },
      approver: { role: 'Manager', person_id: await managerOf(tx, emp.id) },
      warnings,
      changes: [
        { op: 'insert', table: 'time_off_request', as: 'request',
          row: { employment_id: emp.id, plan_code: plan.code, days: `[${input.start_date},${input.end_date}]`, quantity: days, status: 'approved' } },
        { op: 'insert', table: 'time_off_ledger',
          row: { employment_id: emp.id, plan_code: plan.code, entry_type: 'taken', quantity: -days, effective_date: input.start_date, source_request_id: { $ref: 'request' } } },
      ],
    };
  },

  // R-TOFF-001: within the balance, at most 5 working days, no overlap, requested by the worker for themselves.
  async rule(tx, input, actor, plan) {
    const r = plan.reads, reasons = [];
    if (r.worker_person_id !== actor.person_id) reasons.push('It was not requested by the worker for themselves.');
    if (r.working_days > 5) reasons.push(`It is ${r.working_days} working days; the rule allows at most 5.`);
    if (r.working_days > r.balance) reasons.push(`It is more than the available balance of ${r.balance} days.`);
    if (r.overlapping_requests) reasons.push('It overlaps time off already requested.');
    return { pass: reasons.length === 0, reasons };
  },

  conformance: {
    session: { person: 42, via_agent: 'act-reference-agent' },
    valid: { plan_code: 'PTO', start_date: '2026-03-02', end_date: '2026-03-04' },
    variant: { plan_code: 'PTO', start_date: '2026-05-11', end_date: '2026-05-12' },
    out_of_policy: { plan_code: 'PTO', start_date: '2026-04-06', end_date: '2026-04-15' },
    // Someone else takes a day of the same balance between the preview and the submit.
    async perturb(db, ids) {
      await db.query(`with e as (insert into event_log (event_type, subject_type, subject_id, payload, actor_service)
          values ('time_off.adjusted', 'employment', $1, '{}', 'act-kit') returning id)
        insert into time_off_ledger (employment_id, plan_code, entry_type, quantity, effective_date, event_id)
        select $1, 'PTO', 'adjustment', -1, date '2026-02-01', id from e`, [ids.employment]);
    },
  },
};
