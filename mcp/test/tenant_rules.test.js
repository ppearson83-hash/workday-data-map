// TH-020: the live MCP and tenant_access/access.py check one set of read-only rules (tenant_access/read_rules.json). The same case
// file runs here against tenant_access/rules.mjs and in tests/test_tenant_access.py against the Python module.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { checkRead, RuleError, READ_TOOLS } from '../../tenant_access/rules.mjs';
import { HEALTH_READ_TOOLS } from '../live.js';

const CASES = JSON.parse(readFileSync(new URL('../../tenant_access/read_rule_cases.json', import.meta.url), 'utf8'));

test('the shared rules allow the read cases', () => {
  for (const [tool, args] of CASES.allowed) assert.doesNotThrow(() => checkRead(tool, args), `${tool} ${JSON.stringify(args)}`);
});

test('the shared rules refuse every write and trick case', () => {
  for (const [tool, args, why] of CASES.refused) assert.throws(() => checkRead(tool, args), RuleError, `${why}: ${tool} ${JSON.stringify(args)}`);
});

test('the health read tools are exactly the shared read tools', () => {
  assert.deepEqual([...HEALTH_READ_TOOLS].sort(), [...READ_TOOLS].sort());
});
