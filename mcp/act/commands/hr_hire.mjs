// hr/hire: human_only, family employment (security/autonomy). An agent can draft a hire; the person reviews and
// submits it, and the hiring manager decides. Nothing is written to person, employment or assignment until then.
import { ActError } from '../engine.mjs';

export default {
  id: 'hr/hire',
  title: 'Hire',
  bp_type: 'hire',
  event_prefix: 'worker.hire',
  writes: ['person', 'employment', 'assignment'],
  input_schema: {
    type: 'object', required: ['given_name', 'family_name', 'work_email', 'job_profile_code', 'supervisory_org_code', 'hire_date', 'worker_type'],
    properties: {
      given_name: { type: 'string' }, family_name: { type: 'string' }, preferred_name: { type: 'string' }, work_email: { type: 'string' },
      job_profile_code: { type: 'string' }, supervisory_org_code: { type: 'string' }, hire_date: { type: 'date' },
      worker_type: { type: 'string', enum: ['employee', 'contingent'] }, fte: { type: 'number', minimum: 0.1, maximum: 1 },
    },
  },

  async plan(tx, input) {
    const jp = (await tx.query(`select id, code, title from job_profile where code = $1`, [input.job_profile_code])).rows[0];
    if (!jp) throw new ActError('INPUT_INVALID', `No job profile ${input.job_profile_code}`);
    const org = (await tx.query(`select id, code, name from org_unit where org_type = 'supervisory' and code = $1`, [input.supervisory_org_code])).rows[0];
    if (!org) throw new ActError('INPUT_INVALID', `No supervisory organization ${input.supervisory_org_code}`);
    if ((await tx.query(`select 1 from person where lower(work_email) = lower($1)`, [input.work_email])).rows.length)
      throw new ActError('INPUT_INVALID', `A person with work email ${input.work_email} already exists`);
    // The org's manager: the manager most of its members report to.
    const mgr = (await tx.query(`select m.id as employment_id, m.person_id from worker_current w join employment m on m.id = w.manager_employment_id
      where w.supervisory_org_id = $1 group by m.id, m.person_id order by count(*) desc, m.person_id limit 1`, [org.id])).rows[0];
    const next = (await tx.query(`select
      (select 'W' || lpad((coalesce(max(substr(worker_number, 2)::int), 0) + 1)::text, 5, '0') from employment where worker_number ~ '^W\\d+$') as n,
      (select 'P-' || lpad((coalesce(max(substr(public_id, 3)::int), 0) + 1)::text, 6, '0') from person where public_id ~ '^P-\\d+$') as p`)).rows[0];
    const preferred = input.preferred_name || `${input.given_name} ${input.family_name}`;
    return {
      subject_type: 'employment', subject_id: null, effective_date: input.hire_date,
      summary: `Hire ${preferred} as ${jp.title} in ${org.name} from ${input.hire_date}`,
      reads: { job_profile: jp, org, manager: mgr ?? null, worker_number: next.n, public_id: next.p },
      approver: { role: 'Manager', person_id: mgr?.person_id ?? null },
      warnings: [],
      changes: [
        { op: 'insert', table: 'person', as: 'person', row: { public_id: next.p, preferred_name: preferred,
          legal_name: { given: input.given_name, family: input.family_name }, work_email: input.work_email } },
        { op: 'insert', table: 'employment', as: 'employment', row: { person_id: { $ref: 'person' }, worker_number: next.n,
          worker_type: input.worker_type, status: 'active', hire_date: input.hire_date, original_hire_date: input.hire_date } },
        { op: 'insert', table: 'assignment', row: { employment_id: { $ref: 'employment' }, job_profile_id: jp.id, supervisory_org_id: org.id,
          manager_employment_id: mgr?.employment_id ?? null, fte: input.fte ?? 1, valid_during: `[${input.hire_date},)` } },
      ],
    };
  },

  conformance: {
    session: { person: 3, via_agent: 'act-reference-agent' },
    valid: { given_name: 'Ada', family_name: 'Example', work_email: 'ada.example@demo.invalid', job_profile_code: 'ENG',
      supervisory_org_code: 'SUP-018', hire_date: '2027-01-04', worker_type: 'employee' },
    variant: { given_name: 'Ben', family_name: 'Example', work_email: 'ben.example@demo.invalid', job_profile_code: 'CON',
      supervisory_org_code: 'SUP-018', hire_date: '2027-02-01', worker_type: 'contingent' },
    // Another hire is entered between the preview and the submit, so the worker number shown is taken.
    async perturb(db) {
      await db.query(`with p as (insert into person (public_id, preferred_name, legal_name, work_email)
          values ('P-900001', 'Other Hire', '{"given":"Other","family":"Hire"}', 'other.hire@demo.invalid') returning id)
        insert into employment (person_id, worker_number, worker_type, status, hire_date) select id, 'W90001', 'employee', 'active', date '2027-01-04' from p`);
    },
  },
};
