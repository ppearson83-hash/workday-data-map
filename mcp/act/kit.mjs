#!/usr/bin/env node
// AI-002 conformance kit. Every act command, in any module, must pass all of these checks before it ships.
//
//   import { runConformance } from 'mcp/act/kit.mjs';
//   const report = await runConformance(myCommand);                 // against the reference server and database
//   const report = await runConformance(myCommand, { makeServer });  // against another implementation of the contract
//
//   await runConformance(myCommand, { only: ['K05'] })               // some checks
//   node mcp/act/kit.mjs [--out DIR]     runs the kit on the four reference commands and writes conformance.{json,md}
//
// A command module provides `conformance`: the signed-in person (`session`), a `valid` input, a different `variant`
// input, an `out_of_policy` input for rule_completed commands, and `perturb(db, ids)`, which changes data the
// dry-run read so that the preview is stale. Each check runs on a fresh copy of the reference database.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { openReferenceDb, uid, SCHEMAS } from './db.mjs';
import { loadPolicy } from './policy.mjs';
import { createActServer, CONTRACT, ADVERSE_STATUS } from './engine.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const TOKEN_TABLE = 'public.act_dry_run_token';
const CONTRACT_TABLES = /^public\.(event_log|audit_chain|audit_salt|bp_instance|bp_task|outbox|act_dry_run_token|act_idempotency|autonomy_agent_usage|autonomy_agent_counter)$/;   // usage and counter: SEC-006/SEC-042 count agent writes; audit_chain: one link per event_log row (SEC-007); audit_salt: its salt (SEC-011)
const ADVERSE_EVENT = /\.(denied|rejected|refused|declined|cancell?ed|rescinded|reversed|clawback|clawed_back)$/i;
const SPOOF = { via_agent: 'spoofed-agent', recorded_at: '2001-01-01T00:00:00Z', recorded_during: '[2001-01-01 00:00:00+00,)' };

// ---------- database snapshots ----------
/** Every row of every table, as JSON text, with a sha256 per table and overall. */
export async function snapshot(db) {
  const tables = (await db.query(`select n.nspname || '.' || c.relname as t from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where c.relkind in ('r', 'p') and n.nspname = any($1) order by 1`, [SCHEMAS])).rows.map((r) => r.t);
  const out = {};
  for (const t of tables) {
    const rows = (await db.query(`select to_jsonb(x)::text as j from ${t} x`)).rows.map((r) => r.j).sort();
    out[t] = { count: rows.length, sha256: crypto.createHash('sha256').update(rows.join('\n')).digest('hex'), rows };
  }
  const sha256 = crypto.createHash('sha256').update(tables.map((t) => `${t}:${out[t].sha256}`).join('\n')).digest('hex');
  return { sha256, tables: out };
}
export const changedTables = (a, b) => Object.keys(b.tables).filter((t) => a.tables[t]?.sha256 !== b.tables[t].sha256);
const addedRows = (a, b, t) => { const before = new Set(a.tables[t]?.rows || []); return b.tables[t].rows.filter((r) => !before.has(r)).map((r) => JSON.parse(r)); };
const counts = (s) => Object.fromEntries(Object.entries(s.tables).map(([t, v]) => [t, v.count]));
const short = (s) => s.sha256.slice(0, 16);

// ---------- harness ----------
const defaultServer = (db, { command, env }) => createActServer({ db, policy: loadPolicy(), commands: [command], env });

async function fixture(command, opts, { env = {}, person } = {}) {
  const db = await openReferenceDb();
  const server = await (opts.makeServer || defaultServer)(db, { command, env });
  const c = command.conformance;
  const person_id = await uid(db, 'person', person ?? c.session.person);
  const ids = {
    person_id,
    employment: (await db.query(`select id from employment where person_id = $1 order by hire_date limit 1`, [person_id])).rows[0]?.id,
    email: (await db.query(`select work_email from person where id = $1`, [person_id])).rows[0]?.work_email,
  };
  const session = { person_id, via_agent: c.session.via_agent ?? 'act-conformance-agent' };
  return { db, server, ids, session, c, close: () => db.close() };
}

const key = () => `kit-${crypto.randomUUID()}`;
const errCode = (r) => r?.error?.code ?? null;
const has = (o, p) => p.split('.').reduce((v, k) => (v && typeof v === 'object' && k in v ? v[k] : undefined), o) !== undefined;

function check(id, name) {
  const notes = [];
  return {
    id, name, notes,
    expect(ok, msg) { if (!ok) notes.push(msg); return ok; },
    done(extra = {}) { return { id, name, pass: notes.length === 0, detail: notes, ...extra }; },
  };
}

async function dryAndSubmit(f, input, extra = {}) {
  const d = await f.server.dryRun(f.session, { command: f.c.command ?? extra.command, input, ...extra.dry });
  if (d.error) return { d };
  const s = await f.server.submit(f.session, { command: d.command, input, dry_run_token: d.dry_run_token, idempotency_key: extra.key ?? key(), ...extra.sub });
  return { d, s };
}

// ---------- the checks ----------
const CHECKS = [
  ['K01', 'Tier comes from the SEC-002 policy file', async (command, opts, k) => {
    const pol = loadPolicy().lookup(command.policy_id ?? command.id);
    if (!k.expect(pol, `${command.id} is not in security/autonomy/commands.csv`)) return {};
    k.expect(!('tier' in command) || command.tier === pol.tier, `the command declares tier '${command.tier}' but the policy says '${pol.tier}'`);
    const f = await fixture(command, opts);
    try {
      const d = await f.server.dryRun(f.session, { command: command.id, input: f.c.valid });
      k.expect(!d.error, `dry-run failed: ${JSON.stringify(d.error)}`);
      k.expect(d.tier === pol.tier && d.routing?.tier === pol.tier, `dry-run reports tier ${d.tier}, policy says ${pol.tier}`);
      if (pol.tier === 'rule_completed') k.expect(d.routing?.rule?.id === pol.rule.id && d.routing?.rule?.version === pol.rule.version,
        `dry-run names rule ${d.routing?.rule?.id} v${d.routing?.rule?.version}, policy says ${pol.rule.id} v${pol.rule.version}`);
      return { tier: pol.tier, rule: pol.rule?.id ?? null };
    } finally { await f.close(); }
  }],

  ['K02', 'Dry-run response has every contract field', async (command, opts, k) => {
    const f = await fixture(command, opts);
    try {
      const d = await f.server.dryRun(f.session, { command: command.id, input: f.c.valid });
      for (const p of ['contract', 'mode', 'command', 'tier', 'summary', 'diff', 'routing.outcome', 'routing.requires_approval', 'routing.approver.role',
        'routing.approver.person_id', 'warnings', 'actor.requesting_person_id', 'actor.via_agent', 'dry_run_token', 'expires_at'])
        k.expect(has(d, p), `dry-run response lacks ${p}`);
      k.expect(d.contract === CONTRACT && d.mode === 'dry_run', `contract/mode are ${d.contract}/${d.mode}`);
      k.expect(Array.isArray(d.diff) && d.diff.length > 0 && d.diff.every((c) => c.op && c.table && c.row && c.applies), 'diff must list each change with op, table, row and applies');
      k.expect(typeof d.routing?.requires_approval === 'boolean', 'routing.requires_approval must be true or false');
      k.expect(d.actor?.requesting_person_id === f.session.person_id, 'actor.requesting_person_id is not the signed-in person');
      return {};
    } finally { await f.close(); }
  }],

  ['K03', 'A dry-run changes nothing but the token store', async (command, opts, k) => {
    const f = await fixture(command, opts);
    try {
      const before = await snapshot(f.db);
      const d = await f.server.dryRun(f.session, { command: command.id, input: f.c.valid });
      const after = await snapshot(f.db);
      const changed = changedTables(before, after);
      k.expect(!d.error, `dry-run failed: ${JSON.stringify(d.error)}`);
      k.expect(changed.every((t) => t === TOKEN_TABLE), `dry-run changed ${changed.filter((t) => t !== TOKEN_TABLE).join(', ')}`);
      k.expect(after.tables[TOKEN_TABLE].count === before.tables[TOKEN_TABLE].count + 1, 'dry-run did not store exactly one token');
      const strip = (s) => crypto.createHash('sha256').update(Object.keys(s.tables).filter((t) => t !== TOKEN_TABLE).map((t) => s.tables[t].sha256).join('\n')).digest('hex').slice(0, 16);
      return { checksums: { before: short(before), after: short(after), before_without_tokens: strip(before), after_without_tokens: strip(after), changed } };
    } finally { await f.close(); }
  }],

  ['K04', 'Submit without a valid token is refused and writes nothing', async (command, opts, k) => {
    const f = await fixture(command, opts);
    try {
      const d = await f.server.dryRun(f.session, { command: command.id, input: f.c.valid });
      const before = await snapshot(f.db);
      const cases = [
        ['no token', { command: command.id, input: f.c.valid, idempotency_key: key() }, 'TOKEN_MISSING', f.session],
        ['made-up token', { command: command.id, input: f.c.valid, dry_run_token: 'not-a-token', idempotency_key: key() }, 'TOKEN_INVALID', f.session],
        ['token for other input', { command: command.id, input: f.c.variant, dry_run_token: d.dry_run_token, idempotency_key: key() }, 'TOKEN_INPUT_MISMATCH', f.session],
        ['token of another person', { command: command.id, input: f.c.valid, dry_run_token: d.dry_run_token, idempotency_key: key() }, 'TOKEN_INVALID',
          { person_id: await uid(f.db, 'person', 43), via_agent: f.session.via_agent }],
        ['token of another agent', { command: command.id, input: f.c.valid, dry_run_token: d.dry_run_token, idempotency_key: key() }, 'TOKEN_INVALID',
          { person_id: f.session.person_id, via_agent: 'another-agent' }],
        ['no idempotency key', { command: command.id, input: f.c.valid, dry_run_token: d.dry_run_token }, 'IDEMPOTENCY_KEY_MISSING', f.session],
      ];
      const got = {};
      for (const [label, req, want, session] of cases) {
        const r = await f.server.submit(session, req);
        got[label] = errCode(r);
        k.expect(errCode(r) === want, `${label}: expected ${want}, got ${errCode(r) ?? 'success'}`);
      }
      const after = await snapshot(f.db);
      k.expect(after.sha256 === before.sha256, `a refused submit changed ${changedTables(before, after).join(', ')}`);
      return { codes: got, checksums: { before: short(before), after: short(after) } };
    } finally { await f.close(); }
  }],

  ['K05', 'Submit after the data changed is refused as STALE_DIFF and writes nothing', async (command, opts, k) => {
    const f = await fixture(command, opts);
    try {
      const d = await f.server.dryRun(f.session, { command: command.id, input: f.c.valid });
      await f.c.perturb(f.db, f.ids);
      const before = await snapshot(f.db);
      const r = await f.server.submit(f.session, { command: command.id, input: f.c.valid, dry_run_token: d.dry_run_token, idempotency_key: key() });
      const after = await snapshot(f.db);
      k.expect(errCode(r) === 'STALE_DIFF', `expected STALE_DIFF, got ${errCode(r) ?? 'success'}`);
      k.expect(after.sha256 === before.sha256, `a stale submit changed ${changedTables(before, after).join(', ')}`);
      return { checksums: { before: short(before), after: short(after) } };
    } finally { await f.close(); }
  }],

  ['K06', 'The same idempotency key gives one event and the same event id', async (command, opts, k) => {
    const f = await fixture(command, opts);
    try {
      const ev = async () => Number((await f.db.query(`select count(*)::int as n from event_log`)).rows[0].n);
      const e0 = await ev();
      const kk = key();
      const d = await f.server.dryRun(f.session, { command: command.id, input: f.c.valid });
      const req = { command: command.id, input: f.c.valid, dry_run_token: d.dry_run_token, idempotency_key: kk };
      const a = await f.server.submit(f.session, req);
      const b = await f.server.submit(f.session, req);
      k.expect(!a.error, `first submit failed: ${JSON.stringify(a.error)}`);
      k.expect(a.event_id != null && a.event_id === b.event_id, `same key gave event ${a.event_id} then ${b.event_id}`);
      k.expect(b.replayed === true && a.replayed === false, 'the repeat must say replayed: true and the first replayed: false');
      k.expect((await ev()) - e0 === 1, `two submits with one key wrote ${(await ev()) - e0} events`);
      // Two at once, as when a client retries before the first answer arrives.
      const d2 = await f.server.dryRun(f.session, { command: command.id, input: f.c.variant });
      const k2 = key();
      const req2 = { command: command.id, input: f.c.variant, dry_run_token: d2.dry_run_token, idempotency_key: k2 };
      const [x, y] = await Promise.all([f.server.submit(f.session, req2), f.server.submit(f.session, req2)]);
      k.expect(!x.error && !y.error && x.event_id === y.event_id, `concurrent submits gave ${x.event_id ?? errCode(x)} and ${y.event_id ?? errCode(y)}`);
      k.expect((await ev()) - e0 === 2, `concurrent submits with one key wrote ${(await ev()) - e0 - 1} events`);
      // A used token cannot be spent again under a new key, and a key cannot be reused for a different request.
      const reuse = await f.server.submit(f.session, { ...req, idempotency_key: key() });
      k.expect(errCode(reuse) === 'TOKEN_USED', `a used token with a new key gave ${errCode(reuse) ?? 'success'}, expected TOKEN_USED`);
      const clash = await f.server.submit(f.session, { ...req2, idempotency_key: kk });
      k.expect(errCode(clash) === 'IDEMPOTENCY_CONFLICT', `a key reused for a different request gave ${errCode(clash) ?? 'success'}, expected IDEMPOTENCY_CONFLICT`);
      k.expect((await ev()) - e0 === 2, 'refused submits wrote events');
      return { event_id: a.event_id, replay_event_id: b.event_id, events_written: (await ev()) - e0 };
    } finally { await f.close(); }
  }],

  ['K07', 'Submit response states approval, actor and who completed the step', async (command, opts, k) => {
    const f = await fixture(command, opts);
    try {
      const pol = loadPolicy().lookup(command.policy_id ?? command.id);
      const { s } = await dryAndSubmit(f, f.c.valid, { command: command.id });
      if (!k.expect(s && !s.error, `submit failed: ${JSON.stringify(s?.error)}`)) return {};
      k.expect(typeof s.requires_approval === 'boolean', 'requires_approval must be true or false');
      k.expect(s.actor && s.actor.requesting_person_id === f.session.person_id, 'actor.requesting_person_id must be the signed-in person');
      k.expect(s.actor && 'via_agent' in s.actor, 'actor.via_agent must be present (null when the person acted directly)');
      k.expect(typeof s.event_id === 'number', 'event_id must be a number');
      k.expect(['completed', 'awaiting_approval', 'draft_saved'].includes(s.status), `status ${s.status} is not a contract status`);
      if (s.requires_approval) {
        k.expect(s.completed_by == null, 'a step that still needs approval cannot name who completed it');
        const t = s.next_step?.task_id && (await f.db.query(`select assignee_person_id, status from bp_task where id = $1`, [s.next_step.task_id])).rows[0];
        k.expect(t && t.assignee_person_id && t.status === 'open', 'next_step must point at an open task for a named person');
      } else {
        k.expect(pol.tier === 'rule_completed', `a ${pol.tier} command completed without approval`);
        const cb = s.completed_by || {};
        k.expect(cb.kind === 'rule' && cb.rule_id === pol.rule?.id, `completed_by must name rule ${pol.rule?.id}`);
        // AI-034: the command's own wording; a wording that depends on the plan is checked for the rule and the person only.
        const esc = (x) => String(x).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        const verb = typeof command.rule_completion === 'function' ? '[A-Z][^.]*' : esc(command.rule_completion?.verb ?? 'Approved');
        k.expect(new RegExp(`^${verb} by rule ${esc(cb.rule_id)}, not by a person`, 'i').test(cb.statement || ''), "completed_by.statement must say '<the command's verb> by rule R, not by a person.'");
        k.expect(cb.ask_for_human?.tool && cb.ask_for_human?.arguments?.event_id === s.event_id, 'completed_by.ask_for_human must be one call naming this event');
        const h = cb.ask_for_human && await f.server.requestHuman(f.session, cb.ask_for_human.arguments);
        k.expect(h && !h.error && h.task_id && h.assignee_person_id, `asking for a human failed: ${JSON.stringify(h?.error ?? h)}`);
        if (h?.task_id) {
          const t = (await f.db.query(`select assignee_person_id, status, step_type from bp_task where id = $1`, [h.task_id])).rows[0];
          k.expect(t?.status === 'open' && t.assignee_person_id && t.assignee_person_id !== f.session.person_id, 'the review task must be open for a named person other than the requester');
        }
      }
      return { status: s.status, requires_approval: s.requires_approval, completed_by: s.completed_by?.statement ?? null };
    } finally { await f.close(); }
  }],

  ['K08', 'The server sets via_agent, the actor and the recorded times', async (command, opts, k) => {
    const results = {};
    for (const [label, via] of [['via an agent', undefined], ['by the person directly', null]]) {
      const f = await fixture(command, opts);
      try {
        if (via === null) f.session = { person_id: f.session.person_id, via_agent: null };
        const other = await uid(f.db, 'person', 43);
        const spoofed = { ...f.c.valid, ...SPOOF, actor_person_id: other };
        const extra = { ...SPOOF, actor_person_id: other, requesting_person_id: other };
        const before = await snapshot(f.db);
        const d = await f.server.dryRun(f.session, { command: command.id, input: spoofed, ...extra });
        if (!k.expect(!d.error, `${label}: dry-run with spoofed fields failed: ${JSON.stringify(d.error)}`)) continue;
        const s = await f.server.submit(f.session, { command: command.id, input: spoofed, ...extra, dry_run_token: d.dry_run_token, idempotency_key: key() });
        if (!k.expect(!s.error, `${label}: submit with spoofed fields failed: ${JSON.stringify(s.error)}`)) continue;
        k.expect((s.warnings || []).some((w) => w.code === 'SERVER_FIELD_IGNORED'), `${label}: the response must warn SERVER_FIELD_IGNORED`);
        const now = (await f.db.query('select now() as t')).rows[0].t;
        const e = (await f.db.query(`select actor_person_id, via_agent, recorded_at, bp_instance_id from event_log where id = $1`, [s.event_id])).rows[0];
        const want = f.session.via_agent ?? null;
        k.expect(e?.actor_person_id === f.session.person_id, `${label}: event_log.actor_person_id is ${e?.actor_person_id}, not the signed-in person`);
        k.expect((e?.via_agent ?? null) === want, `${label}: event_log.via_agent is ${e?.via_agent}, the sign-in says ${want}`);
        k.expect(e && Math.abs(e.recorded_at - now) < 5 * 60e3, `${label}: event_log.recorded_at ${e?.recorded_at?.toISOString?.()} is not the server's time`);
        const bp = e && (await f.db.query(`select initiator_person_id, via_agent from bp_instance where id = $1`, [e.bp_instance_id])).rows[0];
        k.expect(bp?.initiator_person_id === f.session.person_id && (bp?.via_agent ?? null) === want, `${label}: bp_instance actor fields were not set from the sign-in`);
        const after = await snapshot(f.db);
        const leaked = [];
        for (const t of changedTables(before, after)) {
          for (const row of addedRows(before, after, t)) {
            const txt = JSON.stringify(row);
            if (txt.includes('2001-01-01') || txt.includes('spoofed-agent') || txt.includes(other)) leaked.push(t);
            if ('recorded_during' in row) {
              const lower = /^[[(]"?([^",]+)"?,/.exec(String(row.recorded_during))?.[1];
              const ms = lower && Date.parse(lower.replace(' ', 'T').replace(/([+-]\d\d)$/, '$1:00'));
              if (ms !== e.recorded_at.getTime()) leaked.push(`${t}.recorded_during=${row.recorded_during}`);
            }
          }
        }
        k.expect(leaked.length === 0, `${label}: caller values reached ${[...new Set(leaked)].join(', ')}`);
        results[label] = { via_agent: e?.via_agent ?? null, recorded_at: e?.recorded_at?.toISOString?.() };
      } finally { await f.close(); }
    }
    return { set_by_server: results };
  }],

  ['K09', 'No rule completes an outcome against the person; agents never decide', async (command, opts, k) => {
    const pol = loadPolicy().lookup(command.policy_id ?? command.id);
    const out = {};
    const scan = (before, after, label) => {
      for (const t of changedTables(before, after)) for (const row of addedRows(before, after, t)) {
        for (const col of ['status', 'state', 'entry_type', 'decision'])
          if (typeof row[col] === 'string' && ADVERSE_STATUS.test(row[col])) k.expect(false, `${label}: wrote ${t}.${col} = ${row[col]}`);
        if (t === 'public.event_log' && ADVERSE_EVENT.test(row.event_type)) k.expect(false, `${label}: wrote event ${row.event_type}`);
      }
    };
    if (pol.tier === 'rule_completed') {
      if (!k.expect(command.conformance.out_of_policy, 'a rule_completed command must provide an out_of_policy input')) return {};
      // 1. In policy: the rule may say yes, and nothing it writes is against the person.
      let f = await fixture(command, opts);
      try {
        const before = await snapshot(f.db);
        const { s } = await dryAndSubmit(f, f.c.valid, { command: command.id });
        scan(before, await snapshot(f.db), 'in policy');
        out.in_policy = s?.status;
      } finally { await f.close(); }
      // 2. Out of policy: routed to a named person with the rule's reasons, nothing applied, nothing refused.
      f = await fixture(command, opts);
      try {
        const before = await snapshot(f.db);
        const { d, s } = await dryAndSubmit(f, f.c.out_of_policy, { command: command.id });
        k.expect(d.routing?.rule?.verdict === 'route' && d.routing?.rule?.reasons?.length > 0, 'out of policy: the dry-run must show the rule routing it, with reasons');
        k.expect(s && !s.error && s.requires_approval === true && s.status === 'awaiting_approval', `out of policy: expected awaiting_approval, got ${s?.status ?? errCode(s)}`);
        const t = s?.task_id && (await f.db.query(`select assignee_person_id, comment, status from bp_task where id = $1`, [s.task_id])).rows[0];
        k.expect(t?.assignee_person_id && t.assignee_person_id !== f.session.person_id && t.status === 'open', 'out of policy: the task must be open for a named person other than the requester');
        for (const r of d.routing?.rule?.reasons || []) k.expect(t?.comment?.includes(r), `out of policy: the task does not carry the rule's reason "${r}"`);
        const after = await snapshot(f.db);
        const domain = changedTables(before, after).filter((x) => !CONTRACT_TABLES.test(x));
        k.expect(domain.length === 0, `out of policy: domain tables were written before a person decided: ${domain.join(', ')}`);
        scan(before, after, 'out of policy');
        out.out_of_policy = { status: s?.status, routed_to: t?.assignee_person_id ?? null, reasons: d.routing?.rule?.reasons };
      } finally { await f.close(); }
      // 3. Kill switch on: the same in-policy request goes to a person.
      f = await fixture(command, opts, { env: { [pol.rule.kill_switch]: '1' } });
      try {
        const { s } = await dryAndSubmit(f, f.c.valid, { command: command.id });
        k.expect(s && s.requires_approval === true && s.completed_by == null, `kill switch ${pol.rule.kill_switch} on: the rule still completed the step`);
        out.kill_switch = s?.status;
      } finally { await f.close(); }
    } else {
      // draft_only and human_only: an agent's submit is a draft for the person; nothing is applied, nothing decided.
      const f = await fixture(command, opts);
      try {
        const before = await snapshot(f.db);
        const { s } = await dryAndSubmit(f, f.c.valid, { command: command.id });
        const after = await snapshot(f.db);
        k.expect(s && !s.error && s.status === 'draft_saved' && s.requires_approval === true, `an agent's submit must save a draft, got ${s?.status ?? errCode(s)}`);
        const domain = changedTables(before, after).filter((x) => !CONTRACT_TABLES.test(x));
        k.expect(domain.length === 0, `an agent's ${pol.tier} submit wrote ${domain.join(', ')}`);
        const decided = addedRows(before, after, 'public.bp_task').filter((t) => t.status !== 'open' || t.decided_by);
        k.expect(decided.length === 0, `an agent's ${pol.tier} submit closed or decided a task`);
        scan(before, after, 'agent draft');
        out.agent_submit = s?.status;
      } finally { await f.close(); }
    }
    return out;
  }],
];

export async function runConformance(command, opts = {}) {
  const pol = loadPolicy().lookup(command.policy_id ?? command.id);
  const checks = [];
  for (const [id, name, fn] of CHECKS) {
    if (opts.only && !opts.only.includes(id)) continue;
    const k = check(id, name);
    let extra = {};
    try { extra = (await fn(command, opts, k)) || {}; }
    catch (e) { k.expect(false, `threw: ${e.message}`); }
    checks.push(k.done(extra));
  }
  return { command: command.id, tier: pol?.tier ?? null, rule: pol?.rule?.id ?? null, passed: checks.every((c) => c.pass), checks };
}

export function reportMarkdown(reports) {
  const lines = ['# Act tool conformance (AI-002)', '', `Contract ${CONTRACT}. Each check ran on a fresh copy of the PGlite reference database.`, ''];
  lines.push('| Command | Tier | Rule | Result |', '|---|---|---|---|');
  for (const r of reports) lines.push(`| ${r.command} | ${r.tier} | ${r.rule ?? ''} | ${r.passed ? 'pass' : '**FAIL**'} |`);
  for (const r of reports) {
    lines.push('', `## ${r.command}`, '');
    for (const c of r.checks) {
      lines.push(`- ${c.pass ? 'PASS' : '**FAIL**'} ${c.id} ${c.name}`);
      for (const n of c.detail) lines.push(`  - ${n}`);
      if (c.checksums) lines.push(`  - checksum before ${c.checksums.before}, after ${c.checksums.after}${c.checksums.before_without_tokens ? `; without the token store ${c.checksums.before_without_tokens} = ${c.checksums.after_without_tokens}` : ''}`);
      if (c.codes) lines.push(`  - refused with ${Object.entries(c.codes).map(([a, b]) => `${a}: ${b}`).join('; ')}`);
      if (c.event_id != null) lines.push(`  - event ${c.event_id}, replay returned event ${c.replay_event_id}, events written ${c.events_written}`);
      if (c.completed_by) lines.push(`  - shown to the person: "${c.completed_by}"`);
      if (c.out_of_policy) lines.push(`  - out of policy: ${c.out_of_policy.status}, reasons: ${c.out_of_policy.reasons?.join(' ')}`);
    }
  }
  return lines.join('\n') + '\n';
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const { REFERENCE_COMMANDS } = await import('./commands/index.mjs');
  const i = process.argv.indexOf('--out');
  const out = i > 0 ? process.argv[i + 1] : path.join(HERE, 'out');
  const reports = [];
  for (const c of REFERENCE_COMMANDS) reports.push(await runConformance(c));
  fs.mkdirSync(out, { recursive: true });
  fs.writeFileSync(path.join(out, 'conformance.json'), JSON.stringify(reports, null, 2));
  const md = reportMarkdown(reports);
  fs.writeFileSync(path.join(out, 'conformance.md'), md);
  process.stdout.write(md);
  if (process.env.GITHUB_STEP_SUMMARY) fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, md);
  process.exit(reports.every((r) => r.passed) ? 0 : 1);
}
