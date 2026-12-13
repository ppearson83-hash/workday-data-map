// INT-033: the migration playbook (migrate/PLAYBOOK.md) lists every rule the code enforces. A file that enforces a
// rule carries the comment "MIGRATION RULE <id>"; this test fails when a marked rule is missing from the playbook,
// when a code rule's file has lost its marker, or when an id is listed twice.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync, statSync, existsSync } from 'node:fs';
import { join, dirname, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const PLAYBOOK = readFileSync(join(ROOT, 'migrate/PLAYBOOK.md'), 'utf8');
// Keep in step with the migrate suite's paths in .github/ci/suites.json, so a changed marker always runs this test.
const SCANNED = ['migrate/src', 'migrate/cli.mjs', 'staging', 'cutover', '.github/scripts', '.github/workflows/migrate-sync.yml', '.github/workflows/migrate-run.yml', '.github/workflows/migrate.yml'];
// The rules held by code today: a row cannot be dropped, or turned into a process rule, without changing this list too.
const CODE_RULES = ['MIG-01', 'MIG-02', 'MIG-03', 'MIG-04', 'MIG-05', 'MIG-06', 'MIG-07', 'MIG-08', 'MIG-09', 'MIG-10', 'MIG-11', 'MIG-12', 'MIG-13', 'MIG-14', 'MIG-15', 'MIG-16', 'MIG-21', 'MIG-22'];
const MARK = /MIGRATION RULE (MIG-\d{2})\b/g;

function files(p) {
  const abs = join(ROOT, p);
  if (!existsSync(abs)) return [];
  if (statSync(abs).isFile()) return [abs];
  return readdirSync(abs).flatMap(n => (n === 'node_modules' || n === 'tests' || n === 'test') ? [] : files(join(p, n)));
}

function rules() {
  const rows = PLAYBOOK.split('\n').filter(l => /^\| MIG-\d{2} \|/.test(l)).map(l => l.split('|').map(c => c.trim()));
  return rows.map(([, id, kind, rule, where]) => ({ id, kind, rule, where }));
}

function marks() {
  const found = new Map();
  for (const f of SCANNED.flatMap(files)) {
    for (const m of readFileSync(f, 'utf8').matchAll(MARK)) {
      const rel = relative(ROOT, f);
      found.set(m[1], [...(found.get(m[1]) || []), rel]);
    }
  }
  return found;
}

test('every rule is listed once, with a kind, and every code rule names a file that carries its marker', () => {
  const list = rules();
  assert.ok(list.length >= 15, 'the rule table is missing');
  assert.equal(new Set(list.map(r => r.id)).size, list.length, 'an id is listed twice');
  const found = marks();
  for (const r of list) {
    assert.ok(['code', 'process'].includes(r.kind), `${r.id}: kind is code or process`);
    assert.ok(r.rule.length > 20, `${r.id}: says what the rule is`);
    if (r.kind === 'code') for (const f of r.where.split(', ')) assert.ok((found.get(r.id) || []).includes(f), `${r.id}: ${f} does not carry "MIGRATION RULE ${r.id}"`);
  }
  assert.deepEqual(list.filter(r => r.kind === 'code').map(r => r.id).sort(), [...CODE_RULES].sort(), 'the code rules changed: update CODE_RULES with the playbook');
});

test('every rule marked in the code is in the playbook', () => {
  const listed = new Set(rules().map(r => r.id));
  for (const [id, where] of marks()) assert.ok(listed.has(id), `${id} is marked in ${where.join(', ')} but not listed in migrate/PLAYBOOK.md`);
});

test('the playbook covers what INT-033 asks and names roles, not people or accounts', () => {
  for (const h of ['## Order of load', '## Dry run, apply and read-back', '## Sign-off', '## Secrets and public logs', '## The cannot-map pattern', '## Lessons'])
    assert.ok(PLAYBOOK.includes(h), `missing section ${h}`);
  const lessons = PLAYBOOK.split('## Lessons')[1].split('\n## ')[0].split(/\n\d+\. /).slice(1);
  assert.ok(lessons.length >= 8);
  for (const l of lessons) assert.match(l, /\*Instead:\*/, 'each lesson says what to do instead');
  assert.doesNotMatch(PLAYBOOK, /[\w.+-]+@[\w-]+\.[\w.]+/, 'no email addresses');
  assert.doesNotMatch(PLAYBOOK, /\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/i, 'no tenant or client ids');
});

test('the rules held by configuration hold: a migration is never scheduled and applies only when asked', () => {
  const wf = readFileSync(join(ROOT, '.github/workflows/migrate-sync.yml'), 'utf8');
  assert.doesNotMatch(wf, /^\s*schedule\s*:/m, 'MIG-15: no schedule');
  assert.match(wf, /\n\s+apply:\n(\s+(description|type):.*\n)*\s+default: false\n/, 'MIG-02: the apply box starts unticked');
});
