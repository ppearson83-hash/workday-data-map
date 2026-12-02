// INT-024: the one account and dimension mapping shared with the Finance app's Business Central export
// (FIN-019, blueprint/finance/ledger_target/business_central.json uses the same two keys and shape):
//   account_map   { "<source account code>": "<Business Central G/L account number>" }
//   dimension_map { "<source dimension type>": "<Business Central dimension code>" }
// account_map may carry "_default": "same_code" so a company whose chart is copied as it is needs no list.
import { readFileSync } from 'node:fs';

const CODE = /^[A-Z0-9][A-Z0-9\-_./ ]{0,19}$/;

export function validateLedgerMap(m) {
  const problems = [];
  for (const key of ['account_map', 'dimension_map']) {
    if (!m?.[key] || typeof m[key] !== 'object' || Array.isArray(m[key])) { problems.push(`${key} must be an object`); continue; }
    const seen = new Map();
    for (const [from, to] of Object.entries(m[key])) {
      if (from === '_about') continue;
      if (from === '_default') { if (key !== 'account_map' || to !== 'same_code') problems.push(`${key}._default may only be "same_code" on account_map`); continue; }
      // A key the pipeline could never produce would silently never match.
      if (from.startsWith('_')) { problems.push(`${key}.${from}: only _about and _default may start with an underscore`); continue; }
      if (key === 'account_map' && !CODE.test(from)) { problems.push(`${key}.${from} is not an account code the pipeline produces (upper case, at most 20 characters)`); continue; }
      if (typeof to !== 'string' || !CODE.test(to)) { problems.push(`${key}.${from} is not a Business Central code (upper case, at most 20 characters)`); continue; }
      // Two source codes on one target would merge their balances and break the per-account check.
      if (seen.has(to)) problems.push(`${key}: ${from} and ${seen.get(to)} both map to ${to}`); else seen.set(to, from);
    }
  }
  return problems;
}

export function loadLedgerMap(path) {
  const m = JSON.parse(readFileSync(path, 'utf8'));
  const problems = validateLedgerMap(m);
  if (problems.length) throw new Error(`ledger map is not valid: ${problems.join('; ')}`);
  return m;
}

// With no map at all (tests, a bare config) codes pass through unchanged.
export function mapAccount(map, value) {
  const a = map?.account_map;
  if (!a) return value;
  const account = String(value);
  if (Object.hasOwn(a, account) && !account.startsWith('_')) return a[account];
  if (a._default === 'same_code') {
    // An unlisted code that is also the target of a listed one would merge two accounts.
    if (Object.entries(a).some(([k, v]) => !k.startsWith('_') && v === account)) throw new Error('ledger map: an unlisted account has the same code as a mapped target');
    return account;
  }
  throw new Error('ledger map: an account has no Business Central account (account_map)');
}

export function mapDimension(map, value) {
  const d = map?.dimension_map;
  if (!d) return value;
  const type = String(value);
  if (Object.hasOwn(d, type) && !type.startsWith('_')) return d[type];
  throw new Error(`ledger map: dimension "${type}" has no Business Central dimension (dimension_map)`);
}
