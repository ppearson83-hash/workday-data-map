// INT-024: a trial balance difference stops the load until it is zero or a named person has signed it off.
// A sign-off names the company, period, account and the exact difference, who signed (a role: the repository is
// public), the account they signed with, the date and the reason. Sign-offs live in config/tb_signoffs.json, one
// list for every company the settings hold.
//
// Who signed is checked, not taken on trust: a sign-off counts only when every line of its entry was committed
// by the account it names (git blame of the file; only the login in a GitHub noreply address counts, never the
// author name, which anyone can set), and that account is not the one running the load. The runner comes from Actions itself
// (GITHUB_TRIGGERING_ACTOR, so a re-run counts as whoever pressed re-run), never from a setting someone can type.
// Limit, stated plainly: git authorship is what the commit says. It holds because main only takes squash-merged,
// reviewed pull requests, where GitHub writes the author; someone who can push to main directly could still write
// a commit in another account's name.
import { existsSync, readFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { dirname, basename } from 'node:path';
import { fileURLToPath } from 'node:url';
import { isDeepStrictEqual } from 'node:util';
import { cents } from './transforms.js';

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const PERIOD = /^\d{4}-(0[1-9]|1[0-2])$/;
const text = v => typeof v === 'string' && v.trim().length > 0;
const money = v => typeof v === 'string' && /^-?\d+(\.\d{1,2})?$/.test(v);
export const sameAccount = (a, b) => text(a) && text(b) && a.trim().replace(/\s+/g, '').toLowerCase() === b.trim().replace(/\s+/g, '').toLowerCase();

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

// The line span (1-based, inclusive) of each object in the file's "signoffs" list, found by scanning the text.
// With { chars: true } each span also carries the object's character range [from, to) in the text.
export function entrySpans(raw, { chars = false } = {}) {
  const key = raw.indexOf('"signoffs"');
  if (key < 0) return [];
  let i = raw.indexOf('[', key), depth = 0, inStr = false, start = -1;
  const spans = [], line = at => raw.slice(0, at).split('\n').length;
  for (i += 1; i < raw.length; i++) {
    const ch = raw[i];
    if (inStr) { if (ch === '\\') i++; else if (ch === '"') inStr = false; continue; }
    if (ch === '"') inStr = true;
    else if (ch === '{') { if (depth++ === 0) start = i; }
    else if (ch === '}') { if (--depth === 0) spans.push(chars ? [line(start), line(i), start, i + 1] : [line(start), line(i)]); }
    else if (ch === ']' && depth === 0) break;
  }
  return spans;
}

// The committing account of every line of a file: [{ name, login }] by line number - 1, or null when it cannot be
// known (no git, a shallow clone, a file with uncommitted changes).
export function gitAuthors(path) {
  try {
    const cwd = dirname(path), git = args => execFileSync('git', args, { cwd, stdio: ['ignore', 'pipe', 'ignore'] }).toString();
    if (git(['rev-parse', '--is-shallow-repository']).trim() !== 'false') return null;
    const out = git(['blame', '--line-porcelain', '--', basename(path)]).split('\n');
    const lines = []; let author = null, mail = null, sha = null;
    for (const l of out) {
      if (/^[0-9a-f]{40} /.test(l)) sha = l.slice(0, 40);
      else if (l.startsWith('author ')) author = l.slice(7);
      else if (l.startsWith('author-mail ')) mail = l.slice(12).replace(/^<|>$/g, '');
      else if (l.startsWith('\t')) lines.push(/^0+$/.test(sha) ? null : { name: author, login: (/^(?:\d+\+)?([^@]+)@users\.noreply\.github\.com$/i.exec(mail || '') || [])[1] || null });
    }
    return lines;
  } catch { return null; }
}

// Each sign-off with committed_by: the accounts that committed its lines (null when unknown).
export function loadSignoffs(path, { authors = gitAuthors } = {}) {
  if (path instanceof URL) path = fileURLToPath(path);
  if (!existsSync(path)) return [];
  const raw = readFileSync(path, 'utf8');
  // JSON.parse keeps the LAST of two equal keys while the line scan reads the first, so a second "signoffs" list
  // could be checked against the blame of the first. Refuse any repeated key name outright.
  if ((raw.match(/"signoffs"\s*:/g) || []).length > 1) throw new Error('trial balance sign-offs are not valid: "signoffs" appears more than once');
  const file = JSON.parse(raw);
  const problems = validateSignoffs(file);
  if (problems.length) throw new Error(`trial balance sign-offs are not valid: ${problems.join('; ')}`);
  if (!file.signoffs.length) return [];
  const spans = entrySpans(raw, { chars: true });
  // Each scanned entry must be exactly the parsed entry, so the lines blamed are the lines that are trusted.
  const same = spans.length === file.signoffs.length && spans.every(([, , a, b], i) => {
    try { return isDeepStrictEqual(JSON.parse(raw.slice(a, b)), file.signoffs[i]); } catch { return false; }
  });
  if (!same) throw new Error('trial balance sign-offs are not valid: the entries in the text do not match the parsed list');
  const by = authors(path);
  return file.signoffs.map((s, i) => {
    const span = spans[i];
    const who = by && span ? by.slice(span[0] - 1, span[1]) : null;
    return { ...s, committed_by: who && who.length && who.every(Boolean) ? who : null };
  });
}

// Who committed a sign-off's lines, judged by the GitHub login in the noreply address only. The author NAME is
// whatever the committer's profile says (anyone can set it to another login), so a line with no login can never
// vouch for the signer: 'ok' every line by the signer's login, 'other' some line by another login, else 'unknown'.
export function committedVerdict(s) {
  if (!Array.isArray(s.committed_by) || !s.committed_by.length) return 'unknown';
  if (s.committed_by.some(a => text(a.login) && !sameAccount(a.login, s.signed_by_account))) return 'other';
  return s.committed_by.every(a => sameAccount(a.login, s.signed_by_account)) ? 'ok' : 'unknown';
}
const committedBySigner = s => committedVerdict(s) === 'ok';

// differences: compareTotals output ({ account, expected, actual, difference }) for one company and period.
// runBy: { account, verified } - verified only when Actions says who started the run.
// accepted: the differences a valid sign-off covers, with the signer's role; open: the rest, each with why.
export function judge(differences, { company, period, signoffs = [], runBy } = {}) {
  const accepted = [], open = [];
  const runner = runBy && typeof runBy === 'object' ? runBy : { account: runBy || null, verified: !!runBy };
  for (const d of differences) {
    const row = { company, period, account: d.account, difference: d.difference };
    const mine = signoffs.filter(s => s.company === company && s.period === period && s.account === d.account);
    const exact = mine.filter(s => cents(s.difference) === cents(d.difference));
    let why = null, good = null;
    if (!mine.length) why = 'not_signed_off';
    else if (!exact.length) why = 'signed_difference_differs';
    else if (!runner.verified || !text(runner.account)) why = 'run_by_unknown';
    else {
      // Any one valid sign-off is enough; the reason given is that of the closest miss.
      const notRunner = exact.filter(s => !sameAccount(s.signed_by_account, runner.account));
      good = notRunner.find(committedBySigner) || null;
      if (!good) why = !notRunner.length ? 'signer_ran_the_load' : notRunner.some(s => committedVerdict(s) === 'other') ? 'signoff_not_committed_by_signer' : 'signoff_unverified';
    }
    if (why) open.push({ ...row, why });
    else accepted.push({ ...row, signed_by: good.signed_by, date: good.date, reason: good.reason });
  }
  return { accepted, open };
}

// The account running the load, as Actions reports it. Outside Actions the name is only a label (MIGRATE_RUN_BY):
// it is recorded but never trusted, so no sign-off counts and a real load is refused.
export function runner(env = process.env) {
  if (env.GITHUB_ACTIONS === 'true') {
    const account = env.GITHUB_TRIGGERING_ACTOR || env.GITHUB_ACTOR || null;
    return { account, verified: !!account };
  }
  return { account: env.MIGRATE_RUN_BY || null, verified: false };
}
