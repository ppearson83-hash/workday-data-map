// AI-004: the registry generates the MCP tools, validators and docs; the lint names the command and the rule it breaks;
// a field change reaches every output; and each registry command passes the AI-002 conformance kit.
//   npm ci --prefix mcp/act && node --test mcp/act/registry/test/registry.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { HERE, ROOT, MAX_FIELDS, loadRegistry, lint, build, compileValidator } from '../registry.mjs';
import { runConformance } from '../../kit.mjs';

const entries = loadRegistry();
const clone = (x) => JSON.parse(JSON.stringify(x));
const byId = (id) => clone(entries.find((e) => e.id === id));

test('regenerating the registry changes nothing (zero-line diff)', () => {
  const files = build(entries);
  for (const [f, body] of Object.entries(files)) assert.equal(fs.readFileSync(path.join(HERE, 'generated', f), 'utf8'), body, `generated/${f} is stale`);
  assert.deepEqual(build(loadRegistry()), files, 'the build is not deterministic');
});

test('the registry lints clean and covers at least three commands', () => {
  assert.deepEqual(lint(entries), []);
  assert.ok(entries.length >= 3);
  const tools = JSON.parse(fs.readFileSync(path.join(HERE, 'generated', 'tools.json'), 'utf8')).tools;
  assert.deepEqual(tools.map((t) => t._meta.command), entries.map((e) => e.id));
  for (const t of tools) {
    assert.match(t.name, /^[a-z0-9_]+$/);
    assert.equal(t.inputSchema.additionalProperties, false);
    assert.equal(t.inputSchema.properties.input.additionalProperties, false);
    assert.ok(!JSON.stringify(t.inputSchema).includes('"type":"date"'), `${t.name}: MCP schemas use string/format date`);
  }
});

test('the lint fails a command with more than 30 fields, naming the command and R1', () => {
  const e = byId('psa/enter_time');
  for (let i = e.fields.length; i <= MAX_FIELDS; i++) e.fields.push({ name: `extra_${i}`, type: 'string', description: 'Padding.' });
  const p = lint([e]);
  assert.ok(p.some((x) => x.startsWith('psa/enter_time: R1') && x.includes('31 input fields')), p.join('\n'));
});

test('nested array fields count towards the limit', () => {
  const e = byId('finance/accounting_journal_event');
  for (let i = 0; i < 27; i++) e.fields[3].items.push({ name: `x${i}`, type: 'string', description: 'Padding.' });
  assert.ok(lint([e]).some((x) => x.startsWith('finance/accounting_journal_event: R1')));
});

test('the lint fails a command with no example (R2) or no approval behaviour (R3)', () => {
  const a = byId('hr/hire'); a.examples = [];
  assert.ok(lint([a]).some((x) => x.startsWith('hr/hire: R2')));
  const b = byId('hr/hire'); delete b.approval;
  assert.ok(lint([b]).some((x) => x.startsWith('hr/hire: R3')));
  const c = byId('psa/enter_time'); delete c.approval.rule;
  assert.ok(lint([c]).some((x) => x.startsWith('psa/enter_time: R3') && x.includes('names no rule')));
});

test('the lint fails an example that breaks its own schema (R4) and a tier the policy does not give (R5)', () => {
  const a = byId('psa/enter_time'); a.examples[0].input.hours = 30;
  assert.ok(lint([a]).some((x) => x.startsWith('psa/enter_time: R4') && x.includes('input.hours must be at most 24')));
  const b = byId('hr/hire'); b.approval.tier = 'rule_completed'; b.approval.rule = 'R-X';
  assert.ok(lint([b]).some((x) => x.startsWith('hr/hire: R5') && x.includes('says human_only')));
  const c = byId('hr/hire'); c.id = 'hr/not_a_command'; c.file = 'hr.not_a_command.json';
  assert.ok(lint([c]).some((x) => x.startsWith('hr/not_a_command: R5')));
});

test('the lint fails unknown types, fields without descriptions and a misnamed file (R6, R7)', () => {
  const a = byId('hr/hire'); a.fields[0].type = 'text'; delete a.fields[1].description;
  const p = lint([a]);
  assert.ok(p.some((x) => x.includes('R6') && x.includes('unknown type text')));
  assert.ok(p.some((x) => x.includes('R6') && x.includes('family_name: no description')));
  const b = byId('hr/hire'); b.file = 'hire.json';
  assert.ok(lint([b]).some((x) => x.startsWith('hr/hire: R7')));
});

test('the lint refuses names, limits and enums that could reach generated code (R6), and colliding tool names (R7)', () => {
  globalThis.PWNED = undefined;
  const a = byId('hr/hire'); a.fields[0].name = 'a${globalThis.PWNED=1}';
  assert.ok(lint([a]).some((x) => x.includes('R6') && x.includes('not lower_snake_case')));
  assert.equal(globalThis.PWNED, undefined, 'lint ran code from a field name');
  assert.throws(() => build([a]), /unsafe field name/);
  const b = byId('psa/enter_time'); b.fields.find((f) => f.name === 'hours').minimum = '-Infinity || 1';
  assert.ok(lint([b]).some((x) => x.includes('R6') && x.includes('minimum must be a number')));
  const c = byId('hr/hire'); c.fields.find((f) => f.name === 'worker_type').enum = ['a`b'];
  assert.ok(lint([c]).some((x) => x.includes('R6') && x.includes('plain text')));
  const d = byId('hr/hire'); d.fields[0].format = 'uuid'; d.fields[1].minimum = 3;
  const pd = lint([d]);
  assert.ok(pd.some((x) => x.includes('format uuid is not supported')) && pd.some((x) => x.includes('minimum does not apply to type string')));
  const f = byId('finance/accounting_journal_event'); delete f.fields[3].items;
  assert.ok(lint([f]).some((x) => x.includes('R6') && x.includes('lines[]: declares no fields')));
  const g = byId('hr/hire'); g.id = 'hr.hire';
  assert.ok(lint([byId('hr/hire'), g]).some((x) => x.startsWith('hr.hire: R7')));
});

test('changing one field changes the schema, the validator, the MCP tool and the docs', () => {
  const before = build([byId('psa/enter_time')]);
  const e = byId('psa/enter_time');
  e.fields.find((f) => f.name === 'hours').maximum = 12;
  const after = build([e]);
  for (const f of ['commands.mjs', 'tools.json', 'docs/psa.enter_time.md']) assert.notEqual(after[f], before[f], `${f} did not change`);
  assert.match(after['commands.mjs'], /"maximum":12/);
  assert.match(after['docs/psa.enter_time.md'], /≤ 12/);
  assert.equal(JSON.parse(after['tools.json']).tools[0].inputSchema.properties.input.properties.hours.maximum, 12);
  const input = { project_code: 'PRJ-001', work_date: '2026-11-30', hours: 13 };
  assert.deepEqual(compileValidator(byId('psa/enter_time'))(input), []);
  assert.deepEqual(compileValidator(e)(input), ['input.hours must be at most 12']);
});

test('the generated validators enforce what the registry declares', () => {
  const hire = compileValidator(byId('hr/hire'));
  const ok = byId('hr/hire').examples[0].input;
  assert.deepEqual(hire(ok), []);
  assert.deepEqual(hire({ ...ok, work_email: 'not-an-email' }), ['input.work_email must be an email address']);
  assert.deepEqual(hire({ ...ok, given_name: 'x'.repeat(101) }), ['input.given_name must be at most 100 characters']);
  assert.deepEqual(hire({ ...ok, hire_date: '2027-02-30' }), ['input.hire_date must be a date (YYYY-MM-DD)']);
  assert.deepEqual(hire({ ...ok, worker_type: 'intern' }), ['input.worker_type must be one of employee, contingent']);
  assert.deepEqual(hire({ ...ok, salary: 1 }), ['input.salary is not a field of this command']);
  assert.deepEqual(hire({ ...ok, family_name: '' }), ['input.family_name is required']);
  assert.deepEqual(hire(null), ['input must be an object']);
  const j = compileValidator(byId('finance/accounting_journal_event'));
  const jok = byId('finance/accounting_journal_event').examples[0].input;
  assert.deepEqual(j(jok), []);
  assert.deepEqual(j({ ...jok, lines: [jok.lines[0]] }), ['input.lines needs at least 2 items']);
  assert.deepEqual(j({ ...jok, lines: Array(101).fill(jok.lines[0]) }), ['input.lines takes at most 100 items']);
  assert.deepEqual(j({ ...jok, lines: [{ ...jok.lines[0], debit: -1, bank: 'x' }, jok.lines[1]] }),
    ['input.lines[0].bank is not a field of this command', 'input.lines[0].debit must be at least 0']);
  assert.deepEqual(j({ ...jok, lines: [{ debit: 1 }, 'x'] }), ['input.lines[0].account_code is required', 'input.lines[1] must be an object']);
});

// The kit runs the command module the registry points to, with no command-specific test code: every input it uses
// (valid, variant, out_of_policy) is an example from the registry entry.
for (const e of entries) {
  test(`${e.id} (from the registry) passes the AI-002 conformance kit`, async () => {
    const command = (await import(path.join(ROOT, e.implementation))).default;
    assert.equal(command.id, e.id);
    const { REGISTRY } = await import('../generated/commands.mjs');
    assert.equal(command.input_schema, REGISTRY[e.id].input_schema, 'the module does not use the registry schema');
    assert.equal(command.validate, REGISTRY[e.id].validate, 'the module does not use the generated validator');
    const uses = e.examples.filter((x) => x.use).map((x) => x.use);
    assert.ok(uses.includes('valid') && uses.includes('variant'), 'the kit needs valid and variant examples');
    for (const use of ['valid', 'variant', 'out_of_policy']) {
      const x = e.examples.find((y) => y.use === use);
      if (x) assert.equal(command.conformance[use], REGISTRY[e.id].examples[use], `conformance ${use} is not the registry example`);
      else assert.equal(command.conformance[use], undefined, `conformance ${use} is not from the registry`);
    }
    const r = await runConformance(command);
    const bad = r.checks.filter((c) => !c.pass).map((c) => `${c.id}: ${c.detail.join('; ')}`);
    assert.deepEqual(bad, [], bad.join('\n'));
    assert.equal(r.tier, e.approval.tier);
  });
}
