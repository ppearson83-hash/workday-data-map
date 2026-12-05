// INT-031: approval processes are configuration, not records. This reads each process definition from the source,
// stages it as a blueprint `bp_definition` row, and plans a target approval workflow from the staged row where
// the target has one. Whatever cannot be carried (a step, a condition, an approver, a whole process) goes in a
// cannot-map report with a reason. Every in-scope process ends in one or the other, never neither.
//
// Evidence rule: a step and its type come from the tenant's own definition; an approver comes from the group the
// tenant actually routed that step to (step history: step letter and group only). Documentation is never a
// source for an approver. A step that never ran has no known approver and is reported, not guessed.
//
// Nothing here writes to the source or the target. The report names processes, steps and groups (configuration),
// so it is sealed like any run result; it holds no person, transaction or date.
import { readFileSync } from 'node:fs';
import { extract } from './workday.js';
import { stableId } from './stage.js';

const here = p => new URL(p, import.meta.url);
export const loadApprovalConfig = () => JSON.parse(readFileSync(here('../config/approvals.json'), 'utf8'));
export const loadApprovalTarget = (name = 'business_central') => {
  const unknown = () => Object.assign(new Error('unknown target'), { code: 'unknown_target' });
  if (!/^[a-z_]+$/.test(name)) throw unknown();
  try { return JSON.parse(readFileSync(here(`../config/approval_targets/${name}.json`), 'utf8')); } catch (e) { if (e.code === 'ENOENT') throw unknown(); throw e; }
};

const text = v => (v && typeof v === 'object' ? v.descriptor : v) ?? '';
const list = v => (Array.isArray(v) ? v : v == null || v === '' ? [] : [v]).map(text).filter(Boolean);
// Staged definitions carry the source's name in their key, so they can never collide with the blueprint's own.
export const typeKey = process => `workday_${slug(process) || stableId('bp_definition', String(process)).replace(/-/g, '').slice(0, 12)}`;
export const slug = s => String(s).normalize('NFKD').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
const yes = v => v === true || v === 1 || /^(1|y|yes|true)$/i.test(String(v ?? ''));
// jsonb does not keep key order, so staged and read-back values are compared with their keys sorted.
const canon = v => JSON.stringify(v, (_k, x) => (x && typeof x === 'object' && !Array.isArray(x) ? Object.fromEntries(Object.keys(x).sort().map(k => [k, x[k]])) : x));
const APPROVAL = new Set(['approval', 'approval_chain', 'consolidated_approval']);

// Source rows -> neutral processes. A definition's steps arrive as "<definition> step <letter> - <type...>".
export function readProcesses(definitions, history, cfg) {
  const typeOf = raw => (cfg.step_types.find(([name]) => raw === name || raw.startsWith(`${name} `) || raw.startsWith(`${name}:`)) || [])[1] || 'unknown';
  // definition name -> step letter -> { "group|group": times routed }
  const seen = new Map();
  for (const h of history || []) {
    const def = text(h.businessProcessDefinition), key = String(h.order1 ?? '').trim(), groups = list(h.workflowStepSecurityGroup).sort();
    if (!def || !key || !groups.length || !APPROVAL.has(typeOf(text(h.stepType)))) continue;
    const steps = seen.get(def) || seen.set(def, new Map()).get(def), tally = steps.get(key) || steps.set(key, new Map()).get(key);
    tally.set(groups.join('|'), (tally.get(groups.join('|')) || 0) + 1);
  }
  const out = [], rejects = [];
  for (const d of definitions || []) {
    const process = text(d.businessProcessType), raw = list(d.businessProcessSteps);
    if (!process) { rejects.push({ code: 'no_process_type', process: null }); continue; }
    let name = null, unlettered = 0; const steps = [];
    for (const s of raw) {
      const m = /^(.*) step ((?:[a-z][a-z0-9]{0,4}(?:\.[a-z][a-z0-9]{0,4})*)?) - (.*)$/.exec(s);   // the letter is a, b, c.a, d1, e.e2 ...: a label that merely contains " step 2 - " is not split there
      if (!m) { rejects.push({ code: 'unreadable_step', process }); continue; }
      name ??= m[1];
      // Every step of one definition starts with the same definition name; a label that reads like a second marker would split wrongly.
      if (m[1] !== name) { rejects.push({ code: 'steps_disagree_on_definition_name', process }); continue; }
      // A step of a process that picks its next step as it goes has no letter; it is numbered so it stays distinct.
      if (!m[2]) m[2] = `unlettered_${++unlettered}`;
      // History names a step by its letter. Alternatives under one letter (b.a, b.b) share that letter's history.
      const type = typeOf(m[3].trim()), exact = APPROVAL.has(type) ? seen.get(m[1])?.get(m[2]) : null;
      const parent = !exact && APPROVAL.has(type) && m[2].includes('.') ? seen.get(m[1])?.get(m[2].split('.')[0]) : null, routed = exact || parent;
      // The group most often routed to is the step's approver; the others are kept as evidence of a conditional route.
      const ranked = routed ? [...routed.entries()].sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1)) : [];
      steps.push({ key: m[2], source_type: type, source_label: m[3].trim().slice(0, 120), roles: ranked.length ? ranked[0][0].split('|') : [], observed: ranked.length ? ranked[0][1] : 0, other_routes: ranked.slice(1).map(([g, n]) => ({ roles: g.split('|'), observed: n })), shared_letter: !!parent });
    }
    steps.sort((a, b) => a.key.localeCompare(b.key, 'en', { numeric: true }));
    out.push({ process, definition: name || `${process} (no steps)`, default: yes(d.defaultDefinition), inactive: yes(d.inactive), rule_based: yes(d.ruleBasedDefinition), initiators: list(d.initiatingSecurityGroups), steps });
  }
  // History on a step letter that is not an approval step of today's definition (the definition changed since) is
  // counted and left out: it says nothing reliable about the step that now has that letter.
  let stale = 0;
  for (const [def, steps] of seen) { const p = out.find(x => x.definition === def); for (const key of steps.keys()) if (!p || !p.steps.some(s => (s.key === key || s.key.startsWith(`${key}.`)) && APPROVAL.has(s.source_type))) stale++; }
  return { processes: out, rejects, history_steps_not_in_definition: stale, history_steps_usable: [...seen.values()].reduce((n, m) => n + m.size, 0) };
}

// Neutral processes -> blueprint bp_definition rows (core migration 0005). One row per definition, version 1.
export function stageProcesses(processes, cfg) {
  const rows = [], rejects = {}, rejected = [], used = new Set(); let initiators = 0;
  const reject = (code, process) => { rejects[code] = (rejects[code] || 0) + 1; rejected.push({ code, process }); };
  for (const p of processes) {
    const bpType = p.default ? typeKey(p.process) : `${typeKey(p.process)}--${slug(p.definition) || 'variant'}`;
    if (used.has(bpType)) { reject('duplicate_definition', p.process); continue; }
    used.add(bpType); if (p.initiators.length) initiators++;
    const steps = p.steps.filter(s => s.source_type !== 'initiation').map(s => ({ key: s.key, type: cfg.blueprint_step_types[s.source_type] || 'system', role: s.roles.length === 1 ? s.roles[0] : null, condition: null,
      source_type: s.source_type, source_label: s.source_label, roles: s.roles, observed: s.observed, other_routes: s.other_routes, shared_letter: s.shared_letter, evidence: s.roles.length ? 'tenant_history' : 'tenant_definition' }));
    rows.push({ bp_type: bpType, version: 1, active: p.default && !p.inactive, input_schema: JSON.stringify({ title: p.process, 'x-source': { definition: p.definition, default: p.default, rule_based: p.rule_based, id: stableId('bp_definition', bpType) } }), steps: JSON.stringify(steps) });
  }
  // The blueprint decides who may start a process through role assignments, not on the definition row.
  return { tables: { bp_definition: rows }, rejects, rejected, cannot_map: initiators ? [{ field: 'initiatingSecurityGroups', reason: 'the blueprint definition row has no column for who may start a process', definitions: initiators }] : [] };
}

// Staged rows -> the shape the target plans from. jsonb comes back from a staging run as JSON text.
export function readStaged(run) {
  const json = v => (typeof v === 'string' ? JSON.parse(v) : v);
  return (run['core.bp_definition'] || run.bp_definition || []).map(r => { const head = json(r.input_schema) || {}, src = head['x-source'] || {}; return { bp_type: r.bp_type, process: head.title, definition: src.definition, default: !!src.default, active: yes(r.active), rule_based: !!src.rule_based, steps: json(r.steps) || [] }; });
}

// The plan: one workflow per in-scope process the target can hold, and a cannot-map entry for everything else.
export function planApprovals(staged, cfg, target) {
  const workflows = [], cannot = [], byType = new Map(staged.map(p => [p.bp_type, p]));
  const managers = new Set(cfg.line_manager_groups || []);
  const brief = s => ({ step: s.key, source_type: s.source_type, source_label: s.source_label, roles: s.roles });
  for (const want of cfg.in_scope) {
    const base = typeKey(want.process), def = byType.get(base), subject = target.subjects[want.subject];
    const variants = staged.filter(p => p.bp_type.startsWith(`${base}--`));
    const push = (level, reason, more = {}) => cannot.push({ process: want.process, subject: want.subject, level, reason, source: 'tenant_definition', ...more });
    for (const v of variants) push('variant', 'definition_for_one_organisation_or_purpose', { definition: v.definition, steps: v.steps.length, approvers_observed: [...new Set(v.steps.flatMap(s => s.roles || []))] });
    if (!def) { push('process', variants.length ? 'only_non_default_definitions_in_source' : 'not_in_source'); continue; }
    if (!def.active) { push('process', 'inactive_in_source'); continue; }
    if (!subject) { push('process', 'no_target_workflow_for_this_record', { steps: def.steps.map(brief) }); continue; }
    const approvals = def.steps.filter(s => APPROVAL.has(s.source_type));
    if (!approvals.length) { push('process', 'no_approval_step_in_source', { steps: def.steps.map(brief) }); continue; }
    const wf = { process: want.process, subject: want.subject, record: subject.record, event: subject.event, steps: [], sources: ['tenant_definition', 'tenant_history'], create: { api: !!target.create_route?.api, how: target.create_route?.how || null } };
    for (const s of def.steps) {
      if (!APPROVAL.has(s.source_type)) { push('step', 'step_type_has_no_equivalent', brief(s)); continue; }
      if (!target.step_types.includes(s.source_type)) { push('step', 'step_type_has_no_equivalent', brief(s)); continue; }
      if (!s.roles.length) { push('step', 'approver_not_observed', brief(s)); continue; }
      const chain = s.source_type === 'approval_chain' || s.roles.includes('Management Chain');
      const kind = s.roles.every(r => managers.has(r)) ? (chain ? 'line_manager_chain' : 'line_manager') : 'role_group';
      const how = target.approvers[kind];
      if (!how) { push('step', 'approver_kind_has_no_equivalent', { ...brief(s), approver_kind: kind }); continue; }
      // Alternatives under one letter with the same approver are one approval in the target.
      const twin = s.shared_letter && wf.steps.find(x => x.source_step.split('.')[0] === s.key.split('.')[0] && x.roles.join('|') === s.roles.join('|'));
      if (twin) { twin.source_step += `, ${s.key}`; push('gap', 'alternative_steps_become_one_approval', brief(s)); continue; }
      wf.steps.push({ sequence: wf.steps.length + 1, source_step: s.key, source_type: s.source_type, approver_kind: kind, roles: s.roles, ...how, group: kind === 'role_group' ? s.roles.join(' or ') : undefined, evidence: { source: 'tenant_history', observed: s.observed, shared_letter: !!s.shared_letter } });
      if (kind === 'role_group') push('gap', 'role_is_resolved_per_organisation_in_source', { ...brief(s), note: how.needs });
      else push('gap', 'manager_comes_from_target_user_setup', { ...brief(s), note: how.needs });
      if (kind === 'line_manager' && s.roles.some(r => (cfg.second_level_manager_groups || []).includes(r))) push('gap', 'second_level_manager_becomes_direct_approver', brief(s));
      if (s.source_type === 'approval_chain' && kind === 'role_group') push('gap', 'approval_chain_becomes_one_approval', brief(s));
      if (s.key.includes('.') && !s.shared_letter) push('gap', 'steps_at_one_order_become_sequential', brief(s));
      for (const o of s.other_routes || []) push('gap', 'step_also_routed_to_another_group', { step: s.key, roles: o.roles, observed: o.observed });
    }
    if (!wf.steps.length) { push('process', 'no_approver_could_be_mapped', { source: 'tenant_history' }); continue; }
    // Entry conditions on a step cannot be read through the API, so every planned step is unconditional.
    push('gap', 'step_conditions_not_readable', { steps: approvals.length });
    if (def.rule_based) push('gap', 'rule_based_definition');
    workflows.push(wf);
  }
  const decided = new Set([...workflows.map(w => w.process), ...cannot.filter(c => c.level === 'process').map(c => c.process)]);
  const neither = cfg.in_scope.filter(w => !decided.has(w.process)).length;
  if (neither) throw Object.assign(new Error('a process ended with neither a workflow nor a cannot-map entry'), { code: 'approval_plan_incomplete' });
  const count = f => cannot.filter(f).length;
  return { workflows, cannot_map: cannot, counts: { in_scope: cfg.in_scope.length, workflows: workflows.length, workflow_steps: workflows.reduce((n, w) => n + w.steps.length, 0), cannot_map_processes: count(c => c.level === 'process'), cannot_map_steps: count(c => c.level === 'step'), gaps: count(c => c.level === 'gap'), variants: count(c => c.level === 'variant') } };
}

// The command. Default route is staging: the plan is made only from what the staging run holds.
export async function approvals({ wd }, cfg, { via = 'staging', target = 'business_central', runId, stage, extra = {}, apply = false, today = new Date() } = {}) {
  // MIGRATION RULE MIG-10 (migrate/PLAYBOOK.md)
  if (apply) throw Object.assign(new Error('creating workflows in the target is a separate step that needs a named go-ahead; this command only writes the plan'), { code: 'approvals_plan_only' });
  if (via !== 'staging' && via !== 'direct') throw Object.assign(new Error('unknown route'), { code: 'unknown_route' });
  const acfg = cfg.approvals || loadApprovalConfig(), tgt = target && typeof target === 'object' ? target : loadApprovalTarget(String(target));
  if (Array.isArray(tgt) || !tgt.subjects || !tgt.approvers || !Array.isArray(tgt.step_types)) throw Object.assign(new Error('unknown target'), { code: 'unknown_target' });
  const end = new Date(today.getTime() + 86400000).toISOString().slice(0, 10);
  const params = { ...(cfg.params || {}), history_start: `${acfg.history_start || '2000-01-01'}T00:00:00Z`, history_end: `${end}T00:00:00Z`, ...extra };
  const definitions = await extract(wd, acfg.source.definitions, params), history = await extract(wd, acfg.source.history, params);
  const { processes, rejects, history_steps_not_in_definition: stale, history_steps_usable: usable } = readProcesses(definitions, history, acfg);
  const staged = stageProcesses(processes, acfg);
  const report = { mode: 'plan_only', route: via, target: tgt.target, source: { definitions: definitions.length, history_rows: history.length, processes: processes.length, unreadable: rejects.length, history_steps_not_in_definition: stale, history_from: (acfg.history_start || '2000-01-01') } };
  let rows = staged.tables;
  if (via === 'staging') {
    if (!stage) throw Object.assign(new Error('no staging builder'), { code: 'staging_build_failed' });
    const run = stage(staged, { runId: runId || `run-${today.toISOString().slice(0, 10)}`, source: 'workday:bp_definition', tables: ['core.bp_definition'] });
    // The blueprint ships definitions of its own (its seed processes). Only the rows this run staged are read
    // back, and each must come back exactly as staged.
    const mine = new Map(staged.tables.bp_definition.map(r => [r.bp_type, r])), same = (a, b) => canon(JSON.parse(a)) === canon(typeof b === 'string' ? JSON.parse(b) : b);
    const back = (run.tables['core.bp_definition'] || []).filter(r => mine.has(r.bp_type) && same(mine.get(r.bp_type).steps, r.steps) && same(mine.get(r.bp_type).input_schema, r.input_schema));
    rows = { 'core.bp_definition': back };
    if (back.length !== mine.size) throw Object.assign(new Error('staged definitions read back do not match the definitions staged'), { code: 'staging_readback_mismatch' });
    report.staging = { run_id: run.run_id, contract_version: 1, tables: run.manifest, stage_rejects: staged.rejects, cannot_map: staged.cannot_map };
  }
  const plan = planApprovals(readStaged(rows), acfg, tgt);
  Object.assign(report, { counts: plan.counts, workflows: plan.workflows, cannot_map: plan.cannot_map });
  // What stops the run: nothing read (a source user without access reads as "nothing exists", which is not a
  // finding), or a refused definition of a process that is in scope. A refused definition elsewhere is counted.
  const scope = new Set(acfg.in_scope.map(w => w.process)), refused = [...rejects, ...staged.rejected];
  report.source.refused_in_scope = refused.filter(r => scope.has(r.process)).length;
  report.status = 'ok';
  if (!definitions.length) Object.assign(report, { status: 'stopped', reason: 'no_definitions_read' });
  else if (rejects.some(r => r.code === 'no_process_type')) Object.assign(report, { status: 'stopped', reason: 'definitions_without_a_process_type' });
  else if (!history.length) Object.assign(report, { status: 'stopped', reason: 'no_step_history_read' });
  else if (!usable) Object.assign(report, { status: 'stopped', reason: 'no_usable_step_history' });
  else if (report.source.refused_in_scope) Object.assign(report, { status: 'stopped', reason: 'source_definitions_refused' });
  return report;
}
