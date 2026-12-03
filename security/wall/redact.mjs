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

// The end (in m) of the longest prefix of m that is a valid IBAN once separators are dropped, or 0.
const ibanPrefix = (m) => {
  const keep = [];                                           // index in m of each character that is not a separator
  for (let i = 0; i < m.length; i++) if (!/[ -]/.test(m[i])) keep.push(i);
  for (let n = Math.min(34, keep.length); n >= 15; n--) {
    if (validIban(keep.slice(0, n).map((i) => m[i]).join(''))) return keep[n - 1] + 1;
  }
  return 0;
};

// Order matters: an IBAN, an NI number or a card number contains digit runs the later rules would also take.
export const RULES = [
  // An IBAN whose check digits pass (groups split by spaces or hyphens allowed).
  ['iban', /\b[A-Z]{2}\d{2}(?:[ -]?[A-Z0-9]{4}){2,7}(?:[ -]?[A-Z0-9]{1,3})?\b/gi, (m) => validIban(m.replace(/-/g, ''))],
  // An IBAN with a space or hyphen between any characters (G B 8 2 W E S T ...): the longest run from the start
  // whose check digits pass is removed, and whatever follows it is kept.
  ['iban', /\b[A-Z][ -]?[A-Z][ -]?\d[ -]?\d(?:[ -]?[A-Z0-9]){11,40}\b/gi, null, ibanPrefix],
  // A UK National Insurance number, any prefix (test ranges included: a model should not see those either), with
  // spaces, dots or hyphens between the pairs.
  ['ni_number', /\b[A-Z]{2}[ .-]?\d{2}[ .-]?\d{2}[ .-]?\d{2}[ .-]?[A-D]\b/gi],
  // A payment card number: 13 to 19 digits, in groups or not, passing the Luhn check.
  ['card_number', /\b(?:\d[ -]?){12,18}\d\b/g, (m) => luhn(m.replace(/\D/g, ''))],
  // A US Social Security number with dashes, spaces or dots.
  ['ssn', /\b\d{3}([-. ])\d{2}\1\d{4}\b/g],
  // A UK sort code written with separators (12-34-56, 12 34 56), or six digits right after the words "sort code".
  ['sort_code', /\b\d{2}[-–]\d{2}[-–]\d{2}\b|\b\d{2} \d{2} \d{2}\b|(?<=\bsort(?:[ _-]?code)?\W{0,3})\d{6}\b/gi],
  // An 8-digit account number (UK) or one after the word "account", "acct" or "a/c" (6 to 17 digits).
  ['account_number', /\b\d{8}\b|(?<=\b(?:account|acct|a\/c)(?:[ _-]?(?:number|no))?\W{0,3})\d{6,17}\b/gi],
];

// Characters that hide a number from the rules: zero-width and other invisible format characters are dropped, and
// full-width and other compatibility forms are folded to plain ones (NFKC) before the rules run.
const INVISIBLE = /[\u00AD\u180E\u200B-\u200F\u202A-\u202E\u2060-\u2064\uFEFF]/g;
export const normalise = (text) => text.normalize('NFKC').replace(INVISIBLE, '');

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

export function redact(text, only = null) {
  if (typeof text !== 'string' || !text) return { text, found: {} };
  const found = {};
  let out = normalise(text);
  for (const [rule, re, check, prefix] of RULES) {
    if (only && !only.includes(rule)) continue;
    out = out.replace(re, (m) => {
      if (prefix) {
        const end = prefix(m);
        if (!end) return m;
        found[rule] = (found[rule] || 0) + 1;
        return `[${rule} removed]` + m.slice(end);
      }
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
    if (v && typeof v === 'object') return Object.fromEntries(Object.entries(v).map(([k, x]) => [walk(k), walk(x)]));   // keys too
    return v;
  };
  const out = walk(messages);
  // A number split across messages: the parts are joined with a space and checked again for the checked shapes (IBAN
  // by its check digits, card by Luhn, NI by its letters), which a space between groups does not break. If the joined
  // text holds one, every text that holds a digit is replaced with a notice rather than guessing where the pieces
  // were; the structure (role, type, ids, names) is kept so the request still reads as a conversation.
  const parts = [];
  const collect = (v) => { if (typeof v === 'string') { if (/\d/.test(v)) parts.push(v); } else if (Array.isArray(v)) v.forEach(collect); else if (v && typeof v === 'object') Object.entries(v).forEach(([k, x]) => { collect(k); collect(x); }); };   // the strings that hold a digit
  collect(out);
  const joined = redact(parts.join(' '), ['iban', 'card_number', 'ni_number']);
  if (redactedCount(joined.found) > 0) {
    add(joined.found);
    const STRUCT = new Set(['role', 'type', 'id', 'tool_use_id', 'name', 'model']);
    const blank = (v, key) => typeof v === 'string' ? (STRUCT.has(key) || !/\d/.test(v) ? v : '[removed: a bank or ID number was split across the conversation]')
      : Array.isArray(v) ? v.map((x) => blank(x, key)) : v && typeof v === 'object' ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, blank(x, k)])) : v;
    return { messages: blank(out), found };
  }
  return { messages: out, found };
}

/** Total count of redactions, for a log line. */
export const redactedCount = (found) => Object.values(found || {}).reduce((a, b) => a + b, 0);
