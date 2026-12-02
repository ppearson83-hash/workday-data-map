// TH-020: the read-only rules for the four tenant read tools, from tenant_access/read_rules.json (generated into
// read_rules.mjs). tenant_access/access.py checks the same file in Python, so every path to a tenant applies one set of rules.
// checkRead throws a RuleError with the rule's message; mcp/live.js turns it into its ToolError.
import RULES from './read_rules.mjs';

export class RuleError extends Error {}
export const READ_TOOLS = Object.freeze(Object.keys(RULES.tools));
const rx = (r) => new RegExp(r.pattern ?? r.forbid, (r.flags || '').includes('i') ? 'i' : '');
const SEG = rx(RULES.segment);

export function checkRead(tool, a) {
  const spec = RULES.tools[tool];
  if (!spec) throw new RuleError(`${tool} is not a read tool (${READ_TOOLS.join(', ')})`);
  if (a === null || typeof a !== 'object' || Array.isArray(a)) throw new RuleError('arguments must be an object.');
  const extra = Object.keys(a).filter((k) => !spec.args.includes(k)).sort();
  if (extra.length) throw new RuleError(`Unknown argument "${extra[0]}". Allowed: ${spec.args.join(', ')}.`);
  for (const c of spec.checks) {
    const v = a[c.field];
    if (v === undefined || v === null) {
      if (c.optional || c.params) continue;
      throw new RuleError(`Missing required argument "${c.field}".`);
    }
    if (c.params) {
      const p = RULES.params, key = rx(p.key);
      const e = v && typeof v === 'object' && !Array.isArray(v) ? Object.entries(v) : null;
      if (!e || e.length > p.max_keys || e.some(([k, x]) => typeof x !== 'string' || !key.test(k) || x.length > p.max_value)) throw new RuleError(p.message.replace('{field}', c.field));
      continue;
    }
    if (typeof v !== 'string') throw new RuleError(c.message);
    if (c.segment) { if (!SEG.test(v) || v === '.' || v === '..') throw new RuleError(c.message); }
    else if (c.path) {
      const parts = v.replace(/^\/+|\/+$/g, '').split('/');
      if (!parts[0] || parts.some((x) => !SEG.test(x) || x === '.' || x === '..')) throw new RuleError(c.message);
    } else if (c.pattern !== undefined) { if (!rx(c).test(v)) throw new RuleError(c.message); }
    else if (rx(c).test(v)) throw new RuleError(c.message);
  }
}
