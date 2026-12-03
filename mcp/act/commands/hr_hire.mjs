// hr/hire: human_only, family employment (security/autonomy). An agent can draft a hire; the person reviews and
// submits it, and the hiring manager decides. Nothing is written to person, employment or assignment until then.
import { ActError } from '../engine.mjs';
import { REGISTRY } from '../registry/generated/commands.mjs';

// AI-004: the input schema, validator and examples come from the registry entry (registry/commands/*.json).
const R = REGISTRY['hr/hire'];

export default {
  id: 'hr/hire',
  title: 'Hire',
  bp_type: 'hire',
  event_prefix: 'worker.hire',
  writes: ['person', 'employment', 'assignment'],
  input_schema: R.input_schema,
  validate: R.validate,

  // HR-030: the core applies an approved hire (0026 hr_event_apply), so the instance carries the core's request and
  // route and the approval step is the core's manager_approval. The core plans it here too, so the preview, the
  // approver and the blocking checks are the ones the approval will apply.
  async plan(tx, input, actor) {
    const jp = (await tx.query(`select id, code, title from job_profile where code = $1`, [input.job_profile_code])).rows[0];
    if (!jp) throw new ActError('INPUT_INVALID', `No job profile ${input.job_profile_code}`);
    const org = (await tx.query(`select id, code, name from org_unit where org_type = 'supervisory' and code = $1`, [input.supervisory_org_code])).rows[0];
    if (!org) throw new ActError('INPUT_INVALID', `No supervisory organization ${input.supervisory_org_code}`);
    // Who may start a hire: the core's initiate rule (bp_action_policy hire/initiate, an HR partner or HR admin whose
    // role reaches the hiring org), as hr_can_initiate applies it. Act's transaction is not a core session, so the
    // core cannot see the actor itself; the same rule is applied here to the signed-in person. hr_can_initiate and
    // core_my_roles (core 0009, 0026) are the source of truth: change this query when they change (delegation, say).
    const may = (await tx.query(`with held as (
        select a.position_id, p.supervisory_org_id from employment e
        join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
        join position p on p.id = a.position_id
        where e.person_id = $1 and e.status in ('active', 'on_leave')),
      roles as (
        select ra.role_code, ra.scope, case when ra.scope in ('org', 'org_subtree') then coalesce(ra.org_unit_id, h.supervisory_org_id) end as org_unit_id
        from role_assignment ra join held h on h.position_id = ra.position_id
        where ra.valid_during @> current_date and ra.scope <> 'segment')
      select exists (select 1 from roles r
        join bp_action_policy bp on bp.role_code = r.role_code and bp.bp_type = 'hire' and bp.action = 'initiate'
        join role_definition d on d.code = r.role_code and d.implicit_scope is null
        where case r.scope when 'all' then true when 'org' then r.org_unit_id = $2
                when 'org_subtree' then exists (select 1 from org_closure c where c.ancestor_id = r.org_unit_id and c.descendant_id = $2)
                else false end) as ok`, [actor.person_id, org.id])).rows[0].ok;
    if (!may) throw new ActError('NOT_AUTHORIZED', `Only an HR partner or HR admin for ${org.code} may start a hire there`);
    if ((await tx.query(`select 1 from person where lower(work_email) = lower($1)`, [input.work_email])).rows.length)
      throw new ActError('INPUT_INVALID', `A person with work email ${input.work_email} already exists`);
    // The position: the open one in the team with this job profile, there on the hire date and held by nobody from
    // then on; lowest position id first.
    const pos = (await tx.query(`select p.id, p.public_id from position p
      where p.supervisory_org_id = $1 and p.job_profile_id = $2 and p.status = 'open' and p.valid_during @> $3::date
        and not exists (select 1 from assignment x where x.position_id = p.id and upper_inf(x.recorded_during)
                        and x.valid_during && daterange($3::date, null))
      order by p.public_id limit 1`, [org.id, jp.id, input.hire_date])).rows[0];
    if (!pos) throw new ActError('INPUT_INVALID', `No open ${jp.code} position in ${org.code} on ${input.hire_date}`);
    const request = {
      position_id: pos.id, hire_date: input.hire_date, worker_type: input.worker_type,
      ...(input.fte != null ? { fte: input.fte } : {}),
      person: { given: input.given_name, family: input.family_name,
        ...(input.preferred_name ? { preferred_name: input.preferred_name } : {}), work_email: input.work_email },
    };
    let core;
    try {
      // p_check_access false: the act policy gate decides who may submit; the core re-plans the same way on approval.
      core = (await tx.query(`select hr_event_plan('hire', $1::jsonb, $2, false) as p`, [JSON.stringify(request), actor.person_id])).rows[0].p;
    } catch (e) {
      if (/^hr_event: /.test(e?.message || '')) throw new ActError('INPUT_INVALID', e.message);
      throw e;
    }
    if (core.blocked)
      throw new ActError('INPUT_INVALID', core.warnings.filter((w) => w.severity === 'error').map((w) => w.message).join(' '));
    // Act posts one approval task. A route of more steps (pay outside the grade) is hr_event's to post.
    if (core.route.length !== 1 || core.route[0].step_key !== 'manager_approval')
      throw new ActError('INPUT_INVALID', `This hire needs ${core.route.map((r) => r.step_key).join(', ') || 'no'} approval; submit it with hr_event`);
    const mgr = (await tx.query(`select employment_id, person_id from hr_org_manager($1, $2::date)`, [org.id, input.hire_date])).rows[0];
    const next = (await tx.query(`select
      (select 'W' || lpad((coalesce(max(substr(worker_number, 2)::int), 0) + 1)::text, 5, '0') from employment where worker_number ~ '^W\\d+$') as n,
      (select 'P-' || lpad((coalesce(max(substr(public_id, 3)::int), 0) + 1)::text, 6, '0') from person where public_id ~ '^P-\\d+$') as p,
      $1::date > current_date as future`, [input.hire_date])).rows[0];
    const preferred = core.person.name;
    const a = core.after;
    return {
      subject_type: 'employment', subject_id: null, effective_date: input.hire_date,
      summary: `Hire ${preferred} as ${jp.title} in ${org.name} (position ${pos.public_id}) from ${input.hire_date}`,
      reads: { job_profile: jp, org, position: pos, manager: mgr ?? null, worker_number: next.n, public_id: next.p },
      approver: { role: 'Manager', person_id: core.route[0].assignee_person_id },
      warnings: core.warnings.map((w) => ({ code: w.rule_id, message: w.message })),
      bp_input: { request, route: core.route.map((r) => r.step_key) },
      approval_step_key: 'manager_approval',
      // The preview of what the core writes on approval (hr_event_apply): numbers are the next free ones now.
      changes: [
        { op: 'insert', table: 'person', as: 'person', row: { public_id: next.p, preferred_name: preferred,
          legal_name: { given: input.given_name, family: input.family_name }, work_email: input.work_email } },
        { op: 'insert', table: 'employment', as: 'employment', row: { person_id: { $ref: 'person' }, worker_number: next.n,
          worker_type: input.worker_type, status: next.future ? 'pre_hire' : 'active', hire_date: input.hire_date, original_hire_date: input.hire_date } },
        { op: 'insert', table: 'assignment', row: { employment_id: { $ref: 'employment' }, position_id: a.position_id, job_profile_id: a.job_profile_id,
          supervisory_org_id: a.supervisory_org_id, manager_employment_id: mgr?.employment_id ?? null, time_type: a.time_type,
          fte: Number(a.fte), location_id: a.location_id, valid_during: `[${input.hire_date},)` } },
      ],
    };
  },

  conformance: {
    session: { person: 3, via_agent: 'act-reference-agent' },
    valid: R.examples.valid,
    variant: R.examples.variant,
    // Another hire is entered between the preview and the submit, so the worker number shown is taken.
    async perturb(db) {
      await db.query(`with p as (insert into person (public_id, preferred_name, legal_name, work_email)
          values ('P-900001', 'Other Hire', '{"given":"Other","family":"Hire"}', 'other.hire@demo.invalid') returning id)
        insert into employment (person_id, worker_number, worker_type, status, hire_date) select id, 'W90001', 'employee', 'active', date '2027-01-04' from p`);
    },
  },
};
