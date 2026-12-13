// INT-024: a trial balance difference stops the load until it is zero or a named person has signed it off.
// A sign-off names the company, period, account and the exact difference, who signed (a role: the repository is
// public), the account they signed with, the date and the reason. The person who signs cannot be the account that
// runs the load, and a run that does not know who is running it accepts no sign-off at all.
// Sign-offs live in config/tb_signoffs.json, one list for every company the settings hold.
import { existsSync, readFileSync } from 'node:fs';
import { cents } from './transforms.js';

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const PERIOD = /^\d{4}-(0[1-9]|1[0-2])$/;
const text = v => typeof v === 'string' && v.trim().length > 0;
const money = v => typeof v === 'string' && /^-?\d+(\.\d{1,2})?$/.test(v);

export function validateSignoffs(file) {
  const problems = [];
  if (!Array.isArray(file?.signoffs)) return ['signoffs must be a list'];
  file.signoffs.forEach((s, i) => {
    for (const k of ['company', 'account', 'signed_by', 'signed_by_account', 'reason']) if (!text(s?.[k])) problems.push(`signoffs[${i}].${k} is required`);
    if (!PERIOD.test(String(s?.period))) problems.push(`signoffs[${i}].period must be YYYY-MM`);
    if (!money(s?.difference) || cents(s.difference) === 0) problems.push(`signoffs[${i}].difference must be the non-zero difference as a string, e.g. "0.01"`);
    if (!DAY.test(String(s?.date)) || Number.isNaN(Date.parse(s.date))) problems.push(`signoffs[${i}].date must be YYYY-MM-DD`);
  });
  return problems;
}

export function loadSignoffs(path) {
  if (!existsSync(path)) return [];
  const file = JSON.parse(readFileSync(path, 'utf8'));
  const problems = validateSignoffs(file);
  if (problems.length) throw new Error(`trial balance sign-offs are not valid: ${problems.join('; ')}`);
  return file.signoffs;
}

// differences: compareTotals output ({ account, expected, actual, difference }) for one company and period.
// accepted: the differences a valid sign-off covers, with who signed; open: the rest, each with why it is open.
export function judge(differences, { company, period, signoffs = [], runBy } = {}) {
  const accepted = [], open = [];
  for (const d of differences) {
    const row = { company, period, account: d.account, difference: d.difference };
    const mine = signoffs.filter(s => s.company === company && s.period === period && s.account === d.account);
    const exact = mine.find(s => cents(s.difference) === cents(d.difference));
    let why = null;
    if (!mine.length) why = 'not_signed_off';
    else if (!exact) why = 'signed_difference_differs';
    else if (!text(runBy)) why = 'run_by_unknown';
    else if (exact.signed_by_account.trim().toLowerCase() === String(runBy).trim().toLowerCase()) why = 'signer_ran_the_load';
    if (why) open.push({ ...row, why });
    else accepted.push({ ...row, signed_by: exact.signed_by, signed_by_account: exact.signed_by_account, date: exact.date, reason: exact.reason });
  }
  return { accepted, open };
}
