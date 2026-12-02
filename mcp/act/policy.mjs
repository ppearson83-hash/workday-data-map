// The SEC-002 autonomy policy, read from security/autonomy. A command's tier and rule come from these files,
// never from the command's own code: a command that is not listed there cannot be submitted at all.
import fs from 'node:fs';
import path from 'node:path';
import { ROOT } from './db.mjs';

export function parseCsv(text) {
  const rows = [];
  let row = [], cell = '', q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) {
      if (c === '"' && text[i + 1] === '"') { cell += '"'; i++; }
      else if (c === '"') q = false;
      else cell += c;
    } else if (c === '"') q = true;
    else if (c === ',') { row.push(cell); cell = ''; }
    else if (c === '\n' || c === '\r') {
      if (c === '\r' && text[i + 1] === '\n') i++;
      row.push(cell); cell = '';
      if (row.some((v) => v !== '')) rows.push(row);
      row = [];
    } else cell += c;
  }
  row.push(cell);
  if (row.some((v) => v !== '')) rows.push(row);
  const [head, ...body] = rows;
  return body.map((r) => Object.fromEntries(head.map((h, i) => [h, r[i] ?? ''])));
}

export function loadPolicy(dir = path.join(ROOT, 'security', 'autonomy')) {
  const policy = JSON.parse(fs.readFileSync(path.join(dir, 'policy.json'), 'utf8'));
  const commands = new Map(parseCsv(fs.readFileSync(path.join(dir, 'commands.csv'), 'utf8')).map((r) => [r.command_id, r]));
  const rules = new Map(parseCsv(fs.readFileSync(path.join(dir, 'rules.csv'), 'utf8')).map((r) => [r.rule_id, r]));
  const TIERS = Object.keys(policy.tiers);
  return {
    policy,
    file: path.relative(ROOT, path.join(dir, 'commands.csv')),
    /** { tier, family, rule } for a command id, or null when the policy does not list it. */
    lookup(commandId) {
      const c = commands.get(commandId);
      if (!c) return null;
      if (!TIERS.includes(c.tier)) throw new Error(`${commandId}: tier '${c.tier}' is not one of ${TIERS.join(', ')}`);
      const rule = c.rule_id ? rules.get(c.rule_id) : null;
      if (c.tier === 'rule_completed' && !rule) throw new Error(`${commandId}: rule_completed but rule '${c.rule_id}' is not in rules.csv`);
      return {
        tier: c.tier,
        family: c.family || null,
        rule: rule && {
          id: rule.rule_id, version: Number(rule.version), threshold: rule.threshold, amount_limit: Number(rule.amount_limit || 0),
          accountable_role: rule.accountable_role, exception_route: rule.exception_route,
          review_sample_rate: Number(rule.review_sample_rate || 0), kill_switch: rule.kill_switch,
        },
      };
    },
  };
}
