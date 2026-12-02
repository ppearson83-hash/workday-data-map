// Transform vocabulary for the Workday -> Business Central pipeline.
// Pure functions: no clock, no network, no randomness. Same idea as the integration engine's
// op vocabulary: a mapping is a list of ops per target field, never code.
import { createHash } from 'node:crypto';

export class Reject extends Error {
  constructor(code, detail) { super(`${code}: ${detail}`); this.code = code; this.detail = detail; }
}

const get = (row, path) => {
  if (path == null) return undefined;
  let v = row;
  for (const part of String(path).split('.')) {
    if (v == null) return undefined;
    v = Array.isArray(v) && !/^\d+$/.test(part) ? v[0]?.[part] : v[part];
  }
  return v;
};
const str = v => (v == null ? '' : String(v));
const b32 = 'ABCDEFGHJKMNPQRSTVWXYZ23456789';
function shortHash(s, n) {
  const h = createHash('sha256').update(s).digest();
  let out = '';
  for (let i = 0; i < n; i++) out += b32[h[i] % b32.length];
  return out;
}

// BC Code fields: upper case, limited charset, fixed max length. Over-long values keep a readable
// prefix plus a hash of the full value, so two long ids can never collapse into one code.
export function code(value, max = 20) {
  const clean = str(value).trim().toUpperCase().replace(/[^A-Z0-9\-_./ ]+/g, '-').replace(/\s+/g, ' ').replace(/^-+|-+$/g, '');
  if (clean.length <= max) return clean;
  const tail = shortHash(clean, Math.min(5, Math.max(3, max - 7)));
  return clean.slice(0, max - tail.length - 1) + '-' + tail;
}

const num = v => {
  // WQL currency fields can arrive as { value, currency }.
  if (v && typeof v === 'object' && 'value' in v) v = v.value;
  if (v == null || v === '') return 0;
  const n = typeof v === 'number' ? v : Number(String(v).replace(/,/g, ''));
  if (!Number.isFinite(n)) throw new Reject('not_a_number', str(v));
  return n;
};
// Money is rounded once, at the edge, to 2 decimals using integer arithmetic on cents.
export const cents = v => Math.round((num(v) + Number.EPSILON * Math.sign(num(v))) * 100);
export const money = v => cents(v) / 100;

export const OPS = {
  const: (_v, _row, _ctx, value) => value,
  copy: v => v,
  trim: v => str(v).trim().replace(/\s+/g, ' '),
  upper: v => str(v).toUpperCase(),
  lower: v => str(v).toLowerCase(),
  truncate: (v, _row, _ctx, n) => str(v).slice(0, n),
  code: (v, _row, _ctx, n = 20) => code(v, n),
  // Text before the first separator, e.g. "1000:Cash" -> "1000".
  before: (v, _row, _ctx, sep) => { const s = str(v); const i = s.indexOf(sep); return i < 0 ? s : s.slice(0, i); },
  after: (v, _row, _ctx, sep) => { const s = str(v); const i = s.indexOf(sep); return i < 0 ? s : s.slice(i + sep.length); },
  default: (v, _row, _ctx, value) => (v == null || v === '' ? value : v),
  required: (v, _row, _ctx, name) => { if (v == null || v === '') throw new Reject('required', name || 'value'); return v; },
  map: (v, _row, ctx, name, fallback) => {
    const table = ctx?.crosswalks?.[name];
    if (!table) throw new Reject('unknown_crosswalk', name);
    const hit = table[str(v)];
    if (hit !== undefined) return hit;
    if (fallback !== undefined) return fallback;
    throw new Reject('unmapped_value', `${name}:${str(v)}`);
  },
  date: v => {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(str(v));
    if (!m) throw new Reject('bad_date', str(v));
    return `${m[1]}-${m[2]}-${m[3]}`;
  },
  // A date that may be missing: blank stays blank (pair with omit_empty) instead of rejecting the row.
  date_optional: v => (v == null || v === '' ? '' : OPS.date(v)),
  // Business Central employee status from two Workday flags: not active = Terminated, on leave = Inactive.
  employee_status: (_v, row, _ctx, activePath, leavePath) => { const a = get(row, activePath); if (a == null || a === '') throw new Reject('required', activePath); return (!OPS.bool(a) ? 'Terminated' : OPS.bool(get(row, leavePath)) ? 'Inactive' : 'Active'); },
  number: v => num(v),
  money: v => money(v),
  // BC journal amount: debit positive, credit negative.
  debit_minus_credit: (_v, row, _ctx, debitPath, creditPath) => (cents(get(row, debitPath)) - cents(get(row, creditPath))) / 100,
  negate: v => -num(v),
  bool: v => v === true || /^(1|y|yes|true)$/i.test(str(v)),
  concat: (_v, row, _ctx, ...parts) => parts.map(p => (p.startsWith('$') ? str(get(row, p.slice(1))) : p)).join(''),
};

// field spec: { dst, src?, ops?: [[name, ...args] | name] }
export function applyField(spec, row, ctx) {
  let v = spec.src != null ? get(row, spec.src) : undefined;
  for (const op of spec.ops || []) {
    const [name, ...args] = Array.isArray(op) ? op : [op];
    const fn = OPS[name];
    if (!fn) throw new Error(`unknown transform op "${name}" for ${spec.dst}`);
    v = fn(v, row, ctx, ...args);
  }
  return v;
}

const canonical = o => JSON.stringify(o, Object.keys(o).sort());
export const payloadHash = payload => createHash('sha256').update(canonical(payload)).digest('hex').slice(0, 16);

// One source row -> { key, payload, hash } or { reject }.
export function transformRow(entity, row, ctx = {}) {
  try {
    const payload = {};
    for (const f of entity.fields) {
      const v = applyField(f, row, ctx);
      if (v === undefined || (v === '' && f.omit_empty)) continue;
      payload[f.dst] = v;
    }
    const key = payload[entity.target.key];
    if (key == null || key === '') throw new Reject('required', entity.target.key);
    return { key: String(key), payload, hash: payloadHash(payload) };
  } catch (e) {
    if (e instanceof Reject) return { reject: { code: e.code, detail: e.detail } };
    throw e;
  }
}

export function transformAll(entity, rows, ctx = {}) {
  const out = [], rejects = [], seen = new Map();
  rows.forEach((row, i) => {
    const r = transformRow(entity, row, ctx);
    if (r.reject) return rejects.push({ index: i, ...r.reject });
    if (seen.has(r.key)) {
      if (seen.get(r.key) !== r.hash) rejects.push({ index: i, code: 'duplicate_key', detail: r.key });
      return;
    }
    seen.set(r.key, r.hash);
    out.push(r);
  });
  out.sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
  return { records: out, rejects };
}
export { get as getPath };
