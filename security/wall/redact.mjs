// SEC-010: the model gateway's redaction. Every text the site sends to a model (the eval proxy, text-to-SQL) goes
// through redact() first, so a bank or national ID value that reached a prompt anyway (pasted by a person, or in a
// tool result) is replaced before it leaves. This is the second line: the first is the database wall (core 0048),
// which gives an agent no special-category, bank or ID data at all. Free text such as a health detail has no shape
// to find, so it is kept out by the wall, not here.
//
// redact(text) -> { text, found: { rule: count } }. Only counts are ever logged, never what was found.

const mod97 = (s) => {
  let r = 0;
  for (const ch of s) {
    const v = /[0-9]/.test(ch) ? ch : String(ch.charCodeAt(0) - 55);   // A=10 ... Z=35
    for (const d of v) r = (r * 10 + Number(d)) % 97;
  }
  return r;
};
const validIban = (raw) => {
  const s = raw.replace(/\s+/g, '').toUpperCase();
  return s.length >= 15 && s.length <= 34 && mod97(s.slice(4) + s.slice(0, 4)) === 1;
};

// Order matters: an IBAN, an NI number or a card number contains digit runs the later rules would also take.
export const RULES = [
  // An IBAN whose check digits pass (spaces allowed in groups of four).
  ['iban', /\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,3})?\b/gi, validIban],
  // A UK National Insurance number, any prefix (test ranges included: a model should not see those either).
  ['ni_number', /\b[A-Z]{2}[ ]?\d{2}[ ]?\d{2}[ ]?\d{2}[ ]?[A-D]\b/gi],
  // A payment card number: 13 to 19 digits, in groups or not, passing the Luhn check.
  ['card_number', /\b(?:\d[ -]?){12,18}\d\b/g, (m) => luhn(m.replace(/\D/g, ''))],
  // A US Social Security number written with dashes.
  ['ssn', /\b\d{3}-\d{2}-\d{4}\b/g],
  // A UK sort code written with separators (12-34-56, 12 34 56), or six digits right after the words "sort code".
  ['sort_code', /\b\d{2}[-–]\d{2}[-–]\d{2}\b|\b\d{2} \d{2} \d{2}\b|(?<=sort[ _-]?code\W{0,3})\d{6}\b/gi],
  // An 8-digit account number (UK) or one after the word "account" (6 to 17 digits).
  ['account_number', /\b\d{8}\b|(?<=account(?:[ _-]?(?:number|no))?\W{0,3})\d{6,17}\b/gi],
];

function luhn(d) {
  if (d.length < 13 || d.length > 19) return false;
  let sum = 0;
  for (let i = 0; i < d.length; i++) {
    let x = Number(d[d.length - 1 - i]);
    if (i % 2) { x *= 2; if (x > 9) x -= 9; }
    sum += x;
  }
  return sum % 10 === 0;
}

export function redact(text) {
  if (typeof text !== 'string' || !text) return { text, found: {} };
  const found = {};
  let out = text;
  for (const [rule, re, check] of RULES) {
    out = out.replace(re, (m) => {
      if (check && !check(m)) return m;
      found[rule] = (found[rule] || 0) + 1;
      return `[${rule} removed]`;
    });
  }
  return { text: out, found };
}

/** Redacts every string in a chat request (system and messages, nested content blocks included). */
export function redactMessages(messages) {
  const found = {};
  const add = (f) => { for (const [k, v] of Object.entries(f)) found[k] = (found[k] || 0) + v; };
  const walk = (v) => {
    if (typeof v === 'string') { const r = redact(v); add(r.found); return r.text; }
    if (Array.isArray(v)) return v.map(walk);
    if (v && typeof v === 'object') return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, walk(x)]));
    return v;
  };
  return { messages: walk(messages), found };
}

/** Total count of redactions, for a log line. */
export const redactedCount = (found) => Object.values(found || {}).reduce((a, b) => a + b, 0);
